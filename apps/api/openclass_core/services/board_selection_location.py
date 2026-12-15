"""Capture the exact text range explicitly selected in the local board."""
from .board_fingerprint import board_fingerprint

def _walk(node, path=()):
    if not isinstance(node, dict):
        return
    yield list(path), node
    for index, child in enumerate(node.get("content") or []):
        yield from _walk(child, (*path, index))


def _at(document, path):
    node = document.content_json
    for index in path:
        children = node.get("content") or []
        if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= len(children):
            return None
        node = children[index]
    return node if isinstance(node, dict) else None


def _text(node):
    # Each inline atom occupies one coordinate, even when its displayed LaTeX is longer.
    value, offsets = "", []
    position = 0
    for child in node.get("content") or []:
        text = child.get("text") if child.get("type") == "text" else None
        if isinstance(text, str):
            value += text
            offsets.extend(range(position, position + len(text)))
            position += len(text)
        else:
            atom = "\n" if child.get("type") == "hardBreak" else str((child.get("attrs") or {}).get("latex") or "\ufffc")
            value += atom
            offsets.extend([position] * len(atom))
            position += 1
    return value, offsets


def _normalized(value):
    text, indexes = "", []
    for index, char in enumerate(value):
        if char.isspace():
            if text and not text.endswith(" "):
                text += " "
                indexes.append(index)
        else:
            text += char
            indexes.append(index)
    return text.rstrip(), indexes[:len(text.rstrip())]


def _quote_targets(document, excerpt, before="", after="", paths=None):
    needle, _ = _normalized(excerpt)
    if not needle:
        return []
    text, coordinates = "", []
    for path, node in _walk(document.content_json):
        if node.get("type") not in {"heading", "paragraph", "codeBlock"}:
            continue
        if paths is not None and not any(path[:len(prefix)] == prefix for prefix in paths):
            continue
        value, offsets = _text(node)
        text += value + "\n\n"
        coordinates += [(path, offset) for offset in offsets] + [None, None]
    normalized, indexes = _normalized(text)
    before, _ = _normalized(before)
    after, _ = _normalized(after)
    matches, start = [], normalized.find(needle)
    while start >= 0:
        end = start + len(needle)
        score = int(bool(before) and normalized[:start].rstrip().endswith(before[-80:])) + int(bool(after) and normalized[end:].lstrip().startswith(after[:80]))
        matches.append((score, start, end))
        start = normalized.find(needle, start + 1)
    if not matches:
        return []
    best = max(item[0] for item in matches)
    winners = [item for item in matches if item[0] == best]
    if len(winners) != 1:
        return []
    _, start, end = winners[0]
    anchors = []
    for index in range(indexes[start], indexes[end - 1] + 1):
        coordinate = coordinates[index]
        if coordinate is None:
            continue
        path, offset = coordinate
        if anchors and anchors[-1]["path"] == path:
            anchors[-1]["end"] = offset + 1
        else:
            anchors.append({"path": path, "kind": "text", "start": offset, "end": offset + 1})
    return anchors




def selection_metadata(lesson_id, document, request):
    anchors = []
    for ref in request.selections or ([request.selection] if request.selection else []):
        if (ref.kind != "board" or ref.lesson_id not in (None, lesson_id)
                or ref.document_id not in (None, document.id)):
            continue
        path = ref.board_node_path
        anchors.extend(_quote_targets(document, ref.excerpt, ref.before_text, ref.after_text,
                                     [path] if path else None))
    if not 0 < len(anchors) <= 256:
        return {}
    targets = []
    for anchor in anchors:
        node = _at(document, anchor["path"])
        targets.append({**anchor, "node_hash": board_fingerprint(node),
                        "block_id": (node.get("attrs") or {}).get("blockId", "")})
    return {"board_reply_location": {"version": 1, "lesson_id": lesson_id, "document_id": document.id,
            "document_fingerprint": board_fingerprint(document.content_json), "targets": targets}}
