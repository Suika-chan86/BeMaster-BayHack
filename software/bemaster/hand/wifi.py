"""One or two authenticated STS buses. All timing is based on monotonic clocks, never frame count."""

import asyncio
import hashlib
import hmac
import secrets
import socket
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from . import training_plan as plan
from .commission import check_settings, parse_check
from .discovery import PORT, resolve
from .evaluation import posture

DRIVE_CAPS = {"L": "BM4L2 50", "R": "BM5R2 50"}
RIGHT_FOUR_CAPS = "BM4R2 50"
BM6_CAPS = {"L": "BM6L 50", "R": "BM6R 50"}
_STANDARD_CAPS = {BM6_CAPS["L"]: DRIVE_CAPS["L"], BM6_CAPS["R"]: RIGHT_FOUR_CAPS}
ERRORS = {
    "uart_timeout": "舵机无响应，请检查分线器供电、信号线和 ID 1–6",
    "uart_packet": "舵机回包校验失败，请检查线束与 ID 冲突",
    "start_or_limit": "起点或行程与台架标定不一致",
    "voltage_or_temperature": "电压或温度超限",
    "model_or_mode": "须使用 STS3032-C001 单圈位置模式",
    "wrong_id": "舵机编号错误",
    "not_released": "采集要求六轴全部卸力",
    "not_stationary": "请保持该姿态静止后再读取",
    "timeout": "设备通信超时",
    "unsupported": "当前为旧版固件，请检查无线训练固件",
    "link_lost": "板端心跳超时，检查热点后请断电复核",
    "sustained_output": "输出持续达到上限，检查机械阻力",
    "no_progress": "编码器未向目标前进，请排查卡阻",
    "off_path": "位置偏离预期行程",
    "hold_error": "无法保持已标定位置",
    "arrival_timeout": "未及时到位，请核对行程和实测换指时间",
    "thumb_mismatch": "拇指两轴运动偏差过大",
    "release_unconfirmed": "未确认全部卸力，请立即切断动力",
    "restore_unconfirmed": "未确认输出上限恢复，请切断动力复查",
    "motion_settings": "核对速度及加速度与设备允许值",
    "preset_unstable": "预置时舵机状态不稳定，请断电核对起点、指令回读及负载",
    "output_limit": "输出限制不符合单轴配置",
    "arm_window": "预置时钟超出允许范围",
    "missing_go": "启动确认超时",
    "scan_slow": "六轴扫描超时，请检查总线",
    "late_command": "板端调度超时，已取消后续动作",
    "busy": "设备已有会话，请先停止",
    "locked": "设备已锁定，请断电检查后再启动",
}


def standard_caps(caps):
    """Recognize exact BM6 capabilities only for the existing, short-travel protocols."""
    return _STANDARD_CAPS.get(caps, caps)


def now():
    return time.monotonic() * 1000


async def both(boards, fn):
    """No orphan coroutine may write a late command after stop."""
    tasks = {side: asyncio.create_task(fn(b)) for side, b in boards.items()}
    try:
        await asyncio.gather(*tasks.values())
        return {s: t.result() for s, t in tasks.items()}
    finally:
        for t in tasks.values():
            if not t.done():
                t.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)


def pose(values):
    if len(values) != 6 or any(not x.isdecimal() or not 0 <= int(x) <= 4095 for x in values):
        raise ValueError("六轴反馈不完整")
    return list(map(int, values))


