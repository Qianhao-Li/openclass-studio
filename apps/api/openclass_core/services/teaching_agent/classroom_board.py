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
    r"(?:(?:只|仅)(?:在)?(?:聊天|讨论|回答|聊聊|聊一下|聊|解释|在左侧)(?:回答|一下)?|"
    r"(?:先|暂)?(?:不要|别|不|不用|禁止|请勿|不许|无需|不必)(?:再|去|直接|做任何|做)?"
    r"(?:写入?|生成|动|修改|改|改动|更改|改变|编辑|更新|起草|开发)(?:右侧|我的|这个|当前|这份)?(?:文档|板书|讲义|正文|内容|代码|工作)?|"
    r"(?:板书|文档|讲义|正文)(?:保持不变|维持原样|不动|不要改|不用修改)|"
    r"(?:chat only|only (?:answer|discuss)|read.only|(?:do not|don't|never) (?:draft|write|edit|modify|change|touch)(?: (?:the )?(?:board|document))?))",
    re.I,
)


def read_only(message):
    return any(_NO_WRITE.fullmatch(part.strip()) for part in re.split(r"[，。！？；,;.!?\n]", message))


def offer(work):
    work.tools["write"] = (Write, "Create, append or insert after a unique heading or paragraph. Include a chat reply.")
    if not is_document_empty(work.document):
        work.tools["format_text"] = (FormatText, "Style specified text without replacing its content.")
        work.tools["edit"] = (Edit, "Replace one unique region of the existing document, preserving other blocks.")


def validate_text(text):
    if not text.strip() or looks_like_html_content(text):
        return "Use nonempty Markdown, not HTML."
    if text_figure(text):
        return FIGURE_ERROR
    from openclass_core.services.board_citations import validate_board_citation_pairs
    if validate_board_citation_pairs(text):
        return "Use matching citation references and definitions."


def fragment(markdown):
    return build_document(title="", content_text=normalize_generated_math(markdown))


def _footnotes(nodes):
    for node in nodes:
        if node.get("type") in {"citationRef", "citationReference"}:
            yield node["attrs"]
        yield from _footnotes(node.get("content", ()))


def _with_fresh_labels(nodes, preceding):
    """Labels are local to each generated fragment. Keep pre-existing anchors intact."""
    from openclass_core.services.board_citations import citation_anchor_id

    result = deepcopy(nodes)
    notes = list(_footnotes(result))
    if not notes:
        return result
    used = {str(attrs["label"]) for attrs in _footnotes(preceding)}
    mapping = {}
    label = 1
    for attrs in notes:
        old = attrs["label"]
        if old not in mapping:
            while str(label) in used:
                label += 1
            mapping[old] = str(label)
            label += 1
        current = mapping[old]
        attrs.update(label=current, anchorId=citation_anchor_id(current))
    return result


def _extend(base, blocks):
    if not blocks:
        return base
    tree = deepcopy(base.content_json)
    if is_document_empty(base):
        tree["content"] = []
    content = tree.setdefault("content", [])
    content.extend(_with_fresh_labels(blocks, content))
    return rebuild_document_from_content_json(base, tree)


def _text_nodes(node):
    """Only editable text runs. Never search object attributes, URLs or formula internals."""
    if node["type"] in ("codeBlock", "inlineMath", "blockMath", "interactiveVisualBlock"):
        return
    for i, child in enumerate(node.get("content", ())):
        if child["type"] == "text":
            yield node["content"], i, child
        else:
            yield from _text_nodes(child)


def _literal(document, action):
    """Apply a small user-supplied edit directly to the editor tree, preserving marks and table cells."""
    target = action.before
    if not target.strip():
        return None
    tree = deepcopy(document.content_json)
    found = [(siblings, index, leaf) for siblings, index, leaf in _text_nodes(tree) if target in leaf["text"]]
    if len(found) != 1:
        return None
    siblings, index, leaf = found[0]
    original = leaf["text"]
    start = original.index(target)
    if original.find(target, start+1) >= 0 or any(m["type"] in ("link", "code") for m in leaf.get("marks", [])):
        return None
    if isinstance(action, Edit):
        if re.search(r"[\n\r$\\*_~\x60\[\]<>|]|^#{1,6} ", action.after):
            return None
        text = original.replace(target, action.after, 1)
        if not text.strip():
            return None
        leaf["text"] = text
    else:
        key = "textStyle" if action.mark == "color" else action.mark
        marks = leaf.get("marks", [])
        attrs = next((dict(m.get("attrs") or {}) for m in marks if m["type"] == key), {})
        marks = [m for m in marks if m["type"] != key]
        if key == "textStyle":
            if action.enabled:
                attrs["color"] = action.color
            else:
                attrs.pop("color", None)
            if attrs:
                marks.append({"type": key, "attrs": attrs})
        elif action.enabled:
            marks.append({"type": key})
        middle = {**leaf, "text": target}
        if marks:
            middle["marks"] = marks
        else:
            middle.pop("marks", None)
        if middle.get("marks", []) == leaf.get("marks", []):
            return document
        prefix, suffix = original[:start], original[start+len(target):]
        siblings[index:index+1] = [*([{**leaf, "text": prefix}] if prefix else []), middle,
                                   *([{**leaf, "text": suffix}] if suffix else [])]
    return rebuild_document_from_content_json(document, tree)


