"""Evaluate declared cell dependencies and review decisions within one board revision."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from decimal import Decimal, DecimalException, localcontext
from graphlib import CycleError, TopologicalSorter
from hashlib import sha256
import json
import unicodedata

from openclass_core.services.interactive_visuals.table_cells import (
    _cell,
    _VALUE,
    split_label,
)
from .data_dependencies import _display, _index, _number, _signature, _walk


def cells_by_table(tree):
    tables = [n for n in _walk(tree) if n.get("type") == "table"]
    counts = Counter(
        k for n in tables if isinstance(k := n.get("attrs", {}).get("blockId"), str)
    )
    result = {}
    for table in tables:
        key = table.get("attrs", {}).get("blockId")
        if not isinstance(key, str) or not key or counts[key] != 1:
            continue
        rows = [r.get("content", []) for r in table.get("content", [])]
        duplicates = set()
        for row, cells in enumerate(rows):
            for col, cell in enumerate(cells):
                cid = cell.get("attrs", {}).get("blockId")
                if (
                    not isinstance(cid, str)
                    or not cid
                    or cell.get("type") not in {"tableCell", "tableHeader"}
                ):
                    continue
                pair = (key, cid)
                if pair in result:
                    duplicates.add(pair)
                    continue
                header = _cell(rows[0][col]) if col < len(rows[0]) else None
                label = _cell(cells[0]) or ""
                result[pair] = (cell, header or "", label)
        for pair in duplicates:
            result.pop(pair, None)
    return result


def reading(entry):
    if entry is None:
        return None
    node, header, _ = entry
    raw = _cell(node)
    if not isinstance(raw, str):
        return None
    match = _VALUE.fullmatch(raw.strip())
    if not match:
        return None
    _, header_unit = split_label(header)
    unit = unicodedata.normalize("NFKC", match[2] or header_unit)
    if match[2] and header_unit and unit != unicodedata.normalize("NFKC", header_unit):
        return None
    number = _number(raw)
    return (number, unit) if number is not None else None


def ref_key(ref):
    if not isinstance(ref, dict):
        return None
    table, cell = ref.get("table"), ref.get("cell")
    if not all(isinstance(v, str) and 0 < len(v) <= 200 for v in (table, cell)):
        return None
    return table, cell


def observed(ref, cells):
    value = reading(cells.get(ref_key(ref)))
    if not value or ("unit" in ref and ref["unit"] != value[1]):
        return None
    return value


def calculate(op, values):
    if not isinstance(op, str) or not 2 <= len(values) <= 32:
        return None
    with localcontext() as ctx:
        ctx.prec = 76
        if op in {"sum", "mean"}:
            total = sum(values, Decimal(0))
            return total if op == "sum" else total / len(values)
        if op == "product":
            result = Decimal(1)
            for v in values:
                result *= v
            return result
        if len(values) != 2:
            return None
        a, b = values
        if op == "difference":
            return b - a
        if op == "ratio" and b:
            return a / b
        if op == "percent_change" and a:
            return (b - a) / a * 100
    return None


def formula_inputs(rule):
    refs = rule.get("inputs")
    if not isinstance(refs, list) or not 2 <= len(refs) <= 32:
        return []
    if rule.get("version") == 1 and len(refs) == 2:
        refs = [{"table": rule.get("table"), "cell": cell} for cell in refs]
    if rule.get("version") not in (1, 2) or any(not ref_key(ref) for ref in refs):
        return []
    return refs


def evaluated(rule, cells):
    refs = formula_inputs(rule)
    inputs = [observed(ref, cells) for ref in refs]
    digits = rule.get("places")
    if (
        not refs
        or any(v is None for v in inputs)
        or type(digits) is not int
        or not 0 <= digits <= 30
    ):
        return None
    if (
        rule.get("version") == 2
        and rule.get("op") in {"sum", "mean", "difference", "percent_change"}
        and len({v[1] for v in inputs}) != 1
    ):
        return None
    if (
        rule.get("version") == 2
        and rule.get("op") in {"sum", "mean", "difference"}
        and rule.get("unit") != inputs[0][1]
    ):
        return None
    try:
        with localcontext() as ctx:
            ctx.prec = 76
            value = calculate(rule.get("op"), [v[0] for v in inputs])
            if value is None or not value.is_finite() or abs(value) >= 10**30:
                return None
            return value.quantize(Decimal(1).scaleb(-digits))
    except DecimalException:
        return None


def arranged(rules):
    sorter = TopologicalSorter(
        {
            k: {ref_key(ref) for ref in formula_inputs(rule)} & rules.keys()
            for k, rule in rules.items()
        }
    )
    try:
        sorter.prepare()
    except CycleError:
        pass
    ordered = []
    while sorter.is_active():
        ready = sorter.get_ready()
        if not ready:
            break
        ordered.extend(ready)
        sorter.done(*ready)
    return ordered, rules.keys() - set(ordered)


def fingerprint(refs, cells):
    if (
        not isinstance(refs, list)
        or not 1 <= len(refs) <= 128
        or any(not ref_key(ref) for ref in refs)
    ):
        return None, []
    values, labels = [], []
    for ref in refs:
        key = ref_key(ref)
        v = observed(ref, cells)
        if v is None:
            return None, []
        cell, header, row = cells[key]
        raw = _cell(cell)
        values.append([*key, raw, v[1]])
        labels.append(" · ".join(s for s in (row[:48], header[:64], raw) if s))
    return sha256(
        json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest(), labels


def reconcile_graph(before, after):
    old, current = cells_by_table(before), cells_by_table(after)
    rules = {
        k: entry[0]["attrs"]["dataFormula"]
        for k, entry in old.items()
        if isinstance(entry[0].get("attrs", {}).get("dataFormula"), dict)
    }
    ordered, failed = arranged(rules)
    for key in ordered:
        rule = rules[key]
        original, candidate = reading(old[key]), reading(current.get(key))
        baseline, recomputed = evaluated(rule, old), evaluated(rule, current)
        target_unit = rule.get("unit") if rule.get("version") == 2 else None
        if (
            not original
            or not candidate
            or baseline is None
            or recomputed is None
            or rule.get("table") != key[0]
            or any(
                ref_key(ref) in failed
                or current.get(ref_key(ref), ({},))[0]
                .get("attrs", {})
                .get("bindingStatus")
                == "snapshot"
                for ref in formula_inputs(rule)
            )
            or (
                target_unit is not None
                and (original[1] != target_unit or candidate[1] != target_unit)
            )
            or original[0] != baseline
            or candidate[0] not in {baseline, recomputed}
        ):
            failed.add(key)
            continue
        node = current[key][0]
        if candidate[0] != recomputed:
            with localcontext() as ctx:
                ctx.prec = 76
                if not _display(node, recomputed, rule["places"]):
                    failed.add(key)
                    continue
        node.setdefault("attrs", {})["dataFormula"] = deepcopy(rule)
    for key in failed:
        if key in current:
            attrs = current[key][0].setdefault("attrs", {})
            attrs.pop("dataFormula", None)
            attrs["bindingStatus"] = "snapshot"
    return failed


def update_reviews(before, after, failed, load=None):
    old, now, cells = _index(before), _index(after), cells_by_table(after)
    for key, previous in old.items():
        rule = previous.get("attrs", {}).get("dataReview")
        if key not in now or not isinstance(rule, dict):
            continue
        node = now[key]
        attrs = node.setdefault("attrs", {})
        proposed = attrs.get("dataReview")
        confirmations = proposed.get("accept", {}) if isinstance(proposed, dict) else {}
        if not isinstance(confirmations, dict):
            confirmations = {}
        revised = deepcopy(rule)
        if rule.get("version") == 1:
            refs = rule.get("inputs", [])
            if (
                not isinstance(refs, list)
                or not refs
                or not all(isinstance(k, str) for k in refs)
            ):
                continue
            sig = _signature(now, refs)
            readable = [_cell(now[k]) or "" for k in refs if k in now][:128]
            if any(cid in refs for _, cid in failed):
                sig = None
            pending = sig is None or sig != rule.get("reviewed")
            if (
                pending
                and sig
                and sig == rule.get("pending") == confirmations.get("group")
            ):
                revised["reviewed"] = sig
                pending = False
            if pending:
                revised.update(pending=sig or "unresolved", readings=readable)
            else:
                revised.pop("pending", None)
                revised.pop("readings", None)
        elif rule.get("version") == 2 and isinstance(rule.get("entries"), list):
            if not 1 <= len(rule["entries"]) <= 128 or any(
                not isinstance(entry, dict) or not isinstance(entry.get("id"), str)
                for entry in rule["entries"]
            ):
                continue
            pending = False
            questions = None
            component_replaced = previous.get("attrs", {}).get(
                "artifactHash"
            ) != attrs.get("artifactHash")
            if (
                load
                and component_replaced
                and any("questionKey" in entry for entry in rule["entries"])
            ):
                from .data_dependencies import question_key

                try:
                    resource = load(attrs["artifactHash"])
                    spec = getattr(resource, "spec", None)
                    if (
                        spec
                        and spec.engine == "activity"
                        and isinstance(spec.payload, dict)
                    ):
                        questions = [
                            (
                                question_key(q),
                                str(q.get("prompt", ""))[:140],
                                q.get("id"),
                            )
                            for q in spec.payload.get("questions", [])
                        ]
                except (KeyError, TypeError, ValueError):
                    pass
            for entry in revised["entries"]:
                refs = entry.get("inputs")
                sig, labels = fingerprint(refs, cells)
                if sig and any(ref_key(ref) in failed for ref in refs):
                    sig = None
                if component_replaced and "questionKey" in entry:
                    entry.pop("candidateQuestion", None)
                    matches = [
                        i
                        for i, q in enumerate(questions or [])
                        if q[0] == entry["questionKey"]
                    ]
                    if len(matches) == 1:
                        entry["question"] = matches[0]
                        entry.pop("targetChanged", None)
                    else:
                        entry["targetChanged"] = True
                        qid = entry.get("questionId")
                        matches = [
                            i
                            for i, q in enumerate(questions or [])
                            if qid and q[2] == qid
                        ]
                        i = (
                            (matches[0] if len(matches) == 1 else None)
                            if qid
                            else entry.get("question")
                        )
                        if questions and type(i) is int and 0 <= i < len(questions):
                            entry["question"] = i
                            entry["candidateQuestion"] = list(questions[i][:2])
                candidate = entry.get("candidateQuestion")
                token = sig or "unresolved"
                if entry.get("targetChanged"):
                    token = (
                        sha256((sig + candidate[0]).encode()).hexdigest()
                        if sig
                        and isinstance(candidate, list)
                        and len(candidate) == 2
                        and isinstance(candidate[0], str)
                        else "unresolved"
                    )
                if token != "unresolved" and token == entry.get(
                    "pending"
                ) == confirmations.get(entry["id"]):
                    entry["reviewed"] = sig
                    if entry.pop("targetChanged", False):
                        entry["questionKey"], entry["label"] = entry.pop(
                            "candidateQuestion"
                        )
                if (
                    sig is None
                    or sig != entry.get("reviewed")
                    or entry.get("targetChanged")
                ):
                    pending = True
                    entry.update(pending=token, readings=labels)
                else:
                    entry.pop("pending", None)
                    entry.pop("readings", None)
        else:
            continue
        revised.pop("accept", None)
        attrs["dataReview"] = revised
        if pending:
            attrs["bindingStatus"] = "review"
        elif attrs.get("bindingStatus") == "review":
            attrs.pop("bindingStatus")
