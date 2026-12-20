"""No real board, pairing files, or network calls."""

import asyncio

import pytest

from bemaster.hand import right_link as link
from bemaster.hand import wifi

AXES = {i: link.JointTrial(980, 1020, 1000, 1012) for i in (1, 2, 5, 6)}


class Device(wifi.Board):
    def __init__(self):
        super().__init__("R")
        self.caps = wifi.RIGHT_FOUR_CAPS
        self.sent = []
        self.sixth = 1000

    async def sync(self):
        return

    async def call(self, cmd, **kwargs):
        self.sent.append(cmd)
        op, *args = cmd.split()
        if op == "CHECK":
            return "CHECK 0 " + " ".join(
                f"{i},{self.sixth if i == 6 else 1000},60,29,0,4095,36,200,80,32,1000,1000,50,1,160,250"
                for i in (1, 2, 5, 6)
            )
        if op == "SENSE":
            return "POSE 0 1000 1000 1234 2345 1000 1000"
        if op in ("NEW", "AXIS", "AT"):
            return "OK"
        if op == "ARM":
            return f"ARMED {args[0]}"
        if op == "GO":
            return f"RUNNING {args[0]}"
        if op == "STOP":
            return f"STOPPED {args[0]}"
        if op == "STATE":
            raise ValueError("通信超时")
        pytest.fail("Unknown command")


def execute(board, axes=AXES, confirm="unworn-right-four-verified"):
    asyncio.run(link.trial(board, axes, confirm=confirm, trace=[]))


def test_only_four_axis_controller_can_start():
    board = Device()
    with pytest.raises(ValueError):
        execute(board, confirm="unworn-right-TPF")
    with pytest.raises(ValueError):
        execute(board, {i: a for i, a in AXES.items() if i != 6})
    board.caps = "BM5R2 50"
    with pytest.raises(ValueError):
        execute(board)
    board.caps = wifi.RIGHT_FOUR_CAPS
    board.side = "L"
    with pytest.raises(ValueError):
        execute(board)
    assert board.sent == []


@pytest.mark.parametrize(
    "low,high,start,target",
    [
        (980, 1020, 1000, 1004),
        (980, 1020, 1000, 1017),
        (0, 10, 0, 8),
        (990, 1012, 1000, 1012),
        (980, 1020, 1001, 1012),
        (900, 1150, 1000, 1012),
    ],
)
def test_invalid_before_any_writes(low, high, start, target):
    board = Device()
    with pytest.raises(ValueError):
        execute(board, AXES | {6: link.JointTrial(low, high, start, target)})
    assert board.sent == ["CHECK"]


def test_unexpected_change_on_independent_sixth_blocks_other_axes():
    board = Device()
    board.sixth = 1001
    with pytest.raises(ValueError, match="R6"):
        execute(board)
    assert board.sent == ["CHECK"]


def test_timeout_requests_stop_and_verifies_release_without_replaying():
    board = Device()
    with pytest.raises(ValueError, match="通信超时"):
        execute(board)
    ops = [cmd.split()[0] for cmd in board.sent]
    assert ops[-3:] == ["STATE", "STOP", "SENSE"]
    assert ops.count("ARM") == ops.count("GO") == 1
    assert [cmd.split()[2] for cmd in board.sent if cmd.startswith("AXIS ")] == ["1", "2", "5", "6"]
    moves = [cmd.split()[5:] for cmd in board.sent if cmd.startswith("AT ")]
    assert moves == [
        ["1012", "1012", "-1", "-1", "1012", "1012"],
        ["1000", "1000", "-1", "-1", "1000", "1000"],
    ]
