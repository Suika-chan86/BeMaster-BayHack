"""Synthetic hand postures only. No device, song data or audio is involved."""

import json

import pytest

from bemaster.hand.evaluation import evaluate, expected_actions, observed_actions, posture

OPEN = "000000"
LI = "010000"
BOTH_THUMBS = "000011"
CLOSED = "111111"


@pytest.fixture
def poses():
    # Exercise opposite physical directions, unequal travel and unused support axes.
    return {
        side: [
            {"up": 1000, "down": 1000 + sign * d} if d else {"up": None, "down": None}
            for d in (120, -80, 0, 0, -100, 50)
        ]
        for side, sign in (("L", 1), ("R", -1))
    }


def segment(*parts):
    """Each pair gives an abstract target or a rest and its duration in ms."""
    notes = []
    start = 0
    for i, (mask, duration) in enumerate(parts):
        notes.append(
            {
                "index": i,
                "bar": 1 + i // 4,
                "startMs": start,
                "durationMs": duration,
                "rest": mask is None,
                "mask": mask or OPEN,
            }
        )
        start += duration
    return notes


def trace(poses, end, changes, step=20, skew=0):
    samples = []
    for t in range(0, end, step):
        for hand, cols in (("L", (1, 0, None, None, 4, 4)), ("R", (2, 3, None, None, 5, 5))):
            now = t + (skew if hand == "R" else 0)
            posture = next(mask for at, mask in reversed(changes) if now >= at)
            values = [
                poses[hand][axis]["down" if posture[col] == "1" else "up"]
                if col is not None
                else 2000 + (t % 30)
                for axis, col in enumerate(cols)
            ]
            samples.append({"side": hand, "tMs": now, "values": values})
    return samples


def test_initial_pose_and_same_shape_have_no_repeated_edges(poses):
    notes = segment((LI, 1000), (LI, 500), (LI, 500))
    report = evaluate(notes, trace(poses, 2000, [(0, LI)]), poses, 120)
    assert report["expected"] == report["actual"] == []
    assert report["timing"] is None
    assert report["score"] == report["coverage"] == report["hold"] == 100
    assert [n["durationMs"] for n in report["notes"]] == [1000, 500, 500]
    json.dumps(report, allow_nan=False)


def test_wrong_first_posture_is_not_assumed_correct(poses):
    notes = segment((LI, 600))
    result = evaluate(notes, trace(poses, 600, [(0, OPEN)]), poses, 100)
    assert result["actual"] == []
    assert result["score"] == result["hold"] == result["accuracy"] == 0
    assert "左食指" in result["notes"][0]["feedback"]


def test_parallel_changes_read_six_fingers_once_with_legacy_samples(poses):
    notes = segment((OPEN, 500), (CLOSED, 500), (OPEN, 500))
    samples = trace(poses, 1500, [(0, OPEN), (500, CLOSED), (1000, OPEN)])
    report = evaluate(notes, samples[::-1] + samples[:20], poses, 120)
    assert report["actual"] == expected_actions(notes) == report["expected"]
    assert [a["finger"] for a in report["actual"][:6]] == ["LM", "LI", "RI", "RM", "LT", "RT"]
    assert report["actual"][11] == {"finger": "RT", "action": "up", "tMs": 1000}
    assert report["matched"] == 12
    assert report["score"] == report["timing"] == 100
    assert report["extra"] == report["missed"] == 0


def test_gesture_times_are_independent_of_reference(poses):
    samples = trace(poses, 2000, [(0, OPEN), (240, LI), (780, OPEN)])
    word = evaluate(segment((LI, 300), (LI, 1700)), samples, poses, 200)
    passage = evaluate(segment((OPEN, 500), (CLOSED, 1500)), samples, poses, 80)
    assert (
        word["actual"]
        == passage["actual"]
        == [
            {"tMs": 240, "action": "down", "finger": "LI"},
            {"tMs": 780, "action": "up", "finger": "LI"},
        ]
    )
    assert word["extra"] == 2
    assert passage["missed"] == 6


