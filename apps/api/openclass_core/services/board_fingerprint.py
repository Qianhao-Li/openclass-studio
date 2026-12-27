"""Canonical fingerprint of a saved RIDOC board location."""
import hashlib
import json
import math
import struct
from typing import Any

def _semantic_attrs(value, node_type):
    result = {key: child for key, child in value.items() if key != "blockId" and child is not None and child != ""}
    defaults = {"dir": "auto"}
    defaults.update({"heading": {"level": 1}, "orderedList": {"start": 1},
        "tableCell": {"colspan": 1, "rowspan": 1}, "tableHeader": {"colspan": 1, "rowspan": 1},
        "inlineMath": {"evaluate": False}, "blockMath": {"evaluate": False}}.get(node_type, {}))
    return {key: child for key, child in result.items() if key not in defaults
            or isinstance(child, bool) != isinstance(defaults[key], bool) or child != defaults[key]}


def _fingerprint_value(value: Any):
    # IEEE-754 bytes give Python and the browser identical numeric identities.
    if value is None:
        return ["null"]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError("Invalid board number")
        return ["number", struct.pack(">d", float(value)).hex()]
    if isinstance(value, str):
        return ["string", value]
    if isinstance(value, list):
        return ["array", [_fingerprint_value(item) for item in value]]
    if isinstance(value, dict):
        items = dict(value)
        if isinstance(items.get("attrs"), dict):
            attrs = _semantic_attrs(items["attrs"], items.get("type"))
            if attrs:
                items["attrs"] = attrs
            else:
                items.pop("attrs")
        return ["object", [[key, _fingerprint_value(items[key])] for key in sorted(items)]]
    raise ValueError("Invalid board content")


def board_fingerprint(value: Any) -> str:
    raw = json.dumps(_fingerprint_value(value), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()
