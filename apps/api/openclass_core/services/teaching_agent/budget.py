"""Shared limits on autonomous work. Units are provider calls or draft revisions."""
import os


def _limit(name: str, default: int, maximum: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        value = default
    return max(1, min(maximum, value))


def repair_rounds() -> int:
    return _limit("OPENCLASS_TEACHING_REPAIR_ROUNDS", 3, 6)


def model_calls() -> int:
    return _limit("OPENCLASS_TEACHING_MODEL_CALLS", 8, 24)


def tool_calls() -> int:
    return _limit("OPENCLASS_TEACHING_TOOL_CALLS", 24, 64)
