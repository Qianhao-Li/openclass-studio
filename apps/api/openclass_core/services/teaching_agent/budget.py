"""Bounds for the separate section repair workflow."""
import os


def _limit(name: str, default: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    return max(1, min(maximum, value))


def repair_rounds() -> int:
    return _limit("OPENCLASS_TEACHING_REPAIR_ROUNDS", 3, 6)
