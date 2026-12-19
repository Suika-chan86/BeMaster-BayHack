"""Wire-level CP210x double. No serial devices are enumerated or opened."""

from dataclasses import replace
from struct import pack
from types import SimpleNamespace

import pytest

from bemaster.hand import bus, homing, session
from bemaster.hand.draft import Draft


class Wire:
    def __init__(self):
        self.memory = {i: bytearray(87) for i in range(1, 7)}
        for i, r in self.memory.items():
            r[3:6] = bytes((9, 2, i))
            r[11:20] = pack("<HBBB HBB", 4095, 70, 85, 45, 1000, 108, 36)
            r[30] = r[55] = 1
            r[35:37] = bytes((30, 90))
            r[48:50] = pack("<H", 500 if i == 4 else 1000)
            r[56:58] = pack("<H", 1000 + i)
            r[62:64] = bytes((60, 29))
            r[82:86] = bytes((50, 1, 160, 250))
        self.reply = b""
        self.writes = []
        self.offline = set()
        self.auto = {1, 3, 5}
        self.corrupt = False
        self.closed = False

    def reset_input_buffer(self):
        self.reply = b""

    def write(self, packet):
        assert not self.closed
        assert packet[:2] == b"\xff\xff"
        assert sum(packet[2:]) % 256 == 255
        i, size, op, addr, width = packet[2:7]
        assert size == len(packet) - 4
        if op == 2:
            assert len(packet) == 8
            body = bytes((i, width + 2, 0)) + self.memory[i][addr : addr + width]
            if i not in self.offline:
                self.reply = b"\xff\xff" + body + bytes(((~sum(body) & 255) ^ self.corrupt,))
        else:
            assert i == 254 and op == 0x83
            assert {40: 1, 41: 7, 48: 2}[addr] == width
            rows = {}
            for j in range(7, len(packet) - 1, width + 1):
                device = packet[j]
                data = packet[j + 1 : j + 1 + width]
                assert device not in rows and len(data) == width
                rows[device] = data
                if device in self.offline:
                    continue
                r = self.memory[device]
                r[addr : addr + width] = data
                if addr == 41:
                    assert r[44:46] == bytes(2)
                    assert r[41] and r[46:48] != bytes(2)
                    if device in self.auto:
                        r[40] = 1
                    r[56:58] = r[42:44]
            self.writes.append((addr, rows))
        return len(packet)

    def read(self, size):
        assert len(self.reply) in (0, size)
        return self.reply

    def close(self):
        self.closed = True


@pytest.fixture
def wire(monkeypatch):
    wire = Wire()
    cp = SimpleNamespace(vid=0x10C4, pid=0xEA60, device="mock", serial_number="unique")
    monkeypatch.setattr(bus.list_ports, "comports", lambda: [cp])

    def connect(port, baud, *, exclusive, timeout, write_timeout):
        assert port == "mock" and baud == 115200 and exclusive and timeout and write_timeout
        return wire

    monkeypatch.setattr(bus.serial, "Serial", connect)
    monkeypatch.setattr(bus, "time", SimpleNamespace(sleep=lambda _: None, monotonic=lambda: 1.0))
    return wire


@pytest.fixture
def axes():
    return [bus.Axis(i, 1000 + i, 980, 1200, 90, 90, 90) for i in range(1, 7)]


@pytest.fixture
def hand(wire):
    return bus.Bus("mock", "unique")


def test_identity_and_read_only_scan(wire):
    for port, serial in [("other", "unique"), ("mock", "other"), ("mock", "")]:
        with pytest.raises(ValueError, match="CP210x"):
            bus.Bus(port, serial)
    hand = bus.Bus("mock", "unique")
    assert hand.inspect() == {i: 1000 + i for i in range(1, 7)}
    hand.close()
    assert not wire.writes and wire.closed


@pytest.mark.parametrize(
    "addr,value",
    [
        (3, 7),
        (6, 2),
        (9, 251),
        (14, 59),
        (18, 0),
        (19, 4),
        (30, 2),
        (33, 1),
        (35, 0),
        (40, 1),
        (55, 0),
        (56, 0),
        (58, 1),
        (62, 49),
        (63, 50),
        (64, 1),
        (65, 1),
        (66, 1),
        (82, 0),
        (84, 255),
        (85, 0),
    ],
)
def test_reject_before_any_write(hand, wire, axes, addr, value):
    if addr == 9:
        wire.memory[6][10] = 3  # Hardware minimum 1019 exceeds the measured pose.
    wire.memory[6][addr] = value
    with pytest.raises(ValueError, match="ID 6"):
        hand.prepare(axes, lambda: None)
    hand.close()
    assert not wire.writes