def _insert_after(document, anchor, blocks):
    tree = deepcopy(document.content_json)
    content = tree["content"]
    targets = [i for i, block in enumerate(content) if block["type"] in ("paragraph", "heading")
               and anchor in "".join(child.get("text", "\ufffc") for child in block.get("content", ()))]
    if not anchor.strip() or len(targets) != 1:
        return None
    pos = targets[0] + 1
    content[pos:pos] = _with_fresh_labels(blocks, content)
    return rebuild_document_from_content_json(document, tree)


def apply(work, changes):
    """Resolve edits against one original. No intermediate editor state is published."""
    before = work.document
    source = None
    result = before
    patches, additions = [], []
    for name, data in changes:
        if data.quote and (not data.quote.strip() or data.quote not in work.request.message):
            return "The current request does not authorize this edit. Answer in chat."
        if not data.reply.strip() or text_figure(data.reply):
            return "Give a short, complete chat answer without text figures."
        if isinstance(data, FormatText):
            if data.mark == "color" and data.enabled and not re.fullmatch(r"#[0-9a-fA-F]{6}", data.color):
                return "Use a six-digit hex color."
        elif isinstance(data, Write) or data.after:
            if error := validate_text(data.markdown if isinstance(data, Write) else data.after):
                return error
        if isinstance(data, Write):
            additions.append((name, data))
            continue
        if (len(changes) == 1 and data.before in work.request.message and
                before.content_text.count(data.before) == 1 and before.content_text.strip() != data.before.strip()):
            direct = _literal(before, data)
            if direct is not None:
                result = direct
                continue
        if source is None:
            source = document_to_markdown(before)
        start = source.find(data.before)
        if not data.before.strip() or start < 0 or source.find(data.before, start + 1) >= 0:
            return "Use a unique, exact original text range, or ask which one in chat."
        end = start + len(data.before)
        if isinstance(data, Edit) and not source[:start].strip() and not source[end:].strip() and len(before.content_json["content"]) > 1:
            return "Only edit a local range. Preserve the rest of the document."
        if data.before not in work.request.message and not any(
                lo <= start and end <= hi and turn < work.provider_calls for lo, hi, turn in work.read_ranges):
            return "Read the target passage before changing it."
        if isinstance(data, FormatText):
            if patches:
                return "Use independent formatting or text replacements in one group."
            formatted = _literal(result, data)
            if formatted is None:
                return "Select a unique plain text range within a single style."
            result = formatted
            continue
        if result is not before:
            return "Use independent formatting or text replacements in one group."
        if not data.after and source.strip() == data.before.strip():
            return "Use the editor to clear the entire document."
        replacement = normalize_generated_math(data.after)
        patches.append(SimpleNamespace(start=start, end=end, replacement=replacement, action="replace" if replacement else "delete"))

    if patches:
        patches.sort(key=lambda p: p.start)
        expected, limit = source, len(source)
        for patch in reversed(patches):
            if patch.end > limit:
                return "Use non-overlapping edits on the original document."
            expected = expected[:patch.start] + patch.replacement + expected[patch.end:]
            limit = patch.start
        try:
            result, _ = splice_document(before, source, expected, patches,
                                         lambda text: fragment(text).content_json["content"])
        except UnmappedRichRange:
            return "Select a smaller range that preserves existing structure and resources."
    for name, data in additions:
        addition = fragment(data.markdown)
        blocks = addition.content_json["content"]
        if data.anchor:
            if data.anchor not in work.request.message and not any(
                    data.anchor in document_to_markdown(before)[lo:hi] and turn < work.provider_calls
                    for lo, hi, turn in work.read_ranges):
                return "Read the insertion point first."
            result = _insert_after(result, data.anchor, blocks)
            if result is None:
                return "Choose one unique heading or paragraph as the anchor."
        else:
            result = _extend(result, blocks)
    if not document_changed(before, result):
        return "The document is unchanged. Use chat."
    checked = review_board_change(before, result, authored=True, recover_local=True)
    if not document_changed(before, checked):
        return "Nothing was applied. State the unresolved problem in chat."
    work.document = checked
