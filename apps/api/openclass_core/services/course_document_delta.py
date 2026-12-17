"""Describe precise changes between two serialized board snapshots on the wire."""
from pydantic_core import to_json


def _common_length(left: str, right: str, limit: int, *, suffix: bool = False) -> int:
    low, high = 0, limit
    while low < high:
        mid = (low + high + 1) // 2
        same = left[-mid:] == right[-mid:] if suffix else left[:mid] == right[:mid]
        if same:
            low = mid
        else:
            high = mid - 1
    return low


def board_changes(old: dict, new: dict) -> list[dict]:
    edits = []

    def compare(left, right, path):
        if type(left) is type(right):
            if isinstance(left, dict) and left.keys() == right.keys():
                for key, child in right.items():
                    compare(left[key], child, [*path, key])
                return
            if isinstance(left, list) and len(left) == len(right):
                for index, (before, after) in enumerate(zip(left, right)):
                    compare(before, after, [*path, index])
                return
            if left == right:
                return
            if isinstance(left, str) and len(right) >= 128:
                limit = min(len(left), len(right))
                prefix = _common_length(left, right, limit)
                suffix = _common_length(left, right, limit - prefix, suffix=True)
                if prefix + suffix > 64:
                    edits.append({"path": path, "prefix": prefix, "suffix": suffix,
                                  "insert": right[prefix:len(right) - suffix]})
                    return
        edits.append({"path": path, "value": right})

    compare(old, new, [])
    return edits


def encode_board(previous: tuple[str, dict] | None, value: dict, encoded_size: int):
    if previous is None or encoded_size < 2048:
        return value
    key, old = previous
    delta = {"base": key, "edits": board_changes(old, value)}
    return delta if len(to_json(delta)) + 128 < encoded_size * 0.8 else value
