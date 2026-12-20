"""Evaluate six-hole finger gestures from passive, time-aligned encoder readings.

All times are in milliseconds from the first selected beat. The decoder never
sees the score. Both gestures and time in each posture are measured before the
reference is consulted. These observations cannot establish a seal or sound.
"""

import itertools
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from math import isfinite
from statistics import median
from typing import Literal

from .channels import axis_count, finger_axes
from .encoder import displacement
from .timeline import ORDER

_NAMES = dict(zip(ORDER, ("左中指", "左食指", "右食指", "右中指", "左拇指", "右拇指"), strict=True))
_UNKNOWN = "?"
_OUTSIDE = "!"
Scope = Literal["both", "right"]


def _columns(scope: Scope) -> dict[str, int]:
    """Keep the original six-hole column numbers even when grading only one hand."""
    if scope not in ("both", "right"):
        raise ValueError("评估范围仅支持双手或右手")
    return {f: i for i, f in enumerate(ORDER) if scope == "both" or f[0] == "R"}


def _action(t, finger, bit):
    return {"tMs": t, "finger": finger, "action": "down" if bit == "1" else "up"}


def _changes(notes, columns):
    """Rests leave the previous posture available for a change in the silence."""
    previous = None
    for i, note in enumerate(notes):
        if note["rest"]:
            continue
        if previous is not None:
            for finger, col in columns.items():
                bit = note["mask"][col]
                if bit != notes[previous]["mask"][col]:
                    yield i, previous, _action(note["startMs"], finger, bit)
        previous = i


def expected_actions(notes: list[dict], scope: Scope = "both") -> list[dict]:
    """The first sounding note sets the initial posture, without synthetic edges."""
    return [event for _, _, event in _changes(notes, _columns(scope))]


def _number(x):
    return type(x) in (float, int) and isfinite(x)


def _readings(side, raw):
    """Drop the legacy right sixth slot before validation or duplicate checks."""
    width = axis_count(side)
    if not isinstance(raw, (tuple, list)) or not width <= len(raw) <= 6:
        return None
    values = tuple(raw[:width])
    return values if all(_number(x) and 0 <= x <= 4095 for x in values) else None


def _scales(finger, axes):
    scales = []
    for index in finger_axes(finger):
        try:
            up, down = axes[index]["up"], axes[index]["down"]
        except (TypeError, IndexError, KeyError):
            raise ValueError(f"{_NAMES[finger]} 缺少双端点标定") from None
        if (
            not (_number(up) and _number(down) and 0 <= up <= 4095 and 0 <= down <= 4095)
            or up == down
        ):
            raise ValueError(f"{_NAMES[finger]} 抬落位标定无效")
        # Reference every single-turn sample to its own calibrated up position.
        # This accepts crossings of zero without accumulating extra revolutions.
        scales.append((index, up, displacement(up, down)))

    return scales


def _classify(row, scales):
    levels = [displacement(up, row[i]) / span for i, up, span in scales]
    lo, hi = min(levels), max(levels)
    if lo < -0.3 or hi > 1.3:
        return _OUTSIDE
    if lo >= 0.65:
        return "1"
    if hi <= 0.35:
        return "0"
    return _UNKNOWN


def posture(positions, calibration, previous=None):
    """Recent user pose only. Any disagreement with the prior sample is indeterminate."""
    result = {}
    for finger in ORDER:
        side = finger[0]
        if side not in positions:
            continue
        result[finger] = "unknown"
        row = _readings(side, positions[side])
        if row is None:
            continue
        try:
            scales = _scales(finger, calibration.get(side))
        except ValueError:
            continue
        bit = _classify(row, scales)
        if previous is not None:
            prior = _readings(side, previous.get(side))
            if prior is None or _classify(prior, scales) != bit:
                continue
        result[finger] = {"0": "up", "1": "down"}.get(bit, "unknown")
    return result


