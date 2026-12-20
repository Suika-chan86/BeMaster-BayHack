"""Exercise the BM4, BM5R and BM6 wire paths entirely in memory."""

import asyncio
import hmac
import socket
from collections import deque
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from bemaster.hand import training_plan as plan
from bemaster.hand import wifi
from bemaster.hand.evaluation import evaluate

NOTES = [
    {"index": 0, "bar": 1, "startMs": 0, "durationMs": 500, "rest": False, "mask": "000000"},
    {"index": 1, "bar": 1, "startMs": 500, "durationMs": 500, "rest": False, "mask": "010001"},
]
HOME = [1000] * 6
FINAL = {"L": [1030, 1000, 1000, 1000, 1000, 1000], "R": [1000, 1000, 1000, 1000, 1020, None]}
PREROLL = 40
FOUR_NOTES = [NOTES[0], NOTES[1] | {"mask": "001101"}]


def four_check(*, locked=False, position=1000, low=0, limit=1000, acceleration=250):
    rows = [f"{i},1000,60,29,0,4095,36,200,80,32,1000,1000,50,1,160,250" for i in (1, 2, 5)]
    rows.append(f"6,{position},60,29,{low},4095,36,200,80,32,1000,{limit},50,1,160,{acceleration}")
    return f"CHECK {int(locked)} " + " ".join(rows)


class Device:
    """Bound datagram endpoint. A reply may be lost after the board has acted."""

    def __init__(self, side, clock):
        self.side, self.clock = side, clock
        self.ip = f"192.0.2.{1 if side == 'L' else 2}"
        self.mac = "11" * 6 if side == "L" else "22" * 6
        self.key = bytes.fromhex(self.mac) * 5 + b"12"
        self.offset = 2105 if side == "L" else 2**32 - 780
        self.rx = deque()
        self.requests = []
        self.seq = 0
        self.jobs = []
        self.axes = []
        self.settings = {}
        self.caps = "BM5R2 50" if side == "R" else "BM4L2 50"
        self.lose = {}
        self.error = {}
        self.closed = self.running = False
        self.positions = HOME.copy()
        if side == "R":
            self.positions[5] = -1
        self.epoch = None

    def tick(self, t):
        return (self.offset + t) % 2**32

    def call(self, op, *args):
        if op == "PING":
            return "PONG " + self.mac
        if op == "CLOCK":
            return f"CLOCK {self.tick(self.clock.ms)}"
        if op == "CAPS":
            return self.caps
        if op == "CHECK":
            assert (self.side, self.caps) in {
                ("L", "BM6L 50"),
                ("R", "BM4R2 50"),
                ("R", "BM6R 50"),
            }
            assert "NEW" not in self.requests
            return four_check()
        if op == "SENSE":
            return f"POSE {self.tick(self.clock.ms)} " + " ".join(map(str, self.positions))
        session, *data = args
        if op in ("CAPTURE", "NEW"):
            self.session = session
            if op == "CAPTURE":
                self.epoch = self.clock.ms
                self.running = True
                return f"CAPTURING {session}"
            return "OK"
        if op == "STOP":
            self.running = False
            return f"STOPPED {session}"
        assert session == self.session
        if op == "FETCH":
            assert self.running
            # Firmware reports the next available sequence after a lost UART frame.
            first = int(data[0])
            if self.side == "L" and first == 4:
                first = 5
            end = (self.clock.ms - self.epoch) // 20 + 1
            frames = []
            for n in range(first, min(first + 12, end)):
                if self.side == "L" and n == 4:
                    break
                pose = HOME if n * 20 < PREROLL + 500 else FINAL[self.side]
                if self.side == "R":
                    sixth = 1000 if n * 20 < PREROLL + 500 else 980
                    pose = [*pose[:5], sixth if self.caps in ("BM4R2 50", "BM6R 50") else -1]
                frames.append(",".join(map(str, [self.tick(self.epoch + n * 20), *pose])))
            return " ".join([f"DATA {session} {first}", *frames])
        if op == "AXIS":
            assert len(data) == 8
            assert data[0] not in ("3", "4")
            assert self.side != "R" or self.caps in ("BM4R2 50", "BM6R 50") or data[0] != "6"
            self.axes.append(int(data[0]))
            self.settings[int(data[0])] = tuple(map(int, data[1:]))
            return "OK"
        if op == "AT":
            index, start, due, *goals = map(int, data)
            if 0 <= index < len(self.jobs):
                # The controller accepts an identical retry after a lost ACK.
                assert self.jobs[index] == (start, due, goals)
                return "OK"
            assert index == len(self.jobs) and len(goals) == 6
            assert goals[2:4] == [-1, -1]
            assert self.side != "R" or self.caps in ("BM4R2 50", "BM6R 50") or goals[5] == -1
            self.jobs.append((start, due, goals))
            return "OK"
        if op == "ARM":
            size, board_time = map(int, data)
            assert size == len(self.jobs)
            self.epoch = (board_time - self.offset) % 2**32
            return f"ARMED {session}"
        if op == "GO":
            self.running = True
            return f"RUNNING {session}"
        if op == "STATE":
            if not self.running:
                return "ERR closed"
            assert self.running
            count = 0
            for start, due, goals in self.jobs:
                if start <= self.clock.ms - self.epoch:
                    count += 1
                if due <= self.clock.ms - self.epoch:
                    self.positions = [
                        g if g != -1 else x for g, x in zip(goals, self.positions, strict=True)
                    ]
            return f"STATE {session} {count} {self.tick(self.clock.ms)} " + " ".join(
                map(str, self.positions)
            )
        raise AssertionError(op)

    def sign(self, msg):
        return hmac.digest(self.key, msg, "sha256").hex().encode()

    async def send(self, packet):
        body, tag = packet.rsplit(b" ", 1)
        assert self.sign(b"Q " + body) == tag
        seq, op, *args = body.decode("ascii").split()
        assert int(seq) > self.seq
        self.seq = int(seq)
        self.requests.append(op)
        value = self.error.get(op) or self.call(op, *args)
        if self.lose.get(op, 0):
            self.lose[op] -= 1
            return
        # A stale but correctly signed response and a forged current one must
        # never count as an ACK. The real Board.call must filter both.
        stale = f"{self.seq - 1} ERR stale".encode()
        wrong = f"{self.seq} ERR wrong_key".encode()
        reply = f"{self.seq} {value}".encode()
        self.rx.extend(
            [
                stale + b" " + self.sign(b"A " + stale),
                wrong + b" " + b"0" * 64,
                reply + b" " + self.sign(b"A " + reply),
            ]
        )

    async def recv(self, size):
        await asyncio.sleep(0)
        if not self.rx:
            raise TimeoutError
        return self.rx.popleft()[:size]