def test_reject_bad_calibration(hand, wire, axes):
    for args in [
        (True, 1000, 0, 1100, 10, 10, 10),
        (1, 1000, 0, 999, 10, 10, 10),
        (1, 1000, 0, 1100, 91, 1, 1),
        (1, 1000, 0, 1100, 1, 1, 0),
    ]:
        with pytest.raises(ValueError):
            bus.Axis(*args)
    with pytest.raises(ValueError, match="唯一"):
        hand.prepare(axes[:-1] + [axes[0]], lambda: None)
    wire.memory[3][85] = 1
    with pytest.raises(ValueError, match="下限"):
        hand.prepare(axes, lambda: None)
    assert not wire.writes


def test_preset_sync_feedback_and_restore(hand, axes, wire):
    hand.prepare(axes, lambda: None)
    soft, preset, enable, caps = wire.writes
    assert soft == (48, dict.fromkeys(range(1, 7), pack("<H", 80)))
    assert preset == (41, {i: pack("<BHHH", 5, 1000 + i, 0, 150) for i in range(1, 7)})
    assert enable == (40, dict.fromkeys((2, 4, 6), b"\x01"))
    assert caps == (48, {i: pack("<H", 450 if i == 4 else 900) for i in range(1, 7)})
    hand.move({1: 1080, 5: 1010, 6: 990})
    assert wire.writes[-1] == (
        41,
        {i: pack("<BHHH", 225, pos, 0, 7200) for i, pos in [(1, 1080), (5, 1010), (6, 990)]},
    )
    assert hand.feedback() == {1: 1080, 2: 1002, 3: 1003, 4: 1004, 5: 1010, 6: 990}
    hand.release()
    with pytest.raises(ValueError, match="停机"):
        hand.move({1: 1001})
    hand.close()
    assert wire.writes[-2] == (40, dict.fromkeys(range(1, 7), b"\0"))
    assert wire.writes[-1] == (48, {i: pack("<H", 500 if i == 4 else 1000) for i in range(1, 7)})
    assert wire.closed


@pytest.mark.parametrize(
    "bad",
    [{0: 1010}, {7: 1010}, {True: 1010}, {1: 1201}, {1: 979}, {1: 1020.0}, {5: 1010}, {6: 1010}],
)
def test_bad_targets_release_without_motion(hand, wire, axes, bad):
    hand.prepare(axes, lambda: None)
    with pytest.raises(ValueError):
        hand.move(bad)
    assert sum(addr == 41 for addr, _ in wire.writes) == 1
    assert all(not r[40] for r in wire.memory.values())


def test_cancel_after_preset(hand, wire, axes):
    def cancel():
        if len(wire.writes) >= 2:
            raise RuntimeError("stop")

    with pytest.raises(RuntimeError, match="stop"):
        hand.prepare(axes, cancel)
    assert all(not r[40] for r in wire.memory.values())


@pytest.mark.parametrize("addr,value", [(40, 0), (41, 99), (48, 0), (56, 0), (65, 32)])
def test_feedback_fault_releases_all(hand, wire, axes, addr, value):
    hand.prepare(axes, lambda: None)
    wire.memory[3][addr] = value
    with pytest.raises(ValueError, match="ID 3"):
        hand.feedback()
    assert all(not r[40] for r in wire.memory.values())


def test_sustained_output(hand, wire, axes):
    hand.prepare(axes, lambda: None)
    wire.memory[3][60:62] = pack("<H", 900 | (1 << 10))
    hand.feedback()
    bus.time.monotonic = lambda: 1.3
    with pytest.raises(ValueError, match="持续高输出"):
        hand.feedback()
    assert all(not r[40] for r in wire.memory.values())


def test_corrupt_packet_before_preset(hand, axes, wire):
    wire.corrupt = True
    with pytest.raises(ValueError, match="校验"):
        hand.prepare(axes, lambda: None)
    assert not wire.writes