class Board:
    def __init__(self, side):
        self.side = side
        self.name = "左手" if side == "L" else "右手"
        self.sock = None
        self.caps = None
        self.offset = 0.0
        self.uncertainty = 0.0
        self.seq = time.time_ns()

    async def connect(self):
        obj = plan.pairing(self.side)
        self.mac = obj["mac"]
        try:
            self.ip, self.key, self.boot = await asyncio.to_thread(
                resolve, self.mac, bytes.fromhex(obj["key"]), obj["ip"]
            )
        except (KeyError, TypeError, ValueError, OSError, RuntimeError) as e:
            raise ValueError(f"{self.name}未上线，请检查供电和相同 2.4 GHz 热点") from e
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.connect((self.ip, PORT))
        await self.expect("PING", "PONG " + self.mac)
        try:
            self.caps = await self.call("CAPS")
            readable = {"BM4 50", DRIVE_CAPS[self.side]}
            if self.side == "R":
                readable.update(("BM5R 50", RIGHT_FOUR_CAPS))
            if standard_caps(self.caps) not in readable:
                raise ValueError("固件类型不匹配")
        except ValueError as exc:
            raise ValueError(
                f"{self.name}训练固件未就绪，请检查 BM4、BM5R 或 BM6 版本及网络"
            ) from exc

    def decode(self, fields):
        if self.side != "R" or standard_caps(self.caps) == RIGHT_FOUR_CAPS:
            return pose(fields)
        if len(fields) != 6 or (self.caps in ("BM5R 50", "BM5R2 50") and fields[5] != "-1"):
            raise ValueError("右手通道与固件不符")
        # BM4 can still be used read-only. Never forward its unused sixth reading.
        return pose([*fields[:5], "0"])[:5] + [None]

    def require_drive_firmware(self, *, four=False):
        caps = standard_caps(self.caps)
        if four:
            if self.side != "R" or caps != RIGHT_FOUR_CAPS:
                raise ValueError("四轴台架参数仅适用于右手 BM4R2 或 BM6R 固件，未发送动作")
            return plan.drive_ids(self.side, "BM4R2")
        if self.side == "R" and caps == RIGHT_FOUR_CAPS:
            raise ValueError("右手为四轴联调固件，不能使用三轴曲谱参数，未发送动作")
        if caps != DRIVE_CAPS[self.side]:
            version = DRIVE_CAPS[self.side].split()[0]
            raise ValueError(f"{self.name}旧固件仅可采集。助力需 {version} 固件，未发送动作")
        return plan.drive_ids(self.side)

    def sign(self, body):
        return hmac.new(self.key, body, hashlib.sha256).hexdigest().encode()

    async def call(self, command, *, timeout=0.17, tries=2, allow_closed=False):
        loop = asyncio.get_running_loop()
        for _ in range(tries):
            self.seq += 1
            number = str(self.seq).encode()
            raw = number + b" " + command.encode("ascii")
            packet = raw + b" " + self.sign(b"Q " + raw)
            try:
                async with asyncio.timeout(timeout):
                    await loop.sock_sendall(self.sock, packet)
                    while True:
                        reply = await loop.sock_recv(self.sock, 1500)
                        body, _, tag = reply.rpartition(b" ")
                        if not hmac.compare_digest(tag, self.sign(b"A " + body)):
                            continue
                        ref, _, value = body.partition(b" ")
                        if ref != number:
                            continue
                        answer = value.decode("ascii")
                        if allow_closed and answer == "ERR closed":
                            return answer
                        if answer.startswith("ERR "):
                            code = answer[4:].partition(" ")[0]
                            msg = ERRORS.get(code, "控制板拒绝操作，请检查设备")
                            detail = answer[4:260] if code == "preset_unstable" else answer[4:80]
                            raise ValueError(f"{self.name} · {msg}（{detail}）")
                        return answer
            except TimeoutError:
                continue
        raise ValueError(f"{self.name} {command.split()[0]} 超时，请检查热点或设备电源")

    async def expect(self, command, answer, **kwargs):
        if await self.call(command, **kwargs) != answer:
            raise ValueError(f"{self.name} {command.split()[0]} 返回格式不符")

    async def sync(self):
        estimates = []
        for _ in range(9):
            before = now()
            try:
                result = await self.call("CLOCK", timeout=0.110, tries=1)
            except ValueError:
                continue
            after = now()
            code, _, tick = result.partition(" ")
            if code == "CLOCK" and tick.isdecimal() and 0 <= int(tick) < 2**32:
                estimates.append((after - before, int(tick) - (before + after) / 2))
        best = sorted(estimates)[:3]
        if (
            len(estimates) < 5
            or best[0][0] > 65
            or max(x[1] for x in best) - min(x[1] for x in best) > 36
        ):
            raise ValueError(self.name + "网络时延不稳定，无法对时，请检查热点")
        self.offset = sorted(o for _, o in best)[1]
        self.uncertainty = round(best[-1][0] / 2 + 1, 1)

    def local_time(self, board_ms):
        if not 0 <= board_ms < 2**32:
            raise ValueError("板端时间戳无效")
        t = now()
        d = (board_ms - (t + self.offset) + 2**31) % 2**32 - 2**31
        if not -6000 < d < 100:
            raise ValueError(self.name + "时钟已失步")
        return t + d

    async def sense(self):
        fields = (await self.call("SENSE", timeout=0.35)).split()
        if len(fields) != 8 or fields[0] != "POSE":
            raise ValueError(self.name + "缺少卸力位置反馈")
        return self.decode(fields[2:])

    async def verify_release(self, id_, completed):
        # SENSE checks actual torque-enable registers. A STOP ACK alone is insufficient.
        await self.sense()
        if completed:
            terminal = await self.call(f"STATE {id_}", allow_closed=True)
            if terminal != "ERR closed":
                raise ValueError(self.name + "未确认正常结束")

    async def configure(self, id_, axes, jobs, *, four=False):
        active = self.require_drive_firmware(four=four)
        if len(axes) != 6 or any(
            (i in active) != (motor is not None) for i, motor in enumerate(axes, 1)
        ):
            raise ValueError(f"{self.name}台架轴与固件不匹配")
        # Six wire slots are mandatory. Support fingers and any unused axis
        # must stay at the no-write sentinel even for a malformed plan.
        if any(
            len(batch) != 8
            or any(goal != -1 for i, goal in enumerate(batch[2:], 1) if i not in active)
            for batch in jobs
        ):
            raise ValueError(f"{self.name}含未启用的目标")
        await self.expect(f"NEW {id_}", "OK")
        for i in active:
            m = axes[i - 1]
            await self.expect(
                f"AXIS {id_} {i} {m.home} {m.low} {m.high} {m.speed} {m.acc} {m.cap} {m.tolerance}",
                "OK",
            )
        for j, batch in enumerate(jobs):
            args = " ".join(map(str, batch))
            await self.expect(f"AT {id_} {j} {args}", "OK")


