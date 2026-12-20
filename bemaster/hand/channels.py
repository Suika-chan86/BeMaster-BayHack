"""Shared wireless hand layout. IDs on the wire start at one, array indices at zero."""

_LAYOUT = {
    "L": {"I": (1,), "M": (2,), "T": (5, 6)},
    "R": {"I": (1,), "M": (2,), "T": (5,)},
}


def axis_count(side: str) -> int:
    return {"L": 6, "R": 5}[side]


def finger_ids(side: str) -> dict[str, tuple[int, ...]]:
    return _LAYOUT[side]


def playing(side: str) -> tuple[int, ...]:
    return tuple(i for group in finger_ids(side).values() for i in group)


def finger_axes(finger: str) -> tuple[int, ...]:
    return tuple(i - 1 for i in finger_ids(finger[0])[finger[1]])
