"""Local calibration, the practice room's note clock and verified bench targets."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, model_validator

from bemaster.score.models import Data, Label, Profile
from bemaster.score.notation import SCALE

from .actions import Step, max_span
from .catalog import ROOT, catalog
from .channels import finger_ids, playing
from .encoder import displacement
from .timeline import ORDER

DATA = ROOT / "data"
SIDES = ("L", "R")
Scope = Literal["both", "right"]
Layout = Literal["standard", "BM4R2"]
FINGERING = Profile.model_validate_json((ROOT / "bemaster/score/pendant-c.json").read_bytes())


def pair_dir() -> Path:
    explicit = os.environ.get("BEMASTER_PAIR_DIR")
    if explicit:
        return Path(explicit)
    local = DATA / "pairing"
    return local if local.is_dir() else ROOT.parent / "work/HotspotBench/private"


def pairing(side: str) -> dict:
    folder = pair_dir()
    name = {"L": "Left", "R": "Right"}[side]
    try:
        meta = json.loads((folder / f"{name}.json").read_bytes())
        link = json.loads((folder / f"{name}-session.json").read_bytes())
        if (
            meta["mac"] == link["mac"]
            and meta["side"] == name
            and link["persistent"] is True
            and len(bytes.fromhex(link["key"])) == 32
            and len(bytes.fromhex(meta["mac"])) == 6
        ):
            return link
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raise ValueError(f"{name} 缺少无线配对信息，请检查本机配对目录")


def sides(scope: Scope = "both") -> tuple[str, ...]:
    if scope == "right":
        return ("R",)
    if scope == "both":
        return SIDES
    raise ValueError("训练手别无效")


def drive_ids(side: str, layout: Layout = "standard") -> tuple[int, ...]:
    if layout == "BM4R2":
        if side != "R":
            raise ValueError("BM4R2 只能用于右手")
        return (1, 2, 5, 6)
    return playing(side)


def device_ids(scope: Scope = "both") -> dict:
    ans = {s: pairing(s)["mac"] for s in sides(scope)}
    if len(set(ans.values())) != len(ans):
        raise ValueError("左右手配对身份相同，请检查")
    return ans


def save_private(path: Path, data: dict):
    path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)
    os.replace(f.name, path)


class Selection(Data):
    scope: Scope = "both"
    song: Label
    bpm: float = Field(ge=20, le=400)
    start: int = Field(ge=0)
    end: int = Field(gt=0)


def notes_for(sel: Selection) -> list[dict]:
    rows = [r for r in catalog() if r["id"] == sel.song]
    if len(rows) != 1:
        raise ValueError("曲目不存在，请刷新曲库")
    bars = rows[0]["bars"]
    if not sel.start < sel.end <= 4 * len(bars):
        raise ValueError("选段超出曲谱")
    # Same compact notation as web/music.ts. First expand holds across barlines,
    # then intersect with the selected range (including a cut through a held note).
    raw = []
    held = FINGERING.initialHoles
    for bar in bars:
        if len(bar) != 4:
            raise ValueError("每小节需要四拍")
        for symbol in bar:
            if symbol == "-" and raw:
                raw[-1]["end"] += 1
                continue
            if symbol not in "01234567":
                raise ValueError("不支持的指法或延音")
            if symbol != "0":
                held = FINGERING.pitches[str(60 + SCALE[int(symbol) - 1])]
            at = raw[-1]["end"] if raw else 0
            raw.append(
                {
                    "at": at,
                    "end": at + 1,
                    "rest": symbol == "0",
                    "mask": "".join(str(getattr(held, k)) for k in ORDER),
                }
            )
    notes = []
    for row in raw:
        a = max(row["at"], sel.start)
        b = min(row["end"], sel.end)
        if b > a:
            notes.append(
                {
                    "index": len(notes),
                    "bar": 1 + a // 4,
                    "startMs": (a - sel.start) * 60000 / sel.bpm,
                    "durationMs": (b - a) * 60000 / sel.bpm,
                    "rest": row["rest"],
                    "mask": row["mask"],
                }
            )
    return notes


class Endpoint(Data):
    up: Step | None = None
    down: Step | None = None


def recognizable_span(distance: float) -> bool:
    return 8 <= distance < 2048


Six = Annotated[list[Endpoint], Field(min_length=6, max_length=6)]


class Poses(Data):
    devices: dict[str, str]
    L: Six
    R: Six

    def endpoints(self, scope: Scope = "both"):
        # Preserve prior measurements on disk, but never reuse the decommissioned axis.
        data = {s: [axis.model_dump() for axis in getattr(self, s)] for s in sides(scope)}
        data["R"][5] = Endpoint().model_dump()
        return data

    def validate_capture(self, scope: Scope = "both"):
        for side in sides(scope):
            for i in playing(side):
                axis = getattr(self, side)[i - 1]
                if axis.up is None or axis.down is None:
                    raise ValueError(f"{side}{i} 未采集完整的抬起和放下位置")
                distance = abs(displacement(axis.up, axis.down))
                if not recognizable_span(distance):
                    raise ValueError(
                        f"{side}{i} 抬落相差 {distance} 步，不在识别范围 8–2047 步内，请复核标定"
                    )

    def validate_drive(self, scope: Scope = "both", layout: Layout = "standard"):
        self.validate_capture(scope)
        issues = []
        for side in sides(scope):
            for i in drive_ids(side, layout):
                axis = getattr(self, side)[i - 1]
                if axis.up is None or axis.down is None:
                    issues.append(f"{side}{i} 缺少独立抬落位")
                    continue
                span = abs(displacement(axis.up, axis.down))
                why = []
                if not recognizable_span(span):
                    why.append("抬落端点无法区分")
                if abs(axis.down - axis.up) > 2048:
                    why.append("跨零")
                if span > max_span(i):
                    why.append(f"行程 {span} 步超过 {max_span(i)} 步")
                if why:
                    issues.append(f"{side}{i} " + "、".join(why))
        if issues:
            raise ValueError("，".join(issues) + "。仅可只读评分，助力已锁定。请断电复核装配。")

    def revision(self, scope: Scope = "both", layout: Layout = "standard"):
        data = {
            s: {
                "device": self.devices.get(s),
                "joints": {
                    str(i): getattr(self, s)[i - 1].model_dump() for i in drive_ids(s, layout)
                },
            }
            for s in sides(scope)
        }
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def empty_poses(ids=None):
    return Poses(
        devices=ids or {}, L=[Endpoint() for _ in range(6)], R=[Endpoint() for _ in range(6)]
    )


def load_poses(scope: Scope = "both", layout: Layout = "standard"):
    if layout == "BM4R2" and scope != "right":
        raise ValueError("BM4R2 只能用于右手")
    path = DATA / "wifi-poses.json"
    ids = device_ids(scope)
    poses = Poses.model_validate_json(path.read_bytes()) if path.exists() else empty_poses(ids)
    # Reuse the same physical endpoints in both modes. A replaced controller
    # invalidates only its own readings. Keep the unselected side untouched.
    for s, identity in ids.items():
        if poses.devices.get(s) != identity:
            poses.devices[s] = identity
            setattr(poses, s, [Endpoint() for _ in range(6)])
    if layout == "BM4R2":
        # Never use the retired sixth slot in wifi-poses.json for a new mechanism.
        ref = sixth_reference(ids["R"])
        poses.R[5] = Endpoint(up=ref.up, down=ref.down)
    return poses


class SixthReference(Endpoint):
    device: str


def sixth_reference(identity: str) -> SixthReference:
    """Independent right joint, never inherit an earlier paired thumb calibration."""
    path = DATA / "training" / "right-six.json"
    if path.exists():
        saved = SixthReference.model_validate_json(path.read_bytes())
        if saved.device == identity:
            return saved
    return SixthReference(device=identity)


def _stationary_position(readings: list[dict], side: str, i: int) -> int:
    values = [r[side][i - 1] for r in readings]
    if len(values) < 3 or any(type(v) is not int or not 0 <= v <= 4095 for v in values):
        raise ValueError(f"{side}{i} 读数无效，未保存")
    offsets = sorted(displacement(values[0], v) for v in values)
    if offsets[-1] - offsets[0] > 3:
        raise ValueError(f"{side}{i} 位置不稳定，未保存")
    return int((values[0] + offsets[len(offsets) // 2]) % 4096)


def capture_sixth(pose: Literal["up", "down"], readings: list[dict]) -> None:
    reference = sixth_reference(device_ids("right")["R"])
    setattr(reference, pose, _stationary_position(readings, "R", 6))
    save_private(DATA / "training" / "right-six.json", reference.model_dump())


def capture(side: str, finger: str, pose: str, readings: list[dict], scope: Scope = "both") -> None:
    if side not in sides(scope):
        raise ValueError("仅右手模式不能修改左手标定")
    poses = load_poses(scope)
    for i in playing(side) if finger == "all" else finger_ids(side)[finger]:
        setattr(getattr(poses, side)[i - 1], pose, _stationary_position(readings, side, i))
    save_private(DATA / "wifi-poses.json", poses.model_dump())


class Motor(Data):
    home: Step
    low: Step
    high: Step
    speed: int = Field(ge=50, le=8000)
    acc: int = Field(ge=1, le=254)
    cap: int = Field(ge=1, le=100)
    tolerance: int = Field(ge=1, le=16)
    move_ms: int = Field(ge=50, le=3000)

    @property
    def start_tolerance(self) -> int:
        return min(self.tolerance, 4)

    def at_home(self, position: int) -> bool:
        return (
            self.low <= position <= self.high and abs(position - self.home) <= self.start_tolerance
        )


Motors = Annotated[list[Motor | None], Field(min_length=6, max_length=6)]


class Rig(Data):
    scope: Scope = "both"
    layout: Layout = "standard"
    assembly: Literal["R17-TPF"]
    verified: Literal[True]
    expires: datetime
    revision: str
    fingering: str
    L: Motors | None = None
    R: Motors

    @model_validator(mode="after")
    def check_date(self) -> Self:
        if self.layout == "BM4R2" and self.scope != "right":
            raise ValueError("四轴参数只能用于右手")
        if (self.scope == "both") != (self.L is not None):
            raise ValueError("台架参数与所选手别不符")
        if self.expires.tzinfo is None or self.expires <= datetime.now(UTC):
            raise ValueError("台架标定已过期")
        return self

    def check(self, poses: Poses):
        poses.validate_drive(self.scope, self.layout)
        if (
            self.revision != poses.revision(self.scope, self.layout)
            or self.fingering != FINGERING.fingeringVersion
        ):
            raise ValueError("抬落位置、设备或指法已变化，请复核台架标定")
        for side in sides(self.scope):
            axes = getattr(self, side)
            active = drive_ids(side, self.layout)
            if any((i in active) != (motor is not None) for i, motor in enumerate(axes, 1)):
                raise ValueError(f"{side} 仅 {'、'.join(map(str, active))} 号允许填写台架参数")
            if side == "L" and axes[4].move_ms != axes[5].move_ms:
                raise ValueError(f"{side} 拇指两轴到位时间须一致")
            for i in active:
                axis = axes[i - 1]
                if not (
                    axis.low <= axis.home <= axis.high and 0 < axis.high - axis.low <= max_span(i)
                ):
                    raise ValueError(f"{side}{i} 台架软限位不正确")
                p = getattr(poses, side)[i - 1]
                span = abs(p.up - p.down)
                if (
                    axis.home not in (p.up, p.down)
                    or not axis.low <= min(p.up, p.down)
                    or max(p.up, p.down) > axis.high
                    or 2 * axis.tolerance >= span
                    or span * 1000 > axis.speed * axis.move_ms
                ):
                    raise ValueError(f"{side}{i} 标定端点、速度或容差与安全范围不符")
            a, b = getattr(poses, side)[4:]
            if 6 in active and (axes[4].home == a.up) != (axes[5].home == b.up):
                raise ValueError(f"{side} 拇指两轴须从同一姿态出发")


def rig_path(scope: Scope = "both", layout: Layout = "standard"):
    if layout == "BM4R2":
        if scope != "right":
            raise ValueError("四轴参数只能用于右手")
        return DATA / "training" / "wifi-drive-right-four.json"
    return DATA / ("wifi-drive-right.json" if scope == "right" else "wifi-drive.json")


def rig_for(poses, scope: Scope = "both", layout: Layout = "standard"):
    poses.validate_drive(scope, layout)
    path = rig_path(scope, layout)
    name = "右手" if scope == "right" else "双手"
    if not path.exists():
        raise ValueError(f"未核验{name}台架限位和换指耗时，请填写台架参数")
    try:
        rig = Rig.model_validate_json(path.read_bytes())
    except (ValidationError, OSError) as exc:
        raise ValueError(f"{name}台架标定缺失、无效或已过期") from exc
    if rig.scope != scope or rig.layout != layout:
        raise ValueError("台架参数与所选手别不符")
    rig.check(poses)
    return rig


def profile_snapshot(scope: Scope, layout: Layout = "standard"):
    poses = empty_poses()
    rig = None
    info = {"ready": False, "reason": "", "driveReady": False, "driveReason": "", "revision": ""}
    try:
        poses = load_poses(scope, layout)
        info["poseRevision"] = poses.revision(scope, layout)
        poses.validate_capture(scope)
        info.update(ready=True, revision=poses.revision(scope, layout))
        rig = rig_for(poses, scope, layout)
        info["driveReady"] = True
    except (OSError, ValueError) as exc:
        message = "请复查本机标定文件" if isinstance(exc, (ValidationError, OSError)) else str(exc)
        info["driveReason"] = message
        if not info["ready"]:
            info["reason"] = message
    if scope == "right" and poses.devices.get("R"):
        try:
            reference = poses.R[5] if layout == "BM4R2" else sixth_reference(poses.devices["R"])
            info["rightSix"] = reference.model_dump(exclude={"device"})
        except (OSError, ValueError):
            info["rightSix"] = None
    return info | poses.endpoints(scope) | {"scope": scope, "layout": layout}, rig


def profile(scope: Scope = "both", layout: Layout = "standard"):
    return profile_snapshot(scope, layout)[0]


def bench_check(info: dict, positions: dict, rig: Rig | None):
    """Describe a released snapshot. Never turn observed endpoints into safety limits."""
    axes = []
    off_home = []
    layout = info.get("layout", "standard")
    for side in sides(info["scope"]):
        for i in drive_ids(side, layout):
            point = (
                (info.get("rightSix") or Endpoint().model_dump())
                if side == "R" and i == 6
                else info[side][i - 1]
            )
            up, down = point["up"], point["down"]
            position = positions[side][i - 1]
            span = outside = None
            crosses = False
            if up is not None and down is not None:
                span = abs(displacement(up, down))
                if recognizable_span(span):
                    crosses = abs(up - down) > 2048
                    a = abs(displacement(up, position))
                    b = abs(displacement(down, position))
                    outside = 0 if a + b == span else min(a, b)
            motor = getattr(rig, side)[i - 1] if rig is not None else None
            at_home = motor.at_home(position) if motor else None
            if at_home is False:
                off_home.append(f"{side}{i}")
            axes.append(
                {
                    "id": f"{side}{i}",
                    "position": position,
                    "up": up,
                    "down": down,
                    "span": span,
                    "crossesZero": crosses,
                    "outside": outside,
                    "home": motor.home if motor else None,
                    "tolerance": motor.start_tolerance if motor else None,
                    "atHome": at_home,
                }
            )
    return {
        "axes": axes,
        "startReady": rig is not None and not off_home,
        "reason": (
            "、".join(off_home) + " 未在台架起点，请断电核对。" if off_home else info["driveReason"]
        ),
    }


def note_targets(
    mask: str, side: str, endpoints: list[dict], sixth: dict | None = None
) -> dict[int, int]:
    """Absolute encoder values for a single fingering, without authorizing a move."""
    targets = {
        i: endpoints[i - 1]["down" if mask[ORDER.index(side + finger)] == "1" else "up"]
        for finger, ids in finger_ids(side).items()
        for i in ids
    }
    if side == "R" and sixth and sixth.get("up") is not None and sixth.get("down") is not None:
        targets[6] = sixth["down" if mask[ORDER.index("RT")] == "1" else "up"]
    return targets


# The board requires each previous target to settle before the next dispatch.
# Reserve time to see a fresh STATE snapshot in each stationary window.
CHECKPOINT_MS = 200
SETTLE_MS = 160


def drive_plan(
    notes, poses: Poses, rig: Rig, *, segmented: bool = False, start: list[int] | None = None
) -> tuple[int, dict]:
    """Schedule absolute positions in one verified envelope for the whole performance."""
    rig.check(poses)
    if segmented and (rig.scope != "right" or rig.layout != "BM4R2"):
        raise ValueError("分段驱动需要右手 BM4R2")
    if start is not None:
        if not segmented or len(start) != 6:
            raise ValueError("分段起点反馈格式错误")
        for i in drive_ids("R", rig.layout):
            if type(start[i - 1]) is not int or not rig.R[i - 1].at_home(start[i - 1]):
                raise ValueError(f"R{i} 分段起点超出标定范围")

    def budget(m: Motor):
        # Keep the entire measured travel time for EACH half, never increase speed.
        return 2 * m.move_ms + CHECKPOINT_MS if segmented else m.move_ms

    lead = max(budget(m) for s in sides(rig.scope) for m in getattr(rig, s) if m is not None)
    jobs = {}
    endpoints = poses.endpoints(rig.scope)
    sixth = poses.R[5].model_dump() if rig.layout == "BM4R2" else None
    for side in sides(rig.scope):
        axes = getattr(rig, side)
        targets = [m.home if m else -1 for m in axes]
        # STATE cannot change an armed queue. Use fresh unloaded feedback for
        # the first moving segment, then absolute endpoints to avoid drift.
        origins = list(start) if start is not None else targets.copy()
        groups = {}
        last_due = {}
        for note in notes:
            if note["rest"]:
                continue
            due = lead + round(note["startMs"])
            for i, goal in note_targets(note["mask"], side, endpoints[side], sixth).items():
                if targets[i - 1] == goal:
                    # A note at home, or a repeated fingering, still needs that
                    # posture at its onset. A later move cannot pre-empt it.
                    last_due[i] = due
                    continue
                motor = axes[i - 1]
                at = due - budget(motor)
                if i in last_due and at < last_due[i] + (SETTLE_MS if segmented else 80):
                    raise ValueError(f"第 {note['bar']} 小节 {side}{i} 换指时间不足，请降低 BPM")
                if segmented:
                    initial = origins[i - 1]
                    midpoint = (initial + goal) // 2
                    if (
                        not motor.low <= midpoint <= motor.high
                        or min(
                            abs(midpoint - initial),
                            abs(midpoint - goal),
                            abs(midpoint - targets[i - 1]),
                        )
                        <= 2 * motor.tolerance
                    ):
                        raise ValueError(f"R{i} 中点和端点的到位容差重叠，无法分段")
                    groups.setdefault((at, at + motor.move_ms), [-1] * 6)[i - 1] = midpoint
                    at = due - motor.move_ms
                    origins[i - 1] = goal
                groups.setdefault((at, due), [-1] * 6)[i - 1] = goal
                last_due[i] = due
                targets[i - 1] = goal
        jobs[side] = [(at, due, *positions) for (at, due), positions in sorted(groups.items())]
        if len(jobs[side]) > 512:
            raise ValueError("选段动作过多，请缩短选段")
        if segmented and not jobs[side]:
            raise ValueError("选段没有需要移动的关节，保持卸力")
    return lead, jobs
