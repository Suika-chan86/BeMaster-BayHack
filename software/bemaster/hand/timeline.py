"""Convert the practice player's complete per-beat hole targets to grouped writes."""

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from bemaster.score.models import Data, Holes, Label

from .actions import CHANNELS, Calibration, Finger, apply_holes, lift, lower

ORDER = ("LM", "LI", "RI", "RM", "LT", "RT")


class Playback(Data):
    op: Literal["prepare"]
    confirm: Literal["unworn-TPF"]
    song: Label
    calibration: Label
    fingering: Label
    bpm: float = Field(ge=20, le=400)
    shapes: list[Annotated[str, Field(pattern="^[01]{6}$")]] = Field(min_length=1, max_length=4096)
    start: int = Field(ge=0)
    repeat: int | None = Field(ge=0)

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.start >= len(self.shapes) or (self.repeat is not None and self.repeat > self.start):
            raise ValueError("播放范围无效")
        return self

    @property
    def period(self) -> float:
        return 60 / self.bpm


@dataclass(frozen=True)
class Batch:
    beat: int
    lead_ms: int
    targets: dict[int, int]


def batches(hand: Calibration, playback: Playback, start: int) -> list[Batch]:
    """Build one pass, fully establishing the first pose even on a loop restart."""
    if hand.version != playback.calibration or hand.fingering != playback.fingering:
        raise ValueError("标定版本或指法表不符，请重新检查")
    result = []
    previous = None
    for beat in range(start, len(playback.shapes)):
        bits = playback.shapes[beat]
        holes = Holes(**dict(zip(ORDER, map(int, bits), strict=True)))
        groups = {}
        for i, pos in apply_holes(hand, holes, previous).items():
            lead = hand.joints[i - 1].move_ms
            if lead + 80 > playback.period * 1000:
                raise ValueError(
                    f"第 {beat // 4 + 1} 小节 M{i} 换指时间不足，含反馈余量请降至 "
                    f"{60000 // (lead + 80)} BPM 或以下"
                )
            groups.setdefault(lead, {})[i] = pos
        result.extend(Batch(beat, ms, groups[ms]) for ms in sorted(groups, reverse=True))
        previous = holes
    return result


def schedule(hand: Calibration, playback: Playback) -> Iterator[tuple[float, float, Batch]]:
    """Absolute time offsets keep long loops free of cumulative rounding error."""
    first = batches(hand, playback, playback.start)
    repeat = playback.repeat
    loop = batches(hand, playback, repeat) if repeat is not None else []
    size = len(playback.shapes) - (repeat or 0)

    def iterate():
        for cycle in count():
            for batch in loop if cycle else first:
                due = (batch.beat - playback.start + cycle * size) * playback.period
                yield due - batch.lead_ms / 1000, due, batch
            if repeat is None:
                return

    return iterate()


class Cycle(Data):
    op: Literal["cycle"]
    confirm: Literal["unworn-TPF-fixture"]
    calibration: Label
    finger: Finger


def round_trip(
    hand: Calibration, task: Cycle
) -> tuple[Iterator[tuple[float, float, Batch]], float]:
    if task.calibration != hand.version:
        raise ValueError("台架标定已变，请重新检查")
    joint = hand.joints[CHANNELS[task.finger][0] - 1]
    out, home = (lift, lower) if joint.home == joint.down else (lower, lift)
    travel = joint.move_ms / 1000
    pause = 0.35
    back = travel + pause
    jobs = [
        (-travel, 0.0, Batch(0, joint.move_ms, out(hand, task.finger))),
        (pause, back, Batch(1, joint.move_ms, home(hand, task.finger))),
    ]
    return iter(jobs), back + pause
