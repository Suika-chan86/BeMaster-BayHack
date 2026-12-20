import pytest
from pydantic import ValidationError

from bemaster.score.compiler import compile_score, simulation
from bemaster.score.models import Options, Profile, ScoreError
from bemaster.score.notation import parse_score


def make(notation, **changes):
    return parse_score(
        {"scoreId": "study", "title": "练习", "bpm": 60, "notation": notation, **changes}
    )


def test_right_index_fixture_and_repeat():
    score = make("1 2/ 2/ 0 1")
    plan = compile_score(score, simulation())
    first, second, again, rest, last = plan.events
    assert len(first.actions) == 6
    assert first.targetMs == 0
    assert min(a.startMs for a in first.actions) == -plan.preRollMs
    assert (second.targetMs, second.durationMs) == (1000, 500)
    assert [(a.finger, a.command, a.startMs) for a in second.actions] == [("RI", "lift", 890)]
    assert again.attack and not again.actions
    assert rest.midi is None and rest.holes == again.holes and not rest.actions and not rest.attack
    assert [(a.finger, a.command) for a in last.actions] == [("RI", "lower")]
    assert compile_score(score, simulation()) == plan


def test_cross_bar_tie_and_new_selection_reestablishes_target():
    score = make("1 1 2 2~ | 2 0 2 - | 0 5 - 1")
    plan = compile_score(score, simulation())
    assert not plan.events[4].attack and not plan.events[4].actions
    sliced = compile_score(score, simulation(), Options(fromBar=2, toBar=2, speed=0.5))
    first = sliced.events[0]
    assert first.attack and first.sourceIndex == 4 and first.startTick == 1920
    assert first.targetMs == 0 and len(first.actions) == 6 and sliced.durationMs == 8000
    pause = compile_score(score, simulation(), Options(fromBar=3)).events[0]
    assert pause.holes == first.holes and not pause.attack and len(pause.actions) == 6


def test_pitch_and_nonintegral_timing():
    score = make("1 b2 1 2 | 3 2 1 7,", key="D", bpm=97)
    with pytest.raises(ScoreError) as error:
        compile_score(score, simulation())
    assert error.value.info["midi"] == 63 and error.value.info["event"] == "n2"
    long = make(" | ".join(["1. 2/ 3 4"] * 20), bpm=97)
    plan = compile_score(long, simulation())
    assert plan.durationMs == round(80 * 60000 / 97)
    assert sum(event.durationMs for event in plan.events) == plan.durationMs
    assert parse_score(long.model_dump(by_alias=True)) == long


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("1 2 | 1234", "meter"),
        ("1234 | 0~ 123", "rest"),
        ("1~ 234", "tie"),
        ("123 4~", "tie"),
        ("- 234", "token"),
        ("1 [23] 34", "token"),
    ],
)
def test_bad_notation(text, code):
    with pytest.raises(ScoreError) as exc:
        make(text)
    assert exc.value.info["code"] == code
    assert exc.value.info["bar"]


def test_overlap_and_half_holes_rejected():
    data = make("1234").model_dump(by_alias=True)
    data["events"][1]["startTick"] = 100
    with pytest.raises(ScoreError, match="重叠"):
        parse_score(data)
    profile = simulation().model_dump()
    profile["pitches"]["62"]["LI"] = 0.5
    with pytest.raises(ValidationError):
        Profile.model_validate(profile)


def test_speed_and_range_errors():
    score = make("1/ 2/ 345", bpm=300)
    with pytest.raises(ScoreError) as high:
        compile_score(score, simulation())
    assert high.value.info["finger"] == "RI"
    compile_score(score, simulation(), Options(speed=high.value.info["maxSpeed"]))
    with pytest.raises(ScoreError, match="选段"):
        compile_score(score, simulation(), Options(toBar=2))
