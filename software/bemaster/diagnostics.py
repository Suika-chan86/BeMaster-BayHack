"""Local environment check. This module never opens a physical port."""

from typing import Literal

import serial
from pydantic import BaseModel, ConfigDict, Field


class Holes(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    LI: Literal[0, 1] = 1
    LM: Literal[0, 1] = 1
    LT: Literal[0, 1] = 1
    RI: Literal[0, 1] = 1
    RM: Literal[0, 1] = 1
    RT: Literal[0, 1] = 1


class DemoFrame(BaseModel):
    """Diagnostic WebSocket payload, separate from the device wire protocol."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: Literal["simulation"] = "simulation"
    targetMs: int = Field(ge=0)
    holes: Holes


FRAMES = (
    DemoFrame(targetMs=0, holes=Holes()),
    DemoFrame(targetMs=1000, holes=Holes(RI=0)),
)


def check_loopback(frame: DemoFrame) -> DemoFrame:
    payload = frame.model_dump_json().encode("utf-8") + b"\n"
    with serial.serial_for_url("loop://", timeout=1, write_timeout=1) as port:
        port.write(payload)
        received = port.read_until(b"\n", size=len(payload))
    if received != payload:
        raise OSError("pySerial loopback mismatch")
    return DemoFrame.model_validate_json(received)
