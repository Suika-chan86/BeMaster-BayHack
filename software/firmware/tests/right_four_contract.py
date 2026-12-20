"""BM4R2 commissioning and optional silent catalog replay on the native UART simulator."""

import argparse
import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from bemaster.hand import right_link as link
from bemaster.hand import training_plan as plan
from bemaster.hand import wifi
from bemaster.hand.catalog import compile_entry, masks

BRIDGE = Path(__file__).resolve().parents[1] / ".pio/candidate-build/native/bridge_four"


class Controller(wifi.Board):
    def __init__(self, proc):
        super().__init__("R")
        self.base = wifi.now() - 1000
        self.proc = proc
        self.sent = []
        self.samples = []

    async def call(self, cmd, **options):
        self.sent.append(cmd)
        print(round(wifi.now() - self.base), cmd, file=self.proc.stdin, flush=True)
        reply = self.proc.stdout.readline().strip()
        if cmd.startswith("ARM "):
            await asyncio.sleep(0.066)
        if reply == "ERR closed" and options.get("allow_closed"):
            return reply
        if not reply or reply.startswith("ERR "):
            raise AssertionError((cmd.split()[0], reply))
        if reply.startswith("STATE "):
            _, _, _, tick, *positions = reply.split()
            self.samples.append((int(tick), list(map(int, positions))))
        return reply


