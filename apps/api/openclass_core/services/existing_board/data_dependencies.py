"""Calculations and reviewed explanations that refer to stable cells in one board."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re

from openclass_core.services.interactive_visuals.table_cells import _cell, _VALUE
from openclass_core.services.rich_document import rebuild_document_from_content_json

FORMULA = "dataFormula"
REVIEW = "dataReview"


def _walk(node):
    yield node
    for child in node.get("content", []):
        yield from _walk(child)


def _index(tree):
    result, duplicates = {}, set()
    for node in _walk(tree):
        key = node.get("attrs", {}).get("blockId")
        if isinstance(key, str) and key:
            if key in result:
                duplicates.add(key)
            result[key] = node
    for key in duplicates:
        result.pop(key)
    return result


def _number(raw):
    match = _VALUE.fullmatch(raw or "")
    if not match:
        return None
    value = Decimal(match[1].replace(",", "").replace("−", "-"))
    return (
        value
        if value.is_finite() and -30 <= value.as_tuple().exponent <= 30 and abs(value) < 10**30
        else None
    )


def _calculate(before, after, operation):
    if before is None or after is None:
        return None
    if operation == "difference":
        return after - before
    if operation == "percent_change" and before:
        return (after - before) / before * 100
    return None


def _display(cell, value, places):
    items = cell.get("content", [])
    if len(items) != 1 or items[0].get("type") != "paragraph":
        return False
    leaves = items[0].get("content", [])
    if len(leaves) != 1 or leaves[0].get("type") != "text":
        return False
    old = leaves[0]["text"]
    match = _VALUE.fullmatch(old.strip())
    if not match:
        return False
    if value is None:
        return False
    rounded = value.quantize(Decimal(1).scaleb(-places))
    rendered = format(rounded, "f")
    if rounded > 0 and old.startswith("+"):
        rendered = "+" + rendered
    if "−" in old:
        rendered = rendered.replace("-", "−")
    leaves[0]["text"] = re.sub(re.escape(match[1]), lambda _: rendered, old, count=1)
    return True


def _signature(index, keys):
    readings = [(k, _cell(index[k])) for k in keys if k in index]
    if len(readings) != len(keys) or any(v is None for _, v in readings):
        return None
    return sha256(json.dumps(readings, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def reconcile_dependencies(before, after):
    """A hand edit recomputes declared arithmetic and flags prose that needs a new reading."""
    old = _index(before.content_json)
    if not any(n.get("attrs", {}).get(FORMULA) or n.get("attrs", {}).get(REVIEW) for n in old.values()):
        return after
    tree = deepcopy(after.content_json)
    current = _index(tree)
    table_indices = {}
    for key, previous in old.items():
        if key not in current:
            continue
        node = current[key]
        meta = previous.get("attrs", {}).get(FORMULA)
        if not isinstance(meta, Mapping) or meta.get("version") != 1:
            continue
        refs = meta.get("inputs")
        places = meta.get("places")
        if (
            not isinstance(refs, list)
            or len(refs) != 2
            or not all(isinstance(k, str) for k in refs)
            or type(places) is not int
            or not 0 <= places <= 30
        ):
            continue
        table_key = meta.get("table")
        if not isinstance(table_key, str):
            continue
        table = current.get(table_key)
        if table_key not in table_indices:
            table_indices[table_key] = _index(table) if table and table.get("type") == "table" else {}
        same_table = table_indices[table_key]
        attrs = node.setdefault("attrs", {})
        if (
            key not in same_table
            or not all(k in same_table and k in old for k in refs)
            or any(old[k].get("type") not in {"tableHeader", "tableCell"} for k in refs)
        ):
            attrs.pop(FORMULA, None)
            continue
        previous_values = [_number(_cell(old[k])) for k in refs]
        values = [_number(_cell(same_table[k])) for k in refs]
        previous_output = _number(_cell(previous))
        manual = _number(_cell(node))
        try:
            expected = _calculate(*previous_values, meta.get("op"))
            new_value = _calculate(*values, meta.get("op"))
            quantum = Decimal(1).scaleb(-places)
            if (
                expected is None
                or new_value is None
                or expected.quantize(quantum) != previous_output
                or manual not in {previous_output, new_value.quantize(quantum)}
            ):
                attrs.pop(FORMULA, None)
                attrs["bindingStatus"] = "snapshot"
                continue
            attrs[FORMULA] = deepcopy(meta)
            if (
                values != previous_values
                and manual != new_value.quantize(quantum)
                and not _display(node, new_value, places)
            ):
                attrs.pop(FORMULA, None)
                attrs["bindingStatus"] = "snapshot"
        except InvalidOperation:
            attrs.pop(FORMULA, None)
            attrs["bindingStatus"] = "snapshot"
    for key, previous in old.items():
        meta = previous.get("attrs", {}).get(REVIEW)
        if key not in current or not isinstance(meta, dict) or meta.get("version") != 1:
            continue
        refs = meta.get("inputs")
        if not isinstance(refs, list) or not refs or not all(isinstance(k, str) for k in refs):
            continue
        node = current[key]
        attrs = node.setdefault("attrs", {})
        attrs[REVIEW] = deepcopy(meta)
        if _signature(current, refs) != meta.get("reviewed"):
            attrs["bindingStatus"] = "review"
        elif attrs.get("bindingStatus") == "review":
            attrs.pop("bindingStatus")
    return after if tree == after.content_json else rebuild_document_from_content_json(after, tree)


def export_data_notes(document):
    """Append visible notes on the export copy, keeping relative reading-view paths intact."""

    words = {
        "zh-CN": {"review": "数据已更新，需复核解释", "snapshot": "已保留原数值快照"},
        "en": {"review": "Data changed. Review this explanation.", "snapshot": "Saved data snapshot"},
        "fr": {
            "review": "Données modifiées. Vérifiez cette explication.",
            "snapshot": "Instantané des données",
        },
    }
    labels = words["en"]
    notes = []
    for node in _walk(document.content_json):
        attrs = node.get("attrs", {})
        status = attrs.get("bindingStatus")
        label = labels.get(status) if isinstance(status, str) else None
        if label:
            name = attrs.get("title") or " ".join(
                n["text"] for n in _walk(node) if n.get("type") == "text"
            )
            text = f"{label} ({name[:120]})" if name else label
            notes.append({"type": "paragraph", "content": [{"type": "text", "text": text}]})
    if not notes:
        return document
    tree = document.content_json
    return rebuild_document_from_content_json(document, {**tree, "content": [*tree["content"], *notes]})
