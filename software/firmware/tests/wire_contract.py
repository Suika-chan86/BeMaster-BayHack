"""Run the real host capture and drive clients against two C++ RAM buses.

Run from the software directory as documented in firmware/README.md.
No network or hardware access. Inputs are two-state masks, without audio.
"""

import asyncio
import subprocess
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from math import ceil
from pathlib import Path
from unittest.mock import patch

from bemaster.hand import training_plan as plan
from bemaster.hand import wifi
from bemaster.hand.catalog import catalog, compile_entry, masks
from bemaster.hand.channels import playing
from bemaster.hand.evaluation import evaluate

NATIVE = Path(__file__).resolve().parents[1] / ".pio/candidate-build/native"
BINARY = {"L": NATIVE / "bridge", "R": NATIVE / "bridge_right"}


class MemoryBoard(wifi.Board):
    def __init__(self, side, stack):
        super().__init__(side)
        self.caps = "BM5R2 50" if side == "R" else "BM4L2 50"
        self.base = wifi.now() - (5000 if side == "L" else 17000)
        self.child = stack.enter_context(
            subprocess.Popen(
                [str(BINARY[side])], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
            )
        )

    async def call(self, command, **kwargs):
        if command.startswith("AXIS "):
            assert int(command.split()[2]) in playing(self.side)
        if command.startswith("AT "):
            assert command.split()[7:9] == ["-1", "-1"]
            if self.side == "R":
                assert command.split()[10] == "-1"
        tick = round(wifi.now() - self.base)
        response = self.exchange(tick, command)
        if response == "ERR closed" and kwargs.get("allow_closed"):
            return response
        if not response or response.startswith("ERR "):
            raise AssertionError((self.side, command, response))
        if self.side == "R":
            if response.startswith(("POSE ", "STATE ")):
                assert response.split()[-1] == "-1"
            if response.startswith("DATA "):
                assert all(row.endswith(",-1") for row in response.split()[3:])
        return response

    def exchange(self, tick, command):
        print(tick, command, file=self.child.stdin, flush=True)
        return self.child.stdout.readline().strip()


class Clock:
    """Advance the native controller millisecond by millisecond without wall-clock sleeps."""

    ms = 0

    def now(self):
        return self.ms

    def __getattr__(self, name):
        return getattr(asyncio, name)

    async def sleep(self, seconds):
        self.ms += round(seconds * 1000)
        await asyncio.sleep(0)


class PassiveRight(MemoryBoard):
    def __init__(self, stack, inputs):
        super().__init__("R", stack)
        self.inputs = iter(inputs)
        self.pending = next(self.inputs, None)

    async def call(self, command, **kwargs):
        if command.startswith("CAPTURE "):
            self.start = round(wifi.now() - self.base)
        if command.startswith("FETCH "):
            until = round(wifi.now() - self.base)
            while self.pending and self.start + self.pending[0] <= until:
                ms, pose = self.pending
                assert self.exchange(self.start + ms, "INPUT " + " ".join(map(str, pose))) == "SET"
                self.pending = next(self.inputs, None)
        return await super().call(command, **kwargs)


def fixtures(scope):
    poses = plan.empty_poses({s: "sim_" + s for s in plan.sides(scope)})
    for side in plan.sides(scope):
        for i in playing(side):
            joint = getattr(poses, side)[i - 1]
            joint.up, joint.down = 1000, (980 if i == 6 else 1020)
    axes = [
        plan.Motor(
            home=1000, low=950, high=1100, speed=300, acc=5, cap=100, tolerance=3, move_ms=150
        )
        if i in (1, 2, 5, 6)
        else None
        for i in range(1, 7)
    ]
    rig = plan.Rig(
        scope=scope,
        assembly="R17-TPF",
        verified=True,
        expires=datetime.now(UTC) + timedelta(minutes=2),
        revision=poses.revision(scope),
        fingering=plan.FINGERING.fingeringVersion,
        L=axes if scope == "both" else None,
        R=[*axes[:5], None],
    )
    notes = [
        {"mask": mask, "startMs": 300 * i, "durationMs": 300, "rest": False, "bar": 1}
        for i, mask in enumerate(("111111", "111111", "000000"))
    ]
    return poses, rig, notes