class Clock:
    """Simulate elapsed score time without slowing the event loop."""

    ms = 0

    def __getattr__(self, k):
        return getattr(asyncio, k)

    async def sleep(self, seconds):
        self.ms += round(seconds * 1000)
        await asyncio.sleep(0)


@pytest.fixture
def wire(monkeypatch):
    clock = Clock()
    boards = {s: Device(s, clock) for s in ("L", "R")}
    by_ip = {d.ip: d for d in boards.values()}
    frames = []
    paired, discovered = [], []

    async def emit(message):
        frames.append(message)

    class Socket:
        def __init__(self, family, kind):
            assert (family, kind) == (socket.AF_INET, socket.SOCK_DGRAM)

        def setblocking(self, flag):
            assert not flag

        def connect(self, address):
            ip, port = address
            assert port == 39073
            self.peer = by_ip[ip]

        def close(self):
            self.peer.closed = True

    def pairing(side):
        paired.append(side)
        b = boards[side]
        return {"mac": b.mac, "ip": b.ip, "key": b.key.hex()}

    def resolve(mac, key, ip):
        b = by_ip[ip]
        discovered.append(b.side)
        assert mac == b.mac and key == b.key
        return ip, key, "boot" + b.side

    async def session(operation, *args, scope):
        loop = asyncio.get_running_loop()
        with monkeypatch.context() as patch:
            patch.setattr(
                wifi,
                "socket",
                SimpleNamespace(
                    socket=Socket, AF_INET=socket.AF_INET, SOCK_DGRAM=socket.SOCK_DGRAM
                ),
            )
            patch.setattr(wifi, "resolve", resolve)
            patch.setattr(plan, "pairing", pairing)
            patch.setattr(wifi, "now", lambda: clock.ms)
            patch.setattr(wifi, "asyncio", clock)
            patch.setattr(loop, "sock_sendall", lambda sock, data: sock.peer.send(data))
            patch.setattr(loop, "sock_recv", lambda sock, size: sock.peer.recv(size))
            async with wifi.wireless(scope) as links:
                return await operation(links, *args, emit)

    def run(operation, *args, scope="both"):
        return asyncio.run(session(operation, *args, scope=scope))

    return SimpleNamespace(
        left=boards["L"],
        right=boards["R"],
        run=run,
        frames=frames,
        paired=paired,
        discovered=discovered,
    )


@pytest.fixture
def setup():
    poses = plan.empty_poses({"L": "left", "R": "right"})
    for side in ("L", "R"):
        for i, delta in enumerate([30, 30, 0, 0, 20, -20]):
            axis = getattr(poses, side)[i]
            axis.up = 1000
            axis.down = 1000 + delta
    motors = [
        plan.Motor(
            home=1000, low=950, high=1050, speed=300, acc=5, cap=80, tolerance=3, move_ms=150
        )
        for _ in range(6)
    ]
    motors[2:4] = [None, None]
    rig = plan.Rig(
        assembly="R17-TPF",
        verified=True,
        expires=datetime.now(UTC) + timedelta(hours=1),
        revision=poses.revision(),
        fingering=plan.FINGERING.fingeringVersion,
        L=motors,
        R=[*motors[:5], None],
    )
    return rig, poses


def assert_stopped(wire):
    for device in [wire.left, wire.right]:
        assert device.closed and not device.running
        if "NEW" in device.requests:
            assert device.requests[device.requests.index("STOP") :] in (
                ["STOP", "STOP", "STOP"],
                ["STOP", "SENSE"],
                ["STOP", "SENSE", "STATE"],
            )
        else:
            assert device.requests[-1] == "STOP"