def test_disconnect_attempts_release_on_all_without_restoring_caps(hand, axes, wire):
    hand.prepare(axes, lambda: None)
    wire.offline.add(1)
    with pytest.raises(RuntimeError, match="切断动力"):
        hand.close()
    assert wire.closed
    assert all(not wire.memory[i][40] for i in range(2, 7))
    assert wire.writes[-1] == (40, dict.fromkeys(range(1, 7), b"\0"))


def test_percentage_uses_raw_speed_without_early_rounding(hand, axes, wire):
    axes[0] = replace(axes[0], speed_pct=1)
    hand.prepare(axes, lambda: None)
    expected = pack("<H", 80)
    assert wire.writes[1][1][1][-2:] == expected
    hand.move({1: 1060})
    assert wire.writes[-1][1][1][-2:] == expected
    hand.close()


def test_reject_device_requiring_excessive_preset_speed(hand, axes, wire):
    wire.memory[2][83] = 4
    with pytest.raises(ValueError, match="下限"):
        hand.prepare(axes, lambda: None)
    assert not wire.writes


def test_short_auto_enable_transient_under_reduced_cap(hand, axes, wire):
    reads = 0

    def guard():
        nonlocal reads
        if len(wire.writes) in (2, 3):
            assert wire.memory[1][48:50] == pack("<H", 80)
            # Simulate automatic enable and a short transient for one axis.
            wire.memory[1][66] = int(reads < 10)
            reads += 1

    hand.prepare(axes, guard)
    assert reads >= 10 + 3 * 6
    assert wire.memory[1][48:50] == pack("<H", 900)
    hand.close()


def test_preset_timeout_never_raises_cap_while_enabled(hand, axes, wire):
    now = 1.0
    bus.time.monotonic = lambda: now

    def guard():
        nonlocal now
        now += 0.005
        if len(wire.writes) >= 2:
            wire.memory[1][66] = 1

    with pytest.raises(ValueError, match="限时"):
        hand.prepare(axes, guard)
    assert [addr for addr, _ in wire.writes] == [48, 41, 40, 40, 48]
    assert all(not r[40] for r in wire.memory.values())


@pytest.mark.parametrize("speed,moving", [(0, 1), (600, 0), (0x8001, 1)])
def test_settled_requires_both_speed_and_motion_flag_clear(hand, axes, wire, speed, moving):
    hand.prepare(axes, lambda: None)
    hand.feedback()
    assert hand.settled == set(bus.IDS)
    hand.move({2: 1111})
    assert 2 not in hand.settled
    wire.memory[2][58:60] = pack("<H", speed)
    wire.memory[2][66] = moving
    assert hand.feedback()[2] == 1111
    assert hand.settled == {1, 3, 4, 5, 6}
    wire.memory[2][58:60] = bytes(2)
    wire.memory[2][66] = 0
    hand.feedback()
    assert 2 in hand.settled
    hand.close()
    assert not hand.settled


@pytest.mark.parametrize("first,second", [(1080, 1045), (1080, 1160)])
def test_reversal_or_overshoot_inside_soft_limits_faults(hand, axes, wire, first, second):
    hand.prepare(axes, lambda: None)
    hand.move({2: 1120})
    wire.memory[2][56:58] = pack("<H", first)
    hand.feedback()
    wire.memory[2][56:58] = pack("<H", second)
    with pytest.raises(ValueError, match="反向"):
        hand.feedback()
    assert all(not r[40] for r in wire.memory.values())


@pytest.mark.parametrize("duty,seconds,message", [(100, 0.39, "无进展"), (850, 0.13, "未向目标")])
def test_stall_timeout_not_reset_by_same_goal(hand, axes, wire, duty, seconds, message):
    hand.prepare(axes, lambda: None)
    hand.move({2: 1120})
    wire.memory[2][56:58] = pack("<H", 1002)
    wire.memory[2][60:62] = pack("<H", duty)
    hand.feedback()
    bus.time.monotonic = lambda: 1.0 + seconds
    hand.move({2: 1120})
    wire.memory[2][56:58] = pack("<H", 1003)
    with pytest.raises(ValueError, match=message):
        hand.feedback()
    assert all(not r[40] for r in wire.memory.values())
    assert not hand.settled


