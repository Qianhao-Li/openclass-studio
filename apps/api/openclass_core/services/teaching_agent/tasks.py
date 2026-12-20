"""Bridge existing prepared roles to temporary investigation and writing sessions."""
from __future__ import annotations

import json

from openclass_core.services.board_segment_index import build_board_segment_index
from openclass_core.services.interface_locale import current_interface_locale
from openclass_core.services.original_source_delivery import current_original_source_batch
from .runner import enabled, run
from .workspace import Workspace, protected


def consultation(decision, message):
    from openclass_core.services.teaching_policy import current_teaching_decision
    route = current_teaching_decision()
    if getattr(route, "restrict_reading", False):
        return False
    evidence = (getattr(route, "consult_lesson", "") or getattr(decision, "consult_lesson", "")).strip()
    return bool(evidence and evidence in message)


def ordered_support(adapter, document, focus, message, *, cancelled, activity, validate=None):
    from openclass_core.services.teaching_policy import current_teaching_decision
    decision = current_teaching_decision()
    if not decision or not consultation(decision, message):
        return {}
    result = investigate(adapter, document, focus, decision.consult_lesson, validate=validate,
                         cancelled=cancelled, activity=activity)
    return {"supporting_review": result} if result else {}


def _rows(document):
    return tuple((" / ".join(p.heading_path), p.text) for p in build_board_segment_index(document).segments
                 if p.text and p.text.strip())


def _handoff(work):
    result = work.submission
    if not result:
        return {}
    # Neither generated citations nor search previews become board evidence.
    return {"passages": work.evidence(result.passages),
            "observation": result.related_findings, "unresolved": result.unresolved}


def investigate(adapter, document, focus, goal, *, validate=None, activity=None, cancelled=None):
    if document is None or not enabled(adapter, "read"):
        return {}
    work = Workspace(goal=goal, target=focus.excerpt, passages=_rows(document),
                     validate=validate, activity=activity, cancelled=cancelled)
    result = run(adapter, work)
    if not result or not result.passages:
        return {"passages": [], "unresolved": "No additional passage was verified. State the gap."}
    return _handoff(work)


def review_mutation(adapter, *, plan, focus, document, bind, count, goal, consult, activity, cancelled,
                    validate=None):
    """Return an independently bound revision. No in-place changes to plan or lesson."""
    if (not enabled(adapter, "edit") or len(plan.operations) != 1
            or plan.operations[0].action not in ("write", "edit")):
        return plan, {}
    op = plan.operations[0]

    def revised(text):
        return plan.model_copy(update={"operations": [op.model_copy(update={"content_markdown": text})]})

    def check(text):
        result = bind(revised(text))
        if result.status != "applied" or not result.execution_audit:
            return result.reason or "outside_target"
        if count and len(result.authored_blocks) != count:
            return f"expected_paragraphs:{count}"
        return ""

    work = Workspace(goal=goal, target=focus.excerpt, draft=op.content_markdown,
                     passages=_rows(document) if consult else (),
                     validate_patch=check, validate=validate, activity=activity, cancelled=cancelled)
    result = run(adapter, work)
    if not result:
        return plan, {"unresolved": "Additional review could not be completed."}
    if result.unresolved:
        # A known bad edit may not replace the learner's existing passage.
        raise ValueError(result.unresolved)
    return (revised(work.text) if work.version else plan), _handoff(work) if consult else {}


def _notice():
    return {"zh-CN": "此处内容仍需核对。", "fr": "Ce passage reste à vérifier."}.get(
        current_interface_locale(), "This passage still needs verification.")


def review_writing(adapter, request, produced, *, activity, cancelled):
    """Operate on the current writer's exact carrier, before inserting any resources."""
    turn, text = produced
    if not enabled(adapter, "write") or request.source_document_path or not text.strip():
        return produced
    batch = current_original_source_batch()
    originals = ()
    original_input = None
    if batch is not None:
        batch.validate_current()
        originals = [(item.source_title, item.expanded_text) for item in batch.evidence_items
                     if item.metadata.get("input_kind") == "text" and item.expanded_text]
        from openclass_core.services.ai_execution_adapter import _board_generation_payload
        original_input = json.loads(_board_generation_payload(request).split("\n", 1)[-1])
    work = Workspace(goal=request.requirement.learning_goal, target=request.teaching_plan, draft=text,
                     originals=originals, activity=activity, cancelled=cancelled,
                     validate=batch.validate_current if batch is not None else None)
    result = run(adapter, work, original_input=original_input, images=request.image_inputs, source_delivery=batch)
    return turn, reviewed_text(work, result)


def reviewed_text(work, result):
    """Keep completed repairs. Mask only unambiguously located bad text."""
    if result and not result.unresolved:
        return work.text
    text = work.text
    note = _notice()
    excerpts = list(dict.fromkeys(result.unresolved_excerpts)) if result else []
    unresolved = not excerpts
    for quote in sorted(excerpts, key=len, reverse=True):
        if not quote.strip() or text.count(quote) != 1 or protected(quote):
            unresolved = True
            continue
        proposed = text.replace(quote, note, 1)
        if protected(proposed) != protected(text):
            unresolved = True
            continue
        if proposed.replace(note, "").strip():
            text = proposed
        else:
            unresolved = True
    return note + "\n\n" + text if unresolved else text


def generate_reviewed(adapter, request, *, on_activity, is_cancelled):
    from openclass_core.services.teaching_policy import current_teaching_decision
    from openclass_core.services.codex_app_server import CodexTurnCancelledError
    if is_cancelled and is_cancelled():
        raise CodexTurnCancelledError("Board generation was cancelled")
    decision = current_teaching_decision()
    prepared = decision and not decision.board_write_opt_out and decision.intent == "learning_need"
    section_task = False
    if (prepared and enabled(adapter, "write") and getattr(adapter, "author_workspace", False) is True
            and not request.source_document_path):
        from .author import compose
        return compose(adapter, request, cancelled=is_cancelled, activity=on_activity,
                       batch=current_original_source_batch())
    produced = adapter.generate_board(request, is_cancelled=is_cancelled, on_activity=on_activity)
    if is_cancelled and is_cancelled():
        raise CodexTurnCancelledError("Board generation was cancelled")
    if not prepared or section_task:
        return produced
    return review_writing(adapter, request, produced, activity=on_activity, cancelled=is_cancelled)