def test_duration_in_milliseconds_takes_priority_over_frame_count(poses):
    notes = segment((OPEN, 1200), (LI, 800))
    # The first half is sampled twice as densely as the second.
    dense = trace(poses, 2000, [(0, OPEN)], step=10)
    sparse = trace(poses, 2000, [(0, OPEN)], step=20)
    samples = [r for r in dense if r["tMs"] < 1000] + [r for r in sparse if r["tMs"] >= 1000]
    result = evaluate(notes, samples, poses, 100)
    assert result["accuracy"] == 50
    assert result["hold"] == pytest.approx(60, abs=0.5)
    assert result["missed"] == 1 and result["timing"] == 0


def test_noisy_single_frame_and_short_midrange_do_not_create_gestures(poses):
    notes = segment((OPEN, 1000))
    samples = trace(poses, 1000, [(0, OPEN), (240, LI), (260, OPEN)])
    for row in samples:
        if row["side"] == "L" and 440 <= row["tMs"] <= 480:
            row["values"][0] = 1060
    result = evaluate(notes, samples, poses, 60)
    assert result["actual"] == []
    assert result["score"] == 100


@pytest.mark.parametrize("reading", [1060, 1800])
def test_unresolved_neutral_or_outside_tail_is_not_a_stable_hold(poses, reading):
    notes = segment((OPEN, 200))
    samples = trace(poses, 200, [(0, OPEN)])
    for row in samples:
        if row["side"] == "L" and row["tMs"] >= 100:
            row["values"][0] = reading
    report = evaluate(notes, samples, poses, 300)
    assert report["score"] is None and report["coverage"] == 50
    assert report["fingerCoverage"]["LI"] == 50
    assert report["actual"] == [] and "左食指" in report["notes"][0]["feedback"]


def test_off_arc_spike_is_debounced_but_two_frames_break_continuity(poses):
    notes = segment((OPEN, 500), (LI, 500))
    samples = trace(poses, 1000, [(0, OPEN), (500, LI)])
    left = [s for s in samples if s["side"] == "L"]
    left[24]["values"][0] = 1800
    assert evaluate(notes, samples, poses, 120)["score"] == 100
    left[23]["values"][0] = 1800
    report = evaluate(notes, samples, poses, 120)
    assert report["coverage"] == 96 and report["score"] is None
    assert report["actual"] == [] and report["missed"] == 0
    assert "超出标定范围" in report["notes"][1]["feedback"]
    assert "标定" in report["reason"] and "设备连接" not in report["reason"]
    assert posture({"L": left[24]["values"]}, poses, {"L": left[23]["values"]})["LI"] == "unknown"


def test_neutral_gap_is_bridged_only_when_resolved_in_under_100_ms(poses):
    notes = segment((OPEN, 500))
    samples = trace(poses, 500, [(0, OPEN)])
    for row in samples:
        if row["side"] == "L" and 160 <= row["tMs"] < 260:
            row["values"][0] = 1060
    report = evaluate(notes, samples, poses, 120)
    assert report["coverage"] == 80 and report["score"] is None
    assert report["actual"] == []


def test_extra_mid_note_lift_and_late_change(poses):
    notes = segment((LI, 1000), (OPEN, 500))
    samples = trace(poses, 1500, [(0, LI), (300, OPEN), (420, LI), (1100, OPEN)])
    result = evaluate(notes, samples, poses, 120)
    assert result["matched"] == 1 and result["missed"] == 0
    assert result["extra"] == 2
    assert 0 < result["timing"] < 50
    assert result["hold"] == 85.3
    assert result["notes"][1]["offsetMs"] == 100
    assert "晚" in result["notes"][1]["feedback"]
    assert "多余" in result["notes"][0]["feedback"]


def test_window_shrinks_with_bpm_and_neighboring_note(poses):
    samples = trace(poses, 2000, [(0, OPEN), (1160, LI)])
    long = segment((OPEN, 1000), (LI, 1000))
    split = segment((OPEN, 1000), (LI, 200), (LI, 800))
    assert evaluate(long, samples, poses, 60)["matched"] == 1
    assert evaluate(long, samples, poses, 240)["missed"] == 1
    assert evaluate(split, samples, poses, 60)["missed"] == 1


