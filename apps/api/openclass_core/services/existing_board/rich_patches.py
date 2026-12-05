"""Apply authorized Markdown coordinates to the saved editor tree.

Markdown is a projection. A block that is outside the edit is copied from the
original tree, including nodes that have an empty Markdown representation.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import uuid4

from openclass_core.models import BoardDocument
from openclass_core.services.rich_document import _markdown_blocks, rebuild_document_from_content_json

Node = dict[str, Any]


class Patch(Protocol):
    start: int
    end: int
    replacement: str
    action: str


class UnmappedRichRange(ValueError):
    """The Markdown range cannot uniquely identify a lossless structural edit."""


@dataclass(frozen=True)
class Block:
    start: int
    end: int
    node: Node


def _blocks(nodes: Sequence[Node], markdown: str) -> list[Block]:
    # Use the same separators and trim as document_to_markdown. Searching for
    # node text would confuse identical paragraphs and discard empty blocks.
    result = []
    parts = []
    length = 0
    for node in nodes:
        lines = _markdown_blocks([node])
        if parts and lines:
            length += 2
        start = length
        length += len("\n\n".join(lines))
        parts.extend(lines)
        result.append(Block(start, length, node))
    raw = "\n\n".join(parts)
    if raw.strip() != markdown:
        raise UnmappedRichRange("The saved editor tree does not match the source projection")
    trim = len(raw) - len(raw.lstrip())

    def position(offset: int) -> int:
        return max(0, min(len(markdown), offset - trim))

    return [Block(position(b.start), position(b.end), b.node) for b in result]


def _markdown(node: Node) -> str:
    return "\n\n".join(_markdown_blocks([node])).strip()


def _text_runs(node: Node):
    for index, child in enumerate(node.get("content", [])):
        if child["type"] == "text":
            yield node, index, child
        else:
            yield from _text_runs(child)


@dataclass(frozen=True)
class TextRange:
    start: int
    end: int
    run: int
    leading_trim: int = 0

    def offset(self, position: int) -> int:
        return position - self.start + self.leading_trim


def _projected_runs(node: Node, text: str) -> list[TextRange]:
    """Locate text through the production serializer, including table escaping and mark delimiters."""
    marked = deepcopy(node)
    nonce = uuid4().hex
    markers = []
    for i, (_, _, leaf) in enumerate(_text_runs(marked)):
        value = leaf["text"]
        left, right = len(value) - len(value.lstrip()), len(value.rstrip())
        if right <= left:
            continue
        opening, closing = f"oc{nonce}a{i}z", f"oc{nonce}b{i}z"
        leaf["text"] = value[:left] + opening + value[left:right] + closing + value[right:]
        markers.append((i, value, left, right, opening, closing))

    encoded = _markdown(marked)
    ranges = []
    cursor = removed = 0
    parts = []
    for index, value, left, right, opening, closing in markers:
        a = encoded.find(opening, cursor)
        b = encoded.find(closing, a + len(opening)) if a >= 0 else -1
        if a < 0 or b < 0:
            return []
        inner = encoded[a + len(opening) : b]
        parts.extend((encoded[cursor:a], inner))
        first = a - removed - left
        if first >= 0 and text[first : first + len(value)] == value:
            ranges.append(TextRange(first, first + len(value), index))
        elif inner == value[left:right]:
            ranges.append(TextRange(first + left, first + right, index, left))
        cursor = b + len(closing)
        removed += len(opening) + len(closing)
    return ranges if "".join([*parts, encoded[cursor:]]) == text else []


def _replacement_runs(parent: Node, text: str, parse, common_marks: list) -> list[Node] | None:
    if not text:
        return []
    if parent["type"] == "codeBlock" or not text.strip():
        nodes = [{"type": "text", "text": text}]
    else:
        fragment = parse(text)
        if len(fragment) != 1 or fragment[0]["type"] != "paragraph" or "\n" in text:
            return None
        nodes = deepcopy(fragment[0].get("content", []))
        leading = text[: len(text) - len(text.lstrip())]
        trailing = text[len(text.rstrip()) :]
        if leading:
            nodes.insert(0, {"type": "text", "text": leading})
        if trailing:
            nodes.append({"type": "text", "text": trailing})
    for child in nodes:
        if child["type"] in {"text", "inlineMath"}:
            marks = list(child.get("marks", []))
            existing = {m["type"] for m in marks}
            marks.extend(deepcopy(m) for m in common_marks if m["type"] not in existing)
            if marks:
                child["marks"] = marks
    return nodes


def _inline_edit(node: Node, text: str, start: int, end: int, replacement: str, parse) -> Node | None:
    ranges = _projected_runs(node, text)
    left = next((r for r in ranges if r.start <= start < r.end), None)
    right = next((r for r in reversed(ranges) if r.start < end <= r.end), None)
    if left is None or right is None:
        return None
    result = deepcopy(node)
    runs = list(_text_runs(result))
    parent, first, old_start = runs[left.run]
    other_parent, last, old_end = runs[right.run]
    if parent is not other_parent or first > last:
        return None

    siblings = parent["content"][first : last + 1]
    common = [m for m in old_start.get("marks", []) if all(m in s.get("marks", []) for s in siblings)]
    additions = _replacement_runs(parent, replacement, parse, common)
    if additions is None:
        return None
    prefix = old_start["text"][: left.offset(start)]
    suffix = old_end["text"][right.offset(end) :]
    if prefix:
        additions.insert(0, {**old_start, "text": prefix})
    if suffix:
        additions.append({**old_end, "text": suffix})
    merged = []
    for item in additions:
        previous = merged[-1] if merged else {}
        if item["type"] == previous.get("type") == "text" and (
            {k: v for k, v in item.items() if k != "text"}
            == {k: v for k, v in previous.items() if k != "text"}
        ):
            previous["text"] += item["text"]
        else:
            merged.append(item)
    parent["content"][first : last + 1] = merged
    return result if _markdown(result) == text[:start] + replacement + text[end:] else None


def splice_document(
    original: BoardDocument,
    markdown: str,
    expected: str,
    patches: Sequence[Patch],
    parse: Callable[[str], list[Node]],
) -> tuple[BoardDocument, list[int]]:
    tree = original.content_json
    nodes = tree.get("content", [])
    # Older inputs can have just the default JSON paragraph and an HTML or text body.
    if markdown and nodes in ([], [{"type": "paragraph"}], [{"type": "paragraph", "content": []}]):
        from openclass_core.services.rich_document import html_to_tiptap_doc

        nodes = (
            html_to_tiptap_doc(original.content_html)["content"]
            if original.content_html.strip() and original.content_html.strip() != "<p></p>"
            else parse(markdown)
        )
    output: list[Node] = []
    authored: list[int] = []
    cursor = 0

    def add_fragment(value: str) -> None:
        if value.strip():
            added = parse(value)
            authored.extend(range(len(output), len(output) + len(added)))
            output.extend(added)

    for block in _blocks(nodes, markdown):
        start, end = block.start, block.end
        overlaps = [
            p
            for p in patches
            if start < p.end and p.start < end or p.start == p.end and start < p.start < end
        ]
        shift = sum(len(p.replacement) - (p.end - p.start) for p in patches if p.end <= start)
        mapped = start + shift
        node = block.node
        text = markdown[start:end]
        if overlaps:
            # An empty block inside an authorized deletion belongs to the deleted range.
            if not text:
                continue
            if any(p.action == "delete" and p.start <= start and p.end >= end for p in overlaps):
                continue
            candidate = node
            for patch in sorted(overlaps, key=lambda p: p.start, reverse=True):
                if patch.start < start or patch.end > end:
                    candidate = None
                else:
                    candidate = _inline_edit(
                        candidate,
                        text,
                        patch.start - start,
                        patch.end - start,
                        patch.replacement,
                        parse,
                    )
                if candidate is None:
                    break
                text = _markdown(candidate)
            if candidate is None:
                fully_replaced = any(p.start <= start and p.end >= end for p in overlaps)
                if not fully_replaced and parse(markdown[start:end]) != [node]:
                    raise UnmappedRichRange(
                        "A partial edit cannot preserve all unselected rich content"
                    )
                continue
            node = candidate
        if mapped < cursor or expected[mapped : mapped + len(text)] != text:
            raise UnmappedRichRange("An original block has no exact destination in the edited document")
        add_fragment(expected[cursor:mapped])
        output.append(deepcopy(node))
        cursor = mapped + len(text)
    add_fragment(expected[cursor:])
    if not output:
        output = [{"type": "paragraph"}]
    result = rebuild_document_from_content_json(original, {**tree, "content": output})
    return result, authored
