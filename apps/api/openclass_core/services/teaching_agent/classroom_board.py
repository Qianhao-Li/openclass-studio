"""Local document tools. Never flatten unaffected editor blocks or write to storage."""
import re
from copy import deepcopy
from types import SimpleNamespace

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


class Write(Input):
    quote: str = Field(min_length=1, description="Verbatim current instruction or current answer completing the requested task.")
    markdown: str = Field(min_length=1, description="Finished document or requested addition only, no dialogue.")
    reply: str = Field(min_length=1, description="A separate explanation or concise answer for chat.")


class Edit(Input):
    quote: str = Field(min_length=1)
    before: str = Field(min_length=1, description="Exact unique excerpt from the current board.")
    after: str = Field(min_length=1, description="Replacement Markdown. Include the original to insert around it.")
    reply: str = Field(min_length=1)


_DOCUMENT = r"(?:板书|黑板|白板|文档|讲义|正文)"
_LEAVE = r"(?:不要|别|无需|不用|不必|禁止|请勿|不)(?:再|去|另外)?"
_CHANGE = r"(?:动|改[动写]?|更改|修改|编辑|写|生成|更新|添加|加)"
_KEEP_BOARD = re.compile(
    rf"{_LEAVE}{_CHANGE}?(?:我的|这个|当前|这份)?{_DOCUMENT}|"
    rf"{_DOCUMENT}{_LEAVE}{_CHANGE}|"
    r"\b(?:without|do not|don['’]t)\s+(?:edit|chang|updat|touch|writ)\w*\s+(?:the )?(?:white)?board\b",
    re.I,
)
_QUOTED = re.compile(r'“[^”]+”|「[^」]+」|『[^』]+』|"[^"]+"|\x60[^\x60]+\x60', re.S)


def read_only(message):
    text = _QUOTED.sub("", message)
    return bool(_KEEP_BOARD.search(text) or re.search(
        r"仅供讨论|(?:只|仅)(?:在)?(?:聊天|回答|讨论|提问|解释|在左侧)|"
        r"(?:先不|别|不要|暂不|禁止|请勿|不用|不许)(?:再|去|直接)?(?:写|生成|动|修改?|编辑|起草)(?:右侧|我的|这个|当前|这份)?(?:文档|板书|讲义|正文|内容|到右侧|[，。！？；,;.!?]|$)"
        r"|\b(?:chat only|only (?:answer|discuss)|read.only|(?:do not|don't|never) (?:draft|write|edit|modify|change))\b", text, re.I))


def offer(work):
    work.tools["write"] = (Write, "Create or append the finished requested content and answer together.")
    if not is_document_empty(work.document):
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


def apply(work, changes):
    """Resolve edits against one original. No intermediate editor state is published."""
    before = work.document
    source = document_to_markdown(before) if any(name == "edit" for name, _ in changes) else ""
    patches, additions = [], []
    for name, data in changes:
        if not data.quote.strip() or data.quote not in work.request.message:
            return "The current request does not authorize this edit. Answer in chat."
        if not data.reply.strip() or text_figure(data.reply):
            return "Give a short, complete chat answer without text figures."
        if error := validate_text(data.after if name == "edit" else data.markdown):
            return error
        if name != "edit":
            additions.append((name, data))
            continue
        if not data.before.strip() or source.count(data.before) != 1:
            return "Use a unique, exact original text range, or ask which one in chat."
        start = source.index(data.before)
        end = start + len(data.before)
        if not source[:start].strip() and not source[end:].strip() and len(before.content_json["content"]) > 1:
            return "Only edit a local range. Preserve the rest of the document."
        if data.before not in work.request.message and not any(
                lo <= start and end <= hi and turn < work.provider_calls for lo, hi, turn in work.read_ranges):
            return "Read the target passage before changing it."
        replacement = normalize_generated_math(data.after)
        patches.append(SimpleNamespace(start=start, end=end, replacement=replacement, action="replace"))

    result = before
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
        result = _extend(result, addition.content_json["content"])
    if not document_changed(before, result):
        return "The document is unchanged. Use chat."
    work.document = review_board_change(before, result, authored=True, recover_local=True)
