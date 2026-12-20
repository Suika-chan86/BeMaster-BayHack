"""Versioned JSON models shared by the compiler, CLI and future practice service."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

PPQ = 480
PITCHES = {
    "C": 60,
    "C#": 61,
    "Db": 61,
    "D": 62,
    "D#": 63,
    "Eb": 63,
    "E": 64,
    "F": 65,
    "F#": 66,
    "Gb": 66,
    "G": 67,
    "G#": 68,
    "Ab": 68,
    "A": 69,
    "A#": 70,
    "Bb": 70,
    "B": 71,
}
Key = Literal[
    "C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B"
]
Meter = Literal["2/4", "3/4", "4/4", "6/8"]
Finger = Literal["LI", "LM", "LT", "RI", "RM", "RT"]
Bit = Annotated[int, Field(ge=0, le=1)]
Travel = Annotated[int, Field(gt=0, le=10000)]
Label = Annotated[str, Field(min_length=1, max_length=120, pattern=r"\S")]


class Data(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


class Holes(Data):
    LI: Bit
    LM: Bit
    LT: Bit
    RI: Bit
    RM: Bit
    RT: Bit


class TravelTimes(Data):
    LI: Travel
    LM: Travel
    LT: Travel
    RI: Travel
    RM: Travel
    RT: Travel


class Profile(Data):
    instrument: Literal["ocarina6"]
    fingeringVersion: Label
    calibrationVersion: Label
    initialHoles: Holes
    moveMs: TravelTimes
    pitches: dict[Annotated[str, Field(pattern=r"^(0|[1-9][0-9]?|1[01][0-9]|12[0-7])$")], Holes] = (
        Field(min_length=1)
    )


class Event(Data):
    id: Label
    startTick: int = Field(ge=0)
    durationTick: int = Field(gt=0)
    degree: int = Field(ge=0, le=7, description="0 表示休止，1–7 为大调相对音级")
    accidental: int = Field(default=0, ge=-1, le=1)
    octave: int = Field(default=0, ge=-4, le=4)
    tieToNext: bool = False


class Header(Data):
    schema_id: Literal["bemaster.score.v1"] = Field(alias="schema")
    scoreId: Label
    title: Label
    source: str = ""
    initials: str = ""
    category: Label = "其他"
    focus: str = ""
    level: int = Field(default=1, ge=1, le=3)
    words: list[str] | None = None
    key: Key
    meter: Meter
    bpm: int = Field(ge=1, le=400)
    ppq: Literal[480] = PPQ

    @property
    def bar_ticks(self) -> int:
        top, bottom = self.meter.split("/")
        return int(top) * PPQ * 4 // int(bottom)


class Score(Header):
    events: list[Event] = Field(min_length=1, max_length=20000)


class Options(Data):
    speed: float = Field(default=1.0, ge=0.05, le=4.0)
    fromBar: int = Field(default=1, ge=1)
    toBar: int | None = Field(default=None, ge=1)


class Action(Data):
    finger: Finger
    command: Literal["lift", "lower"]
    startMs: int


class Frame(Event):
    sourceIndex: int
    bar: int
    midi: int | None
    attack: bool
    targetMs: int
    durationMs: int
    holes: Holes
    actions: list[Action]


class Plan(Data):
    schema_id: Literal["bemaster.plan.v1"] = Field(alias="schema")
    mode: Literal["simulation"] = "simulation"
    scoreId: Label
    title: Label
    instrument: Literal["ocarina6"]
    fingeringVersion: Label
    calibrationVersion: Label
    ppq: Literal[480] = PPQ
    key: Key
    meter: Meter
    bpm: int
    speed: float
    fromBar: int
    toBar: int
    preRollMs: int
    durationMs: int
    events: list[Frame]
    diagnostics: list[str]


class ScoreError(ValueError):
    """A repairable error including the original measure and event when available."""

    def __init__(
        self, code: str, message: str, bar: int | None = None, event: str | None = None, **details
    ):
        self.info = {"code": code, "message": message, "bar": bar, "event": event, **details}
        super().__init__(message)
