"""Resolve a paragraph from the learner's literal clues, within one saved document."""
from __future__ import annotations

import re
from openclass_core.services.board_segment_index import build_board_segment_index, compact_segment_text
from openclass_core.services.rich_document import _markdown_blocks
from .focus_resolver import FocusResolver, TargetResolution, MAX_APPROVED_BOARD_TARGET_CHARS

_QUOTED = re.compile(r'[“「『«"]([^”」』»"\n]{2,500})[”」』»"]')
_PREFIX = re.compile(
    r'(?:以\s*[“「『"]([^”」』"\n]+)[”」』"]\s*(?:开头|起始)|'
    r'(?:beginning with|starting with|commençant par)\s*[“«"]([^”»"\n]+)[”»"])', re.I)
_BODY = re.compile(r'正文|自然段|段落|这段|那段|\b(?:paragraph|body text|paragraphe)\b', re.I)
_PROSE_FORMAT = re.compile(
    r'(?:写|改|分|整理|扩展)(?:成|为|作)[^，。！？\n]{0,34}[一二两三四五六七八九十百\d]+\s*个?自然段'
    r'|\b(?:in|into|en)\s+(?:[a-zéèû]+|\d+)\s+paragraph(?:s|es?)?\b', re.I)


def prose_replacement(task):
    """A paragraph count limits proactive additions only for the current local edit."""
    from openclass_core.services.interactive_visuals.presentation_intent import directives, resolve_directives
    if (task.requested_action != "edit" or task.content_extent != "paragraph"
            or task.location_status != "resolved" or task.document_destination != "current_lesson"
            or not task.target_location or task.target_location.kind != "paragraph"
            or not _PROSE_FORMAT.search(task.question_or_topic)):
        return False
    saved = getattr(task, "presentation_directives", None)
    policy = resolve_directives("proactive", directives(task.question_or_topic, saved))
    return not policy.explicit


def _compact(text):
    return compact_segment_text(text, limit=MAX_APPROVED_BOARD_TARGET_CHARS).casefold()


def resolve_passage(lesson, hint, *, message, parent=None, expansion=False):
    """None leaves ordinary targeting intact. A failed explicit clue forbids a fuzzy fallback."""
    if parent is None and not expansion and _PREFIX.search(message):
        # Even a shortened planner hint must respect an opening quoted by the learner.
        literals = [x for x in _QUOTED.findall(message) if _compact(x) in _compact(hint) and not any(x in m.group(0) for m in _PREFIX.finditer(message))]
        if not _PREFIX.search(hint):
            hint = " ".join([*(f'“{x}”' for x in literals), *(m.group(0) for m in _PREFIX.finditer(message))])
    if not hint.strip():
        return None
    starts = [_compact(a or b) for a, b in _PREFIX.findall(hint)]
    quoted = [_compact(x) for x in _QUOTED.findall(hint)]
    named_body = bool(_BODY.search(hint))
    if parent is None and not expansion and not starts and not quoted and (
        len(_compact(hint)) < 4 or _compact(hint) not in _compact(message)
    ):
        return None
    if parent is None and not expansion and message and any(
        clue not in _compact(message) for clue in [*starts, *quoted]
    ):
        return FocusResolver()._unresolved("target_not_found")
    segments = build_board_segment_index(lesson.board_document).segments
    paragraphs = [s for s in segments if s.kind == "paragraph" and len(s.node_path) == 1]
    headings = [s for s in segments if s.kind == "heading"]
    titles = [s for s in headings if _compact(s.text) in quoted]
    if parent is not None:
        if parent.kind != "heading" or len(parent.source_segment_ids) != 1:
            return None
        titles = [s for s in headings if s.segment_id == parent.segment_id and s.text_hash == parent.text_hash
                  and parent.document_id == lesson.board_document.id
                  and parent.lesson_id == lesson.id and parent.order_start == s.order_index]
        if len(titles) != 1:
            return FocusResolver()._unresolved("selection_stale_hash")
    if not titles and expansion:
        titles = [s for s in headings if _compact(hint) in _compact(s.text)]
    if titles:
        # A heading owns the consecutive blocks until the next heading.
        owners = {h.order_index for h in titles}
        allowed = set()
        current = None
        for member in segments:
            if member.kind == "heading":
                current = member.order_index
            elif current in owners:
                allowed.add(member.order_index)
        paragraphs = [s for s in paragraphs if s.order_index in allowed]
    if starts:
        matches = [s for s in paragraphs if any(_compact(s.text).startswith(start) for start in starts)]
        if len(starts) != 1 or len(quoted) > len(starts) + len({_compact(h.text) for h in titles}):
            return FocusResolver()._unresolved("ambiguous_candidates")
    else:
        clues = [q for q in quoted if q not in {_compact(h.text) for h in titles}] or [_compact(hint)]
        matches = [s for s in paragraphs if any(q and q in _compact(s.text) for q in clues)]
        if not matches and expansion and len(titles) == 1 and len(paragraphs) == 1:
            matches = paragraphs
        if not matches and not (named_body and titles or expansion and titles):
            return None
        if not (named_body or expansion) and any(_compact(hint) in _compact(h.text) for h in headings):
            return None
    if len(matches) != 1:
        return FocusResolver()._unresolved("ambiguous_candidates" if matches else "target_not_found",
            candidates=FocusResolver()._candidate_refs(lesson, matches, confidence=1.0))
    segment = matches[0]
    if len(segments) == 1:
        return FocusResolver()._unresolved("whole_board_scope_requires_confirmation")
    node = lesson.board_document.content_json["content"][segment.node_path[0]]
    blocks = _markdown_blocks([node])
    if len(blocks) != 1 or not blocks[0].strip() or len(blocks[0]) > MAX_APPROVED_BOARD_TARGET_CHARS:
        return FocusResolver()._unresolved("target_scope_too_large")
    # The executor rechecks the block identity, source hash, and canonical excerpt.
    focus = FocusResolver._focus_ref(lesson, segment, confidence=1.0,
        reason="verified_paragraph", excerpt_override=blocks[0].strip())
    return TargetResolution(status="resolved", machine_reason="resolved_by_text_clue", focus=focus)


def recover_pending_passage(lesson, task):
    """A previous version could bind a compound paragraph hint to its section heading."""
    focus = task.target_location
    if (task.requested_action != "edit" or task.content_extent != "paragraph"
            or task.document_destination != "current_lesson"
            or not focus or focus.kind != "heading" or not _PREFIX.search(task.target_hint)):
        return None
    return resolve_passage(lesson, task.target_hint, message="", parent=focus)
