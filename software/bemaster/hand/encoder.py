"""Signed, single-turn sensor offsets. Never use these as drive targets."""


def displacement(start: float, end: float) -> int | float:
    return (end - start + 2048) % 4096 - 2048