def test_rest_permits_preparation_and_unrelated_changes_inside_it(poses):
    notes = segment((None, 200), (OPEN, 400), (None, 680), (LI, 600))
    samples = trace(poses, 1880, [(0, CLOSED), (140, OPEN), (740, BOTH_THUMBS), (920, LI)])
    report = evaluate(notes, samples, poses, 100)
    assert report["expected"] == [{"tMs": 1280, "action": "down", "finger": "LI"}]
    assert report["extra"] == report["missed"] == 0
    assert report["score"] == report["timing"] == 100
    assert report["notes"][0]["accuracy"] is None
    assert report["notes"][3]["offsetMs"] == 0
    assert evaluate(segment((None, 300)), samples, poses, 100)["score"] is None


def test_preparation_reversed_during_rest_cannot_earn_timing_credit(poses):
    right_index = "001000"
    notes = segment((OPEN, 500), (None, 500), (right_index, 500))
    moves = [(0, OPEN), (680, right_index), (840, OPEN)]
    report = evaluate(notes, trace(poses, 1500, moves), poses, 120, "right")
    assert report["timing"] == report["matched"] == report["extra"] == 0
    assert report["missed"] == 1 and report["score"] == 35
    assert report["notes"][1]["actualIndexes"] == [0, 1]
    assert "漏换右食指" in report["notes"][2]["feedback"]
    # A later real change must receive its own measured delay.
    late = trace(poses, 1500, moves + [(1180, right_index)])
    delayed = evaluate(notes, late, poses, 120, "right")
    assert delayed["notes"][2]["offsetMs"] == 180
    assert delayed["notes"][2]["actualIndexes"] == [2]


def test_held_preparation_has_priority_over_later_bounce(poses):
    notes = segment((OPEN, 500), (None, 500), (LI, 500))
    samples = trace(poses, 1500, [(0, OPEN), (680, LI), (1040, OPEN), (1100, LI)])
    report = evaluate(notes, samples, poses, 120)
    assert report["matched"] == 1 and report["extra"] == 2
    assert report["notes"][2]["offsetMs"] == 0
    assert report["notes"][2]["actualIndexes"] == [0, 1, 2]
    assert "晚了" not in report["notes"][2]["feedback"]


def test_reversal_hidden_by_packet_loss_invalidates_rest_preparation(poses):
    notes = segment((OPEN, 500), (None, 500), (LI, 500))
    samples = trace(poses, 1500, [(0, OPEN), (680, LI), (840, OPEN)])
    samples = [s for s in samples if not (s["side"] == "L" and 800 <= s["tMs"] < 880)]
    report = evaluate(notes, samples, poses, 120)
    assert report["coverage"] == 100 and report["score"] is None
    assert report["matched"] == report["missed"] == 0
    assert "采样中断" in report["notes"][2]["feedback"]


def test_left_thumb_requires_both_axes_and_recognizes_delayed_second_channel(poses):
    notes = segment((OPEN, 500), (BOTH_THUMBS, 500))
    samples = trace(poses, 1000, [(0, OPEN), (500, BOTH_THUMBS)], skew=4)
    for row in samples:
        if row["side"] == "L" and row["tMs"] < 535:
            row["values"][5] = poses["L"][5]["up"]
    result = evaluate(notes, samples, poses, 120)
    assert result["actual"] == [
        {"tMs": 504, "finger": "RT", "action": "down"},
        {"tMs": 540, "finger": "LT", "action": "down"},
    ]
    assert result["coverage"] == 99.6
    assert result["accuracy"] == 100 and result["timing"] < 100
    for row in samples:
        if row["side"] == "L":
            row["values"][5] = poses["L"][5]["up"]
    incomplete = evaluate(notes, samples, poses, 120)
    assert incomplete["score"] is None and incomplete["reason"]
    assert not any(a["finger"] == "LT" for a in incomplete["actual"])


