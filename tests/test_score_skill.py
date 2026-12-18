import json
from pathlib import Path

from bemaster.score.compiler import compile_score, simulation
from bemaster.score.models import Plan, Profile, Score
from bemaster.score.notation import parse_score, read_input

SKILL = Path(__file__).resolve().parents[1] / "skills" / "score-to-actions"


def test_templates_and_schemas_match_current_compiler():
    normalized = parse_score(read_input(SKILL / "assets/study.json")[0])
    assert normalized == parse_score(read_input(SKILL / "assets/score.json")[0])
    assert compile_score(normalized, simulation()).durationMs == 8000
    for model in (Score, Profile, Plan):
        path = SKILL / "references" / (model.__name__.lower() + ".schema.json")
        assert json.loads(path.read_text(encoding="utf-8")) == model.model_json_schema()
