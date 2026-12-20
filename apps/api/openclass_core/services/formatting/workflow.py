"""Existing-board formatting uses the normal task, confirmation, CAS and history protocol."""

from .operations import children, visible
from .planner import plan_formats
from ..existing_board.mutation_plan import board_document_hash


def resolve_scope(document, task):
    if task.content_extent == "whole_board":
        if task.confirmation_status != "confirmed":
            raise ValueError("A document-wide change must be confirmed")
        return None, None
    focus = task.target_location
    if not focus or not focus.node_paths or task.location_status != "resolved":
        raise ValueError("Missing formatting target")
    nodes = children(document.content_json)
    allowed = {p[0] for p in focus.node_paths if p and 0 <= p[0] < len(nodes)}
    if not allowed or any(not p or p[0] not in allowed for p in focus.node_paths):
        raise ValueError("Unresolved block")
    exact = None
    if (
        focus.exact_selection
        or task.content_extent == "sentence"
        or focus.reason == "resolved_by_selection"
    ):
        parts = focus.excerpt.split("\n\n")
        if len(parts) != len(allowed):
            raise ValueError("Please select a contiguous target")
        exact = {}
        for idx, text in zip(sorted(allowed), parts, strict=True):
            raw = visible(nodes[idx])
            if nodes[idx]["type"] in (
                "image",
                "table",
                "resourceVisualBlock",
                "interactiveVisualBlock",
            ):
                if len(allowed) != 1 or any(len(p) > 1 for p in focus.node_paths):
                    raise ValueError("Select a single object")
                return allowed, None
            if not text or raw.count(text) != 1:
                raise ValueError("Cannot uniquely identify selection")
            start = raw.index(text)
            exact[idx] = (start, start + len(text))
    elif any(len(p) > 1 for p in focus.node_paths):
        raise ValueError("Select a complete top-level block or exact text")
    return allowed, exact


def execute(
    *,
    lesson,
    request,
    user_id,
    adapter,
    selected_model,
    decision,
    task,
    branch_name,
    base_head_id,
    run_id,
    version_id,
    roles,
    activity,
    on_delta,
    on_board_task_update,
    on_agent_activity,
    is_cancelled,
):
    from ..existing_board import workflow as w

    before = lesson.board_document
    if (
        task.requested_action != "edit"
        or task.document_destination != "current_lesson"
        or not task.format_request
        or task.base_document_hash != board_document_hash(before)
        or task.base_commit_id != base_head_id
        or task.missing_items
    ):
        raise w.ExistingBoardWorkflowError(
            "Formatting requires an authorized, current board edit"
        )
    try:
        allowed, exact = resolve_scope(before, task)
        after, plan = plan_formats(
            before,
            task.format_request,
            adapter=adapter,
            allowed=allowed,
            exact=exact,
            on_activity=on_agent_activity,
            is_cancelled=is_cancelled,
            activity=activity,
        )
    except (ValueError, OverflowError):
        raise w.ExistingBoardWorkflowError(
            "Check the selected scope or formatting instruction"
        )
    changed = before != after
    task.mutation_plan = {
        "kind": "formatting",
        "properties": [s.property for s in plan.steps],
    }
    roles.append(
        w._role_execution(
            "board_editor",
            selected_model,
            ["frozen_style_request", "verified_target", "style_operations"],
            document_write_allowed=True,
        )
    )
    if changed:
        message, extra = w._generate_task_message(
            adapter,
            task,
            mode="mutation_completed",
            on_activity=on_agent_activity,
            is_cancelled=is_cancelled,
            status_context={"formatting_applied": task.mutation_plan["properties"]},
        )
        activity.extend(extra)
        roles.append(
            w._role_execution(
                "chatbot",
                selected_model,
                ["board_task_sheet", "mutation_execution_status"],
            )
        )
    else:
        message = (
            "当前格式已经符合要求。"
            if any("\u4e00" <= c <= "\u9fff" for c in task.format_request)
            else "The requested formatting is already in place."
        )
    if is_cancelled and is_cancelled() or not message.strip():
        raise w.ExistingBoardWorkflowError("Formatting interrupted before commit")
    trace = w._decision_trace(decision, task, "consumed", role="chatbot")
    trace["matched_rules"].append("validated_document_formatting")
    trace["document_changed"] = changed
    common = dict(
        user_id=user_id,
        expected_branch=branch_name,
        expected_head=base_head_id,
        task=task,
        run_id=run_id,
        version_id=version_id,
        request=request,
        chatbot_message=message,
        selected_model=selected_model,
        decision=decision,
        trace=trace,
        roles=roles,
    )
    if changed:
        audit = {
            "document_hash_before": board_document_hash(before),
            "document_hash_after": board_document_hash(after),
            "kind": "formatting",
        }
        w._persist_mutation(
            lesson,
            **common,
            next_document=after,
            mutation_audit=audit,
            format_plan=plan,
        )
    else:
        w._persist_task_phase(lesson, **common, phase="consumed", clear_active=True)
    w._publish_task_update(on_board_task_update, task, run_id, version_id, "consumed")
    w._publish_delta(on_delta, message)
    return w._build_response(
        lesson_id=lesson.id,
        user_id=user_id,
        task=task,
        active_task=None,
        phase="consumed",
        run_id=run_id,
        version_id=version_id,
        chatbot_message=message,
        activity=activity,
        decision_reason=decision.reason,
        needs_clarification=False,
        document_changed=changed,
        document_operation_status="succeeded" if changed else "none",
    )
