"""Local document tools. Never flatten unaffected editor blocks or write to storage."""
import re
from difflib import unified_diff
from copy import deepcopy
from types import SimpleNamespace
from typing import Literal

from pydantic import Field

from openclass_core.services.board_change_review import BoardValidationError, review_board_change
from openclass_core.services.diagram_policy import FIGURE_ERROR, text_figure
from openclass_core.services.existing_board.rich_patches import splice_document, UnmappedRichRange
from openclass_core.services.rich_document import (
    rebuild_document_from_content_json,
    build_document, document_changed, document_to_markdown, is_document_empty, looks_like_html_content,
)
from .lesson_math import normalize_generated_math
from .workspace import Input


class BoardAction(Input):
    quote: str = Field(default="", description="If supplied, use the user's exact current words.")


class Insert(Input):
    markdown: str = Field(min_length=1, description="Only finished new content. Omit existing paragraphs.")
    anchor: str = Field(default="", description="Optional unique paragraph or heading text to insert after.")


class Replace(Input):
    before: str = Field(min_length=1, description="Exact unique text in the current board.")
    after: str = Field(description="Replacement text or Markdown. Empty deletes the targeted text.")


class Style(Input):
    before: str = Field(min_length=1, description="Exact unique visible text to format.")
    mark: Literal["bold", "italic", "underline", "strike", "color"]
    enabled: bool = True
    color: str = Field(default="", description="For text color use #RRGGBB.")


class Write(Insert, BoardAction):
    pass


class FormatText(Style, BoardAction):
    pass


class Edit(BoardAction):
    operations: list[Replace | Style | Insert] = Field(
        min_length=1, description="Related edits in order, applied together or not at all. Use before+after to replace, before+mark to style, markdown to insert.")


def offer(work):
    work.tools["write"] = (Write, "Create, append or insert after a unique heading or paragraph.")
    work.tools["format_text"] = (FormatText, "Style specified text without replacing its content.")
    work.tools["edit"] = (Edit, "Make one local edit or a group of dependent edits to the current document.")
    from .classroom_visual import offer_visual
    offer_visual(work)


def validate_text(text, *, bound=False):
    if not text.strip() or looks_like_html_content(text):
        return "Use nonempty Markdown, not HTML."
    if text_figure(text):
        return FIGURE_ERROR
    from openclass_core.services.board_citations import validate_board_citation_pairs
    if not bound and validate_board_citation_pairs(text):
        return "Use matching citation references and definitions."


def fragment(markdown):
    # A supplied source number already identifies evidence in this turn.
    return build_document(title="", content_text=normalize_generated_math(markdown), normalize_citations=False)


def _bound_changes(work, changes):
    """Reuse the editor's citation binder. A displayed label is never a new grant."""
    from openclass_core.services.google_sources.citation_labels import bind_operation_list_citations
    from openclass_core.services.google_sources.turn_evidence import current_citation_binding, current_pdf_evidence_ids

    batch = getattr(work, "source_batch", None)
    if not batch:
        return changes, None
    citations, reserved = current_citation_binding()
    delivered = {item.id for item in batch.evidence_items}
    citations = [c for c in citations if c.evidence_id in delivered]
    fields = ["markdown" if isinstance(d, Insert) else "after" if isinstance(d, Replace) else None for _, d in changes]
    notes = []
    texts = bind_operation_list_citations(
        [getattr(d, key) if key else "" for (_, d), key in zip(changes, fields)], citations,
        reserved_labels=reserved, pdf_evidence_ids=current_pdf_evidence_ids(), document_notes=notes,
    )
    return [(name, d.model_copy(update={key: text}) if key else d)
            for (name, d), key, text in zip(changes, fields, texts)], notes


def _footnotes(nodes):
    for node in nodes:
        if node.get("type") in {"citationRef", "citationReference"}:
            yield node["attrs"]
        yield from _footnotes(node.get("content", ()))


def _fresh_labels(nodes, used):
    """Independent, unsourced fragments can each start numbering at 1."""
    from openclass_core.services.board_citations import citation_anchor_id
    labels = {}
    n = 1
    for attrs in _footnotes(nodes):
        old = attrs["label"]
        if old not in labels:
            while str(n) in used:
                n += 1
            labels[old] = str(n)
            used.add(str(n))
        label = labels[old]
        attrs.update(label=label, anchorId=citation_anchor_id(label))


def _anchor(blocks, text):
    return [b for b in blocks if b and b["type"] in ("paragraph", "heading")
            and text in "".join(c.get("text", "\ufffc") for c in b.get("content", ()))]