def test_auth_capture_retry_drops_wrapping_board_clock_and_actual_evaluation(wire, setup):
    wire.right.lose["FETCH"] = 1
    samples, stats = wire.run(wifi.record, 1000, PREROLL)
    assert_stopped(wire)
    assert wire.frames[0] == {"op": "ready", "durationMs": 1000, "prerollMs": PREROLL}
    assert wire.frames[-1]["positions"] == FINAL
    assert all(
        set(b.requests) == {"PING", "CAPS", "CLOCK", "CAPTURE", "FETCH", "STOP"}
        for b in [wire.left, wire.right]
    )
    assert wire.right.requests.count("FETCH") == wire.left.requests.count("FETCH") + 1
    assert stats["L"]["dropped"] == 1 and stats["R"]["dropped"] == 0
    right = [s for s in samples if s["side"] == "R"]
    assert right[0]["boardMs"] > right[-1]["boardMs"]
    assert [s["tMs"] for s in right] == [s["seq"] * 20 - PREROLL for s in right]
    result = evaluate(NOTES, samples, setup[1].endpoints(), 120)
    assert result["score"] == 100 and result["actual"] == result["expected"]
    assert result["matched"] == 2


def test_authenticated_dual_drive_has_common_deadline_and_stops(wire, setup):
    wire.run(wifi.drive, NOTES, 1000, *setup)
    assert_stopped(wire)
    assert wire.left.axes == [1, 2, 5, 6]
    assert wire.right.axes == [1, 2, 5]
    assert wire.left.epoch == wire.right.epoch == 2450
    assert wire.left.jobs == [(500, 650, [1030, -1, -1, -1, -1, -1])]
    assert wire.right.jobs == [(500, 650, [-1, -1, -1, -1, 1020, -1])]
    assert wire.frames[0]["prerollMs"] == 2600
    assert wire.frames[-1]["positions"] == FINAL and wire.frames[-1]["count"] == 2


def test_bm6_pair_captures_both_six_slot_streams_without_motion(wire, setup):
    wire.left.caps, wire.right.caps = "BM6L 50", "BM6R 50"
    samples, stats = wire.run(wifi.record, 1000, PREROLL)
    assert_stopped(wire)
    assert set(stats) == {"L", "R"}
    # The simulated left UART drops frame 4 while the right bus remains continuous.
    assert stats["L"]["dropped"] == 1 and stats["R"]["measuredHz"] == 50
    assert all(s["tMs"] == 20 * s["seq"] - PREROLL for s in samples)
    assert all(len(s["values"]) == 6 and s["values"][5] is not None for s in samples)
    assert wire.frames[-1]["positions"]["R"][5] == 980
    assert evaluate(NOTES, samples, setup[1].endpoints(), 120)["score"] == 100
    for device in (wire.left, wire.right):
        assert set(device.requests) == {"PING", "CAPS", "CLOCK", "CAPTURE", "FETCH", "STOP"}


@pytest.mark.parametrize("side,caps", [("L", "BM6R 50"), ("R", "BM6L 50"), ("R", "BM6R 25")])
def test_bm6_identity_and_rate_must_match_before_capture(wire, side, caps):
    device = wire.left if side == "L" else wire.right
    device.caps = caps
    with pytest.raises(ValueError, match="训练固件未就绪"):
        wire.run(wifi.record, 1000, PREROLL)
    assert all("CAPTURE" not in d.requests for d in (wire.left, wire.right))


def test_bm6_pair_cannot_use_standard_three_axis_drive(wire, setup):
    wire.left.caps, wire.right.caps = "BM6L 50", "BM6R 50"
    with pytest.raises(ValueError, match="三轴"):
        wire.run(wifi.drive, NOTES, 1000, *setup)
    assert wire.left.requests == wire.right.requests == ["PING", "CAPS"]


def test_bm6_left_checks_its_own_four_axes_on_legacy_pair(wire, setup):
    wire.left.caps = "BM6L 50"
    wire.run(wifi.drive, NOTES, 1000, *setup)
    assert_stopped(wire)
    assert wire.left.requests[:5] == ["PING", "CAPS", "CHECK", "SENSE", "NEW"]
    assert wire.left.axes == [1, 2, 5, 6]
    assert "CHECK" not in wire.right.requests and wire.right.axes == [1, 2, 5]
    assert wire.frames[-1]["positions"] == FINAL


@pytest.mark.parametrize("side", ["L", "R"])
def test_bm6_short_travel_protocol_rejects_a_long_stroke(wire, setup, four_setup, side):
    if side == "L":
        rig, poses = setup
        wire.left.caps, wire.right.caps = "BM6L 50", "BM5R2 50"
    else:
        rig, poses = four_setup
        wire.right.caps = "BM6R 50"
    getattr(poses, side)[0].down = 2536
    rig.revision = poses.revision(rig.scope, rig.layout)
    with pytest.raises(ValueError, match="行程 1536 步超过"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, rig, poses, scope=rig.scope)
    assert all("NEW" not in board.requests for board in (wire.left, wire.right))


