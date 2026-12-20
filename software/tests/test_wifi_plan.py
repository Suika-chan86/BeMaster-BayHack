"""Planning and delayed assessment. All hardware calls use explicit mocks."""

from datetime import UTC, datetime, timedelta

import pytest

from bemaster.hand import training_plan as p
from bemaster.hand.catalog import catalog, compile_entry, masks
from bemaster.hand.evaluation import expected_actions


def test_all_library_timelines_match_catalog_and_bpm():
    for entry in catalog():
        size = len(entry["bars"]) * 4
        expected = masks(compile_entry(entry))
        for bpm in (entry["tempo"], 57, 96.5, 180):
            notes = p.notes_for(p.Selection(song=entry["id"], bpm=bpm, start=0, end=size))
            assert [
                n["mask"] for n in notes for _ in range(round(n["durationMs"] * bpm / 60000))
            ] == expected
            assert sum(n["durationMs"] for n in notes) == pytest.approx(size * 60000 / bpm)
            actions = expected_actions(notes)
            assert expected_actions(notes, "right") == [
                a for a in actions if a["finger"] in ("RI", "RM", "RT")
            ]
            for a in actions:
                assert any(n["startMs"] == a["tMs"] for n in notes if not n["rest"])


def test_hold_across_bars_clipped_at_both_edges(monkeypatch):
    monkeypatch.setattr(p, "catalog", lambda: [{"id": "test", "bars": ["0001", "--10", "0---"]}])
    notes = p.notes_for(p.Selection(song="test", bpm=120, start=4, end=10))
    assert [n["durationMs"] for n in notes] == [1000, 500, 500, 1000]
    assert notes[0]["bar"] == 2 and notes[0]["startMs"] == 0
    assert not expected_actions(notes)
    assert notes[2]["rest"] and notes[2]["mask"] == notes[1]["mask"]


def example():
    poses = p.empty_poses()
    for s in p.SIDES:
        for i in p.playing(s):
            a = getattr(poses, s)[i - 1]
            a.up = 1000
            a.down = 1030 if i != 6 else 980

    def axis():
        return p.Motor(
            home=1000, low=960, high=1040, speed=300, acc=5, cap=80, tolerance=3, move_ms=160
        )

    rig = p.Rig(
        assembly="R17-TPF",
        verified=True,
        expires=datetime.now(UTC) + timedelta(hours=1),
        revision=poses.revision(),
        fingering=p.FINGERING.fingeringVersion,
        L=[axis(), axis(), None, None, axis(), axis()],
        R=[axis(), axis(), None, None, axis(), None],
    )
    return poses, rig


def test_drive_delta_repeated_rest_support_thumb_and_same_due():
    poses, rig = example()
    notes = [
        {"startMs": ms, "mask": mask, "bar": 1, "rest": rest}
        for ms, mask, rest in [
            (0, "010010", False),
            (500, "010010", False),
            (1000, "010010", True),
            (1500, "001000", False),
        ]
    ]
    lead, q = p.drive_plan(notes, poses, rig)
    assert lead == 160
    assert q["L"] == [
        (0, 160, 1030, -1, -1, -1, 1030, 980),
        (1500, 1660, 1000, -1, -1, -1, 1000, 1000),
    ]
    assert q["R"] == [(1500, 1660, 1030, -1, -1, -1, -1, -1)]
    with pytest.raises(ValueError, match="降低 BPM"):
        p.drive_plan([notes[0], notes[-1] | {"startMs": 200}], poses, rig)


@pytest.mark.parametrize("onsets", [[0], [0, 500]])
def test_right_move_cannot_preempt_a_note_already_in_position(onsets):
    poses, rig = example()
    rig.scope, rig.L, rig.revision = "right", None, poses.revision("right")
    rig.R[0].move_ms = 450
    same = [{"startMs": t, "mask": "000000", "bar": 1, "rest": False} for t in onsets]
    change = {"startMs": onsets[-1] + 250, "mask": "001000", "bar": 1, "rest": False}
    with pytest.raises(ValueError, match="R1.*降低 BPM"):
        p.drive_plan([*same, change], poses, rig)
    # The same move is possible at a slower tempo, without sending holds.
    lead, jobs = p.drive_plan([*same, change | {"startMs": onsets[-1] + 600}], poses, rig)
    assert lead == 450 and len(jobs["R"]) == 1
    assert jobs["R"][0][:2] == (onsets[-1] + 600, onsets[-1] + 1050)


@pytest.mark.parametrize("scope", ["right", "both"])
@pytest.mark.parametrize("bpm", [None, 60, 96.5, 180])
def test_full_length_plans_reach_every_posture_with_no_extra_writes(scope, bpm):
    poses, rig = example()
    # Different finger transit times must still produce the same arrival beat.
    if scope == "right":
        rig.scope = scope
        rig.L = None
        rig.revision = poses.revision(scope)
    else:
        rig.L[0].move_ms = 130
    rig.R[1].move_ms = 190
    for entry in catalog():
        end = 4 * len(entry["bars"])
        notes = p.notes_for(
            p.Selection(scope=scope, song=entry["id"], bpm=bpm or entry["tempo"], start=0, end=end)
        )
        lead, queues = p.drive_plan(notes, poses, rig)
        assert set(queues) == ({"R"} if scope == "right" else {"L", "R"})
        assert lead == 190
        for side, batches in queues.items():
            state = {i: getattr(rig, side)[i - 1].home for i in p.playing(side)}
            events = {}
            for at, due, *targets in batches:
                assert at >= 0 and targets[2:4] == [-1, -1]
                if side == "R":
                    assert targets[5] == -1
                else:
                    assert (targets[4] == -1) == (targets[5] == -1)
                for i in p.playing(side):
                    value = targets[i - 1]
                    if value == -1:
                        continue
                    assert due - at == getattr(rig, side)[i - 1].move_ms
                    assert i not in events.setdefault(due, {})
                    events[due][i] = value
            for note in notes:
                updates = events.pop(lead + round(note["startMs"]), {})
                if note["rest"]:
                    assert not updates
                    continue
                for i, value in updates.items():
                    assert state[i] != value
                    state[i] = value
                for finger, ids in p.finger_ids(side).items():
                    closed = note["mask"][p.ORDER.index(side + finger)] == "1"
                    for i in ids:
                        pose = getattr(poses, side)[i - 1]
                        assert state[i] == (pose.down if closed else pose.up)
            assert not events


def test_unverified_or_stale_calibration_cannot_move():
    poses, rig = example()
    rig.L[4].move_ms = 140
    with pytest.raises(ValueError, match="拇指"):
        rig.check(poses)
    rig.L[4].move_ms = 160
    rig.L[1].high = 1001
    with pytest.raises(ValueError, match="端点"):
        rig.check(poses)
    poses.R[0].down += 1
    with pytest.raises(ValueError, match="已变化"):
        rig.check(poses)


def test_passive_capture_is_not_powered_travel_authorization():
    poses, rig = example()
    for i, pair in [(1, (1400, 600)), (2, (250, 3450)), (5, (1500, 600)), (6, (2200, 2240))]:
        axis = poses.R[i - 1]
        axis.up, axis.down = pair
    poses.validate_capture("right")
    rig.scope = "right"
    rig.L = None
    rig.revision = poses.revision("right")
    with pytest.raises(ValueError, match="R1.*R2.*跨零.*R5"):
        p.drive_plan([], poses, rig)
    for invalid in [1400, 1405, 3448]:
        poses.R[0].down = invalid
        with pytest.raises(ValueError, match="R1"):
            poses.validate_capture("right")
