"""Synthetic passive trajectories. No transport, calibration writes or motor settings."""

from copy import deepcopy

import pytest

from bemaster.hand.motion import motion_summary
from bemaster.hand.timeline import ORDER

DOWN = [0] * 5 + [0.2, 0.4, 0.6, 0.8] + [1] * 5
UP = [1] * 5 + [0.75, 0.5, 0.25] + [0] * 5
SPANS = (100, -80, 0, 0, -100, 50)
AXES = {"I": (0,), "M": (1,), "T": (4, 5)}


@pytest.fixture
def poses():
    return {
        side: [{"up": 1000, "down": 1000 + sign * span} if span else {} for span in SPANS]
        for side, sign in (("L", 1), ("R", -1))
    }


def samples(finger, levels, second=None):
    side, kind = finger
    records = []
    for i, x in enumerate(levels):
        values = [1000] * 6
        for j in AXES[kind]:
            level = second[i] if second is not None and j == 5 else x
            values[j] += round(level * SPANS[j] * (1 if side == "L" else -1))
        values[2:4] = [1500 + i % 10, 1700 - i % 8]
        records.append(
            {
                "side": side,
                "seq": i + 150,
                "tMs": 20 * i + 1.2,
                "boardMs": (2**32 - 121 + i * 20) % 2**32,
                "values": values,
            }
        )
    return records


def summary(rows, poses):
    results = motion_summary(rows, poses)
    assert [r["finger"] for r in results] == list(ORDER)
    assert all(set(r) == {"finger", "upMs", "downMs"} for r in results)
    return {r["finger"]: (r["upMs"], r["downMs"]) for r in results}


@pytest.mark.parametrize("finger", ORDER)
def test_distinct_directions_debounce_and_no_mutation(poses, finger):
    rows = samples(finger, DOWN + [1] * 30 + UP + DOWN)
    old = deepcopy((rows, poses))
    result = summary(rows, poses)
    assert result.pop(finger) == ([80], [100, 100])
    assert all(x == ([], []) for x in result.values())
    assert (rows, poses) == old


def test_actual_board_time_and_independent_streams(poses):
    left = samples("LM", DOWN)
    right = samples("RT", UP)
    for i, r in enumerate(left):
        r["tMs"] += i
        r["boardMs"] = (r["boardMs"] + i) % 2**32
    records = sorted(right + left, key=lambda s: s["tMs"])
    result = summary(records, poses)
    assert result["LM"] == ([], [105])
    assert result["RT"] == ([80], [])


def test_both_left_thumb_channels_must_arrive_and_overlap(poses):
    delayed = [0] + DOWN[:-1]
    assert summary(samples("LT", DOWN, delayed), poses)["LT"] == ([], [120])
    for other in ([0] * len(DOWN), [0] * 2 + DOWN[:-2], DOWN[:-2] + [0, 0]):
        assert summary(samples("LT", DOWN, other), poses)["LT"] == ([], [])


@pytest.mark.parametrize("finger", ["RI", "RM", "RT"])
@pytest.mark.parametrize("tail", [[], [None], [float("nan")], [8192], ["bad"]])
def test_right_motion_does_not_depend_on_r6_data_or_calibration(poses, finger, tail):
    rows = samples(finger, DOWN + UP)
    poses["R"].pop()
    for row in rows:
        row["values"][5:] = tail
    assert summary(rows, poses)[finger] == ([80], [100])
    for row in rows:
        row["values"] = row["values"][:4]
    assert summary(rows, poses)[finger] == ([], [])


def test_right_motion_ignores_r6_drift_and_never_falls_back_to_it(poses):
    rows = samples("RT", DOWN + UP)
    for row in rows:
        row["values"][5] = round(6 * row["tMs"])
    assert summary(rows, poses)["RT"] == ([80], [100])
    assert summary(samples("RT", [0] * len(DOWN), DOWN), poses)["RT"] == ([], [])
    poses["R"][4] = None
    assert summary(samples("RT", DOWN), poses)["RT"] == ([], [])


@pytest.mark.parametrize(
    "levels",
    [
        DOWN[2:],
        DOWN[:-2],
        [0] * 7 + [1] * 8,
        [0] * 5 + [0.5] + [1] * 5,
        [0] * 5 + [0.25, 0.45, 0.20, 0.55, 0.8] + [1] * 6,
        [0] * 5 + [0.25, 0.5] + [0.5] * 15 + [0.75] + [1] * 5,
        [0] * 5 + [0.25, 0.5, 0.75, 1.35] + [1] * 5,
        [0] * 5 + [0.25, 0.5, 0.75, 1, 0.5] + [1] * 5,
        [0] * 5 + [0.25, 0.5, 0.75, 1] + [0.89, 1] * 6,
    ],
)
def test_rejects_insufficient_dwell_teleports_reversals_pauses_and_spikes(poses, levels):
    assert summary(samples("LI", levels), poses)["LI"] == ([], [])


@pytest.mark.parametrize(
    "cause", ["seq", "dt", "duplicate", "reboot", "missing", "invalid", "truncated"]
)
def test_lost_frames_start_a_fresh_trial(poses, cause):
    records = samples("LI", DOWN + UP)
    if cause == "seq":
        records[7]["seq"] += 1
    if cause == "dt":
        for r in records[7:]:
            r["tMs"] += 20
            r["boardMs"] += 20
    if cause == "duplicate":
        records.insert(7, records[6])
    if cause == "reboot":
        records[7]["boardMs"] = 1234
    if cause == "missing":
        records.pop(7)
    if cause == "invalid":
        records[7]["values"][0] = float("nan")
    if cause == "truncated":
        records[7]["values"] = []
    assert summary(records, poses)["LI"] == ([80], [])


def test_missing_or_degenerate_calibration_never_infers_a_duration(poses):
    records = samples("LT", DOWN)
    for invalid in (None, 1000, 1001, 4095):
        poses["L"][5]["down"] = invalid
        assert summary(records, poses)["LT"] == ([], [])
    assert all(r == ([], []) for r in summary(records, {}).values())
    assert all(r == ([], []) for r in summary([], poses).values())


def test_extreme_trial_is_excluded_only_with_repeated_same_direction_data(poses):
    slow = [0] * 5 + [i / 25 for i in range(1, 25)] + [1] * 5
    few = summary(samples("LI", DOWN + UP + slow), poses)
    assert len(few["LI"][1]) == 2 and few["LI"][1][-1] > 300
    repeated = summary(samples("LI", (DOWN + UP) * 3 + slow), poses)
    assert repeated["LI"] == ([80] * 3, [100] * 3)


@pytest.mark.parametrize(
    ("finger", "axes"),
    [
        ("RM", [(4031, 100)]),
        ("RM", [(35, -100)]),
        ("RT", [(4046, 100), (25, -50)]),
        ("LT", [(50, -100), (4071, 50)]),
    ],
)
def test_wrapped_single_turn_intermediate_samples_and_outliers(poses, finger, axes):
    levels = DOWN + UP
    records = samples(finger, levels)
    for axis, (up, span) in zip(AXES[finger[1]], axes, strict=True):
        poses[finger[0]][axis] = {"up": up, "down": (up + span) % 4096}
        for row, progress in zip(records, levels, strict=True):
            row["values"][axis] = (up + round(progress * span)) % 4096
    assert summary(records, poses)[finger] == ([80], [100])
    # A reading on the far side of the encoder is outside the calibrated arc.
    records[7]["values"][4 if finger == "RT" else AXES[finger[1]][-1]] = 2048
    assert summary(records, poses)[finger] == ([80], [])