def _decoder(finger, rows, axes, period, edges, actions, hidden):
    """Two stable observations confirm an edge, backdated to the first crossing.

    Normalizing each axis separately handles reversed horns and thumb linkages.
    Bridging a short neutral region suppresses chatter. Neither an extended
    neutral region nor a lost packet burst is evidence of a finger action.
    """
    scales = _scales(finger, axes)
    active = confirmed = candidate = _UNKNOWN
    first = last = unclear = lost = None
    outside = False
    gap = min(100, max(45, period * 2.5))
    for t, row in rows:
        if last is not None and t - last > gap:
            stop = unclear if unclear is not None else last + period
            edges.append((stop, finger, _UNKNOWN))
            if lost is None:
                lost = (stop, "gap")
            candidate = active = _UNKNOWN
            unclear = None
            outside = False
        last = t
        bit = _classify(row, scales)
        # One isolated spike can be noise. Two consecutive off-arc readings
        # break continuity, even when the whole excursion lasts under 100 ms.
        if outside and bit == _OUTSIDE and lost is None:
            lost = (unclear, "range")
        outside = bit == _OUTSIDE
        if unclear is not None and active != _UNKNOWN and (lost is not None or t - unclear >= 100):
            edges.append((unclear, finger, _UNKNOWN))
            active = _UNKNOWN
        if bit in (_UNKNOWN, _OUTSIDE):
            candidate = _UNKNOWN
            if unclear is None:
                unclear = t
            continue
        unclear = None
        if bit == active:
            candidate = _UNKNOWN
        elif candidate != bit:
            first, candidate = t, bit
        elif t - first >= min(10, period / 2):
            if confirmed != _UNKNOWN and confirmed != bit:
                if lost is None:
                    actions.append(_action(first, finger, bit))
                else:
                    # Different endpoints across unusable data show a change,
                    # but it cannot be attributed to a particular beat or time.
                    start, cause = lost
                    hidden[finger].append((start, first, cause))
            edges.append((first, finger, bit))
            active = confirmed = bit
            candidate, lost = _UNKNOWN, None
    if last is not None and active != _UNKNOWN:
        # Only bridge a brief neutral band when a later sample resolves it.
        stop = unclear if unclear is not None else last + period
        edges.append((stop, finger, _UNKNOWN))


def _observed(samples, calibration, columns, *, start=-float("inf"), end=float("inf")):
    streams = {finger[0]: {} for finger in columns}
    for sample in samples:
        side = sample["side"]
        if side == "L" and side not in streams:
            continue
        t = sample["tMs"]
        if side not in streams or not _number(t):
            raise ValueError("采样须包含手别和有效时间")
        if not start <= t < end:
            continue
        row = _readings(side, sample["values"])
        if row is None:
            raise ValueError("编码器位置无效")
        if streams[side].setdefault(t, row) != row:
            raise ValueError("同一时刻的舵机采样冲突")
    edges, actions, times, periods = [], [], {}, {}
    hidden = defaultdict(list)
    for side, stream in streams.items():
        rows = sorted(stream.items())
        ts = times[side] = [t for t, _ in rows]
        # Bound the extrapolation at the end of a valid run, even for sparse logs.
        period = median(b - a for a, b in itertools.pairwise(ts)) if len(ts) > 1 else 20
        periods[side] = period = max(5, min(50, period))
        if not rows:
            continue
        for finger in columns:
            if finger[0] == side:
                _decoder(finger, rows, calibration.get(side), period, edges, actions, hidden)
    actions.sort(key=lambda x: (x["tMs"], ORDER.index(x["finger"])))
    return sorted(edges, key=lambda x: x[0]), actions, times, periods, hidden


def observed_actions(samples: list[dict], calibration: dict, scope: Scope = "both") -> list[dict]:
    """Decode measured changes over the whole recording without a reference."""
    _, actions, _, _, _ = _observed(samples, calibration, _columns(scope))
    return actions


