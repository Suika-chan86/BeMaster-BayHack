"""An exclusive serial worker. The event loop only handles the browser connection."""

import time
from collections.abc import Callable
from contextlib import closing
from threading import Event

from .actions import Calibration
from .bus import Axis, Bus
from .timeline import Cycle, Playback, round_trip, schedule


class Stopped(Exception):
    """A manual stop still has to finish release verification."""


class Supervised:
    """A stop, missed heartbeat or clock failure cancels further serial commands."""

    def __init__(self):
        self.cancel = Event()
        self.ready = False
        self.origin: float | None = None
        self.last = time.monotonic()

    def guard(self):
        if self.cancel.is_set():
            raise Stopped
        if time.monotonic() - self.last > 0.50:
            raise ValueError("页面心跳超时")

    def pulse(self, elapsed: float | None):
        """Elapsed seconds use the page clock, relative to the agreed start."""
        self.guard()
        now = time.monotonic()
        if elapsed is None:
            if self.origin is not None:
                raise ValueError("缺少同步时钟")
        elif self.origin is None:
            if not self.ready or not -17 <= elapsed <= -self.preroll + 0.1:
                raise ValueError("预备时间不足")
            self.origin = now - elapsed
        elif abs(now - self.origin - elapsed) > 0.12:
            raise ValueError("页面与设备时钟偏差过大")
        self.last = now

    @property
    def preroll(self):
        return 0.25


class Session(Supervised):
    def __init__(self, hand: Calibration, playback: Playback | Cycle):
        super().__init__()
        self.hand = hand
        if isinstance(playback, Cycle):
            self.jobs, self.duration = round_trip(hand, playback)
        else:
            self.jobs = schedule(hand, playback)
            self.duration = (len(playback.shapes) - playback.start) * playback.period

    @property
    def preroll(self):
        return max(j.move_ms for j in self.hand.joints) / 1000 + 0.25

    def run(self, report: Callable[[dict], None]):
        axes = [Axis(**j.model_dump(include=set(Axis.__annotations__))) for j in self.hand.joints]
        try:
            with closing(Bus(self.hand.port, self.hand.serial_number)) as bus:
                bus.prepare(axes, self.guard)
                self.guard()
                self.ready = True
                report({"op": "ready", "preroll": self.preroll})
                timeout = time.monotonic() + 2
                while self.origin is None:
                    self.guard()
                    if time.monotonic() >= timeout:
                        raise ValueError("同步启动超时")
                    bus.feedback()
                    self.cancel.wait(0.01)
                self.play(bus, report)
        except Stopped:
            return

    def play(self, bus: Bus, report: Callable[[dict], None]):
        assert self.origin is not None
        origin = self.origin

        def elapsed():
            return time.monotonic() - origin

        expected = {j.id: (j.home, -self.preroll, True) for j in self.hand.joints}
        skew_samples = 0
        pending = next(self.jobs, None)
        last_report = float("-inf")
        seq = 0
        while True:
            self.guard()
            now = elapsed()
            if pending is None and now >= self.duration:
                if any(not arrived for _, _, arrived in expected.values()):
                    raise ValueError("末帧尚未确认到位")
                return
            if pending is not None and now >= pending[0]:
                at, due, batch = pending
                if now - at > 0.075 or now >= due:
                    raise ValueError(f"第 {batch.beat + 1} 拍调度过期，已取消后续动作")
                if any(i in expected and not expected[i][2] for i in batch.targets):
                    raise ValueError("上一动作尚未到位，停止换指")
                bus.move(batch.targets)
                expected.update({i: (pos, due, False) for i, pos in batch.targets.items()})
                seq += 1
                pending = next(self.jobs, None)
                continue

            positions = bus.feedback()
            self.guard()
            now = elapsed()
            for i, (goal, due, confirmed) in expected.items():
                near = (
                    i in bus.settled
                    and abs(positions[i] - goal) <= self.hand.joints[i - 1].tolerance
                )
                if not near and (confirmed or now > due + 0.075):
                    raise ValueError(f"M{i} 位置偏离或到位超时")
                if near and now >= due:
                    expected[i] = goal, due, True
            # Consecutive samples distinguish a persistent mismatch from serial read skew.
            upper, lower = self.hand.joints[4:]
            progress5 = (positions[5] - upper.down) / (upper.up - upper.down)
            progress6 = (positions[6] - lower.down) / (lower.up - lower.down)
            allowance = upper.tolerance / abs(upper.up - upper.down) + lower.tolerance / abs(
                lower.up - lower.down
            )
            skew_samples = (
                skew_samples + 1 if abs(progress5 - progress6) > max(0.30, allowance) else 0
            )
            if skew_samples >= 2:
                raise ValueError("M5、M6 拇指联动偏差过大")
            if now - last_report >= 0.08:
                report(
                    {
                        "op": "feedback",
                        "seq": seq,
                        "elapsed": now,
                        "positions": [positions[i] for i in range(1, 7)],
                    }
                )
                last_report = now
            self.cancel.wait(min(0.012, max(0, pending[0] - now)) if pending else 0.012)