@pytest.mark.parametrize(
    "check,error",
    [
        (four_check(locked=True), "左手控制板已锁定"),
        (four_check(position=1008), "L6.*起点"),
        (four_check(limit=60), "L6.*输出"),
        (four_check().rsplit(" ", 1)[0], "左手预检反馈不完整"),
    ],
)
def test_bm6_left_bad_check_blocks_both_before_upload(wire, setup, check, error):
    wire.left.caps = "BM6L 50"
    wire.left.error["CHECK"] = check
    with pytest.raises(ValueError, match=error):
        wire.run(wifi.drive, NOTES, 1000, *setup)
    assert wire.left.requests == ["PING", "CAPS", "CHECK"]
    assert wire.right.requests == ["PING", "CAPS"]


def test_left_check_never_uses_right_identity_or_rig(right_setup):
    details = wifi.parse_check(four_check(), four=True, side="L")
    assert [a["id"] for a in details["axes"]] == ["L1", "L2", "L5", "L6"]
    assert wifi.check_settings(details, None, side="L") == ""
    assert "手别" in wifi.check_settings(details, None)
    assert "双手标准" in wifi.check_settings(details, right_setup[0], side="L")


@pytest.mark.parametrize(
    "operation,stage",
    [
        (wifi.record, "CAPTURE"),
        (wifi.record, "FETCH"),
        (wifi.drive, "ARM"),
        (wifi.drive, "GO"),
        (wifi.drive, "STATE"),
    ],
)
def test_lost_replies_after_execution_still_stop_both_boards(wire, setup, operation, stage):
    wire.right.lose[stage] = 10
    args = [1000, PREROLL] if operation == wifi.record else [NOTES, 1000, *setup]
    with pytest.raises(ValueError, match=stage + " 超时"):
        wire.run(operation, *args)
    assert_stopped(wire)
    if stage == "ARM":
        for dev in [wire.left, wire.right]:
            assert dev.requests.count("ARM") == 1 and "GO" not in dev.requests


def test_unconfirmed_stop_has_priority_over_motion_error(wire, setup):
    wire.left.error["STATE"] = "ERR start_or_limit"
    wire.right.lose["STOP"] = 3
    with pytest.raises(ValueError, match="未确认双手全部卸力"):
        wire.run(wifi.drive, NOTES, 1000, *setup)
    assert wire.right.requests.count("STOP") == 3
    assert_stopped(wire)


def test_other_board_cannot_move_if_one_pose_is_off_home(wire, setup):
    wire.right.positions[1] = 1040
    with pytest.raises(ValueError, match="未在标定起点"):
        wire.run(wifi.drive, NOTES, 1000, *setup)
    for dev in [wire.left, wire.right]:
        assert dev.closed and dev.requests[-1] == "SENSE" and "NEW" not in dev.requests


@pytest.mark.parametrize("drive", [False, True])
def test_cancel_while_streaming_sends_stop_to_both_before_socket_close(wire, setup, drive):
    async def interrupt(boards, emit):
        async def closed_page(message):
            await emit(message)
            if message["op"] == "frame":
                raise asyncio.CancelledError

        if drive:
            return await wifi.drive(boards, NOTES, 1000, *setup, closed_page)
        return await wifi.record(boards, 1000, PREROLL, closed_page)

    with pytest.raises(asyncio.CancelledError):
        wire.run(interrupt)
    assert wire.frames[-1]["op"] == "frame"
    assert_stopped(wire)


def test_prior_signed_data_cannot_be_used_in_new_recording(wire):
    wire.right.error["FETCH"] = "DATA other_session 0 0,900,900,900,900,900,900"
    with pytest.raises(ValueError, match="无效的采样帧"):
        wire.run(wifi.record, 1000, PREROLL)
    assert_stopped(wire)


def test_legacy_board_blocks_capture_for_both_hands(wire):
    wire.left.error["CAPS"] = "ERR unsupported"
    with pytest.raises(ValueError, match="BM4"):
        wire.run(wifi.record, 1000, PREROLL)
    for device in [wire.left, wire.right]:
        assert device.closed and "CAPTURE" not in device.requests


@pytest.fixture
def right_setup(setup):
    rig, original = setup
    poses = plan.empty_poses({"R": "right"})
    poses.R = original.R
    right = plan.Rig(
        scope="right",
        assembly="R17-TPF",
        verified=True,
        expires=rig.expires,
        revision=poses.revision("right"),
        fingering=rig.fingering,
        R=rig.R,
    )
    return right, poses


@pytest.fixture
def four_setup(wire, right_setup):
    rig, poses = right_setup
    rig.layout = "BM4R2"
    # Opposite rotation and a different measured travel time from R5.
    poses.R[5] = plan.Endpoint(up=1000, down=980)
    rig.R[5] = rig.R[4].model_copy(
        update={"move_ms": 200, "speed": 250, "acc": 6, "cap": 64, "tolerance": 2}
    )
    rig.revision = poses.revision("right", "BM4R2")
    wire.right.caps = "BM4R2 50"
    wire.right.positions = [1000, 1000, 1234, 2345, 1000, 1000]
    return rig, poses