@dataclass
class _Measure:
    observed: float = 0
    correct: float = 0
    wrong: dict = field(default_factory=lambda: defaultdict(float))
    wrong_fingers: list = field(default_factory=list)
    unknown: dict = field(default_factory=lambda: defaultdict(float))
    sparse: bool = False
    offsets: list = field(default_factory=list)
    missed: list = field(default_factory=list)
    extra: list = field(default_factory=list)
    actual_indexes: list = field(default_factory=list)
    obscured: Literal["gap", "range"] | None = None
    valid: bool = False


def _measure(notes, edges, times, columns):
    """Integrate simultaneous posture of the selected fingers by elapsed time."""
    rows = [_Measure() for _ in notes]
    state = dict.fromkeys(columns, _UNKNOWN)
    i = 0
    last = notes[0]["startMs"]
    end_time = notes[-1]["startMs"] + notes[-1]["durationMs"]
    # Include time before the first recognized posture and after the last sample.
    for t, finger, bit in itertools.chain(edges, [(end_time, next(iter(columns)), _UNKNOWN)]):
        if last < t:
            while i < len(notes) and notes[i]["startMs"] < t:
                note, row = notes[i], rows[i]
                start = note["startMs"]
                end = start + note["durationMs"]
                dt = min(t, end) - max(start, last)
                if dt > 0 and not note["rest"] and _UNKNOWN in state.values():
                    for name in columns:
                        if state[name] == _UNKNOWN:
                            row.unknown[name] += dt
                elif dt > 0 and not note["rest"]:
                    row.observed += dt
                    correct = True
                    for name, col in columns.items():
                        if state[name] != note["mask"][col]:
                            row.wrong[name] += dt
                            correct = False
                    if correct:
                        row.correct += dt
                if end > t:
                    break
                i += 1
        last, state[finger] = t, bit
    for note, row in zip(notes, rows, strict=True):
        start = note["startMs"]
        end = start + note["durationMs"]
        row.sparse = any(bisect_left(ts, end) - bisect_left(ts, start) < 2 for ts in times.values())
        row.valid = row.observed >= 0.7 * note["durationMs"] and not row.sparse
    return rows


def _match(notes, rows, indexed_actions, periods, bpm, hidden, changes):
    """Each true transition gets at most one same-finger, same-direction edge.

    Windows are shorter than half either neighboring note. A change already
    made in the preceding rest is on time. Moves wholly in a rest are ungraded.
    """
    starts = [n["startMs"] for n in notes]
    grouped = defaultdict(list)
    transitions = defaultdict(list)
    for j, a in indexed_actions:
        grouped[a["finger"], a["action"]].append((a["tMs"], j))
        transitions[a["finger"]].append(a["tMs"])
    for finger, gaps in hidden.items():
        transitions[finger].extend(start for start, _, _ in gaps)
        transitions[finger].sort()
    matched = set()
    quality = 0.0
    for i, previous, change in changes:
        finger, t = change["finger"], change["tMs"]
        window = min(
            250, 0.45 * min(60000 / bpm, notes[i]["durationMs"], notes[previous]["durationMs"])
        )
        after_rest = previous + 1 < i
        earliest = starts[previous] + notes[previous]["durationMs"] if after_rest else t
        lower = earliest - window
        if after_rest:
            # A preparation must survive until the onset. A reversal in the
            # rest, including one hidden by a gap, cancels the earlier move.
            times = transitions[finger]
            last = bisect_right(times, t) - 1
            if last >= 0:
                lower = max(lower, times[last])
        events = grouped[finger, change["action"]]
        k = bisect_left(events, (t,))
        options = []
        for at, j in events[max(0, k - 1) : k + 1]:
            if lower <= at <= t + window and j not in matched:
                # A held preparation is on time, even if a later corrective
                # movement is closer to the note boundary.
                offset = at - min(t, max(at, earliest))
                options.append((abs(offset), at, j, offset))
        if not options:
            gaps = hidden[finger]
            j = bisect_right(gaps, (t + window, float("inf"))) - 1
            if j >= 0 and gaps[j][1] >= earliest - window:
                rows[i].obscured = gaps[j][2]
                rows[i].valid = False
            elif rows[i].valid and rows[previous].valid:
                rows[i].missed.append(finger)
            continue
        _, _, j, offset = min(options)
        matched.add(j)
        rows[i].actual_indexes.append(j)
        deadband = min(periods[finger[0]], window / 4)
        quality += min(1, (window - abs(offset)) / (window - deadband))
        rows[i].offsets.append((finger, offset, deadband))
    for j, a in indexed_actions:
        i = bisect_right(starts, a["tMs"]) - 1
        if j not in matched and i >= 0:
            rows[i].actual_indexes.append(j)
            if rows[i].valid:
                rows[i].extra.append(a["finger"])
    return len(matched), quality


