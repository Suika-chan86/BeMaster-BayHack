from datetime import UTC, datetime, timedelta

import pytest

from bemaster.hand.actions import Calibration, Joint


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
