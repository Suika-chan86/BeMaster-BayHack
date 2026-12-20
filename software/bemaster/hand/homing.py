"""An explicit, single-use bench operation for six mechanically detached shafts."""

import secrets
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal

from bemaster.score.models import Data, Label

from .actions import Calibration
from .bus import DETACHED_HOME, IDS, Bus
from .draft import Draft
from .session import Stopped, Supervised

MAX_STEP = 64
TOLERANCE = 4
TICKET_SECONDS = 60


class HomeRequest(Data):
    op: Literal["home600"]
    confirm: Literal["all-six-detached-unloaded"]
    ticket: Label


@dataclass(frozen=True)
class Inspection:
    profile: Calibration | Draft
    positions: dict[int, int]
    ticket: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    expires: float = field(default_factory=lambda: time.monotonic() + TICKET_SECONDS)

    def validate(self, request: HomeRequest, current: Calibration | Draft):
        if (
            self.ticket != request.ticket
            or self.profile != current
            or time.monotonic() >= self.expires
        ):
            raise ValueError("设备检查已过期或配置已变，请重新读取设备")


class Homing(Supervised):
    def __init__(self, inspection: Inspection):
        super().__init__()
        self.inspection = inspection
        self.arrived: list[int] | None = None

    def run(self, report: Callable[[dict], None]):
        profile = self.inspection.profile
        try:
            with closing(Bus(profile.port, profile.serial_number)) as bus:
                self.guard()
                starts = bus.inspect()
                self.guard()
                for i in IDS:
                    if abs(starts[i] - self.inspection.positions[i]) > TOLERANCE:
                        raise ValueError(f"M{i} 位置已变，请重新读取设备")
                if all(x == DETACHED_HOME for x in starts.values()):
                    self.arrived = [starts[i] for i in IDS]
                    return
                # Wait for a live response from the page before even presetting torque.
                self.ready = True
                report({"op": "ready", "preroll": self.preroll})
                timeout = time.monotonic() + 2
                while self.origin is None:
                    self.guard()
                    if time.monotonic() >= timeout:
                        raise ValueError("回位握手超时")
                    self.cancel.wait(0.01)
                self.guard()
                bus.prepare_detached(starts, self.guard)
                self._travel(bus, starts, report)
                bus.release()
                self.cancel.wait(0.12)
                self.guard()
                readings = bus.released_positions()
                for i in IDS:
                    if abs(readings[i] - DETACHED_HOME) > TOLERANCE:
                        raise ValueError(f"M{i} 卸力后为 {readings[i]} 步，超出 600±4，请检查")
                self.arrived = [readings[i] for i in IDS]
        except Stopped:
            # closing() has already requested release and checked the output switches.
            return

    def _travel(self, bus: Bus, starts: dict[int, int], report: Callable[[dict], None]):
        goals = starts.copy()
        last_report = float("-inf")
        deadline = time.monotonic() + 120
        while any(g != DETACHED_HOME for g in goals.values()):
            self.guard()
            if time.monotonic() >= deadline:
                raise ValueError("回位超时")
            # Absolute single-turn commands: never take a shortcut across the encoder seam.
            goals = {
                i: g + max(-MAX_STEP, min(MAX_STEP, DETACHED_HOME - g)) for i, g in goals.items()
            }
            bus.move(goals, slow=True)
            until = min(deadline, time.monotonic() + 3)
            stable = 0
            while stable < 3:
                self.guard()
                positions = bus.feedback()
                self.guard()
                now = time.monotonic()
                if now >= until:
                    raise ValueError("回位未按时停稳，请检查轴是否受阻")
                reached = all(
                    i in bus.settled and abs(positions[i] - goals[i]) <= TOLERANCE for i in IDS
                )
                stable = stable + 1 if reached else 0
                if now - last_report >= 0.10 or stable == 3:
                    report({"op": "feedback", "positions": [positions[i] for i in IDS]})
                    last_report = now
                if stable < 3:
                    self.cancel.wait(0.02)
