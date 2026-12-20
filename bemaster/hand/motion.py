"""Time manually induced finger transitions in passive 50 Hz monitor data.

The monitor verifies torque-off at acquisition. These intervals describe the
wearer's movement, not loaded servo settling time, motor settings or travel
limits. Only measured samples contribute, with no interpolation over gaps.
"""

from collections import deque
from math import isfinite
from statistics import median

from .channels import finger_axes
from .encoder import displacement
from .evaluation import _readings
from .timeline import ORDER

_DWELL = 4  # four nominal samples span 60 ms, on each end
_PERIOD_MS = 20
_MAX_MS = 2000


def _position(x):
    return type(x) in (int, float) and 0 <= x <= 4095


def _scales(calibration, finger):
    axes = (calibration or {}).get(finger[0])
    result = []
    for i in finger_axes(finger):
        if not axes or i >= len(axes) or not isinstance(axes[i], dict):
            return []
        up, down = axes[i].get("up"), axes[i].get("down")
        if not _position(up) or not _position(down):
            return []
        span = displacement(up, down)
        if not 8 <= abs(span) < 2048:
            return []
        result.append((i, up, span))
    return result


def _contiguous(a, b):
    dt = b["tMs"] - a["tMs"]
    if not 10 <= dt <= 30:
        return False
    if ("seq" in a or "seq" in b) and (
        type(a.get("seq")) is not int or type(b.get("seq")) is not int or b["seq"] != a["seq"] + 1
    ):
        return False
    if "boardMs" in a or "boardMs" in b:
        if not all(type(r.get("boardMs")) is int for r in (a, b)):
            return False
        if abs((b["boardMs"] - a["boardMs"]) % 2**32 - dt) > 2:
            return False
    return True


def _levels(row, scales):
    t = row.get("tMs")
    if type(t) not in (float, int) or not isfinite(t):
        return None
    values = _readings(row["side"], row.get("values"))
    if values is None:
        return None
    levels = tuple(displacement(up, values[i]) / span for i, up, span in scales)
    # The two active left thumb axes must move together.
    if min(levels) < -0.15 or max(levels) > 1.15 or max(levels) - min(levels) > 0.30:
        return None
    return levels


def _endpoint(window, resolution):
    if len(window) < _DWELL or window[-1][0] - window[0][0] < 50:
        return None
    for axis, step in enumerate(resolution):
        held = [p[axis] for _, p in window]
        if max(held) - min(held) > max(0.05, step):
            return None
    if all(max(p) <= 0.125 for _, p in window):
        return 0
    if all(min(p) >= 0.875 for _, p in window):
        return 1
    return None


def _measured(path, target, resolution):
    # From the last sample at the old stable endpoint to the first sample of
    # the confirmed destination dwell. The confirmation delay is not included.
    duration = path[-_DWELL][0] - path[0][0]
    if not 60 <= duration <= _MAX_MS:
        return None
    for axis, step in enumerate(resolution):
        last = path[0][0]
        best = checkpoint = None
        middle = False
        for t, coords in path:
            progress = coords[axis] if target else 1 - coords[axis]
            if best is None:
                best = checkpoint = progress
            # Reject spikes, substantial reversals and midstroke pauses.
            if progress > best + 0.5 or progress < best - max(0.08, step):
                return None
            best = max(best, progress)
            if t - last > 250:
                return None
            if progress - checkpoint >= 0.04 or progress >= 0.875:
                checkpoint, last = progress, t
            middle |= 0.25 <= progress <= 0.75
        if not middle:
            return None
    return round(duration)


def _filter(times):
    # Reject isolated extreme durations only with enough same-direction trials.
    if len(times) < 4:
        return times
    center = median(times)
    mad = median(abs(v - center) for v in times)
    limit = max(3 * _PERIOD_MS, 4.5 * mad)
    return [v for v in times if abs(v - center) <= limit]


def motion_summary(samples: list[dict], calibration: dict) -> list[dict]:
    """Return paired endpoint transitions by direction; absent evidence stays empty."""
    rows = {s: [] for s in ("L", "R")}
    for sample in samples:
        if sample.get("side") in rows:
            rows[sample["side"]].append(sample)
    summary = []
    for finger in ORDER:
        times = ([], [])
        scales = _scales(calibration, finger)
        if scales:
            resolution = [1 / abs(span) for _, _, span in scales]
            previous = origin = None
            dwell = deque(maxlen=_DWELL)
            path = []
            for sample in rows[finger[0]]:
                levels = _levels(sample, scales)
                if levels is None or (previous is not None and not _contiguous(previous, sample)):
                    dwell.clear()
                    path.clear()
                    previous = None
                if levels is None:
                    continue
                previous = sample
                point = (sample["tMs"], levels)
                dwell.append(point)
                if path:
                    path.append(point)
                    if point[0] - path[0][0] > _MAX_MS + 100:
                        path.clear()
                target = _endpoint(dwell, resolution)
                if target is not None:
                    if path and target != origin:
                        ms = _measured(path, target, resolution)
                        if ms is not None:
                            times[target].append(ms)
                    origin = target
                    path = [point]
        summary.append({"finger": finger, "upMs": _filter(times[0]), "downMs": _filter(times[1])})
    return summary
