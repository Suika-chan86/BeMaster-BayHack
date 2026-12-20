"""STS3032-C001, right-hand fixture only, Waveshare 115200 serial forwarding.

One owner calls prepare, move and feedback in sequence, then closes in finally.
The forwarder has no independent watchdog. Physical power cutoff is essential.
Protocol: https://ftservo.github.io/ftservo-wiki/reference/protocol/ft-scs/
Registers: https://ftservo.github.io/ftservo-wiki/reference/parameter/memory-sts/
"""

import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass
from struct import pack

import serial
from serial.tools import list_ports

IDS = range(1, 7)
DETACHED_HOME = 600


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def _word(raw: bytes, index: int) -> int:
    return int.from_bytes(raw[index : index + 2], "little")


def _still(raw: bytes) -> bool:
    return not _word(raw, 58) and not raw[66]


@dataclass(frozen=True)
class Axis:
    id: int
    home: int
    low: int
    high: int
    torque_pct: int
    speed_pct: int
    acc_pct: int
    tolerance: int = 4

    def __post_init__(self):
        _require(all(type(v) is int for v in vars(self).values()), "舵机参数须为整数")
        _require(
            self.id in IDS and 0 <= self.low <= self.home <= self.high <= 4095,
            f"ID {self.id} 编号或限位错误",
        )
        _require(
            all(1 <= v <= 90 for v in (self.torque_pct, self.speed_pct, self.acc_pct)),
            f"ID {self.id} 输出、速度和加速度须在 1–90% 内",
        )
        _require(1 <= self.tolerance <= 16, f"ID {self.id} 容差须在 1–16 步内")


@dataclass(frozen=True)
class _Drive:
    axis: Axis
    cap: int
    speed: int
    acc: int

    def goal(self, position: int, *, preset: bool = False) -> bytes:
        _require(
            type(position) is int and self.axis.low <= position <= self.axis.high,
            f"ID {self.axis.id} 目标越界",
        )
        acc, speed = (min(self.acc, 5), min(self.speed, 150)) if preset else (self.acc, self.speed)
        return pack("<BHHH", acc, position, 0, speed)


def _drive(axis: Axis, cfg: bytes, old_cap: int) -> _Drive:
    i = axis.id
    _require(_word(cfg, 9) <= axis.low <= axis.high <= _word(cfg, 11), f"ID {i} 标定越过硬件限位")
    # 0 is a special maximum, never round small requests down to zero.
    cap = old_cap * axis.torque_pct // 100
    speed = cfg[82] * cfg[84] * axis.speed_pct // 100
    acc = cfg[85] * axis.acc_pct // 100
    _require(
        cap > 0 and min(cap, 80) >= cfg[24] and acc > 0 and min(150, speed) >= cfg[82] * cfg[83],
        f"ID {i} 预置或运行参数低于硬件下限",
    )
    return _Drive(axis, cap, speed, acc)


class _Travel:
    """Measure progress from encoder samples, never from a command ACK or poll count."""

    def __init__(self, start: int, goal: int, now: float):
        self.goal = goal
        self.low, self.high = sorted((start, goal))
        self.best = self.checkpoint = abs(goal - start)
        self.last_progress = now

    def check(self, axis: Axis, position: int, now: float, loaded_for: float) -> None:
        error = abs(position - self.goal)
        _require(
            self.low - 32 <= position <= self.high + 32 and error <= self.best + 32,
            f"ID {axis.id} 反向移动或偏离预期路径",
        )
        self.best = min(self.best, error)
        if error <= axis.tolerance or error <= self.checkpoint - 4:
            self.checkpoint, self.last_progress = error, now
        stalled = now - self.last_progress
        _require(stalled < 0.12 or loaded_for < 0.10, f"ID {axis.id} 高输出但未向目标前进")
        _require(stalled < 0.38, f"ID {axis.id} 位置无进展，请检查卡阻")