def _paragraphs(node):
    if node["type"] in ("paragraph", "heading"):
        yield node
    elif node["type"] not in ("codeBlock", "interactiveVisualBlock", "citationReference"):
        for child in node.get("content", ()):
            yield from _paragraphs(child)


def _unique(text, value):
    pos = text.find(value)
    return pos if pos >= 0 and text.find(value, pos + 1) < 0 else -1


def _target(tree, text):
    """Match visible text across adjacent marks, without crossing protected objects."""
    found = None
    for block in _paragraphs(tree):
        line = "".join(c.get("text", "\ufffc") for c in block.get("content", ()))
        if text not in line:
            continue
        start = _unique(line, text)
        if found or start < 0 or "\ufffc" in text:
            return None
        found = block, start, start + len(text)
    return found


def _set_mark(leaf, action):
    key = "textStyle" if action.mark == "color" else action.mark
    marks = leaf.get("marks", [])
    rest = [m for m in marks if m["type"] != key]
    if key == "textStyle":
        attrs = next((dict(m.get("attrs") or {}) for m in marks if m["type"] == key), {})
        if action.enabled:
            attrs["color"] = action.color
        else:
            attrs.pop("color", None)
        if attrs:
            rest.append({"type": key, "attrs": attrs})
    elif action.enabled:
        rest.append({"type": key})
    result = dict(leaf)
    result.pop("marks", None)
    if rest:
        result["marks"] = rest
    return result


def _inline(block, start, end, action):
    offset, output = 0, []
    for leaf in block["content"]:
        text = leaf.get("text", "\ufffc")
        lo, hi = max(0, start - offset), min(len(text), end - offset)
        offset += len(text)
        if lo >= hi:
            output.append(leaf)
            continue
        if leaf["type"] != "text" or any(m["type"] in ("link", "code") for m in leaf.get("marks", [])):
            return False
        if isinstance(action, Replace):
            if hi-lo != len(action.before) or re.search(r"[\n\r$\\*_~\x60\[\]<>|]|^#{1,6} ", action.after):
                return False
            value = text[:lo] + action.after + text[hi:]
            if not value.strip():
                return False
            output.append({**leaf, "text": value})
        else:
            marked = _set_mark(leaf, action)
            if marked == leaf:
                output.append(leaf)
                continue
            if lo:
                output.append({**leaf, "text": text[:lo]})
            output.append({**marked, "text": text[lo:hi]})
            if hi < len(text):
                output.append({**leaf, "text": text[hi:]})
    block["content"] = output
    return True


def _markdown_change(before, data):
    source = document_to_markdown(before)
    start = _unique(source, data.before)
    if start < 0 or (source.strip() == data.before.strip() and (
            len(before.content_json["content"]) > 1 or not data.after)):
        return None
    replacement = normalize_generated_math(data.after)
    patch = SimpleNamespace(start=start, end=start+len(data.before), replacement=replacement,
                            action="replace" if replacement else "delete")
    expected = source[:start] + replacement + source[patch.end:]
    try:
        return splice_document(before, source, expected, [patch], lambda t: fragment(t).content_json["content"])[0]
    except UnmappedRichRange:
        return None


def _range_issue(work, blocks, target):
    from .course_turn import _label

    count = sum("".join(n.get("text", "\ufffc") for n in block.get("content", ())).count(target)
                for block in _paragraphs({"type": "doc", "content": blocks}))
    if not count:
        reason = _label("找不到指定的原文。", "The requested text was not found.", "Texte introuvable.")
    elif count > 1:
        reason = _label(f"原文有 {count} 处匹配，请指定段落。", f"Found {count} matches. Specify the passage.",
                        f"{count} occurrences trouvées. Précisez le passage.")
    else:
        reason = _label("请缩小修改范围，避开受保护内容。", "Choose a smaller range outside protected content.",
                        "Précisez une sélection sans contenu protégé.")
    work.edit_failure = reason + _label("板书未改动。", " The board is unchanged.", " Document inchangé.")
    return reason


def receipt(before, after):
    """Report the actual change, without copying the entire document into the next prompt."""
    old, new = (document_to_markdown(d).splitlines() for d in (before, after))
    delta = unified_diff(old, new, n=0, lineterm="")
    return {"applied": True, "diff": "\n".join(delta)[:2400] or "Formatting only"}