@pytest.mark.parametrize("problem", ["empty", "no_right", "sparse", "lost_note", "no_overlap"])
def test_missing_or_unaligned_data_is_ungradable(poses, problem):
    notes = segment((OPEN, 2000), (LI, 100), (LI, 2000))
    samples = trace(poses, 4100, [(0, OPEN), (2000, LI)])
    if problem == "empty":
        samples = []
    if problem == "no_right":
        samples = [s for s in samples if s["side"] == "L"]
    if problem == "sparse":
        samples = samples[::12] + samples[1::12]
    if problem == "lost_note":
        samples = [s for s in samples if not 2000 <= s["tMs"] < 2100]
    if problem == "no_overlap":
        for row in samples:
            if row["side"] == "L":
                row["tMs"] += 4100
    report = evaluate(notes, samples, poses, 120)
    assert report["score"] is report["accuracy"] is report["hold"] is report["timing"] is None
    assert report["reason"]
    assert report["missed"] == 0
    if problem == "lost_note":
        assert report["coverage"] > 90
        assert report["notes"][1]["accuracy"] is None


def test_invalid_endpoints_and_samples(poses):
    notes = segment((OPEN, 600))
    samples = trace(poses, 600, [(0, OPEN)])
    with pytest.raises(ValueError, match="冲突"):
        evaluate(notes, samples + [samples[0] | {"values": [1] * 6}], poses, 100)
    with pytest.raises(ValueError, match="位置"):
        evaluate(notes, [samples[0] | {"values": [1] * 5 + [float("nan")]}], poses, 100)
    poses["L"][4]["down"] = poses["L"][4]["up"]
    with pytest.raises(ValueError, match="左拇指"):
        evaluate(notes, samples, poses, 100)


def test_count_in_is_not_an_extra_edge_at_the_start(poses):
    samples = trace(poses, 700, [(-200, CLOSED), (0, LI), (500, CLOSED)])
    lead = [s | {"tMs": s["tMs"] - 200} for s in trace(poses, 200, [(0, CLOSED)])]
    report = evaluate(segment((LI, 500)), lead + samples, poses, 120)
    assert report["score"] == 100
    assert report["actual"] == []
    assert report["notes"][0]["feedback"] == ""


def test_unseen_transition_is_not_a_miss_even_with_good_overall_coverage(poses):
    samples = trace(poses, 2000, [(0, OPEN), (1000, LI)])
    # A short radio dropout hides the change. The two stable positions
    # establish a real edge, but give no ground truth for its timing.
    samples = [s for s in samples if not (s["side"] == "L" and 960 <= s["tMs"] < 1040)]
    report = evaluate(segment((OPEN, 1000), (LI, 1000)), samples, poses, 60)
    assert report["coverage"] == 96
    assert report["score"] is None
    assert report["actual"] == [] and report["missed"] == 0
    assert "采样中断" in report["notes"][1]["feedback"]


def test_slow_crossing_is_confirmed_only_once(poses):
    samples = trace(poses, 2000, [(0, OPEN), (1000, LI)])
    for row in samples:
        if row["side"] == "L" and 860 <= row["tMs"] < 1000:
            row["values"][0] = 1060
    report = evaluate(segment((OPEN, 1000), (LI, 1000)), samples, poses, 60)
    assert report["actual"] == [{"finger": "LI", "action": "down", "tMs": 1000}]
    assert report["timing"] == 100
    assert report["coverage"] == 93


def test_early_transition_is_linked_to_the_correct_note(poses):
    samples = trace(poses, 1000, [(0, OPEN), (400, LI)])
    report = evaluate(segment((OPEN, 500), (LI, 500)), samples, poses, 120)
    assert report["notes"][0]["actualIndexes"] == []
    assert report["notes"][1]["actualIndexes"] == [0]
    assert report["notes"][1]["offsetMs"] == -100
    assert "提前" in report["notes"][1]["feedback"]


def test_right_only_tracks_three_fingers_in_six_hole_targets(poses):
    notes = segment((OPEN, 500), (CLOSED, 500), (OPEN, 500))
    all_samples = trace(poses, 1500, [(0, OPEN), (500, CLOSED), (1000, OPEN)])
    samples = [s for s in all_samples if s["side"] == "R"]
    report = evaluate(notes, samples, {"R": poses["R"]}, 120, scope="right")
    assert report["actual"] == report["expected"] == expected_actions(notes, scope="right")
    assert report["expected"] == [
        {"finger": f, "tMs": t, "action": action}
        for t, action in ((500, "down"), (1000, "up"))
        for f in ("RI", "RM", "RT")
    ]
    assert report["score"] == report["accuracy"] == report["hold"] == report["timing"] == 100
    assert report["matched"] == 6 and report["missed"] == report["extra"] == 0
    assert [n["actualIndexes"] for n in report["notes"]] == [[], [0, 1, 2], [3, 4, 5]]
    assert evaluate(notes, samples, poses, 120)["score"] is None
    assert len(expected_actions(notes)) == 12