@asynccontextmanager
async def wireless(scope="both"):
    """Resolve only requested hands. Never open an extra board as a fallback."""
    identities = plan.device_ids(scope)
    boards = {side: Board(side) for side in plan.sides(scope)}
    try:
        await both(boards, Board.connect)
        if any(identities[side] != board.mac for side, board in boards.items()):
            raise ValueError("配对身份已改变，请重新检查设备")
        if len(boards) == 2 and (
            boards["L"].ip == boards["R"].ip or boards["L"].boot == boards["R"].boot
        ):
            raise ValueError("设备身份重复，拒绝联动")
        yield boards
    finally:
        for b in boards.values():
            if b.sock:
                b.sock.close()


class ReleasedAfterStop(asyncio.CancelledError):
    """Cancellation with a positively verified release from each selected controller."""


@asynccontextmanager
async def supervised(boards, *, drive):
    id_ = secrets.token_hex(4)
    finished = False
    cancelled = False
    try:
        yield id_
        finished = True
    except asyncio.CancelledError:
        cancelled = True
    finally:
        # Even if the request was cancelled during an ACK, complete the independent
        # stop sequence before closing sockets or releasing the device lock.
        async def stop(b):
            try:
                await b.expect(f"STOP {id_}", f"STOPPED {id_}", timeout=0.24, tries=3)
                if drive:
                    await b.verify_release(id_, finished)
                return None
            except (OSError, ValueError) as exc:
                return str(exc)

        release = asyncio.create_task(both(boards, stop))
        while not release.done():
            try:
                await asyncio.shield(release)
            except asyncio.CancelledError:
                cancelled = True
        target = "右手" if set(boards) == {"R"} else "双手"
        if release.cancelled():
            raise ValueError(f"未确认{target}卸力，请立即物理断电核对")
        errors = [error for error in release.result().values() if error is not None]
        if errors:
            if drive:
                raise ValueError(
                    f"未确认{target}全部卸力并正常结束，请立即物理切断{target}动力并检查。"
                    + "。".join(errors)
                )
            raise ValueError(f"采集停止未收到{target}确认，请检查网络。采集期间未发送运动指令")
    if cancelled:
        if drive:
            raise ReleasedAfterStop()
        raise asyncio.CancelledError()


