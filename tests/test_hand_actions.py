from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from bemaster.hand.actions import Calibration, Joint, apply_holes, lift, lower
from bemaster.score.models import Holes


@pytest.fixture
def hand():
    return Calibration(
        assembly="R17-right-TPF",
        instrument="test",
        version="fixture",
        port="virtual",
        serial_number="fixture",
        expires=datetime.now(UTC) + timedelta(hours=1),
        bench_verified=True,
        fingering="test",
        joints=[
            Joint(
                id=i,
                low=900,
                high=1200,
                home=1000,
                down=1000,
                cw=1,
                up=950 if i == 6 else 1070,
                torque_pct=10,
                speed_pct=10,
                acc_pct=10,
                move_ms=160,
                tolerance=4,
            )
            for i in range(1, 7)
        ],
    )


def test_independent_lift_and_lower(hand):
    for i, finger in enumerate(("RI", "RM", "RR", "RP"), 1):
        assert lift(hand, finger) == {i: 1070}
        assert lower(hand, finger) == {i: 1000}
    assert lift(hand, "RT") == {5: 1070, 6: 950}
    assert lower(hand, "RT") == {5: 1000, 6: 1000}


def test_diff_support_and_thumb(hand):
    first = Holes(LI=1, LM=1, LT=1, RI=1, RM=0, RT=1)
    assert apply_holes(hand, first) == {1: 1000, 2: 1070, 3: 1000, 4: 1000, 5: 1000, 6: 1000}
    assert apply_holes(hand, first, first) == {}
    assert apply_holes(hand, first.model_copy(update={"LM": 0}), first) == {}
    assert apply_holes(hand, first.model_copy(update={"RT": 0, "RI": 0}), first) == {
        1: 1070,
        5: 1070,
        6: 950,
    }


@pytest.mark.parametrize(
    "field,value",
    [
        ("torque_pct", 91),
        ("acc_pct", 0),
        ("speed_pct", True),
        ("low", 1001),
        ("up", 4096),
        ("up", 1007),
        ("home", 1050),
        ("cw", -1),
        ("id", 2),
    ],
)
def test_reject_invalid_axis(hand, field, value):
    data = hand.model_dump()
    data["joints"][0][field] = value
    with pytest.raises(ValidationError):
        Calibration.model_validate(data)


def test_reject_incompatible_setup(hand):
    for patch in [{"bench_verified": False}, {"expires": datetime.now(UTC)}, {"assembly": "TF"}]:
        with pytest.raises(ValidationError):
            Calibration.model_validate(hand.model_dump() | patch)
    for patch in [{"up": 1100}, {"move_ms": 200}, {"home": 950}]:
        data = hand.model_dump()
        data["joints"][-1].update(patch)
        with pytest.raises(ValidationError):
            Calibration.model_validate(data)