def test_right_ignores_left_targets_and_sensor_changes(poses):
    left_only = "110010"
    notes = segment((OPEN, 400), (left_only, 600), (LI, 500))
    samples = trace(poses, 1500, [(0, LI), (100, OPEN), (700, left_only), (900, OPEN)])
    report = evaluate(notes, samples, {"R": poses["R"]}, 120, "right")
    assert report["actual"] == report["expected"] == expected_actions(notes, "right") == []
    assert report["timing"] is None and report["score"] == report["coverage"] == 100
    assert all(not n["feedback"] for n in report["notes"])
    assert report["extra"] == report["missed"] == 0


def test_right_diagnostics_count_only_right_errors(poses):
    notes = segment((OPEN, 500), (CLOSED, 500))
    samples = trace(poses, 1000, [(0, LI), (600, "001100")])
    report = evaluate(notes, samples, poses, 120, "right")
    assert report["accuracy"] == report["hold"] == 50
    assert report["missed"] == 1 and report["matched"] == 2 and report["extra"] == 0
    assert 0 < report["timing"] < 100
    assert report["notes"][1]["offsetMs"] == 100
    assert "右拇指应按下" in report["notes"][1]["feedback"]
    assert all("左" not in n["feedback"] for n in report["notes"])


def test_missing_right_or_unclear_r5_is_ungradable(poses):
    notes = segment((OPEN, 500), (CLOSED, 500))
    samples = trace(poses, 1000, [(0, OPEN), (500, CLOSED)])
    left = [s for s in samples if s["side"] == "L"]
    report = evaluate(notes, left, {"L": poses["L"]}, 120, "right")
    assert report["score"] is report["accuracy"] is report["hold"] is report["timing"] is None
    assert report["coverage"] == report["missed"] == report["extra"] == 0
    assert "右手" in report["reason"] and all("右手" in n["feedback"] for n in report["notes"])
    for sample in samples:
        if sample["side"] == "R" and sample["tMs"] >= 500:
            sample["values"][4] = 1050
    partial = evaluate(notes, samples, poses, 120, "right")
    assert partial["score"] is None and partial["coverage"] == 50
    assert partial["fingerCoverage"] == {"RI": 100, "RM": 100, "RT": 50}
    assert "右拇指 50%" in partial["reason"]
    assert "右拇指" in partial["notes"][1]["feedback"]
    assert all(a["finger"] != "RT" for a in partial["actual"])


def test_invalid_scope_does_not_silently_change_the_grade(poses):
    notes = segment((OPEN, 500))
    with pytest.raises(ValueError, match="评估范围"):
        expected_actions(notes, "left")
    with pytest.raises(ValueError, match="评估范围"):
        evaluate(notes, [], poses, 120, "left")
    with pytest.raises(ValueError, match="六孔"):
        evaluate(segment(("000", 500)), [], poses, 120, "right")


@pytest.mark.parametrize(
    ("up", "down", "near_up", "near_down"), [(4031, 35, 4066, 0), (35, 4031, 0, 4066)]
)
def test_single_turn_middle_finger_crosses_zero_both_ways(poses, up, down, near_up, near_down):
    poses["R"][1] = {"up": up, "down": down}
    target = "000100"
    notes = segment((OPEN, 500), (target, 500), (OPEN, 500))
    rows = trace(poses, 1500, [(0, OPEN), (500, target), (1000, OPEN)])
    # 4095 is between thresholds. Crossing to 0 changes which side of the
    # hysteresis band we are on, and neither 4095 nor 0 is a missing value.
    for row in rows:
        if row["side"] != "R":
            continue
        t = row["tMs"]
        if t in (480, 980):
            row["values"][1] = 4095
        elif 500 <= t < 560:
            row["values"][1] = near_down
        elif 1000 <= t < 1060:
            row["values"][1] = near_up
    result = evaluate(notes, rows, poses, 120, "right")
    assert result["score"] == result["coverage"] == 100
    assert result["actual"] == [
        {"tMs": 500, "finger": "RM", "action": "down"},
        {"tMs": 1000, "finger": "RM", "action": "up"},
    ]
    for row in rows:
        if row["side"] == "R" and 500 <= row["tMs"] < 1000:
            row["values"][1] = 2048
    unknown = evaluate(notes, rows, poses, 120, "right")
    assert unknown["score"] is None and unknown["notes"][1]["coverage"] == 0
    assert unknown["actual"] == []