@dataclass
class Sampler:
    side: str
    seq: int = 0
    gaps: int = 0
    latest: float | None = None
    rows: list[dict] = field(default_factory=list)

    async def fetch(self, b, id_, origin):
        answer = await b.call(f"FETCH {id_} {self.seq}", timeout=0.175, tries=3)
        fields = answer.split()
        if not 3 <= len(fields) <= 15 or fields[:2] != ["DATA", id_]:
            raise ValueError("无效的采样帧")
        first = int(fields[2])
        if first < self.seq or first - self.seq > 500:
            raise ValueError("采样序号异常")
        self.gaps += first - self.seq
        self.seq = first
        for row in fields[3:]:
            tick, *values = row.split(",")
            board_ms = int(tick)
            t = round(b.local_time(board_ms) - origin, 3)
            if self.latest is not None and t <= self.latest:
                raise ValueError("板端采样时钟异常或重启")
            self.rows.append(
                {
                    "side": self.side,
                    "seq": self.seq,
                    "tMs": t,
                    "boardMs": board_ms,
                    "values": b.decode(values),
                }
            )
            self.seq += 1
            self.latest = t
        return len(fields) - 3


async def record(boards, duration, preroll, emit, stop=None, *, calibration=None):
    streams = {s: Sampler(s) for s in boards}
    await both(boards, Board.sync)
    async with supervised(boards, drive=False) as id_:
        await both(boards, lambda b: b.expect(f"CAPTURE {id_}", f"CAPTURING {id_}", timeout=0.35))
        origin = now() + preroll
        await emit({"op": "ready", "prerollMs": preroll, "durationMs": duration})
        last_frame = -1e12
        while True:
            tick = now()
            n = await both(boards, lambda b: streams[b.side].fetch(b, id_, origin))
            elapsed = now() - origin
            if all(s.rows for s in streams.values()) and elapsed - last_frame >= 65:
                positions = {k: s.rows[-1]["values"] for k, s in streams.items()}
                frame = {
                    "op": "frame",
                    "elapsedMs": round(elapsed, 2),
                    "count": sum(len(s.rows) for s in streams.values()),
                    "positions": positions,
                }
                if calibration is not None and elapsed < 0:
                    # Confirm against actual board samples, not slow browser refreshes.
                    previous = {}
                    for k, s in streams.items():
                        if len(s.rows) < 2:
                            continue
                        a, b = s.rows[-2:]
                        if (
                            b["seq"] == a["seq"] + 1
                            and 10 <= b["tMs"] - a["tMs"] <= 30
                            and 0 <= elapsed - b["tMs"] <= 120
                        ):
                            previous[k] = a["values"]
                    frame["posture"] = posture(positions, calibration, previous)
                await emit(frame)
                last_frame = elapsed
            if stop is not None and stop.is_set():
                break
            if elapsed >= duration and (
                all(s.latest is not None and s.latest >= duration for s in streams.values())
                or elapsed >= duration + 550
            ):
                break
            if any(x == 12 for x in n.values()):
                continue
            await asyncio.sleep(max(0.002, (tick + 78 - now()) / 1000))
    samples = sorted(
        [row for s in streams.values() for row in s.rows if -200 <= row["tMs"] <= duration + 100],
        key=lambda row: row["tMs"],
    )
    stats = {
        k: {"dropped": v.gaps, "received": len(v.rows), "clockUncertaintyMs": boards[k].uncertainty}
        for k, v in streams.items()
    }
    for side, stream in streams.items():
        if len(stream.rows) > 1:
            diffs = [
                b["tMs"] - a["tMs"] for a, b in zip(stream.rows, stream.rows[1:], strict=False)
            ]
            stats[side]["measuredHz"] = round(len(diffs) * 1000 / sum(diffs), 2)
            stats[side]["maxIntervalMs"] = round(max(diffs), 2)
    return samples, stats


