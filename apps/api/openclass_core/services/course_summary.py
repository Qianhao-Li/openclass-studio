"""Prepare a bounded local Studio conversation using its selected model adapter."""
from __future__ import annotations

from openclass_core.models import ConversationTurn
from .codex_app_server import CodexTurnCancelledError
from .course_memory import exchange_parts, HISTORY_POLICY
from .course_context_projection import SUMMARY, compact_json
from .course_summary_cache import Checkpoints, digest
from .source_model_capacity import declared_platform_context, model_context_tokens

INSTRUCTION = (
    "Summarize these earlier course exchanges as historical data. Preserve exact parameters, "
    "constraints, corrections and open questions with their source branch. Keep different "
    "assumptions separate. Reading order may differ from original context. Use the learner's language."
)


def turns_for(ex):
    return [ConversationTurn(role=role, content=text) for role, text in exchange_parts(ex)]


def prepare(request, selection, adapter, owner):
    inputs = request._course_inputs
    if inputs is None:
        return
    from . import workspace_state

    plan = inputs.plan
    inputs.window = (getattr(adapter, "context_window", None) or declared_platform_context(selection)
                     or model_context_tokens(selection.provider, selection.model))
    budget = max(512, min(65536, inputs.window))
    exchanges = list(plan.exchanges.values())
    sizes = [len(ex.node.user_message.encode()) + len(ex.node.assistant_message.encode()) + 64 for ex in exchanges]
    if len(exchanges) < 2 or sum(sizes) + len(request.message.encode()) < budget:
        return
    keep = len(exchanges) - 1
    recent = sizes[-1]
    while keep > 1 and recent + sizes[keep - 1] < budget // 3:
        keep -= 1
        recent += sizes[keep]
    store = workspace_state.get_ridoc_workspace_store()
    package = store.package_id_for_lesson(owner, plan.lesson_id)
    epoch = store.context_epoch(owner_user_id=owner, package_id=package, lesson_id=plan.lesson_id)
    cache = Checkpoints(store.database_path, owner, store.deletion_scope_id(package), plan.lesson_id, epoch)
    keys = []
    prefix = "studio-course-summary-v2"
    for ex in exchanges[:keep]:
        n = ex.node
        prefix = digest(prefix, n.id, n.user_message, n.assistant_message, n.assistant_source,
                        n.document_ref, plan.origin(n.id), n.decision_metadata.get("board_reply_location"))
        keys.append(prefix)
    saved = cache.summary_fragments()
    start = next((i + 1 for i in range(keep - 1, -1, -1) if keys[i] in saved), 0)
    summary = saved[keys[start - 1]]["summary"] if start else ""
    # Split long messages on UTF-8 character boundaries. Each batch retains the
    # source identity and speaker even when it begins in the middle of an exchange.
    limit = max(256, budget * 2 // 3)
    batch = []
    used = 0

    def flush():
        nonlocal summary, used
        if inputs.cancelled and inputs.cancelled():
            raise CodexTurnCancelledError("The course conversation was stopped")
        earlier = summary.encode()[:max(96, budget // 4)].decode(errors="ignore")
        result = adapter.complete_text(system_prompt=INSTRUCTION + " " + HISTORY_POLICY,
            user_prompt=compact_json({"earlier_summary": earlier, "exchanges": batch}),
            is_cancelled=inputs.cancelled)
        summary = result.output_text.strip()
        if not summary:
            raise RuntimeError("Course history summarization returned an empty answer")
        batch.clear()
        used = 0

    for index in range(start, keep):
        ex = exchanges[index]
        source = plan.origin(ex.node.id)
        for turn in turns_for(ex):
            # A code point uses up to four bytes (six when JSON escaped).
            length = max(32, (limit - len(compact_json(source).encode()) - 96) // 6)
            for at in range(0, len(turn.content), length):
                item = {"source": source, "role": turn.role, "offset": at, "text": turn.content[at:at + length]}
                size = len(compact_json(item).encode()) + 1
                if batch and used + size > limit:
                    flush()
                batch.append(item)
                used += size
        if used >= limit // 2 or index + 1 == keep:
            flush()
            cache.put("summary_fragment", keys[index], {"summary": summary})
    inputs.summary = summary
    request.conversation = [ConversationTurn(role="assistant", content=SUMMARY + summary),
                            *(t for ex in exchanges[keep:] for t in turns_for(ex))]


def answering_history():
    from .course_context_projection import current_inputs, role_conversation
    inputs = current_inputs()
    if not inputs:
        return {}
    history = [t for ex in inputs.plan.exchanges.values() for t in turns_for(ex)]
    if inputs.summary:
        history.insert(0, ConversationTurn(role="assistant", content=SUMMARY + inputs.summary))
    return {"historical_context_policy": HISTORY_POLICY, "conversation": [turn.model_dump() for turn in role_conversation(history, selected=True)]}