async def main(scope):
    frames = []

    async def emit(msg):
        if msg["op"] == "frame":
            frames.append(msg)

    with ExitStack() as stack:
        boards = {s: MemoryBoard(s, stack) for s in plan.sides(scope)}
        for board in boards.values():
            assert await board.call("CAPS") == board.caps
        samples, stats = await wifi.record(boards, 500, 100, emit)
        for side in boards:
            rows = [s for s in samples if s["side"] == side]
            assert len(rows) >= 29 and stats[side]["dropped"] == 0
            idle = [1000] * 5 + [None if side == "R" else 1000]
            assert all(r["values"] == idle for r in rows)
            assert all(b["boardMs"] - a["boardMs"] == 20 for a, b in pairwise(rows))
        print("PASS: capture 50 Hz, no writes, no gaps, independent board clocks")
        frames.clear()
        poses, rig, notes = fixtures(scope)
        await wifi.drive(boards, notes, 900, rig, poses, emit)
        assert frames[-1]["count"] == 2 * len(boards)
        assert set(frames[-1]["positions"]) == set(boards)
        for side in boards:
            pressed = [1020, 1020, 1000, 1000, 1020, None if side == "R" else 980]
            assert any(f["positions"][side] == pressed for f in frames)
            assert frames[-1]["positions"][side] == [1000] * 5 + [None if side == "R" else 1000]
        print(f"PASS: {scope} timed playback, held pose, thumb mapping and release")
        for b in boards.values():
            b.child.stdin.close()
            assert b.child.wait(timeout=2) == 0


async def library():
    # The independent score compiler supplies the expected pose on every beat.
    # The production note planner independently builds queues and scoring windows.
    entries = catalog()
    changes = batches = sample_count = 0
    frames = []

    async def emit(msg):
        if msg["op"] == "frame":
            frames.append(msg)

    for entry in entries:
        poses, rig, _ = fixtures("right")
        bpm = entry["tempo"]
        targets = [
            tuple(1020 if mask[i] == "1" else 1000 for i in (2, 3, 5))
            for mask in masks(compile_entry(entry))
        ]
        beat = 60000 / bpm
        duration = beat * len(targets)
        notes = plan.notes_for(
            plan.Selection(scope="right", song=entry["id"], bpm=bpm, start=0, end=len(targets))
        )
        frames.clear()
        preroll = 1200
        inputs = [
            (preroll + ceil(i * beat) - 1, pose)
            for i, pose in enumerate(targets)
            if not i or pose != targets[i - 1]
        ]
        clock = Clock()
        with (
            ExitStack() as stack,
            patch.object(wifi, "asyncio", clock),
            patch.object(wifi, "now", clock.now),
        ):
            sensor = PassiveRight(stack, inputs)
            rows, stats = await wifi.record({"R": sensor}, duration, preroll, emit)
            assert sensor.pending is None
            assert stats["R"]["dropped"] == 0 and stats["R"]["measuredHz"] == 50
            report = evaluate(notes, rows, poses.endpoints("right"), bpm, "right")
            count = sum(a != b for x, y in pairwise(targets) for a, b in zip(x, y, strict=True))
            assert len(report["actual"]) == len(report["expected"]) == count
            assert report["missed"] == report["extra"] == 0 and report["score"] is not None
            sample_count += len(rows)
            changes += count
            frames.clear()
            board = MemoryBoard("R", stack)
            assert await board.call("CAPS") == board.caps
            await wifi.drive({"R": board}, notes, duration, rig, poses, emit)
            for i, expected in enumerate(targets):
                frame = next(f for f in frames if f["elapsedMs"] >= i * beat)
                actual = frame["positions"]["R"]
                assert (actual[0], actual[1], actual[4]) == expected, (entry["id"], i)
                assert actual[2:4] == [1000, 1000] and actual[5] is None
            assert frames[-1]["elapsedMs"] >= duration
            batches += frames[-1]["count"]
            for device in (sensor, board):
                device.child.stdin.close()
                assert device.child.wait(timeout=2) == 0
    print(
        f"PASS: {len(entries)} right-only full scores, {sample_count} simulated samples, "
        f"{changes} matched changes, {batches} command groups, all beats and releases verified"
    )


if __name__ == "__main__":
    asyncio.run(main("both"))
    asyncio.run(main("right"))
    asyncio.run(library())