@asynccontextmanager
async def _drive_display(emit):
    """Keep the start message ordered and coalesce frames during WebSocket backpressure."""
    ready = asyncio.get_running_loop().create_future()
    frames = asyncio.Queue(maxsize=1)

    async def display():
        message = await ready
        final = False
        while True:
            async with asyncio.timeout(0.25):
                await emit(message)
            if final:
                return
            message, final = await frames.get()

    sender = asyncio.create_task(display())
    try:
        yield ready, frames, sender
        # The inner supervision context has already released the actuators.
        try:
            await sender
        except asyncio.CancelledError:
            raise ReleasedAfterStop() from None
    finally:
        if not sender.done():
            sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)


class SegmentFeedback:
    """Validate each stationary checkpoint against board time, never a queue ACK alone."""

    def __init__(self, jobs, motors):
        self.motors = motors
        self.points = sorted(
            (due, index, i, goal)
            for index, (_, due, *targets) in enumerate(jobs, 1)
            for i, goal in enumerate(targets, 1)
            if goal != -1
        )
        self.confirmed = 0
        self.max_error = 0

    def observe(self, elapsed, sent, positions):
        for i, motor in enumerate(self.motors, 1):
            if motor and not motor.low <= positions[i - 1] <= motor.high:
                raise ValueError(f"R{i} 分段回读越过台架限位")
        while self.confirmed < len(self.points):
            due, index, i, goal = self.points[self.confirmed]
            if elapsed < due:
                break
            # Once the hold ends, the same value might belong to a later move.
            if elapsed >= due + plan.SETTLE_MS or sent < index:
                raise ValueError(f"R{i} 分段到位回读缺失，已中止")
            error = abs(positions[i - 1] - goal)
            if error > self.motors[i - 1].tolerance:
                raise ValueError(f"R{i} 分段位置偏差 {error} 步，已中止")
            self.confirmed += 1
            self.max_error = max(self.max_error, error)
        return {"confirmed": self.confirmed, "total": len(self.points), "maxError": self.max_error}


