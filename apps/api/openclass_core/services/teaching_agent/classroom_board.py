"""Local document tools. Never flatten unaffected editor blocks or write to storage."""
import re
from types import SimpleNamespace

from pydantic import Field

from openclass_core.services.board_change_review import review_board_change
from openclass_core.services.diagram_policy import FIGURE_ERROR, text_figure
from openclass_core.services.existing_board.rich_patches import splice_document, UnmappedRichRange
from openclass_core.services.rich_document import (
    build_document, document_changed, document_to_markdown, is_document_empty, looks_like_html_content,
)
from .arrange_intent import _KEEP_BOARD, _QUOTED
from .arrange_store import _extend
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