def test_slow_progress_and_holding_inside_configured_tolerance(hand, axes, wire):
    axes[1] = replace(axes[1], tolerance=8)
    hand.prepare(axes, lambda: None)
    hand.move({2: 1120})
    now = 1.0
    bus.time.monotonic = lambda: now
    for position in (1040, 1070, 1114, 1114, 1114):
        now += 0.3
        wire.memory[2][56:58] = pack("<H", position)
        assert hand.feedback()[2] == position
    hand.close()


@pytest.fixture
def detached(wire, monkeypatch):
    starts = [2111, 3490, 2725, 4028, 2980, 1475]

    def create(positions=starts):
        for i, x in enumerate(positions, 1):
            wire.memory[i][56:58] = pack("<H", x)
        device = Draft(
            assembly="R17-right-TPF",
            fingering="pendant-c-v1",
            port="mock",
            serial_number="unique",
            revision="virtual",
            joints=[],
        )
        job = homing.Homing(homing.Inspection(device, dict(enumerate(positions, 1))))

        def wait(seconds):
            clock.now += seconds

        monkeypatch.setattr(job.cancel, "wait", wait)

        def report(msg):
            job.pulse(-job.preroll if msg["op"] == "ready" else clock.now - job.origin)

        return job, report

    clock = SimpleNamespace(now=0)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(session, "time", clock)
    monkeypatch.setattr(homing, "time", clock)
    return create


@pytest.mark.parametrize(
    "starts", [(2111, 3490, 2725, 4028, 2980, 1475), (0, 4095, 599, 600, 401, 994)]
)
def test_home_600_segmented_absolute_and_released(wire, detached, starts):
    job, report = detached(starts)
    job.run(report)
    assert job.arrived == [600] * 6 and wire.closed
    frames = [data for addr, data in wire.writes if addr == 41]
    assert len(frames) > 1
    for i, x in enumerate(starts, 1):
        for frame in frames:
            raw = frame[i]
            assert raw[0] == 5 and int.from_bytes(raw[5:], "little") == 150
            new = int.from_bytes(raw[1:3], "little")
            assert min(x, 600) <= new <= max(x, 600)
            assert abs(x - new) <= 64
            x = new
        assert x == 600 and not wire.memory[i][40]
    assert wire.writes[-2] == (40, dict.fromkeys(bus.IDS, b"\x00"))
    assert wire.writes[-1][0] == 48
    for addr, values in wire.writes[:-1]:
        if addr == 48:
            assert all(0 < int.from_bytes(v, "little") <= 100 for v in values.values())


def test_already_home_no_writes(wire, detached):
    job, report = detached([600] * 6)
    job.run(report)
    assert job.arrived == [600] * 6 and wire.closed and not wire.writes


@pytest.mark.parametrize("failure", ["limit", "drift", "lost-client", "alarm"])
def test_homing_preflight_blocks_before_power(wire, detached, failure):
    job, report = detached()
    if failure == "limit":
        wire.memory[6][9:11] = pack("<H", 700)
    if failure == "drift":
        wire.memory[2][56:58] = pack("<H", 3400)
    if failure == "lost-client":

        def report(msg):
            pass

    if failure == "alarm":
        wire.memory[5][65] = 1
    with pytest.raises(ValueError):
        job.run(report)
    assert wire.closed and not wire.writes and job.arrived is None


@pytest.mark.parametrize("failure", ["stop", "stall", "lost-client", "bounce"])
def test_homing_interruption_releases_without_success(wire, detached, failure):
    job, pulse = detached()

    def report(msg):
        if msg["op"] == "feedback":
            if failure == "stop":
                job.cancel.set()
            if failure == "stall":
                wire.memory[1][66] = 1
            if failure in ("lost-client", "stop"):
                return
        pulse(msg)

    if failure == "bounce":
        original = wire.write

        def rebound(packet):
            size = original(packet)
            if packet[4:6] == bytes([0x83, 40]) and packet[8] == 0:
                wire.memory[6][56:58] = pack("<H", 612)
            return size

        wire.write = rebound
    if failure == "stop":
        job.run(report)
        assert sum(addr == 41 for addr, _ in wire.writes) == 2
    else:
        with pytest.raises(
            ValueError, match={"lost-client": "心跳", "stall": "停稳", "bounce": "卸力后"}[failure]
        ):
            job.run(report)
    assert wire.closed and job.arrived is None and all(not r[40] for r in wire.memory.values())