def assert_only_right(wire):
    assert set(wire.paired) == {"R"} and wire.discovered == ["R"]
    assert not wire.left.requests and not wire.left.closed
    assert not wire.left.axes and not wire.left.jobs
    assert wire.right.requests[:2] == ["PING", "CAPS"]
    assert wire.right.closed


def test_only_right_senses_without_discovering_left(wire):
    async def sense(boards, emit):
        return await wifi.both(boards, wifi.Board.sense)

    assert wire.run(sense, scope="right") == {"R": [*HOME[:5], None]}
    assert_only_right(wire)
    assert wire.right.requests[-1] == "SENSE"


def test_only_right_samples_without_discovering_left(wire):
    wire.left.error["CAPS"] = "ERR unsupported"
    samples, stats = wire.run(wifi.record, 1000, PREROLL, scope="right")
    assert_only_right(wire)
    assert wire.right.requests[-1] == "STOP" and not wire.right.running
    assert set(stats) == {"R"} and stats["R"]["measuredHz"] == 50
    assert {sample["side"] for sample in samples} == {"R"}
    assert wire.frames[-1]["positions"] == {"R": FINAL["R"]}


def test_only_right_drive_uploads_only_its_own_jobs_and_stops(wire, right_setup):
    wire.run(wifi.drive, NOTES, 1000, *right_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests[-3:] == ["STOP", "SENSE", "STATE"] and not wire.right.running
    assert wire.right.jobs == [(500, 650, [-1, -1, -1, -1, 1020, -1])]
    assert wire.right.axes == [1, 2, 5]
    assert wire.frames[-1]["positions"] == {"R": FINAL["R"]}
    assert wire.frames[-1]["count"] == 1


@pytest.mark.parametrize("drive", [False, True])
def test_only_right_reports_its_own_unconfirmed_stop(wire, right_setup, drive):
    wire.right.lose["STOP"] = 3
    with pytest.raises(ValueError, match="右手") as info:
        if drive:
            wire.run(wifi.drive, NOTES, 1000, *right_setup, scope="right")
        else:
            wire.run(wifi.record, 1000, PREROLL, scope="right")
    assert_only_right(wire)
    assert wire.right.requests.count("STOP") == 3
    assert all(word not in str(info.value) for word in ["双手", "双侧", "两侧", "左手"])


@pytest.mark.parametrize("scope", ["both", "right"])
def test_wrong_drive_scope_rejected_before_even_sensing(scope, setup, right_setup):
    rig, poses = setup if scope == "right" else right_setup
    boards = {s: SimpleNamespace(side=s) for s in plan.sides(scope)}
    with pytest.raises(ValueError, match="驱动范围"):
        asyncio.run(wifi.drive(boards, NOTES, 1000, rig, poses, None))


def test_mislabelled_right_link_rejected_before_even_sensing(right_setup):
    with pytest.raises(ValueError, match="驱动范围"):
        asyncio.run(wifi.drive({"R": SimpleNamespace(side="L")}, NOTES, 1000, *right_setup, None))


def test_right_cancel_sends_no_stop_to_left(wire, right_setup):
    async def interrupt(boards, emit):
        async def cancel(msg):
            if msg["op"] == "frame":
                raise asyncio.CancelledError

        await wifi.drive(boards, NOTES, 1000, *right_setup, cancel)

    with pytest.raises(asyncio.CancelledError):
        wire.run(interrupt, scope="right")
    assert_only_right(wire)
    assert wire.right.requests[-2:] == ["STOP", "SENSE"] and not wire.right.running


def test_legacy_right_is_read_only_and_never_arms(wire, right_setup):
    wire.right.error["CAPS"] = "BM4 50"
    with pytest.raises(ValueError, match="BM5R"):
        wire.run(wifi.drive, NOTES, 1000, *right_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests == ["PING", "CAPS"]


def test_new_board_requires_inactive_slot_marker(wire):
    wire.right.positions[5] = 987

    async def sense(boards, emit):
        return await wifi.both(boards, wifi.Board.sense)

    with pytest.raises(ValueError, match="通道"):
        wire.run(sense, scope="right")
    assert_only_right(wire)


@pytest.mark.parametrize("caps", ["BM4R2 50", "BM6R 50"])
def test_four_joint_board_can_read_six_but_never_arm_via_three_axis_driver(wire, right_setup, caps):
    wire.right.caps = caps
    wire.right.positions[5] = 962

    async def inspect_and_reject(boards, emit):
        assert await wifi.both(boards, wifi.Board.sense) == {"R": [*HOME[:5], 962]}
        with pytest.raises(ValueError, match="四轴"):
            await wifi.drive(boards, NOTES, 1000, *right_setup, emit)

    wire.run(inspect_and_reject, scope="right")
    assert "NEW" not in wire.right.requests
    assert_only_right(wire)


@pytest.mark.parametrize("caps", ["BM4R2 50", "BM6R 50"])
def test_right_four_checks_registers_and_drives_independent_axes_to_one_deadline(
    wire, four_setup, caps
):
    wire.right.caps = caps
    wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    board = wire.right
    assert board.requests[:5] == ["PING", "CAPS", "CHECK", "SENSE", "NEW"]
    assert board.axes == [1, 2, 5, 6]
    assert board.settings[5] == (1000, 950, 1050, 300, 5, 80, 3)
    assert board.settings[6] == (1000, 950, 1050, 250, 6, 64, 2)
    assert board.jobs == [
        (500, 700, [-1, -1, -1, -1, -1, 980]),
        (550, 700, [1030, 1030, -1, -1, 1020, -1]),
    ]
    assert wire.frames[0]["prerollMs"] == 2650
    assert wire.frames[-1]["positions"] == {"R": [1030, 1030, 1234, 2345, 1020, 980]}
    assert wire.frames[-1]["count"] == 2
    assert board.requests[-3:] == ["STOP", "SENSE", "STATE"] and not board.running


@pytest.mark.parametrize("caps", ["BM4 50", "BM5R 50", "BM5R2 50"])
def test_four_axis_rig_requires_exact_firmware_before_any_work(wire, four_setup, caps):
    wire.right.caps = caps
    with pytest.raises(ValueError, match="BM4R2"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests == ["PING", "CAPS"]


def test_four_axis_layout_never_permits_two_hands(wire, setup):
    rig, poses = setup
    rig.layout = "BM4R2"
    with pytest.raises(ValueError, match="BM4R2"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, rig, poses)
    assert wire.left.requests == wire.right.requests == ["PING", "CAPS"]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (four_check(locked=True), "锁定"),
        (four_check().rsplit(" ", 1)[0], "预检反馈不完整"),
        (four_check(position=1010), "R6.*起点"),
        (four_check(low=980), "R6.*限位"),
        (four_check(limit=50), "R6.*输出"),
        (four_check(acceleration=5), "R6.*加速度"),
    ],
)
def test_four_check_fault_rejects_before_new(wire, four_setup, reply, expected):
    wire.right.error["CHECK"] = reply
    with pytest.raises(ValueError, match=expected):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests == ["PING", "CAPS", "CHECK"]


def test_four_missing_register_snapshot_never_falls_back_to_sense(wire, four_setup):
    wire.right.lose["CHECK"] = 2
    with pytest.raises(ValueError, match="CHECK 超时"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests == ["PING", "CAPS", "CHECK", "CHECK"]


def test_four_stale_sixth_calibration_never_contacts_the_bus(wire, four_setup):
    rig, poses = four_setup
    poses.R[5].down = 975
    with pytest.raises(ValueError, match="已变化"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, rig, poses, scope="right")
    assert_only_right(wire)
    assert wire.right.requests == ["PING", "CAPS"]


@pytest.mark.parametrize("joint", [1, 2, 5, 6])
def test_four_rechecks_each_home_after_check_before_upload(wire, four_setup, joint):
    wire.right.positions[joint - 1] = 1010
    with pytest.raises(ValueError, match=f"R{joint} 未在标定起点"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests == ["PING", "CAPS", "CHECK", "SENSE"]


@pytest.mark.parametrize("joint", [3, 4])
def test_four_never_uploads_a_target_for_passive_slots(wire, four_setup, monkeypatch, joint):
    drive_plan = plan.drive_plan

    def corrupted(*args):
        lead, jobs = drive_plan(*args)
        batch = list(jobs["R"][0])
        batch[joint + 1] = 999
        jobs["R"][0] = tuple(batch)
        return lead, jobs

    monkeypatch.setattr(plan, "drive_plan", corrupted)
    with pytest.raises(ValueError, match="未启用"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert not {"NEW", "AXIS", "AT", "ARM", "GO"}.intersection(wire.right.requests)


@pytest.mark.parametrize("joint", [1, 2, 5, 6])
def test_four_final_position_checked_for_each_active_axis(wire, four_setup, joint):
    board = wire.right
    original = board.call

    def stuck(op, *args):
        reply = original(op, *args)
        if op == "STATE" and reply.startswith("STATE "):
            fields = reply.split()
            fields[3 + joint] = "1000"
            return " ".join(fields)
        return reply

    board.call = stuck
    with pytest.raises(ValueError, match=f"R{joint} 末音未到位"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert board.requests[-2:] == ["STOP", "SENSE"] and not board.running


def test_four_release_requires_a_valid_sixth_response(wire, four_setup):
    board = wire.right
    original = board.call

    def bad_release(op, *args):
        if op == "SENSE" and "STOP" in board.requests:
            return "POSE 0 1030 1030 1234 2345 1020 -1"
        return original(op, *args)

    board.call = bad_release
    with pytest.raises(ValueError, match="未确认右手全部卸力"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert board.requests[-2:] == ["STOP", "SENSE"] and not board.running


@pytest.mark.parametrize("stage", ["AXIS", "AT", "GO", "STATE"])
def test_four_lost_replies_stop_and_verify_the_right_board(wire, four_setup, stage):
    wire.right.lose[stage] = 2
    with pytest.raises(ValueError, match=stage + " 超时"):
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert_only_right(wire)
    assert wire.right.requests[-2:] == ["STOP", "SENSE"] and not wire.right.running


def test_four_arm_fault_preserves_bounded_diagnostic_and_stops(wire, four_setup):
    diagnostic = (
        "preset_unstable R6 command reg43=128 expected=129 pos=1001 start=1000 "
        "torque=0 load=27 speed=0 moving=0"
    )
    wire.right.error["ARM"] = "ERR " + diagnostic + " " * 260 + "truncated"
    with pytest.raises(ValueError, match="预置") as info:
        wire.run(wifi.drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert diagnostic in str(info.value) and "truncated" not in str(info.value)
    assert_only_right(wire)
    assert "GO" not in wire.right.requests
    assert wire.right.requests[-3:] == ["ARM", "STOP", "SENSE"]


def test_old_board_sixth_reading_is_not_recorded(wire):
    wire.right.error["CAPS"] = "BM4 50"
    wire.right.positions[5] = 2222

    async def sense(boards, emit):
        return await wifi.both(boards, wifi.Board.sense)

    assert wire.run(sense, scope="right") == {"R": [*HOME[:5], None]}
    assert_only_right(wire)


@pytest.mark.parametrize(
    "case, expected",
    [
        ("stuck", "末音未到位"),
        ("fault", "未确认右手全部卸力"),
        ("release", "未确认右手全部卸力"),
    ],
)
def test_final_count_alone_cannot_confirm_playback(wire, right_setup, case, expected):
    board = wire.right
    original = board.call

    def read(op, *args):
        if not board.running and "STOP" in board.requests:
            if case == "fault" and op == "STATE":
                return "ERR voltage_or_temperature"
            if case == "release" and op == "SENSE":
                return "ERR not_released"
        result = original(op, *args)
        if case == "stuck" and op == "STATE" and result.startswith("STATE "):
            fields = result.split()
            fields[8] = "1000"
            return " ".join(fields)
        return result

    board.call = read
    with pytest.raises(ValueError, match=expected):
        wire.run(wifi.drive, NOTES, 1000, *right_setup, scope="right")
    assert_only_right(wire)
    assert "STOP" in board.requests and not board.running


@pytest.mark.parametrize("side,old", [("L", "BM4 50"), ("R", "BM5R 50"), ("R", "BM4 50")])
def test_pre_fix_firmware_never_authorizes_any_arm(wire, setup, side, old):
    board = wire.left if side == "L" else wire.right
    board.error["CAPS"] = old
    with pytest.raises(ValueError, match="旧固件"):
        wire.run(wifi.drive, NOTES, 1000, *setup)
    assert wire.left.requests == wire.right.requests == ["PING", "CAPS"]


def test_prep_posture_rechecks_actual_raw_samples_and_stops_at_downbeat(wire, right_setup):
    async def capture(boards, emit):
        return await wifi.record(
            boards, 1000, 300, emit, calibration=right_setup[1].endpoints("right")
        )

    wire.run(capture, scope="right")
    frames = [x for x in wire.frames if x["op"] == "frame"]
    assert any(
        x.get("posture") == {"RI": "up", "RM": "up", "RT": "up"}
        for x in frames
        if x["elapsedMs"] < 0
    )
    assert all("posture" not in x for x in frames if x["elapsedMs"] >= 0)
    assert_only_right(wire)


@pytest.mark.parametrize("delayed", ["ready", "frame"])
def test_slow_browser_keeps_only_latest_frame_and_never_delays_stop(wire, right_setup, delayed):
    stopped = asyncio.Event()
    original = wire.right.call

    def call(op, *args):
        if op == "STOP":
            stopped.set()
        return original(op, *args)

    wire.right.call = call

    async def run(boards, emit):
        async def congested(message):
            if message["op"] == delayed and not stopped.is_set():
                # Accelerated board clock. No browser write can finish until STOP.
                await stopped.wait()
            await emit(message)

        await wifi.drive(boards, NOTES, 1000, *right_setup, congested)

    wire.run(run, scope="right")
    assert wire.right.requests.count("STATE") > 40
    assert wire.right.requests[-3:] == ["STOP", "SENSE", "STATE"]
    assert wire.frames[0]["op"] == "ready"
    assert len(wire.frames) == (2 if delayed == "ready" else 3)
    assert wire.frames[-1]["elapsedMs"] >= 1000
    assert wire.frames[-1]["positions"] == {"R": FINAL["R"]}
    assert_only_right(wire)


@pytest.mark.parametrize("failure", [OSError, TimeoutError, asyncio.CancelledError])
def test_browser_fault_interrupts_pending_state_before_issuing_stop(
    wire, setup, failure, monkeypatch
):
    blocked = asyncio.Event()
    cancelled = asyncio.Event()
    original = wifi.Board.call

    async def call(self, command, **kwargs):
        if (
            self.side == "R"
            and command.startswith("STATE ")
            and wire.right.running
            and wire.right.requests.count("STATE") == 1
        ):
            blocked.set()
            try:
                await asyncio.Event().wait()
            finally:
                assert "STOP" not in wire.right.requests
                cancelled.set()
        return await original(self, command, **kwargs)

    monkeypatch.setattr(wifi.Board, "call", call)

    async def run(boards, emit):
        async def broken(message):
            if message["op"] == "frame":
                await blocked.wait()
                if failure is TimeoutError:
                    await asyncio.Event().wait()
                raise failure

        await wifi.drive(boards, NOTES, 1000, *setup, broken)

    with pytest.raises(failure):
        wire.run(run)
    assert blocked.is_set() and cancelled.is_set()
    assert_stopped(wire)
    assert wire.right.requests[-2:] == ["STOP", "SENSE"]


@pytest.mark.parametrize("seconds_left", [-0.1, 3.1])
def test_drive_rechecks_remaining_calibration_time_after_clock_sync(
    wire, right_setup, monkeypatch, seconds_left
):
    rig, poses = right_setup
    clock = SimpleNamespace(time_ns=wifi.time.time_ns, time=wifi.time.time)
    monkeypatch.setattr(wifi, "time", clock)
    original = wire.right.call

    def call(op, *args):
        if op == "CLOCK" and wire.right.requests.count("CLOCK") == 9:
            clock.time = lambda: rig.expires.timestamp() - seconds_left
        return original(op, *args)

    wire.right.call = call
    with pytest.raises(ValueError, match="台架标定有效期不足"):
        wire.run(wifi.drive, NOTES, 1000, rig, poses, scope="right")
    assert "ARM" not in wire.right.requests and "GO" not in wire.right.requests
    assert wire.right.requests[-3:] == ["CLOCK", "STOP", "SENSE"]
    assert_only_right(wire)


async def segmented_drive(boards, notes, duration, rig, poses, emit):
    return await wifi.drive(boards, notes, duration, rig, poses, emit, segmented=True)


@pytest.mark.parametrize("caps", ["BM4R2 50", "BM6R 50"])
def test_segmented_start_from_feedback_then_no_accumulated_offset(wire, four_setup, caps):
    wire.right.caps = caps
    notes = [FOUR_NOTES[1] | {"startMs": 0}, FOUR_NOTES[0] | {"startMs": 1000}]
    wire.right.positions[0] += 2
    wire.run(segmented_drive, notes, 2000, *four_setup, scope="right")
    board = wire.right
    assert_only_right(wire)
    # Start at the measured 1002. Repeated transitions use absolute, nominal endpoints.
    assert [j[2][0] for j in board.jobs if j[2][0] != -1] == [1016, 1030, 1015, 1000]
    assert [j[2][5] for j in board.jobs if j[2][5] != -1] == [990, 980, 990, 1000]
    assert all(j[2][2:4] == [-1, -1] for j in board.jobs)
    assert board.requests.count("ARM") == board.requests.count("GO") == 1
    assert board.requests[-3:] == ["STOP", "SENSE", "STATE"]
    assert wire.frames[-1]["feedback"] == {"confirmed": 16, "total": 16, "maxError": 0}


def test_segmented_fast_tempo_and_overlapping_windows_fail_before_upload(wire, four_setup):
    with pytest.raises(ValueError, match="BPM"):
        wire.run(segmented_drive, FOUR_NOTES, 1000, *four_setup, scope="right")
    assert "NEW" not in wire.right.requests
    rig, poses = four_setup
    rig.R[0].tolerance = 8
    with pytest.raises(ValueError, match="R1 中点"):
        plan.drive_plan([FOUR_NOTES[1]], poses, rig, segmented=True)


def test_segmented_foreign_or_unstable_home_blocked(wire, four_setup):
    wire.right.positions[5] = 1002
    wire.right.error["CHECK"] = four_check(position=998)
    with pytest.raises(ValueError, match="R6 自检和分段起点不一致"):
        wire.run(segmented_drive, [FOUR_NOTES[1]], 1500, *four_setup, scope="right")
    assert "NEW" not in wire.right.requests


def test_intermediate_error_cancels_even_if_final_target_would_be_valid(wire, four_setup):
    board = wire.right
    original = board.call

    def missed_midpoint(op, *args):
        value = original(op, *args)
        if op == "STATE" and value.startswith("STATE ") and board.positions[5] == 990:
            fields = value.split()
            fields[9] = "1000"
            return " ".join(fields)
        return value

    board.call = missed_midpoint
    with pytest.raises(ValueError, match="R6 分段位置偏差"):
        wire.run(
            segmented_drive, [FOUR_NOTES[1] | {"startMs": 0}], 1500, *four_setup, scope="right"
        )
    assert board.requests[-2:] == ["STOP", "SENSE"] and not board.running
    assert board.clock.ms - board.epoch < 400


def test_feedback_uses_sample_clock_and_axis_count(four_setup):
    rig, _ = four_setup
    batch = [(0, 150, 1015, 1015, -1, -1, -1, -1)]
    pos = [1014, 1017, 0, 0, 1000, 1000]
    guard = wifi.SegmentFeedback(batch, rig.R)
    assert guard.observe(149, 1, pos)["confirmed"] == 0
    assert guard.observe(150, 1, pos) == {"confirmed": 2, "total": 2, "maxError": 2}
    assert guard.observe(150, 1, pos)["confirmed"] == 2
    for elapsed, sent in [(310, 1), (151, 0)]:
        with pytest.raises(ValueError, match="回读缺失"):
            wifi.SegmentFeedback(batch, rig.R).observe(elapsed, sent, pos)
    with pytest.raises(ValueError, match="限位"):
        guard.observe(151, 1, [1100, *pos[1:]])