def apply(work, name, action):
    """Apply one tool on a private tree. A rejected edit leaves earlier calls intact."""
    from openclass_core.services.google_sources.citation_labels import CitationLabelError
    from openclass_core.services.google_sources.turn_evidence import remember_document_numbering

    before = work.document
    if action.quote and (not action.quote.strip() or action.quote not in work.request.message):
        return "Use the user's exact current words."
    items = action.operations if isinstance(action, Edit) else [action]
    operations = [(name, item) for item in items]
    try:
        changes, notes = _bound_changes(work, operations)
        bound = notes is not None
    except CitationLabelError as exc:
        return str(exc)
    tree = deepcopy(before.content_json)
    blocks = tree["content"]
    if is_document_empty(before):
        blocks.clear()
    # Positions refer to the board at the start of this assistant message.
    # Inserted rows stay after their anchor even when several calls reuse it.
    order = list(work.batch_blocks if work.batch_blocks is not None else before.content_json["content"])
    if not blocks:
        order.clear()
    used = {str(a["label"]) for a in _footnotes(blocks)}
    created = []
    for name, data in changes:
        if name == "revise_visual":
            from .visual_tools import revise
            if error := revise(work, data, blocks):
                return error
            continue
        if isinstance(data, Style):
            if data.mark == "color" and data.enabled and not re.fullmatch(r"#[0-9a-fA-F]{6}", data.color):
                return "Use a six-digit hex color."
        elif isinstance(data, Insert) or data.after:
            if error := validate_text(data.markdown if isinstance(data, Insert) else data.after, bound=bound):
                return error
        target = data.anchor if isinstance(data, Insert) else data.before
        if target and target not in work.request.message and not (
                any(target in text for text in created) or any(target in text for text in work.written)
                or any(turn < work.provider_calls and (text is None or target in text) for text, turn in work.read_ranges)):
            return "Read the target passage before changing it."
        if isinstance(data, Insert):
            addition = fragment(data.markdown)
            incoming = addition.content_json["content"]
            if not bound:
                _fresh_labels(incoming, used)
            pos = len(blocks)
            while pos and blocks[pos-1]["type"] == "citationReference":
                pos -= 1
            if target:
                hits = _anchor(order, target)
                basis = order if hits else blocks
                matches = hits or _anchor(blocks, target)
                if len(matches) != 1 or not target.strip():
                    return _range_issue(work, blocks, target)
                pos = next(i+1 for i, block in enumerate(basis) if block is matches[0])
                while pos < len(order) and order[pos] is None:
                    pos += 1
            if name == "illustrate":
                from .classroom_visual import insert
                if issue := insert(work, data, addition, blocks[:pos] + incoming, pos + len(incoming)):
                    return issue
            body = [n for n in incoming if n["type"] != "citationReference"]
            blocks[pos:pos] = body
            blocks.extend(n for n in incoming if n["type"] == "citationReference")
            order[pos:pos] = [None] * len(body)
            created.append(data.markdown)
            continue
        if not target.strip():
            return "Select a nonempty target."
        location = _target(tree, target)
        if not location or not _inline(*location, data):
            if not isinstance(data, Replace):
                return _range_issue(work, blocks, target)
            current = rebuild_document_from_content_json(before, tree)
            updated = _markdown_change(current, data)
            if updated is None:
                return _range_issue(work, blocks, target)
            tree = updated.content_json
            blocks = tree["content"]
            if len(blocks) != len(order):
                order = deepcopy(blocks)
        if isinstance(data, Replace):
            created.append(data.after)
    if notes:
        # Several independent calls can cite the same verified page.
        refs = {str(b["attrs"]["label"]) for b in blocks if b["type"] == "citationReference"}
        for note in fragment("\n".join(notes)).content_json["content"]:
            if note["type"] != "citationReference" or str(note["attrs"]["label"]) not in refs:
                blocks.append(note)
    result = rebuild_document_from_content_json(before, tree)
    if not document_changed(before, result):
        return "The document is unchanged. Use chat."
    try:
        checked = review_board_change(before, result, authored=True, recover_local=True)
    except BoardValidationError as error:
        from .course_turn import _label
        work.edit_failure = _label("文档转换未通过检查，这次修改未写入。", "Document conversion failed. Edit not applied.",
                                   "Conversion impossible. Modification non appliquée.")
        return f"{work.edit_failure} ({error.issues[0].code})"
    if not document_changed(before, checked):
        return "Nothing was applied. State the unresolved problem in chat."
    if bound:
        remember_document_numbering(document_to_markdown(checked), normalize=False)
    work.document = checked
    work.written.extend(created)
    work.batch_blocks = order