def open_bridge():
    return subprocess.Popen([str(BRIDGE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)


async def run():
    with open_bridge() as proc:
        b = Controller(proc)
        b.caps = await b.call("CAPS")
        axes = {
            i: link.JointTrial(980, 1020, 1000, 1012 if i != 6 else 988) for i in link.RIGHT_FOUR
        }
        trace = []
        final = await link.trial(b, axes, confirm="unworn-right-four-verified", trace=trace)
        moves = [cmd.split()[5:] for cmd in b.sent if cmd.startswith("AT ")]
        assert moves == [
            ["1012", "1012", "-1", "-1", "1012", "988"],
            ["1000", "1000", "-1", "-1", "1000", "1000"],
        ]
        assert all(a["position"] == 1000 for a in final)
        assert {r["count"] for r in trace} == {0, 1, 2}
        assert any(list(r["positions"].values()) == [1012, 1012, 1012, 988] for r in trace)
        assert sum(s.startswith("STOP ") for s in b.sent) == 1
        proc.stdin.close()
        assert proc.wait(timeout=2) == 0
        print("PASS native R1/2/5/6: one frame out, one back, release, limits restored")


def fake_rig():
    """All settings are synthetic and stay in memory."""
    poses = plan.empty_poses({"R": "simulated"})
    motors = [None] * 6
    for i in (1, 2, 5, 6):
        poses.R[i - 1] = plan.Endpoint(up=1000, down=988 if i == 6 else 1012)
        motors[i - 1] = plan.Motor(
            home=1000,
            low=980,
            high=1020,
            speed=150,
            acc=1,
            cap=32,
            tolerance=2,
            move_ms=210 if i == 6 else 150,
        )
    rig = plan.Rig(
        scope="right",
        layout="BM4R2",
        assembly="R17-TPF",
        verified=True,
        expires=datetime.now(UTC) + timedelta(minutes=2),
        revision=poses.revision("right", "BM4R2"),
        fingering=plan.FINGERING.fingeringVersion,
        R=motors,
    )
    return rig, poses


async def drive_contract():
    """Run the actual host scheduler against an isolated C++ in-memory servo bus."""
    rig, poses = fake_rig()
    notes = [
        {"mask": mask, "startMs": 400 * j, "durationMs": 400, "rest": False, "bar": 1}
        for j, mask in enumerate(("000000", "001101", "000000"))
    ]
    frames = []

    async def emit(message):
        if message["op"] == "frame":
            frames.append(message)

    with open_bridge() as proc:
        board = Controller(proc)
        board.caps = await board.call("CAPS")
        assert board.caps == "BM4R2 50"
        await wifi.drive({"R": board}, notes, 1200, rig, poses, emit)
        ops = [cmd.split()[0] for cmd in board.sent]
        assert ops[:4] == ["CAPS", "CHECK", "SENSE", "NEW"]
        assert [int(cmd.split()[2]) for cmd in board.sent if cmd.startswith("AXIS ")] == [
            1,
            2,
            5,
            6,
        ]
        assert [list(map(int, cmd.split()[3:])) for cmd in board.sent if cmd.startswith("AT ")] == [
            [400, 610, -1, -1, -1, -1, -1, 988],
            [460, 610, 1012, 1012, -1, -1, 1012, -1],
            [800, 1010, -1, -1, -1, -1, -1, 1000],
            [860, 1010, 1000, 1000, -1, -1, 1000, -1],
        ]
        assert any(
            400 <= f["elapsedMs"] < 590
            and f["positions"]["R"] == [1012, 1012, 1000, 1000, 1012, 988]
            for f in frames
        )
        assert frames[-1]["elapsedMs"] >= 1200 and frames[-1]["count"] == 4
        assert frames[-1]["positions"] == {"R": [1000] * 6}
        assert ops[-3:] == ["STOP", "SENSE", "STATE"]
        proc.stdin.close()
        assert proc.wait(timeout=2) == 0
        print("PASS native BM4R2 drive: independent starts, common deadlines, stop and release")


async def star_contract():
    """Check segmented motion and measured arrivals in a silent full-length replay."""
    entry = next(row for row in plan.catalog() if row["id"] == "star")
    selection = plan.Selection(
        scope="right", song="star", bpm=80, start=0, end=4 * len(entry["bars"])
    )
    notes = plan.notes_for(selection)
    beat_ms = 60000 / selection.bpm
    duration = sum(n["durationMs"] for n in notes)
    assert duration == 36000 and len(notes) == 42
    # The independent catalog compiler expands held notes to individual beats.
    beats = masks(compile_entry(entry))
    assert len(beats) == selection.end and all(mask[5] == "1" for mask in beats)
    rig, poses = fake_rig()
    lead, jobs = plan.drive_plan(notes, poses, rig, segmented=True)
    assert lead == max(2 * m.move_ms + 200 for m in rig.R if m is not None)
    frames = []

    def expected(mask):
        result = [1000] * 6
        for i, col in ((1, 2), (2, 3), (5, 5), (6, 5)):
            endpoint = poses.R[i - 1]
            result[i - 1] = endpoint.down if mask[col] == "1" else endpoint.up
        return result

    async def emit(message):
        if message["op"] == "frame":
            frames.append(message)

    targets = [expected(mask) for mask in beats]
    for note in notes:
        assert beats[int(note["startMs"] / beat_ms)] == note["mask"]
    # Build the expected two stages independently for every changed joint.
    # Each half traverses its own axis's motion budget, with a 200 ms dwell.
    segments = {}
    for i in (1, 2, 5, 6):
        motor = rig.R[i - 1]
        move = motor.move_ms
        previous = motor.home
        segments[i] = []
        for j, pose in enumerate(targets):
            goal = pose[i - 1]
            if goal != previous:
                due = lead + round(j * beat_ms)
                mid = (previous + goal) // 2
                segments[i].append((due - 2 * move - 200, due - move - 200, mid))
                segments[i].append((due - move, due, goal))
                previous = goal
    total = sum(len(items) for items in segments.values())
    assert all(len(segments[i]) == 2 and segments[i][-1][1] == lead for i in (5, 6))

    with open_bridge() as proc:
        board = Controller(proc)
        board.caps = await board.call("CAPS")
        assert board.caps == "BM4R2 50"
        await wifi.drive({"R": board}, notes, duration, rig, poses, emit, segmented=True)
        ops = [cmd.split()[0] for cmd in board.sent]
        assert ops[:4] == ["CAPS", "CHECK", "SENSE", "NEW"]
        assert ops[-3:] == ["STOP", "SENSE", "STATE"] and ops.count("STOP") == 1
        batches = [tuple(map(int, cmd.split()[3:])) for cmd in board.sent if cmd.startswith("AT ")]
        assert batches == list(map(tuple, jobs["R"]))
        assert frames[-1]["count"] == len(batches)
        assert frames[-1]["elapsedMs"] >= duration
        proof = frames[-1]["feedback"]
        assert proof["confirmed"] == proof["total"] == total > 0
        assert proof["maxError"] == 0
        assert all(batch[4:6] == (-1, -1) for batch in batches)
        epoch = int(next(cmd for cmd in board.sent if cmd.startswith("ARM ")).split()[3])
        # Use the controller's scan time, independent of browser frame delivery.
        readings = [(tick - epoch, pose) for tick, pose in board.samples]
        assert all(pose[2:4] == [1000, 1000] for _, pose in readings)
        for i, expected_writes in segments.items():
            writes = [(b[0], b[1], b[i + 1]) for b in batches if b[i + 1] != -1]
            assert writes == expected_writes
            for j, (_, due, goal) in enumerate(writes):
                until = writes[j + 1][0] if j + 1 < len(writes) else lead + duration
                reached = [pose[i - 1] for tick, pose in readings if due <= tick < until]
                assert reached and all(value == goal for value in reached)
        playing = [(tick, pose) for tick, pose in readings if tick >= lead]
        assert playing[0][1] == targets[0]
        assert all(pose[4:] == targets[0][4:] for _, pose in playing)
        for i, target in enumerate(targets):
            start = lead + i * beat_ms
            # Check until the first permitted preparation for the next beat.
            until = min([start + beat_ms, *(batch[0] for batch in batches if batch[0] > start)])
            checks = [(tick, pose) for tick, pose in playing if start <= tick < until]
            assert checks and checks[0][0] <= start + 150
            assert all(pose == target for _, pose in checks)
        assert frames[-1]["positions"]["R"] == targets[-1]
        released = await link.snapshot(board)
        assert all(axis["currentLimit"] == 1000 for axis in released)
        proc.stdin.close()
        assert proc.wait(timeout=2) == 0
        print(f"PASS native BM4R2 star, 80 BPM, 36 s, {total} axis segments confirmed, release")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--star", action="store_true", help="Also run a silent 36-second replay")
    args = parser.parse_args()
    asyncio.run(run())
    asyncio.run(drive_contract())
    if args.star:
        asyncio.run(star_contract())
