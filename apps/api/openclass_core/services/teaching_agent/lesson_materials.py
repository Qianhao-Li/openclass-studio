"""Citation visibility for materials selected in this turn."""
import re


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