async def drive(boards, notes, duration, rig, poses, emit, *, segmented=False):
    if set(boards) != set(plan.sides(rig.scope)) or any(
        side != board.side for side, board in boards.items()
    ):
        raise ValueError("驱动范围与已连接设备不一致，未发送动作")
    four = getattr(rig, "layout", None) == "BM4R2"
    if four and rig.scope != "right":
        raise ValueError("BM4R2 四轴台架参数仅适用于右手单独驱动")
    lead, jobs = (
        plan.drive_plan(notes, poses, rig, segmented=True)
        if segmented
        else plan.drive_plan(notes, poses, rig)
    )
    if set(jobs) != set(boards):
        raise ValueError("动作计划与已连接设备不一致，未发送动作")
    active = {side: board.require_drive_firmware(four=four) for side, board in boards.items()}
    if four:
        # Validate the live register snapshot against the independent rig.
        # No upload or session state is created if the board fails this gate.
        details = parse_check(await boards["R"].call("CHECK", timeout=0.4), four=True)
        fault = check_settings(details, rig)
        if fault:
            raise ValueError(fault)
    if "L" in boards and boards["L"].caps == BM6_CAPS["L"]:
        left = parse_check(await boards["L"].call("CHECK", timeout=0.4), four=True, side="L")
        fault = check_settings(left, rig, side="L")
        if fault:
            raise ValueError(fault)
    current = await both(boards, Board.sense)
    for side, measured in current.items():
        for i in active[side]:
            val, axis = measured[i - 1], getattr(rig, side)[i - 1]
            if not axis.at_home(val):
                raise ValueError(f"{side}{i} 未在标定起点，请断电核对")
    feedback = None
    if segmented:
        # The controller accepts AT only while loading. Correct the initial
        # waypoints once from measured starts and retain the same final goals.
        for axis in details["axes"]:
            i = int(axis["id"][1:])
            if abs(current["R"][i - 1] - axis["position"]) > rig.R[i - 1].start_tolerance:
                raise ValueError(f"R{i} 自检和分段起点不一致")
        lead, jobs = plan.drive_plan(notes, poses, rig, segmented=True, start=current["R"])
        feedback = SegmentFeedback(jobs["R"], rig.R)
    async with (
        _drive_display(emit) as (ready, frames, sender),
        supervised(boards, drive=True) as id_,
    ):
        await both(
            boards, lambda b: b.configure(id_, getattr(rig, b.side), jobs[b.side], four=four)
        )
        await both(boards, Board.sync)
        # Selected devices prepare at low output, then require GO and ongoing heartbeats.
        preparation = 2450
        final_wait = 250
        # Upload and clock sync can consume the remainder of a short calibration lease.
        if (
            rig.expires.timestamp()
            <= time.time() + (preparation + lead + duration + final_wait) / 1000
        ):
            raise ValueError("台架标定有效期不足以覆盖预备和播放，请重新核验")
        epoch = now() + preparation

        async def arm(b):
            due = round(epoch + b.offset) % 2**32
            await b.expect(
                f"ARM {id_} {len(jobs[b.side])} {due}", f"ARMED {id_}", timeout=0.58, tries=1
            )

        await both(boards, arm)
        if now() > epoch - 800:
            raise ValueError("设备预置过晚，取消本轮")
        await both(boards, lambda b: b.expect(f"GO {id_}", f"RUNNING {id_}", timeout=0.130))
        origin = epoch + lead
        ready.set_result(
            {"op": "ready", "prerollMs": round(origin - now()), "durationMs": duration}
        )
        sent = {k: 0 for k in boards}
        sampled = {k: -float("inf") for k in boards}
        final = {side: {i: getattr(rig, side)[i - 1].home for i in active[side]} for side in boards}
        for side, batches in jobs.items():
            for _, _, *targets in batches:
                for i in active[side]:
                    if targets[i - 1] != -1:
                        final[side][i] = targets[i - 1]

        async def read(b):
            fields = (await b.call(f"STATE {id_}", timeout=0.125)).split()
            if len(fields) != 10 or fields[:2] != ["STATE", id_]:
                raise ValueError(b.name + "状态不可用，请停机检查")
            count = int(fields[2])
            stamp = b.local_time(int(fields[3]))
            if (
                not sent[b.side] <= count <= len(jobs[b.side])
                or abs(stamp - now()) > 250
                or stamp + 1 < sampled[b.side]
            ):
                raise ValueError(b.name + "驱动状态过期")
            sampled[b.side] = stamp
            sent[b.side] = count
            return b.decode(fields[4:])

        async def monitor():
            while True:
                at = now()
                positions = await both(boards, read)
                elapsed = now() - origin
                progress = None
                if feedback is not None:
                    progress = feedback.observe(sampled["R"] - epoch, sent["R"], positions["R"])
                complete = False
                if elapsed >= duration:
                    if any(sent[k] != len(jobs[k]) for k in boards):
                        raise ValueError("动作序列未完成")
                    # Check feedback from after the last beat, not the queue cursor alone.
                    if all(t >= origin + duration for t in sampled.values()):
                        if progress and progress["confirmed"] != progress["total"]:
                            raise ValueError("分段到位回读不完整")
                        for side, targets in final.items():
                            for i, target in targets.items():
                                if (
                                    abs(positions[side][i - 1] - target)
                                    > getattr(rig, side)[i - 1].tolerance
                                ):
                                    raise ValueError(f"{side}{i} 末音未到位")
                        complete = True
                    elif elapsed - duration > final_wait:
                        raise ValueError("未收到末音结束后的反馈")
                frame = {
                    "op": "frame",
                    "positions": positions,
                    "count": sum(sent.values()),
                    "elapsedMs": round(elapsed, 1),
                }
                if progress:
                    frame["feedback"] = progress
                if frames.full():
                    frames.get_nowait()
                frames.put_nowait((frame, complete))
                if complete:
                    return
                await asyncio.sleep(max(0.002, (at + 65 - now()) / 1000))

        # A failed, timed-out or cancelled browser send must interrupt even a
        # pending STATE retry. Drain the board operation before starting STOP.
        poller = asyncio.create_task(monitor())
        try:
            await asyncio.wait((poller, sender), return_when=asyncio.FIRST_COMPLETED)
            if sender.done():
                sender.result()
            poller.result()
        finally:
            if not poller.done():
                poller.cancel()
            await asyncio.gather(poller, return_exceptions=True)