def _pct(value):
    return round(100 * min(1.0, max(0.0, value)), 1)


def _metrics(notes, rows, duration, expected, matched, quality):
    """Apply the same evidence thresholds and weights to a finger or a whole posture."""
    observed = sum(r.observed for r in rows)
    coverage = observed / duration if duration else 0
    extra = sum(len(r.extra) for r in rows)
    report = {
        "score": None,
        "accuracy": None,
        "hold": None,
        "timing": None,
        "coverage": _pct(coverage),
        "matched": matched,
        "missed": sum(len(r.missed) for r in rows),
        "extra": extra,
    }
    sounding = [row for note, row in zip(notes, rows, strict=True) if not note["rest"]]
    if coverage < 0.9 or any(not r.valid for r in sounding):
        return report
    accuracy = sum(r.correct > r.observed / 2 for r in sounding) / len(sounding)
    hold = sum(r.correct for r in rows) / observed
    # Time-weighted event F1. Static passages have no evidence of transition timing.
    timing = 2 * quality / (expected + matched + extra) if expected else None
    score = 0.5 * accuracy + 0.2 * hold
    score = score + 0.3 * timing if timing is not None else score / 0.7
    return report | {
        "score": _pct(score),
        "accuracy": _pct(accuracy),
        "hold": _pct(hold),
        "timing": _pct(timing) if timing is not None else None,
    }


def _detail(note, row, hand):
    output = {key: note[key] for key in ("index", "bar", "startMs", "durationMs", "rest")}
    output["actualIndexes"] = sorted(row.actual_indexes)
    output.update(accuracy=None, hold=None, coverage=_pct(row.observed / note["durationMs"]))
    if note["rest"]:
        return output | {"feedback": "休止，不计指法分"}
    issues = []
    if row.obscured == "range":
        issues.append("换指时读数连续超出标定范围，无法判断时机")
    elif row.obscured == "gap":
        issues.append("换指时采样中断，无法判断时机")
    elif not row.valid:
        if not row.sparse and row.unknown:
            worst = max(row.unknown, key=row.unknown.get)
            issues.append(f"{_NAMES[worst]}抬落状态不明确，无法计分")
        else:
            issues.append(f"有效的{hand}采样不足")
    else:
        output.update(
            accuracy=100 if row.correct > row.observed / 2 else 0,
            hold=_pct(row.correct / row.observed),
        )
    if row.missed:
        issues.append("漏换" + "、".join(_NAMES[f] for f in row.missed))
    if row.extra:
        names = "、".join(_NAMES[f] for f in dict.fromkeys(row.extra))
        issues.append(f"{names}多余动作 {len(row.extra)} 次")
    if not output["accuracy"]:
        wrong = row.wrong_fingers
        if not wrong and row.valid and row.wrong:
            wrong = [max(row.wrong, key=row.wrong.get)]
        for finger in wrong:
            goal = "按下" if note["mask"][ORDER.index(finger)] == "1" else "抬起"
            issues.append(f"{_NAMES[finger]}应{goal}")
    if row.offsets:
        finger, delta, grace = max(row.offsets, key=lambda m: abs(m[1]))
        output["offsetMs"] = round(delta)
        if abs(delta) > grace:
            issues.append(
                f"{_NAMES[finger]}{'提前' if delta < 0 else '晚了'} {round(abs(delta))} ms"
            )
    if not issues and output["hold"] < 90:
        issues.append("指法保持时间不足")
    return output | {"feedback": "，".join(issues)}


