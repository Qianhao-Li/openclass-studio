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


def question_key(question):
    record = {k: question.get(k, "") for k in ("prompt", "choices", "answer", "explanation")}
    return sha256(json.dumps(record, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def reconcile_dependencies(before, after, *, load=None):
    """Evaluate declared arithmetic in dependency order and expose pending reviews."""
    if not any(n.get("attrs", {}).get(FORMULA) or n.get("attrs", {}).get(REVIEW) for n in _walk(before.content_json)):
        return after
    from .calculation_graph import reconcile_graph, update_reviews

    tree = deepcopy(after.content_json)
    failed = reconcile_graph(before.content_json, tree)
    update_reviews(before.content_json, tree, failed, load)
    return after if tree == after.content_json else rebuild_document_from_content_json(after, tree)


def export_data_notes(document):
    """Append visible notes on the export copy, keeping relative reading-view paths intact."""

    words = {
        "zh-CN": {"review": "数据已更新，需复核解释", "snapshot": "已保留原数值快照", "partial": "部分系列已保留为快照"},
        "en": {"review": "Data changed. Review this explanation.", "snapshot": "Saved data snapshot", "partial": "Some series are snapshots"},
        "fr": {
            "review": "Données modifiées. Vérifiez cette explication.",
            "snapshot": "Instantané des données", "partial": "Certaines séries sont des instantanés",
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
