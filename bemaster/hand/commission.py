"""Read-only CHECK decoding. A snapshot never supplies calibration values."""

from . import training_plan as plan

_IDS = (1, 2, 5)
FOUR_IDS = (1, 2, 5, 6)
RIGHT_FOUR = FOUR_IDS
_HANDS = {"L": "左手", "R": "右手"}
# Wire order follows Controller::handle(CHECK). Register 48 is the present
# output ceiling in thousandths, not an electrical current or force reading.
_FIELDS = (
    "id",
    "position",
    "volts",
    "temperature",
    "hardwareLow",
    "hardwareHigh",
    "protectionMask",
    "overloadTime",
    "overloadThreshold",
    "minimumOutput",
    "maximumOutput",
    "currentLimit",
    "speedUnit",
    "minimumSpeed",
    "maximumSpeed",
    "maximumAcceleration",
)
_MAXIMA = (255, 4095, 255, 255, 4095, 4095, 255, 255, 255, 255, 65535, 65535, 255, 255, 255, 255)


def parse_check(raw: str, *, four: bool = False, side: str = "R") -> dict:
    if side not in _HANDS:
        raise ValueError("预检手别无效")
    hand = _HANDS[side]
    if not isinstance(raw, str) or not raw.isascii() or len(raw) > 512:
        raise ValueError(f"{hand}预检反馈格式无效")
    parts = raw.split(" ")
    ids = FOUR_IDS if four or side == "L" else _IDS
    if len(parts) != len(ids) + 2 or parts[0] != "CHECK" or parts[1] not in ("0", "1"):
        raise ValueError(f"{hand}预检反馈不完整")
    axes = []
    for expected, row in zip(ids, parts[2:], strict=True):
        fields = row.split(",")
        if len(fields) != len(_FIELDS) or any(
            not x.isdecimal() or len(x) > 5 or str(int(x)) != x or int(x) > limit
            for x, limit in zip(fields, _MAXIMA, strict=True)
        ):
            raise ValueError(f"{side}{expected} 预检寄存器格式无效")
        axis = dict(zip(_FIELDS, map(int, fields), strict=True))
        if axis["id"] != expected:
            raise ValueError(f"{hand}预检轴顺序必须为 " + "、".join(f"{side}{i}" for i in ids))
        axis["id"] = f"{side}{expected}"
        axis["volts"] /= 10
        axis["protection"] = (
            axis["protectionMask"] & 36 == 36
            and axis["overloadTime"] > 0
            and 1 <= axis["overloadThreshold"] <= 100
        )
        axes.append(axis)
    return {"locked": parts[1] == "1", "axes": axes}


def check_settings(diagnostics: dict, rig: plan.Rig | None, *, side: str = "R") -> str:
    """Check shared register constraints, then compare an independently verified rig."""
    if side not in _HANDS:
        return "预检手别无效"
    hand = _HANDS[side]
    if diagnostics["locked"]:
        return f"{hand}控制板已锁定，请断电检查"
    ids = FOUR_IDS if side == "L" or len(diagnostics["axes"]) == 4 else _IDS
    if [axis["id"] for axis in diagnostics["axes"]] != [f"{side}{i}" for i in ids]:
        return f"{hand}预检轴与所选手别不符"
    if rig is not None:
        if side == "L" and (rig.scope != "both" or rig.layout != "standard" or rig.L is None):
            return "左手预检需要双手标准台架参数"
        if side == "R" and ids == FOUR_IDS and (rig.layout != "BM4R2" or rig.scope != "right"):
            return "四轴联调不能使用三轴曲谱参数"
        motors = getattr(rig, side)
        if ids != plan.drive_ids(side, rig.layout) or any(
            (i in ids) != (m is not None) for i, m in enumerate(motors, 1)
        ):
            return f"{hand}台架标定轴必须为 " + "、".join(f"{side}{i}" for i in ids)
        try:
            rig.check_date()
        except ValueError as exc:
            return str(exc)
    for i, a in zip(ids, diagnostics["axes"], strict=True):
        label = a["id"]
        low, high = a["hardwareLow"], a["hardwareHigh"]
        if not 5 <= a["volts"] <= 6.5 or a["temperature"] >= 50:
            return f"{label} 电压或温度超限"
        if not low < high or not low <= a["position"] <= high:
            return f"{label} 硬件限位或当前位置异常"
        if not a["protection"]:
            return f"{label} 保护开关或过载保护设置异常"
        if (
            a["speedUnit"] != 50
            or not 1 <= a["minimumSpeed"] <= 3
            or not a["minimumSpeed"] <= a["maximumSpeed"] <= 160
            or not 1 <= a["maximumAcceleration"] <= 254
        ):
            return f"{label} 速度或加速度寄存器设置异常"
        limit = a["currentLimit"]
        if not 0 < limit <= a["maximumOutput"] <= 1000 or a["minimumOutput"] > min(limit, 80):
            return f"{label} 输出限制与预置要求不符"
        if rig is None:
            continue
        motor = motors[i - 1]
        if motor.low < low or motor.high > high:
            return f"{label} 台架标定超出硬件限位"
        if not motor.at_home(a["position"]):
            return f"{label} 当前位置未在标定起点范围内"
        if (
            a["minimumSpeed"] * 50 > min(150, motor.speed)
            or a["maximumSpeed"] * 50 < motor.speed
            or a["maximumAcceleration"] < motor.acc
        ):
            return f"{label} 台架速度或加速度超出设备范围"
        if motor.cap > limit or min(motor.cap, 80) < a["minimumOutput"]:
            return f"{label} 台架输出限制与设备不符"
    return ""
