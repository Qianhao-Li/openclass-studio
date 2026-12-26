"""Local document tools. Never flatten unaffected editor blocks or write to storage."""
import re
from copy import deepcopy
from types import SimpleNamespace
from typing import Literal

from pydantic import Field

from openclass_core.services.board_change_review import review_board_change
from openclass_core.services.diagram_policy import FIGURE_ERROR, text_figure
from openclass_core.services.existing_board.rich_patches import splice_document, UnmappedRichRange
from openclass_core.services.rich_document import (
    rebuild_document_from_content_json,
    build_document, document_changed, document_to_markdown, is_document_empty, looks_like_html_content,
)
from .lesson_math import normalize_generated_math
from .workspace import Input


class BoardAction(Input):
    reply: str = Field(min_length=1, description="One concise answer for chat. Use the same answer for grouped changes.")
    quote: str = Field(default="", description="If supplied, use the user's exact current words.")


class Write(BoardAction):
    markdown: str = Field(min_length=1, description="Only finished new content. Omit existing paragraphs.")
    anchor: str = Field(default="", description="Optional unique paragraph or heading text to insert after.")


class Edit(BoardAction):
    before: str = Field(min_length=1, description="Exact unique text in the current board.")
    after: str = Field(description="Replacement text or Markdown. Empty deletes the targeted text.")


class FormatText(BoardAction):
    before: str = Field(min_length=1, description="Exact unique visible text to format.")
    mark: Literal["bold", "italic", "underline", "strike", "color"]
    enabled: bool = True
    color: str = Field(default="", description="For text color use #RRGGBB.")


# Only a standalone opt-out removes the tools. Pi interprets quotes and scoped instructions.
_NO_WRITE = re.compile(
    r"(?:(?:我们|请|这轮|这一轮|先|暂时|现在|本次|这次|这回|就|还是|你|咱们|本轮)\s*)*"
    r"(?:先聊(?:聊|一下)?|(?:只|仅)(?:在)?(?:聊天|讨论|回答|聊聊|聊一下|聊|解释|在左侧)(?:回答|一下)?|"
    r"(?:先|暂)?(?:不要|别|不|不用|禁止|请勿|不许|无需|不必)(?:再|去|直接|做任何|做)?"
    r"(?:写入?|生成|动|修改|改|改动|更改|改变|编辑|更新|起草|开发)(?:右侧|我的|这个|当前|这份)?(?:文档|板书|讲义|正文|内容|代码|工作)?|"
    r"(?:板书|文档|讲义|正文)(?:暂时|先)?(?:保持不变|保持原样|维持原样|不动|不要改|不用修改)|"
    r"(?:chat only|only (?:answer|discuss)|read.only|(?:do not|don't|never) (?:draft|write|edit|modify|change|touch)(?: (?:the )?(?:board|document))?))",
    re.I,
)


def read_only(message):
    # Examples may contain complete commands, including punctuation.
    message = re.sub(r'「[^」]*」|『[^』]*』|“[^”]*”|«[^»]*»|"[^"\n]*"|`[^`]*`', "…", message)
    return any(_NO_WRITE.fullmatch(part.strip()) for part in re.split(r"[，。！？；,;.!?\n]", message))


def offer(work):
    work.tools["write"] = (Write, "Create, append or insert after a unique heading or paragraph. Include a chat reply.")
    if not is_document_empty(work.document):
        work.tools["format_text"] = (FormatText, "Style specified text without replacing its content.")
        work.tools["edit"] = (Edit, "Replace one unique region of the existing document, preserving other blocks.")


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
    fields = ["markdown" if isinstance(d, Write) else "after" if isinstance(d, Edit) else None for _, d in changes]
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


def _insertions(doc, additions, bound):
    """Resolve all destinations before inserting. Equal positions retain request order."""
    tree = deepcopy(doc.content_json)
    blocks = [] if is_document_empty(doc) else tree["content"]
    used = {str(a["label"]) for a in _footnotes(blocks)}
    slots, notes = {}, []
    last = len(blocks)
    while last and blocks[last - 1]["type"] == "citationReference":
        last -= 1
    for anchor, incoming in additions:
        pos = last
        if anchor:
            hits = [i+1 for i, b in enumerate(blocks) if b["type"] in ("paragraph", "heading")
                    and anchor in "".join(c.get("text", "\ufffc") for c in b.get("content", ()))]
            if len(hits) != 1 or not anchor.strip():
                return None
            pos, = hits
        if not bound:
            _fresh_labels(incoming, used)
        for node in incoming:
            (notes if node["type"] == "citationReference" else slots.setdefault(pos, [])).append(node)
    for pos in sorted(slots, reverse=True):
        blocks[pos:pos] = slots[pos]
    tree["content"] = blocks + notes
    return rebuild_document_from_content_json(doc, tree)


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
        if isinstance(action, Edit):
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


