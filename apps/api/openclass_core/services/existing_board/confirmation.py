"""Bind a standalone learner reply to the pending task in the current lesson."""
import re

from openclass_core.models import BoardTaskConfirmation, ChatRequest
from openclass_core.services import workspace_state


# Natural follow-ups apply only to one pending, reversible, local text change.
_ACCEPT = frozenset({
    "好", "好的", "可以", "没错", "开始吧", "开始工作", "就按这个方案", "按这个方案执行",
    "按刚才的方案做", "就这么做", "照这个做",
    "yes", "go ahead", "do it", "proceed", "vas-y", "oui", "allez-y",
})


_TEACH = re.compile(r"[,，]?\s*(?:并讲解|完成后讲解|写完后讲解|然后讲解|then explain it|puis explique)[.。!！]*$", re.I)


def requests_followup_explanation(message: str) -> bool:
    return bool(_TEACH.search(message.strip()))


def accepts_local_edit(message: str) -> bool:
    if requests_followup_explanation(message):
        message = _TEACH.sub("", message).strip()
        if message in {"确认", "确认执行", "confirm", "je confirme"}:
            return True
    parts = re.split(r"\s*[,，。！!]\s*", message.strip().casefold().rstrip("!！。."))
    return 0 < len(parts) <= 2 and all(part in _ACCEPT for part in parts)


def standalone_confirmation(request: ChatRequest) -> bool:
    """Only skip classification for a bound reply that carries no other instruction."""
    if (request.board_task_confirmation != "confirm" or request.interaction_mode != "ask"
            or request.attachments or request.selection or request.selections or request.source_query_scope
            or request.formula_ink or request.board_generation_action or request.teaching_action
            or request.history_branch_action or request.chat_edit_source_commit_id):
        return False
    text = " ".join(request.message.casefold().split()).rstrip(".。!！").strip()
    return _REPLIES.get(text) == "confirm" or accepts_local_edit(text)

_REPLIES: dict[str, BoardTaskConfirmation] = dict.fromkeys((
    "确认", "确认执行", "确认执行当前板书内容任务", "confirm", "confirm execution",
    "confirm execution of current board content task", "je confirme", "confirmer",
), "confirm") | dict.fromkeys((
    "取消", "取消任务", "取消当前板书内容任务", "cancel", "cancel task",
    "cancel the current board content task", "annuler", "annuler la tâche",
), "decline")


def bind_pending_task_reply(request: ChatRequest, *, user_id: str, lesson_id: str) -> ChatRequest:
    if (request.board_task_confirmation or request.interaction_mode != "ask"
            or request.history_branch_action or request.chat_edit_source_commit_id or request.selection
            or request.selections or request.formula_ink or request.attachments or request.source_query_scope
            or request.teaching_action or request.board_generation_action):
        return request
    text = " ".join(request.message.casefold().split()).rstrip(".。!！").strip()
    action = _REPLIES.get(text)
    if action is None and not accepts_local_edit(text):
        return request
    runtime = workspace_state.load_lesson_runtime_state_for_user(user_id, lesson_id)
    task = runtime.runtime_snapshot.board_task_requirements if runtime else None
    if not task or task.confirmation_status != "awaiting" or task.interaction_session:
        return request
    if action is None:
        if (task.requested_action not in {"write", "edit"}
                or task.content_extent not in {"sentence", "paragraph", "section"}
                or task.document_destination != "current_lesson" or task.missing_items
                or task.location_status != "resolved" or not task.base_document_hash
                or not task.target_location or task.target_location.lesson_id != lesson_id
                or runtime.commit_metadata.get("pending_teaching_offer")):
            return request
        action = "confirm"
    return request.model_copy(update={"board_task_confirmation": action})
