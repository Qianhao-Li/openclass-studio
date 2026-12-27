"""Address rich top-level objects and individual table cells in immutable snapshots."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from difflib import SequenceMatcher
import json

from openclass_core.services.ridoc_document_actions import DocumentActionBlocked
from openclass_core.services.ridoc_v3 import content_hash

TEXT = {"paragraph", "heading", "codeBlock"}


def _identity(node, *, component=False):
    attrs = node.get("attrs")
    if not isinstance(attrs, dict):
        return None
    names = ("componentId", "blockId", "id") if component else ("blockId", "id")
    for name in names:
        value = attrs.get(name)
        if isinstance(value, str) and value.strip():
            return name, value
    return None


def needs_fields(document):
    tree = (
        document.content_json
        if hasattr(document, "content_json")
        else document.get("content_json", {})
    )
    nodes = tree.get("content", [])
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        return True
    ids = [_identity(n) for n in nodes]
    return any(n.get("type") not in TEXT for n in nodes) or len(
        [i for i in ids if i]
    ) != len({i for i in ids if i})


def _slot(kind, address, value):
    return {
        "kind": kind,
        "slot": json.dumps(address, ensure_ascii=False, separators=(",", ":")),
        "value": value,
    }


def _split(node):
    # The first assignment of a legacy blockId is independent of a change to the
    # existing component resource. Missing attrs and an empty attrs object differ.
    fields = {k: deepcopy(v) for k, v in node.items() if k not in {"content", "attrs"}}
    attrs = deepcopy(node.get("attrs", {}))
    if not isinstance(attrs, dict):
        raise DocumentActionBlocked("Invalid attributes in a structured document block")
    locator = {"present": "attrs" in node}
    if "blockId" in attrs:
        locator["blockId"] = attrs.pop("blockId")
    return [
        _slot(
            "node",
            "properties",
            {"fields": fields, "attrs": attrs, "content": "content" in node},
        ),
        _slot("locator", "blockId", locator),
    ]


def _table_cells(rows):
    return all(
        isinstance(row, dict)
        and row.get("type") == "tableRow"
        and isinstance(row.get("content"), list)
        and all(
            isinstance(c, dict) and c.get("type") in {"tableCell", "tableHeader"}
            for c in row["content"]
        )
        for row in rows
    )


def _table_tokens(rows):
    cell_ids = Counter(_identity(c) for row in rows for c in row["content"])
    row_ids = Counter(_identity(row) for row in rows)
    result = []
    for r, row in enumerate(rows):
        rid = _identity(row)
        first = _identity(row["content"][0]) if row["content"] else None
        if rid and row_ids[rid] == 1:
            row_key = ["row", *rid]
        elif first and cell_ids[first] == 1:
            row_key = ["row-first-cell", *first]
        else:
            row_key = ["position", r]
        result.append(
            _slot(
                "row",
                row_key,
                {k: deepcopy(v) for k, v in row.items() if k != "content"},
            )
        )
        for c, cell in enumerate(row["content"]):
            cid = _identity(cell)
            key = (
                ["cell", *cid]
                if cid and cell_ids[cid] == 1
                else ["position", row_key, c]
            )
            result.append(_slot("cell", key, deepcopy(cell)))
    return result


def layout(document):
    from .ridoc_range_actions import inline_tokens

    root = document.content_json
    nodes = root.get("content", [])
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        raise DocumentActionBlocked("Invalid structured document root")
    identities = [
        _identity(n, component=n.get("type") == "interactiveVisualBlock") for n in nodes
    ]
    counts = Counter(identities)
    tapes, shells, paths = {}, {}, {}
    for i, (node, identity) in enumerate(zip(nodes, identities, strict=True)):
        named = bool(identity and counts[identity] == 1)
        key = (
            "block:" + json.dumps(identity, ensure_ascii=False)
            if named
            else f"path:{i}"
        )
        kind = node.get("type")
        contents = node.get("content", [])
        if not isinstance(contents, list) or not all(
            isinstance(child, dict) for child in contents
        ):
            raise DocumentActionBlocked(
                "Invalid children in a structured document block"
            )
        tape = _split(node)
        if kind in TEXT:
            mode = "text"
            tape.extend(inline_tokens(contents))
        elif kind == "table" and _table_cells(contents):
            mode = "table"
            tape.extend(_table_tokens(contents))
        else:
            mode = "object"
            tape.append(_slot("body", "children", deepcopy(contents)))
        tapes[key], paths[key], shells[key] = tape, [i], {"type": kind, "mode": mode}
    root_hash = content_hash(
        {
            "id": document.id,
            "title": document.title,
            "page_settings": document.page_settings.model_dump(mode="json"),
            "root": {k: v for k, v in root.items() if k != "content"},
        }
    )
    structure = content_hash(
        {"version": 3, "root": root_hash, "order": list(tapes), "shells": shells}
    )
    return {
        "template": root,
        "paths": paths,
        "tapes": tapes,
        "layout_hash": structure,
        "root_hash": root_hash,
        "flat": True,
        "shells": shells,
    }


def rebuild(document, trace):
    from .ridoc_range_actions import tokens_inline
    from .rich_document import rebuild_document_from_content_json

    nodes = []
    for key in trace["block_order"]:
        block = trace["blocks"][key]
        tape = [item["value"] for item in block["tokens"]]
        if len(tape) < 2 or tape[0]["kind"] != "node" or tape[1]["kind"] != "locator":
            raise DocumentActionBlocked(
                "The retained block properties cannot be located"
            )
        spec, locator = tape[0]["value"], tape[1]["value"]
        node = deepcopy(spec["fields"])
        attrs = deepcopy(spec["attrs"])
        if "blockId" in locator:
            attrs["blockId"] = locator["blockId"]
        if attrs or locator["present"]:
            node["attrs"] = attrs
        mode = block["shell"]["mode"]
        if mode == "text":
            children = tokens_inline(tape[2:])
        elif mode == "object" and len(tape) == 3 and tape[2]["kind"] == "body":
            children = deepcopy(tape[2]["value"])
        elif mode == "table":
            children = []
            for field in tape[2:]:
                if field["kind"] == "row":
                    children.append({**deepcopy(field["value"]), "content": []})
                elif field["kind"] == "cell" and children:
                    children[-1]["content"].append(deepcopy(field["value"]))
                else:
                    raise DocumentActionBlocked(
                        "The retained table cells no longer form rows"
                    )
        else:
            raise DocumentActionBlocked(
                "The retained component cannot be reconstructed"
            )
        if spec["content"] or children:
            node["content"] = children
        nodes.append(node)
    return rebuild_document_from_content_json(
        document, {**document.content_json, "content": nodes}
    )


def changes(old, new, text_diff):
    if old == new:
        return [], []

    def address(t):
        return t["kind"], t.get("slot")

    separate = [(i, i + 1, i, i + 1) for i in range(2) if old[i] != new[i]]
    if (
        any(t["kind"] in {"text", "inline"} for t in [*old[2:], *new[2:]])
        or not old[2:]
        or not new[2:]
    ):
        edits, ambiguous = text_diff(old[2:], new[2:])
        return separate + [tuple(x + 2 for x in edit) for edit in edits], [
            {**item, "start": item["start"] + 2, "end": item["end"] + 2}
            for item in ambiguous
        ]
    left, right = list(map(address, old)), list(map(address, new))
    if left == right:
        return [(i, i + 1, i, i + 1) for i in range(len(old)) if old[i] != new[i]], []
    # An unlabelled row or cell may have moved. Its table remains independently reversible.
    if any(slot and slot.startswith('["position",') for _, slot in [*left, *right]):
        return [(0, len(old), 0, len(new))], [
            {
                "start": 0,
                "end": len(old),
                "reason": "Table structure changed without unique row or cell identities",
            }
        ]
    edits = []
    for tag, a, b, c, d in SequenceMatcher(
        None, left, right, autojunk=False
    ).get_opcodes():
        if tag != "equal":
            edits.append((a, b, c, d))
        else:
            edits.extend(
                (i, i + 1, j, j + 1)
                for i, j in zip(range(a, b), range(c, d))
                if old[i] != new[j]
            )
    return edits, []


def safe_outer_matches(old, new):
    # Crossing identity anchors imply a move. Group the moved middle and keep
    # reliably matched outer objects independent, including legacy unlabelled siblings.
    left, right = list(old["tapes"]), list(new["tapes"])

    def same(i, j):
        a, b = left[i], right[j]
        return old["shells"][a] == new["shells"][b] and (
            a == b and a.startswith("block:") or old["tapes"][a] == new["tapes"][b]
        )

    n = 0
    while n < min(len(left), len(right)) and same(n, n):
        n += 1
    tail = 0
    while tail < min(len(left), len(right)) - n and same(
        len(left) - 1 - tail, len(right) - 1 - tail
    ):
        tail += 1
    return [(i, i) for i in range(n)] + [
        (len(left) - i, len(right) - i) for i in range(tail, 0, -1)
    ]