def test_wrapped_left_thumb_axes_have_independent_directions_and_joint_arrival(poses):
    poses["L"][4:] = [{"up": 4056, "down": 40}, {"up": 40, "down": 4056}]
    notes = segment((OPEN, 500), (BOTH_THUMBS, 500))
    rows = trace(poses, 1000, [(0, OPEN), (500, BOTH_THUMBS)])
    for row in rows:
        if row["side"] == "L" and 500 <= row["tMs"] < 600:
            row["values"][4:] = [16, 0 if row["tMs"] < 540 else 4080]
    result = evaluate(notes, rows, poses, 120)
    assert result["actual"] == [
        {"tMs": 500, "finger": "RT", "action": "down"},
        {"tMs": 540, "finger": "LT", "action": "down"},
    ]
    assert result["notes"][1]["offsetMs"] == 40
    assert result["coverage"] == result["accuracy"] == 100


@pytest.mark.parametrize("scope", ["both", "right"])
@pytest.mark.parametrize("tail", [[], [None], [float("nan")], [-1], [4096], ["bad"]])
def test_r6_is_ignored_before_validation_and_duplicate_checks(poses, scope, tail):
    notes = segment((OPEN, 400), (BOTH_THUMBS, 400), (OPEN, 400))
    rows = trace(poses, 1200, [(0, OPEN), (400, BOTH_THUMBS), (800, OPEN)])
    poses["R"].pop()
    for row in rows:
        if row["side"] == "R":
            row["values"][5:] = tail
    # A repeated packet with another disabled-slot value is still the same frame.
    rows.append(rows[1] | {"values": rows[1]["values"][:5] + [123]})
    result = evaluate(notes, rows, poses, 120, scope)
    assert result["score"] == result["coverage"] == 100
    assert (
        result["actual"] == observed_actions(rows, poses, scope) == expected_actions(notes, scope)
    )
    assert [a["action"] for a in result["actual"] if a["finger"] == "RT"] == ["down", "up"]


@pytest.mark.parametrize("scope", ["both", "right"])
def test_only_r5_can_report_a_right_thumb_change(poses, scope):
    notes = segment((OPEN, 500), ("000001", 500))
    rows = trace(poses, 1000, [(0, OPEN), (500, "000001")])
    for row in rows:
        if row["side"] == "R":
            row["values"][4] = poses["R"][4]["up"]
    result = evaluate(notes, rows, poses, 120, scope)
    assert result["actual"] == observed_actions(rows, poses, scope) == []
    assert result["missed"] == 1 and result["coverage"] == 100
    assert "右拇指应按下" in result["notes"][1]["feedback"]
    poses["R"][4] = None
    with pytest.raises(ValueError, match="右拇指"):
        observed_actions(rows, poses, scope)


def test_observed_actions_keep_whole_recording_and_ignore_r6_drift(poses):
    rows = trace(poses, 1200, [(0, OPEN), (300, BOTH_THUMBS), (700, OPEN)])
    for row in rows:
        if row["side"] == "R":
            row["values"][5] = row["tMs"] * 3
    calibration = {"R": poses["R"][:5] + [None]}
    assert observed_actions(rows[::-1], calibration, "right") == [
        {"tMs": 300, "finger": "RT", "action": "down"},
        {"tMs": 700, "finger": "RT", "action": "up"},
    ]
    notes = segment((OPEN, 600))
    assert len(evaluate(notes, rows, calibration, 120, "right")["actual"]) == 1
    with pytest.raises(ValueError, match="位置"):
        observed_actions([rows[1] | {"values": rows[1]["values"][:4]}], calibration, "right")
    with pytest.raises(ValueError, match="位置"):
        observed_actions([rows[0] | {"values": rows[0]["values"][:5]}], poses)