def _local_changes(doc, actions):
    tree = deepcopy(doc.content_json)
    groups = {}
    for data in actions:
        found = _target(tree, data.before)
        if not found:
            return None
        block, start, end = found
        groups.setdefault(id(block), []).append((start, end, block, data))
    for rows in groups.values():
        # Styles may overlap each other. Only replacements move the underlying text.
        next_action = next_edit = float("inf")
        for start, end, block, data in sorted(rows, reverse=True, key=lambda row: row[0]):
            if end > (next_action if isinstance(data, Edit) else next_edit):
                return None
            if not _inline(block, start, end, data):
                return None
            next_action = start
            if isinstance(data, Edit):
                next_edit = start
    return rebuild_document_from_content_json(doc, tree)


def _markdown_changes(before, source, edits):
    patches = []
    for data in edits:
        start = _unique(source, data.before)
        if start < 0:
            return None
        replacement = normalize_generated_math(data.after)
        patches.append(SimpleNamespace(start=start, end=start+len(data.before), replacement=replacement,
                                       action="replace" if replacement else "delete"))
    patches.sort(key=lambda p: p.start)
    expected, limit = source, len(source)
    for patch in reversed(patches):
        if patch.end > limit:
            return None
        expected = expected[:patch.start] + patch.replacement + expected[patch.end:]
        limit = patch.start
    try:
        return splice_document(before, source, expected, patches, lambda t: fragment(t).content_json["content"])[0]
    except UnmappedRichRange:
        return None


def apply(work, changes):
    """Resolve edits against one original. No intermediate editor state is published."""
    from openclass_core.services.google_sources.citation_labels import CitationLabelError
    from openclass_core.services.google_sources.turn_evidence import remember_document_numbering

    before = work.document
    source = document_to_markdown(before)
    try:
        changes, notes = _bound_changes(work, changes)
        bound = notes is not None
    except CitationLabelError as exc:
        return str(exc)
    actions, additions = [], []
    for name, data in changes:
        if data.quote and (not data.quote.strip() or data.quote not in work.request.message):
            return "The current request does not authorize this edit. Answer in chat."
        if not data.reply.strip() or text_figure(data.reply):
            return "Give a short, complete chat answer without text figures."
        if isinstance(data, FormatText):
            if data.mark == "color" and data.enabled and not re.fullmatch(r"#[0-9a-fA-F]{6}", data.color):
                return "Use a six-digit hex color."
        elif isinstance(data, Write) or data.after:
            if error := validate_text(data.markdown if isinstance(data, Write) else data.after, bound=bound):
                return error
        target = data.anchor if isinstance(data, Write) else data.before
        if target and target not in work.request.message and not any(
                turn < work.provider_calls and ((lo == 0 and hi == len(source)) or target in source[lo:hi])
                for lo, hi, turn in work.read_ranges):
            return "Read the target passage before changing it."
        if isinstance(data, Write):
            addition = fragment(data.markdown)
            additions.append((data.anchor, addition.content_json["content"]))
            continue
        if not target.strip():
            return "Select a nonempty target."
        if isinstance(data, Edit) and source.strip() == target.strip() and (
                len(before.content_json["content"]) > 1 or not data.after):
            return "Only edit a local range. Preserve the rest of the document."
        actions.append(data)

    result = before
    if actions:
        result = _local_changes(before, actions)
        if result is None and all(isinstance(a, Edit) for a in actions):
            result = _markdown_changes(before, source, actions)
        if result is None:
            return "Use unique, non-overlapping text ranges. Preserve protected objects."
    if notes:
        additions.append(("", fragment("\n".join(notes)).content_json["content"]))
    if additions:
        result = _insertions(result, additions, bound)
        if result is None:
            return "Choose one unique heading or paragraph as the anchor."
    if not document_changed(before, result):
        return "The document is unchanged. Use chat."
    checked = review_board_change(before, result, authored=True, recover_local=True)
    if not document_changed(before, checked):
        return "Nothing was applied. State the unresolved problem in chat."
    if bound:
        remember_document_numbering(document_to_markdown(checked), normalize=False)
    work.document = checked
