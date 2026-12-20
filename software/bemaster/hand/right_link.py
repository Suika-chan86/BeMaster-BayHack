"""BM4R2 commissioning on an unoccupied fixture with four independent joints.

Only two synchronous packets, one small step per joint and the return.
Never infer mechanical clearance from playing poses or encoder readings.
"""

import asyncio
from dataclasses import dataclass

from . import wifi
from .actions import max_span
from .commission import RIGHT_FOUR, check_settings, parse_check

# A commissioning run has its own small envelope within the measured free span.
STEP_LIMIT = 16
CAP = 32
TOLERANCE = 2
SPEED = 50
ACC = 1
OUT_DUE = 1150
BACK_START = 1700
BACK_DUE = BACK_START + OUT_DUE


@dataclass(frozen=True)
class JointTrial:
    low: int
    high: int
    start: int
    target: int

    def check(self, number, axis):
        if any(type(x) is not int for x in (self.low, self.high, self.start, self.target)):
            raise ValueError(f"R{number} 需要整数步数")
        if not 2 * TOLERANCE < abs(self.start - self.target) <= STEP_LIMIT:
            raise ValueError(f"R{number} 首次联动幅度无效")
        if not (
            axis["hardwareLow"] <= self.low <= min(self.start, self.target) - TOLERANCE
            and max(self.start, self.target) + TOLERANCE <= self.high <= axis["hardwareHigh"]
            and self.high - self.low <= max_span(number)
        ):
            raise ValueError(f"R{number} 必须在已核验的单圈工作区内留有余量")
        if self.start != axis["position"]:
            raise ValueError(f"R{number} 起点发生变化")
        if not (axis["minimumOutput"] <= CAP <= axis["currentLimit"]):
            raise ValueError(f"R{number} 输出范围不兼容")
        if axis["minimumSpeed"] * 50 > SPEED or axis["maximumAcceleration"] < ACC:
            raise ValueError(f"R{number} 速度参数不兼容")


def points(raw):
    return {i: raw[i - 1] for i in RIGHT_FOUR}


async def snapshot(board):
    if board.side != "R" or board.caps != wifi.RIGHT_FOUR_CAPS:
        raise ValueError("四轴联调仅允许已配对的右手 BM4R2")
    data = parse_check(await board.call("CHECK", timeout=0.4), four=True)
    problem = check_settings(data, None)
    if problem:
        raise ValueError(problem)
    return data["axes"]


async def trial(board, joints, *, confirm, trace):
    """Caller owns exclusive access. Trace stays available even on an interrupted run."""
    if confirm != "unworn-right-four-verified" or set(joints) != set(RIGHT_FOUR):
        raise ValueError("需核验无人台架与四轴工作区")
    axes = await snapshot(board)
    for i, axis in zip(RIGHT_FOUR, axes, strict=True):
        joints[i].check(i, axis)
    home = {i: joints[i].start for i in RIGHT_FOUR}
    target = {i: joints[i].target for i in RIGHT_FOUR}
    await board.sync()
    if board.uncertainty > 25:
        raise ValueError("热点校时误差过大")
    for _ in range(3):
        if points(await board.sense()) != home:
            raise ValueError("预检期间起点发生变化")
        await asyncio.sleep(0.08)
    async with wifi.supervised({"R": board}, drive=True) as token:
        await board.expect(f"NEW {token}", "OK", timeout=0.22, tries=1)
        for i in RIGHT_FOUR:
            j = joints[i]
            await board.expect(
                f"AXIS {token} {i} {j.start} {j.low} {j.high} {SPEED} {ACC} {CAP} {TOLERANCE}",
                "OK",
                timeout=0.22,
                tries=1,
            )
        for n, (at, due, pose) in enumerate(((0, OUT_DUE, target), (BACK_START, BACK_DUE, home))):
            six = " ".join(str(pose.get(i, -1)) for i in range(1, 7))
            await board.expect(f"AT {token} {n} {at} {due} {six}", "OK", timeout=0.22, tries=1)
        epoch = wifi.now() + 1650
        tick = round(epoch + board.offset) % 2**32
        await board.expect(f"ARM {token} 2 {tick}", f"ARMED {token}", timeout=0.32, tries=1)
        await board.expect(f"GO {token}", f"RUNNING {token}", timeout=0.17, tries=1)
        previous, count = -float("inf"), 0
        confirmed = False
        while True:
            start = wifi.now()
            fields = (await board.call(f"STATE {token}", timeout=0.125, tries=2)).split()
            if (
                len(fields) != 10
                or fields[:2] != ["STATE", token]
                or not count <= int(fields[2]) <= 2
            ):
                raise ValueError("状态回读异常")
            count = int(fields[2])
            t = board.local_time(int(fields[3]))
            if t <= previous or not -25 <= wifi.now() - t <= 180:
                raise ValueError("回读时间异常")
            previous = t
            ms = round(t - epoch, 1)
            observed = points(board.decode(fields[4:]))
            trace.append({"ms": ms, "count": count, "positions": observed})
            for i, j in joints.items():
                if not j.low <= observed[i] <= j.high:
                    raise ValueError(f"R{i} 偏离工作区")
            if count == 1 and OUT_DUE <= ms < BACK_START - 150:
                confirmed = all(abs(observed[i] - target[i]) <= TOLERANCE for i in RIGHT_FOUR)
            if ms >= BACK_START - 240 and not confirmed:
                raise ValueError("未确认四轴全部到达去程目标")
            if count == 2 and ms >= BACK_DUE + 100:
                if not all(abs(observed[i] - home[i]) <= TOLERANCE for i in RIGHT_FOUR):
                    raise ValueError("未确认四轴全部回到起点")
                break
            if wifi.now() - epoch > BACK_DUE + 380:
                raise ValueError("联动回读超时")
            await asyncio.sleep(max(0.002, (start + 65 - wifi.now()) / 1000))
    end = await snapshot(board)
    if [m["currentLimit"] for m in axes] != [m["currentLimit"] for m in end]:
        raise ValueError("上限恢复未确认，请断电复核")
    return end
