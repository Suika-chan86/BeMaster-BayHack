"""Synthetic hole states and a virtual clock. No USB, serial or audio access."""

from itertools import islice

import pytest

from bemaster.hand import session
from bemaster.hand.timeline import Cycle, Playback, schedule


def playback(*shapes, **changes):
    params = {
        "op": "prepare",
        "song": "test",
        "confirm": "unworn-TPF",
        "calibration": "fixture",
        "fingering": "test",
        "bpm": 120.0,
        "shapes": list(shapes),
        "start": 0,
        "repeat": None,
    }
    return Playback(**(params | changes))


def test_hold_rest_and_left_changes_keep_support(hand):
    # The player represents a rest or extension by keeping the previous hole state.
    plan = playback("111111", "111111", "111111", "001101", "001100", "001100")
    first, thumb = schedule(hand, plan)
    assert first[2].targets == dict.fromkeys(range(1, 7), 1000)
    assert thumb[1] == 2.0
    assert thumb[2].targets == {5: 1070, 6: 950}


def test_seek_then_loop_reestablishes_all_six_channels(hand):
    plan = playback("111111", "110111", "110111", "110111", start=2, repeat=1)
    jobs = list(islice(schedule(hand, plan), 4))
    assert [job.beat for _, _, job in jobs] == [2, 1, 1, 1]
    assert [due for _, due, _ in jobs] == [0, 1, 2.5, 4]
    for at, due, job in jobs:
        assert at == pytest.approx(due - 0.16)
        assert job.targets == {1: 1070, 2: 1000, 3: 1000, 4: 1000, 5: 1000, 6: 1000}


def test_different_leads_share_deadline_and_thumb_pair(hand):
    hand.joints[0].move_ms = 240
    jobs = list(schedule(hand, playback("111111", "110110")))
    early, late = jobs[2:]
    assert early[:2] == pytest.approx((0.26, 0.5))
    assert late[:2] == pytest.approx((0.34, 0.5))
    assert early[2].targets == {1: 1070}
    assert late[2].targets == {5: 1070, 6: 950}


@pytest.mark.parametrize("change", [{"bpm": 300.0}, {"calibration": "old"}, {"fingering": "old"}])
def test_reject_incompatible_plan_before_connect(hand, change):
    with pytest.raises(ValueError, match="BPM|版本"):
        session.Session(hand, playback("111111", **change))


class Clock:
    now = 0.0

    def monotonic(self):
        return self.now

    def wait(self, seconds):
        # A real wait can overshoot the requested duration. Always make progress.
        self.now += max(0.0001, seconds)
        assert self.now < 10, "virtual session did not stop"


class FakeBus:
    def __init__(self):
        self.positions = {}
        self.settled = set(range(1, 7))
        self.writes = []
        self.closed = False
        self.stuck = None
        self.moving = None

    def prepare(self, axes, guard):
        guard()
        self.positions = {axis.id: axis.home for axis in axes}

    def move(self, targets):
        self.writes.append(targets.copy())
        self.settled.discard(self.moving)
        self.positions.update({i: pos for i, pos in targets.items() if i != self.stuck})

    def feedback(self):
        return self.positions.copy()

    def close(self):
        self.closed = True


@pytest.fixture
def rig(hand, monkeypatch):
    clock = Clock()
    bus = FakeBus()
    monkeypatch.setattr(session, "time", clock)
    monkeypatch.setattr(session, "Bus", lambda port, serial_number: bus)
    worker = session.Session(hand, playback("111110", "111110", "110111"))
    monkeypatch.setattr(worker.cancel, "wait", clock.wait)
    return worker, bus, clock


def heartbeat(worker, message):
    if message["op"] == "ready":
        worker.pulse(-message["preroll"])
    else:
        worker.pulse(message["elapsed"])


