"""No transport or device. Exercise the CHECK wire format and synthetic rig comparisons."""

from datetime import UTC, datetime, timedelta

import pytest

from bemaster.hand import training_plan as plan
from bemaster.hand.commission import check_settings, parse_check

# Deliberately synthetic positions and register readings for the three-axis layout.
ROWS = (
    "1,1200,59,25,0,4095,36,200,80,32,1000,1000,50,1,160,250",
    "2,2400,60,26,0,4095,36,200,80,32,1000,1000,50,1,160,250",
    "5,3600,61,27,0,4095,36,200,80,32,1000,1000,50,1,160,250",
)
SNAPSHOT = "CHECK 0 " + " ".join(ROWS)


def test_read_only_snapshot():
    info = parse_check(SNAPSHOT)
    assert info["locked"] is False
    assert [a["id"] for a in info["axes"]] == ["R1", "R2", "R5"]
    assert [a["position"] for a in info["axes"]] == [1200, 2400, 3600]
    assert [a["volts"] for a in info["axes"]] == [5.9, 6.0, 6.1]
    assert [a["temperature"] for a in info["axes"]] == [25, 26, 27]
    assert all(a["minimumOutput"] == 32 and a["currentLimit"] == 1000 for a in info["axes"])
    assert all(a["protection"] for a in info["axes"])
    assert check_settings(info, None) == ""
    assert "锁定" in check_settings(parse_check(SNAPSHOT.replace("CHECK 0", "CHECK 1")), None)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "ERR busy",
        SNAPSHOT.replace("CHECK", "POSE"),
        SNAPSHOT.replace("CHECK 0", "CHECK 2"),
        "CHECK 0 " + " ".join(ROWS[:2]),
        "CHECK 0 " + " ".join(reversed(ROWS)),
        SNAPSHOT + " 6," + ROWS[2][2:],
        SNAPSHOT.replace(" 5,", " 6,"),
        SNAPSHOT.replace(" 2,", " 1,"),
        SNAPSHOT[:-4],
        SNAPSHOT + ",0",
        SNAPSHOT + "\n",
        SNAPSHOT.replace("1200", "4096"),
        SNAPSHOT.replace("1200", "１２００"),
        SNAPSHOT.replace("1200", "-1"),
        SNAPSHOT.replace("59", "5.9"),
        SNAPSHOT.replace(",36,", ",256,"),
        SNAPSHOT.replace("1000", "65536"),
    ],
)
def test_reject_malformed_or_unexpected_axes(raw):
    with pytest.raises(ValueError):
        parse_check(raw)


def synthetic(field, value):
    # Independent fixture. No value from the device snapshot is used to set a rig.
    rows = []
    for i in (1, 2, 5):
        row = [i, 1000, 60, 27, 0, 4095, 37, 40, 80, 20, 900, 150, 50, 1, 100, 200]
        if i == 5:
            row[field] = value
        rows.append(",".join(map(str, row)))
    return parse_check("CHECK 0 " + " ".join(rows))


@pytest.mark.parametrize(
    "field,value,reason",
    [
        (2, 49, "电压"),
        (3, 50, "温度"),
        (4, 1001, "硬件限位"),
        (6, 4, "保护"),
        (7, 0, "保护"),
        (8, 101, "保护"),
        (9, 81, "输出"),
        (10, 1001, "输出"),
        (11, 901, "输出"),
        (11, 0, "输出"),
        (12, 49, "速度"),
        (13, 0, "速度"),
        (13, 4, "速度"),
        (14, 0, "速度"),
        (14, 161, "速度"),
        (15, 255, "加速度"),
    ],
)
def test_common_hardware_checks_need_no_calibration(field, value, reason):
    fault = check_settings(synthetic(field, value), None)
    assert "R5" in fault and reason in fault


@pytest.fixture
def rig():
    motors = [
        plan.Motor(
            home=1000, low=950, high=1100, speed=100, acc=5, cap=60, tolerance=8, move_ms=300
        )
        if i in (1, 2, 5)
        else None
        for i in range(1, 7)
    ]
    return plan.Rig(
        scope="right",
        assembly="R17-TPF",
        verified=True,
        expires=datetime.now(UTC) + timedelta(minutes=1),
        revision="synthetic",
        fingering="synthetic",
        R=motors,
    )


@pytest.mark.parametrize(
    "field,value,reason",
    [
        (1, 1005, "起点"),
        (4, 951, "限位"),
        (5, 1099, "限位"),
        (9, 61, "输出"),
        (11, 59, "输出"),
        (13, 3, "速度"),
        (14, 1, "速度"),
        (15, 4, "加速度"),
    ],
)
def test_compare_independent_settings_without_changing_them(rig, field, value, reason):
    original = rig.model_dump()
    diagnostics = synthetic(field, value)
    assert check_settings(diagnostics, None) == ""
    fault = check_settings(diagnostics, rig)
    assert "R5" in fault and reason in fault
    assert rig.model_dump() == original


def test_start_tolerance_clamped_to_four_and_expiry_rechecked(rig):
    info = synthetic(1, 1004)
    assert check_settings(info, rig) == ""
    expired = rig.model_copy(update={"expires": datetime.now(UTC) - timedelta(seconds=1)})
    assert "过期" in check_settings(info, expired)