class Bus:
    def __init__(self, port: str, serial_number: str):
        matches = [
            device
            for device in list_ports.comports()
            if (device.vid, device.pid) == (0x10C4, 0xEA60)
            and device.serial_number == serial_number
        ]
        _require(
            bool(serial_number) and len(matches) == 1 and matches[0].device == port,
            "CP210x 的端口、序列号不匹配或不唯一",
        )
        self._port = serial.Serial(port, 115200, timeout=0.115, write_timeout=0.12, exclusive=True)
        self._cfg: dict[int, bytes] = {}
        self._drives: dict[int, _Drive] = {}
        self._original: dict[int, bytes] = {}
        self._commands: dict[int, bytes] = {}
        self._loaded: dict[int, float] = {}
        self._positions: dict[int, int] = {}
        self._travel: dict[int, _Travel] = {}
        self.settled: set[int] = set()
        self._ready = False
        self._used = False
        self._guard: Callable[[], None] = lambda: None
        time.sleep(0.65)

    def _send(self, device: int, instruction: int, params: bytes) -> None:
        body = bytes((device, len(params) + 2, instruction)) + params
        frame = b"\xff\xff" + body + bytes((~sum(body) & 255,))
        _require(self._port.write(frame) == len(frame), "串口写入不完整")

    def _read(self, i: int, start: int, size: int) -> bytes:
        self._port.reset_input_buffer()
        self._send(i, 2, bytes((start, size)))
        reply = self._port.read(size + 6)
        prefix = f"ID {i} 寄存器 {start}"
        _require(len(reply) == size + 6, f"{prefix} 回包超时或不完整，请检查串口转发")
        _require(
            reply[:4] == bytes((255, 255, i, size + 2)) and sum(reply[2:]) % 256 == 255,
            f"{prefix} 回包格式或校验错误",
        )
        _require(reply[4] == 0, f"{prefix} 设备报警 0x{reply[4]:02X}")
        # Pad to index fields by their documented register numbers.
        return bytes(start) + reply[5:-1]

    def _sync(self, address: int, values: dict[int, bytes]) -> None:
        # SYNC_WRITE carries a list of selected IDs. There is no write ACK.
        width = {40: 1, 41: 7, 48: 2}[address]
        _require(
            bool(values)
            and all(type(i) is int and i in IDS and len(v) == width for i, v in values.items()),
            "同步写入参数错误",
        )
        rows = b"".join(bytes((i,)) + v for i, v in values.items())
        self._send(254, 0x83, bytes((address, width)) + rows)

    def _sample(self, i: int, *, idle: bool = False) -> bytes:
        self._guard()
        cfg = self._cfg[i]
        r = self._read(i, 40, 27)
        _require(r[55] == 1 and not r[64] and not r[65], f"ID {i} 未锁定、报警或有待执行指令")
        _require(
            50 <= r[62] <= 65 and cfg[15] < r[62] < cfg[14] and r[63] < min(50, cfg[13]),
            f"ID {i} 电压或温度异常",
        )
        _require(_word(cfg, 9) <= _word(r, 56) <= _word(cfg, 11), f"ID {i} 超出硬件限位")
        _require(0 < _word(r, 48) <= _word(cfg, 16) <= 1000, f"ID {i} 扭矩限制异常")
        if idle:
            _require(not r[40] and _still(r), f"ID {i} 未静止或未卸力")
        return r

    def inspect(self) -> dict[int, int]:
        """Read all six axes without sending any writes."""
        _require(not self._used, "请重新连接后自检")
        positions = {}
        for i in IDS:
            self._guard()
            cfg = self._read(i, 0, 40)
            _require(
                cfg[2:7] == bytes((0, 9, 2, i, 0))
                and cfg[18] == 108
                and cfg[30] == 1
                and cfg[33] == 0
                and _word(cfg, 9) < _word(cfg, 11) <= 4095,
                f"ID {i} 需要 STS3032-C001 单圈位置模式和对应相位",
            )
            _require(
                cfg[19] & 36 == 36 and cfg[35] > 0 and 0 < cfg[36] <= 100,
                f"ID {i} 过热或过载保护配置异常",
            )
            self._guard()
            cfg += self._read(i, 82, 4)[40:]
            _require(
                cfg[82] == 50 and 0 < cfg[83] <= cfg[84] <= 160 and 0 < cfg[85] <= 254,
                f"ID {i} 出厂速度或加速度范围异常",
            )
            self._cfg[i] = cfg
            positions[i] = _word(self._sample(i, idle=True), 56)
        return positions

    @contextmanager
    def _protected(self):
        try:
            yield
        except BaseException:
            self.release()
            raise

    def prepare(self, axes: Iterable[Axis], guard: Callable[[], None]) -> None:
        """Require the actual start pose. Never drive to an assumed home."""
        with self._protected():
            self._guard = guard
            items = list(axes)
            _require(sorted(a.id for a in items) == list(IDS), "须提供唯一的 ID 1–6")
            previous = self.inspect()
            originals = {}
            for a in items:
                i = a.id
                r = self._sample(i, idle=True)
                position = _word(r, 56)
                _require(
                    abs(position - previous[i]) <= 2
                    and abs(position - a.home) <= min(4, a.tolerance),
                    f"ID {i} 起点不稳定或未处在标定初始位",
                )
                drive = _drive(a, self._cfg[i], _word(r, 48))
                self._drives[i] = drive
                self._commands[i] = drive.goal(position, preset=True)
                originals[i] = r[48:50]

            guard()
            self._used = True
            self._original = originals
            caps = {i: d.cap for i, d in self._drives.items()}
            soft = {i: min(v, 80) for i, v in caps.items()}
            self._sync(48, {i: pack("<H", v) for i, v in soft.items()})
            for i in IDS:
                r = self._sample(i, idle=True)
                _require(
                    _word(r, 48) == soft[i]
                    and abs(_word(r, 56) - _word(self._commands[i], 1)) <= 2,
                    f"ID {i} 低输出限值或起点复核失败",
                )

            # Some firmware enables torque as soon as the target is written.
            guard()
            deadline = time.monotonic() + 0.75
            self._sync(41, self._commands)
            enable = {}
            for i in IDS:
                r = self._verify(i, soft[i], preset=True)
                if r[40] == 0:
                    _require(self._at_start(i, r), f"ID {i} 上力前位置改变")
                    enable[i] = b"\x01"
            _require(time.monotonic() < deadline, "预置超时")
            if enable:
                guard()
                self._sync(40, enable)
            # Allow a brief start transient only under the reduced duty cap.
            stable = 0
            while stable < 3:
                time.sleep(0.02)
                stopped = True
                for i in IDS:
                    r = self._verify(i, soft[i], preset=True)
                    _require(r[40] == 1, f"ID {i} 未能确认上力")
                    stopped = stopped and self._at_start(i, r)
                    _require(time.monotonic() < deadline, "预置未在限时内稳定")
                stable = stable + 1 if stopped else 0
            guard()
            self._sync(48, {i: pack("<H", v) for i, v in caps.items()})
            for i in IDS:
                r = self._verify(i, caps[i], preset=True)
                _require(r[40] == 1 and self._at_start(i, r), f"ID {i} 上力状态异常")
                self._positions[i] = _word(r, 56)
                self._travel[i] = _Travel(self._positions[i], _word(r, 42), time.monotonic())
            self._ready = True

    def prepare_detached(self, starts: dict[int, int], guard: Callable[[], None]) -> None:
        """Use only on disconnected shafts. Check all paths before writing any RAM."""
        axes = []
        for i in IDS:
            cfg = self._cfg[i]
            low, high = _word(cfg, 9), _word(cfg, 11)
            _require(low <= DETACHED_HOME <= high, f"ID {i} 的硬件限位不包含 600 步")
            a, b = sorted((starts[i], DETACHED_HOME))
            # Temporary, local corridors for this operation only. Do not change calibration.
            axes.append(Axis(i, starts[i], max(low, a - 12), min(high, b + 12), 10, 2, 2))
        self.prepare(axes, guard)

    def released_positions(self) -> dict[int, int]:
        """After release, recheck torque, stillness, alarms and positions on the same port."""
        _require(self._used and not self._ready and not self._original, "尚未确认卸力")
        return {i: _word(self._sample(i, idle=True), 56) for i in IDS}

    def _at_start(self, i: int, r: bytes) -> bool:
        tolerance = min(4, self._drives[i].axis.tolerance)
        return _still(r) and abs(_word(r, 56) - _word(r, 42)) <= tolerance

    def _verify(self, i: int, cap: int, *, preset: bool = False) -> bytes:
        r = self._sample(i)
        axis = self._drives[i].axis
        _require(_word(r, 48) == cap and r[41:48] == self._commands[i], f"ID {i} 指令回读不符")
        position = _word(r, 56)
        _require(axis.low <= position <= axis.high, f"ID {i} 位置越过软限位")
        load = _word(r, 60) & 1023
        if preset:
            _require(
                r[40] in (0, 1) and abs(position - _word(r, 42)) <= 24 and load < 112,
                f"ID {i} 预置失稳",
            )
        else:
            _require(r[40] == 1, f"ID {i} 运行时已卸力")
            cfg = self._cfg[i]
            now = time.monotonic()
            loaded_for = 0.0
            # Register 60 is output duty, not measured finger force.
            if load >= min(800, cfg[36] * 10, cap):
                loaded_for = now - self._loaded.setdefault(i, now)
                _require(
                    loaded_for < min(0.2, cfg[35] * 0.01),
                    f"ID {i} 持续高输出，请检查阻力",
                )
            else:
                self._loaded.pop(i, None)
            self._travel[i].check(axis, position, now, loaded_for)
        return r

    def move(self, targets: dict[int, int], *, slow: bool = False) -> None:
        """Send one group. The scheduler must poll feedback to confirm execution."""
        with self._protected():
            _require(self._ready, "未预置或已停机")
            _require(all(type(i) is int and i in IDS for i in targets), "通道须为 1–6")
            _require((5 in targets) == (6 in targets), "拇指两轴须同步下发")
            if targets:
                commands = {i: self._drives[i].goal(pos, preset=slow) for i, pos in targets.items()}
                self._guard()
                start = time.monotonic()
                self._sync(41, commands)
                self.settled.difference_update(targets)
                for i, goal in targets.items():
                    if self._travel[i].goal != goal:
                        self._travel[i] = _Travel(self._positions[i], goal, start)
                self._commands.update(commands)

    def feedback(self) -> dict[int, int]:
        """Also publish stationary IDs from this scan. Check goal tolerance separately."""
        with self._protected():
            _require(self._ready, "未预置或已停机")
            samples = {i: self._verify(i, self._drives[i].cap) for i in IDS}
            self.settled = {i for i, r in samples.items() if _still(r)}
            self._positions = {i: _word(r, 56) for i, r in samples.items()}
            return self._positions.copy()

    def release(self) -> None:
        """Disable all before reading any confirmation. Never restore caps under load."""
        self._ready = False
        self.settled.clear()
        if not self._original:
            return
        pending = set(IDS)
        last_error = None
        for _ in range(2):
            try:
                self._sync(40, {i: b"\x00" for i in IDS})
            except (OSError, ValueError) as exc:
                last_error = exc
                continue
            for i in sorted(pending):
                try:
                    if self._read(i, 40, 1)[40] == 0:
                        pending.remove(i)
                except (OSError, ValueError) as exc:
                    last_error = exc
            if not pending:
                break
        if pending:
            raise RuntimeError(f"ID {sorted(pending)} 无法确认卸力，请立即切断动力") from last_error
        self._sync(48, self._original)
        for i in IDS:
            r = self._read(i, 40, 10)
            _require(
                not r[40] and r[48:50] == self._original[i], f"ID {i} 卸力或原限值复核失败，请断电"
            )
        self._original.clear()

    def close(self) -> None:
        try:
            self.release()
        finally:
            self._port.close()