def test_worker_finishes_after_last_beat(rig):
    worker, bus, clock = rig
    worker.run(lambda message: heartbeat(worker, message))
    assert bus.writes == [
        {1: 1000, 2: 1000, 3: 1000, 4: 1000, 5: 1070, 6: 950},
        {1: 1070, 5: 1000, 6: 1000},
    ]
    assert clock.now - worker.origin == pytest.approx(1.5, abs=0.02)
    assert bus.closed


@pytest.mark.parametrize("fault", ["stuck", "still_moving"])
def test_one_thumb_axis_not_settled_aborts_before_next_group(rig, fault):
    worker, bus, _ = rig
    if fault == "stuck":
        bus.stuck = 6
    else:
        # Crossing the goal while still moving does not confirm arrival.
        bus.moving = 6
    with pytest.raises(ValueError, match="M6"):
        worker.run(lambda message: heartbeat(worker, message))
    assert len(bus.writes) == 1 and bus.closed


def test_operator_stop_cancels_future_groups(rig):
    worker, bus, _ = rig

    def report(message):
        heartbeat(worker, message)
        if bus.writes:
            worker.cancel.set()

    worker.run(report)
    assert len(bus.writes) == 1 and bus.closed


def test_lost_heartbeat_stops_instead_of_continuing(rig):
    worker, bus, _ = rig

    def report(message):
        if message["op"] == "ready":
            heartbeat(worker, message)

    with pytest.raises(ValueError, match="心跳"):
        worker.run(report)
    assert len(bus.writes) == 1 and bus.closed


def test_late_dispatch_is_not_replayed(rig):
    worker, bus, clock = rig

    def report(message):
        heartbeat(worker, message)
        if message["op"] == "ready":
            clock.now += 0.38

    with pytest.raises(ValueError, match="过期"):
        worker.run(report)
    assert not bus.writes and bus.closed


def test_clock_drift_stops_before_next_group(rig):
    worker, bus, _ = rig

    def report(message):
        if bus.writes:
            worker.pulse(message["elapsed"] + 0.25)
        else:
            heartbeat(worker, message)

    with pytest.raises(ValueError, match="时钟偏差"):
        worker.run(report)
    assert len(bus.writes) == 1 and bus.closed


def test_held_position_must_stay_within_tolerance(rig):
    worker, bus, _ = rig

    def report(message):
        heartbeat(worker, message)
        if message.get("elapsed", -1) > 0.1:
            bus.positions[3] += 10

    with pytest.raises(ValueError, match="M3"):
        worker.run(report)
    assert len(bus.writes) == 1 and bus.closed


@pytest.mark.parametrize(
    ("finger", "channels"), [("RI", {1}), ("RM", {2}), ("RR", {3}), ("RP", {4}), ("RT", {5, 6})]
)
def test_single_round_trip_including_support_fingers(rig, hand, monkeypatch, finger, channels):
    _, bus, clock = rig
    worker = session.Session(
        hand,
        Cycle(op="cycle", confirm="unworn-TPF-fixture", calibration=hand.version, finger=finger),
    )
    monkeypatch.setattr(worker.cancel, "wait", clock.wait)
    worker.run(lambda message: heartbeat(worker, message))
    assert bus.writes == [{i: hand.joints[i - 1].up for i in channels}, {i: 1000 for i in channels}]
    assert bus.closed


def test_thumb_skew_aborts_before_deadline(rig):
    worker, bus, clock = rig
    bus.stuck = 5
    with pytest.raises(ValueError, match="拇指联动偏差"):
        worker.run(lambda message: heartbeat(worker, message))
    assert clock.now < worker.origin and bus.closed


def test_cycle_rejects_unselected_or_unconfirmed_action(hand):
    with pytest.raises(ValueError):
        Cycle(op="cycle", confirm="unworn-TPF", calibration=hand.version, finger="RI")
    with pytest.raises(ValueError):
        Cycle(op="cycle", confirm="unworn-TPF-fixture", calibration=hand.version, finger="all")
    task = Cycle(op="cycle", confirm="unworn-TPF-fixture", calibration="outdated", finger="RT")
    with pytest.raises(ValueError, match="标定"):
        session.Session(hand, task)