def test_known_middle_finger_miss_survives_unclear_index_finger(poses):
    middle = "000100"
    notes = segment((middle, 500), (middle, 500), (OPEN, 500), (OPEN, 500))
    rows = trace(poses, 2000, [(0, middle)])
    for sample in rows:
        if sample["side"] == "R" and sample["tMs"] < 1200:
            sample["values"][0] = 940  # halfway between the index endpoints
    result = evaluate(notes, rows, poses, 120, "right")
    fingers = result["perFinger"]
    assert result["score"] is result["accuracy"] is result["timing"] is result["hold"] is None
    assert result["coverage"] == 40 and result["missed"] == 1
    assert result["fingerCoverage"] == {"RI": 40, "RM": 100, "RT": 100}
    assert fingers["RI"]["score"] is None and fingers["RI"]["missed"] == 0
    assert fingers["RM"] == {
        "score": 35,
        "accuracy": 50,
        "hold": 50,
        "timing": 0,
        "coverage": 100,
        "matched": 0,
        "missed": 1,
        "extra": 0,
    }
    assert fingers["RT"]["accuracy"] == fingers["RT"]["hold"] == 100
    assert fingers["RT"]["timing"] is fingers["RT"]["score"] is None
    third = result["notes"][2]
    assert third["accuracy"] is None and "右食指" in third["feedback"]
    assert "漏换右中指" in third["feedback"] and "右中指应抬起" in third["feedback"]


def test_missing_left_does_not_hide_measured_right_changes_or_extra_actions(poses):
    rows = trace(poses, 1000, [(0, OPEN), (120, "000001"), (260, OPEN), (500, "001000")])
    rows = [row for row in rows if row["side"] == "R"]
    result = evaluate(segment((OPEN, 500), ("011000", 500)), rows, poses, 120)
    fingers = result["perFinger"]
    assert result["score"] is None and result["coverage"] == 0
    assert result["missed"] == 0 and result["matched"] == 1 and result["extra"] == 2
    assert fingers["LI"]["score"] is None and fingers["LI"]["coverage"] == 0
    assert fingers["RI"]["score"] == fingers["RI"]["timing"] == 100
    assert fingers["RT"]["extra"] == 2 and fingers["RT"]["timing"] is None
    assert "右拇指多余动作 2 次" in result["notes"][0]["feedback"]
    assert [n["actualIndexes"] for n in result["notes"]] == [[0, 1], [2]]


def test_single_transition_finger_uses_joint_formula_without_static_score_inflation(poses):
    notes = segment((OPEN, 500), ("000100", 1000))
    rows = trace(poses, 1500, [(0, OPEN), (600, "000100")])
    result = evaluate(notes, rows, poses, 120, "right")
    fingers = result["perFinger"]
    assert set(fingers) == {"RI", "RM", "RT"}
    assert fingers["RM"] == {key: result[key] for key in fingers["RM"]}
    assert result["hold"] == 93.3 and result["timing"] == 61
    assert result["score"] == 87
    assert fingers["RI"]["score"] is fingers["RT"]["score"] is None
    static = evaluate(segment((OPEN, 500)), rows, poses, 120, "right")
    assert static["score"] == 100 and static["timing"] is None
    assert all(m["score"] is m["timing"] is None for m in static["perFinger"].values())


def test_finger_must_pass_its_own_note_coverage_and_gap_checks(poses):
    notes = segment((OPEN, 1000), ("001100", 1000))
    rows = trace(poses, 2000, [(0, OPEN), (1000, "001100")])
    for row in rows:
        if row["side"] == "R" and 960 <= row["tMs"] < 1040:
            row["values"][0] = 1800
    result = evaluate(notes, rows, poses, 60, "right")
    fingers = result["perFinger"]
    assert fingers["RI"]["coverage"] == 96 and fingers["RI"]["score"] is None
    assert fingers["RM"]["score"] == 100 and fingers["RM"]["matched"] == 1
    assert result["score"] is None and result["missed"] == 0
    assert "超出标定范围" in result["notes"][1]["feedback"]