def evaluate(
    notes: list[dict], samples: list[dict], calibration: dict, bpm: float, scope: Scope = "both"
) -> dict:
    """Report finger accuracy, transition timing and posture duration on a 0–100 scale."""
    if not _number(bpm) or bpm <= 0 or not notes:
        raise ValueError("缺少有效的速度或音符")
    columns = _columns(scope)
    hand = "右手" if scope == "right" else "双手"
    end = notes[0]["startMs"]
    for note in notes:
        start, duration, mask = note["startMs"], note["durationMs"], note["mask"]
        if (
            not _number(start)
            or not _number(duration)
            or duration <= 0
            or abs(start - end) > 1
            or not isinstance(mask, str)
            or len(mask) != 6
            or set(mask) - {"0", "1"}
        ):
            raise ValueError("音符时间或六孔指法无效")
        end = start + duration
    # Establish a fresh initial posture. A hand getting ready during the
    # count-in is not an extra transition at the start of the selected phrase.
    edges, actual, times, periods, hidden = _observed(
        samples, calibration, columns, start=notes[0]["startMs"], end=end
    )
    changes = list(_changes(notes, columns))
    expected = [event for _, _, event in changes]
    duration = sum(n["durationMs"] for n in notes if not n["rest"])
    # Keep the joint-time integral independent from the per-finger diagnostics.
    # Only events are additive: each finger is matched once using its own data.
    rows = _measure(notes, edges, times, columns)
    per_finger = {}
    matched, quality = 0, 0.0
    for finger, col in columns.items():
        selected = (edge for edge in edges if edge[1] == finger)
        parts = _measure(notes, selected, {finger[0]: times[finger[0]]}, {finger: col})
        indexed = [(i, event) for i, event in enumerate(actual) if event["finger"] == finger]
        targets = [change for change in changes if change[2]["finger"] == finger]
        hits, weight = _match(notes, parts, indexed, periods, bpm, hidden, targets)
        matched += hits
        quality += weight
        metrics = _metrics(notes, parts, duration, len(targets), hits, weight)
        if not targets:
            # A static finger provides posture evidence only.
            metrics["score"] = None
        per_finger[finger] = metrics
        for row, part in zip(rows, parts, strict=True):
            row.missed.extend(part.missed)
            row.extra.extend(part.extra)
            row.actual_indexes.extend(part.actual_indexes)
            row.offsets.extend(part.offsets)
            if part.obscured:
                row.obscured = part.obscured
                row.valid = False
            if part.valid and part.correct <= part.observed / 2:
                row.wrong_fingers.append(finger)
    details = [_detail(n, r, hand) for n, r in zip(notes, rows, strict=True)]
    report = _metrics(notes, rows, duration, len(expected), matched, quality) | {
        "reason": "",
        "expected": expected,
        "actual": actual,
        "notes": details,
        "perFinger": per_finger,
        "fingerCoverage": {f: metrics["coverage"] for f, metrics in per_finger.items()},
    }
    if not duration:
        return report | {"reason": "选段只有休止，没有可评估的音符"}
    if report["score"] is None:
        if any(r.obscured == "range" for r in rows):
            return report | {"reason": f"{hand}换指时读数连续超出标定范围，请复核手指抬落位置。"}
        if any(
            (r.sparse or r.obscured == "gap") and not n["rest"]
            for n, r in zip(notes, rows, strict=True)
        ):
            return report | {"reason": f"{hand}有音符缺少连续采样，请检查设备连接。"}
        rates = report["fingerCoverage"]
        return report | {
            "reason": "可识别指位的时长不足，本次不计总分。各指识别率为"
            + "、".join(f"{_NAMES[f]} {rate:g}%" for f, rate in rates.items())
            + "。"
        }
    return report
