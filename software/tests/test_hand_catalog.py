import csv
import json

import pytest
from pydantic import ValidationError

from bemaster.hand.__main__ import export_plan, write
from bemaster.hand.actions import Calibration
from bemaster.hand.catalog import ROOT, catalog, compile_entry, masks, verify
from bemaster.hand.timeline import Playback, schedule


@pytest.mark.parametrize("entry", catalog(), ids=lambda entry: entry["id"])
def test_entire_song_agrees_with_live_control(entry, hand):
    plan = compile_entry(entry)
    hand.fingering = "pendant-c-v1"
    targets = masks(plan)
    assert len(targets) == len(entry["bars"]) * 4
    exported = export_plan(plan, hand)
    assert exported["batches"][0]["sendMs"] == -160
    assert set(exported["batches"][0]["positions"]) == set(range(1, 7))
    assert all(set(b["positions"]) <= {1, 2} for b in exported["batches"][1:])
    assert sum(f["durationMs"] for f in exported["frames"]) == plan.durationMs
    for rate in (0.5, 0.75, 1):
        play = Playback(
            op="prepare",
            confirm="unworn-TPF",
            song=plan.scoreId,
            calibration=hand.version,
            fingering=plan.fingeringVersion,
            shapes=targets,
            start=0,
            repeat=None,
            bpm=rate * plan.bpm,
        )
        verify(play)
        moves = list(schedule(hand, play))
        assert len(moves) == sum(bool(f["send"]) for f in exported["frames"])
        for (at, due, batch), expected in zip(moves, exported["batches"], strict=True):
            assert batch.targets == expected["positions"]
            assert round(due * 1000 * rate) == expected["dueMs"]
            assert at < due
            assert set(batch.targets) == set(range(1, 7)) or set(batch.targets) <= {1, 2}


def test_export_is_offline_and_template_disabled(tmp_path):
    with pytest.raises(ValidationError):
        Calibration.model_validate_json((ROOT / "data/right-hand.example.json").read_bytes())
    count, frames = write(tmp_path)
    data = json.loads((tmp_path / "plans.json").read_text())
    assert count == len(catalog()) and data["mode"] == "offline"
    assert all("batches" not in plan for plan in data["plans"])
    with (tmp_path / "actions.csv").open(encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f))) == frames
