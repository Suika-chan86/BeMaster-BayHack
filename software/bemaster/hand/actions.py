"""R17 right-hand primitives. Encoder positions come only from calibration."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from bemaster.score.models import Data, Holes, Label

Step = Annotated[int, Field(ge=0, le=4095)]
Percent = Annotated[int, Field(ge=1, le=90)]
Finger = Literal["RI", "RM", "RR", "RP", "RT"]
CHANNELS = {"RI": (1,), "RM": (2,), "RR": (3,), "RP": (4,), "RT": (5, 6)}
PLAYING = ("RI", "RM", "RT")


def max_span(i: int) -> int:
    # R17 ServoLab travel ceilings in steps (45°, 18°, 15°).
    return {5: 204, 6: 170}.get(i, 512)


class Joint(Data):
    id: int = Field(ge=1, le=6)
    low: Step
    high: Step
    down: Step
    up: Step
    home: Step
    cw: int = Field(ge=-1, le=1)
    torque_pct: Percent
    speed_pct: Percent
    acc_pct: Percent
    move_ms: int = Field(ge=50, le=3000)
    tolerance: int = Field(ge=1, le=16)

    @model_validator(mode="after")
    def travel(self) -> Self:
        if self.home not in (self.down, self.up) or not self.cw:
            raise ValueError(f"M{self.id} 须标明顺时针符号和起点对应的端点")
        if self.id in (3, 4) and self.home != self.down:
            raise ValueError(f"M{self.id} 初始位须为托持位")
        span = abs(self.up - self.down)
        if not 2 * self.tolerance < span <= max_span(self.id):
            raise ValueError(f"M{self.id} 行程超出范围或端点容差重叠")
        if not self.low <= min(self.down, self.up) < max(self.down, self.up) <= self.high:
            raise ValueError(f"M{self.id} 端点超出软限位")
        if self.id <= 4 and (self.down + self.up - 2 * self.home) * self.cw <= 0:
            raise ValueError(f"M{self.id} 从初始位出发须顺时针")
        return self


class Calibration(Data):
    assembly: Literal["R17-right-TPF"]
    fingering: Label
    instrument: Label
    version: Label
    port: Label
    serial_number: Label
    expires: datetime
    bench_verified: bool
    joints: list[Joint]

    @model_validator(mode="after")
    def validate_hand(self) -> Self:
        if not self.bench_verified or not self.expires.tzinfo or self.expires <= datetime.now(UTC):
            raise ValueError("台架标定未确认或已过期")
        if [j.id for j in self.joints] != list(range(1, 7)):
            raise ValueError("右手须依次标定 ID 1–6")
        a, b = self.joints[4:]
        if (a.home == a.up) != (b.home == b.up) or a.move_ms != b.move_ms:
            raise ValueError("拇指两轴须使用相同的初始姿态和联动时长")
        if (a.up - a.down) * a.cw * (b.up - b.down) * b.cw >= 0:
            raise ValueError("请核对 R17 拇指双轴反向联动")
        return self


def lift(hand: Calibration, finger: Finger) -> dict[int, int]:
    return {i: hand.joints[i - 1].up for i in CHANNELS[finger]}


def lower(hand: Calibration, finger: Finger) -> dict[int, int]:
    return {i: hand.joints[i - 1].down for i in CHANNELS[finger]}


def changes(target: Holes, previous: Holes | None = None) -> dict[int, str]:
    """Physical channel endpoint names, shared by exports and live control."""
    goals = {} if previous else {3: "down", 4: "down"}
    for finger in PLAYING:
        bit = getattr(target, finger)
        if previous is None or bit != getattr(previous, finger):
            goals.update(dict.fromkeys(CHANNELS[finger], "down" if bit else "up"))
    return dict(sorted(goals.items()))


def apply_holes(hand: Calibration, target: Holes, previous: Holes | None = None) -> dict[int, int]:
    """A first frame includes support. A re-attack or left-only change sends nothing."""
    return {i: getattr(hand.joints[i - 1], name) for i, name in changes(target, previous).items()}
