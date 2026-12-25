"""Current-turn source selection and optional citation visibility."""
import re
from openclass_core.services.google_sources.board_context import request_source_scope


def selected(request):
    if request.formula_ink:
        return None
    if any(s.kind != "source" for s in [request.selection, *request.selections] if s):
        return None
    scope = request_source_scope(request)
    if not scope or not scope.refs:
        return None
    bound = {r.source_ingestion_id for r in scope.refs}
    if any(item.source_ingestion_id not in bound for item in request.attachments):
        return None
    return scope


def display_rule(text):
    if re.search(
        r"(?:隐藏|不(?:显示|标注|展示|保留)|不必显示|不写)(?:全部|任何|所有|内容|资料|材料|原文|的|\s)*(?:出处|来源)|(?:出处|来源).{0,5}(?:不显示|隐藏)|\b(?:hide|omit|no)\s+(?:all\s+)?(?:sources|citations|attribution)\b",
        text,
        re.I,
    ):
        return "hide"
    if re.search(
        r"(?:显示|标注|展示|保留|注明|标明)(?:全部|所有|内容|资料|材料|原文|的|\s)*(?:出处|来源)|(?:出处|来源).{0,5}(?:全部显示|都显示)|\b(?:show|include|display)\s+(?:all\s+)?(?:sources|citations|attribution)\b",
        text,
        re.I,
    ):
        return "show"
    return ""
