"""Rebuild the browser's targets independently from the repository catalog."""

import json
from pathlib import Path

from bemaster.score.compiler import compile_score
from bemaster.score.models import PPQ, Plan, Profile
from bemaster.score.notation import parse_score

from .timeline import ORDER, Playback

ROOT = Path(__file__).resolve().parents[2]


def catalog() -> list[dict]:
    return json.loads((ROOT / "web/catalog.json").read_text(encoding="utf-8"))


def compile_entry(entry: dict) -> Plan:
    profile = Profile.model_validate_json((ROOT / "bemaster/score/pendant-c.json").read_bytes())
    score = parse_score(
        {
            "scoreId": entry["id"],
            "title": entry["title"],
            "bpm": entry["tempo"],
            "notation": "|".join(entry["bars"]),
        }
    )
    return compile_score(score, profile)


def masks(plan: Plan) -> list[str]:
    return [
        "".join(str(getattr(event.holes, key)) for key in ORDER)
        for event in plan.events
        for _ in range(event.durationTick // PPQ)
    ]


def verify(playback: Playback) -> None:
    matches = [row for row in catalog() if row["id"] == playback.song]
    if len(matches) != 1:
        raise ValueError("网页曲目未同步，请重新构建")
    plan = compile_entry(matches[0])
    if plan.fingeringVersion != playback.fingering:
        raise ValueError("网页与本地指法版本不一致")
    expected = masks(plan)
    if playback.repeat is not None:
        if len(playback.shapes) % 4 or playback.repeat % 4:
            raise ValueError("循环须按小节选段")
        expected = expected[: len(playback.shapes)]
    if playback.shapes != expected:
        raise ValueError("网页目标与曲谱不匹配，请重新构建")
