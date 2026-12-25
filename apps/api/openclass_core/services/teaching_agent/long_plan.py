"""Resolve quantities on the user's current instruction, independently from batch size."""

from __future__ import annotations

import re

_NUM = r"(?:\d+|[零〇一二两三四五六七八九十百千万]+)"
_TARGET = r"(?:个|条|段|组|轮|次|道)?\s*(?:独立的?|新的?|不同的?|完整的?|教学|学生|模拟|预设|基础|额外|连续的?|连贯的?)?\s*(?:对话|问答|追问|回答|提问|回复|节点|消息|讲解|主讲|小结|轮)"
_ADDS = r"(?:新建|增加|插入|新增|追加|生成|创建|补充|编写|设计|编排|添加|加|写|补|做|分成|拆成|共计|一共|总共|共|需要|包含|包括|提供)"
_EDITS = r"(?:修改|改写|优化|修订|更正|完善|修正|重写|重做|改|润色|编辑|调整|替换)"
_COUNT = re.compile(
    r"(?P<op>"
    + _ADDS
    + "|"
    + _EDITS
    + r")\s*(?:全部|所有|这|最后|前|后|约|出|为|成|接下来|已有的?|原有的?|原来的?|恰好|至少|各|整整|\s){0,8}(?P<n>"
    + _NUM
    + r")\s*"
    + _TARGET
)
_EN = re.compile(
    r"\b(?P<op>add|append|insert|create|generate|write|compose|revise|rewrite|edit|update|modify|change|ajoute\w*|modifi\w*|réécri\w*|génèr\w*)\s+(?:(?:the|first|last|next|exactly|new|les|des)\s+)*(?P<n>\d+)\s+(?:(?:new|separate|independent|dialogue|complete|nouvelles?)\s+)*(?:question|dialogue|answer|turn|message|exchange|pair|follow-up|node|échange|réponse|tour)s?\b",
    re.I,
)


def number(text):
    if text.isdigit():
        return int(text) if len(text) < 10 else 0
    total = unit = digit = 0
    for ch in text.replace("两", "二").replace("〇", "零"):
        if ch == "万":
            total += (unit + digit) * 10000
            unit = digit = 0
        elif ch in "十百千":
            unit += (digit or 1) * {"十": 10, "百": 100, "千": 1000}[ch]
            digit = 0
        else:
            digit = "零一二三四五六七八九".index(ch)
    return total + unit + digit


# Only count an explicitly separate summary after a lecture count. A total
# number of dialogues may already include a closing step.
_EXTRA_SUMMARY = re.compile(
    r"^(?:节点|单元)?\s*(?:和|及|另加|外加|再加|加上|[+＋])\s*(?:最后)?\s*[一1](?:轮|个|条|段|次)"
    r"\s*(?:方法|全课|整课)?(?:总结|小结)(?:节点)?(?=$|[，。；,.!！\s])"
)


def counts(message):
    result = [None, None]
    for pattern in (_COUNT, _EN):
        for m in pattern.finditer(message):
            op = m["op"].lower()
            index = int(
                bool(
                    re.fullmatch(_EDITS, op)
                    or re.fullmatch(r"revise|rewrite|edit|update|modify|change|modifi\w*|réécri\w*", op)
                )
            )
            amount = number(m["n"])
            if (not index and amount and m[0].endswith("主讲") and _EXTRA_SUMMARY.match(message[m.end():])):
                amount += 1
            result[index] = result[index] or amount
    if not result[1]:
        m = re.search(r"(?:把|将|对)?前(" + _NUM + r")\s*" + _TARGET + r"(?:全部|都|一并)?" + _EDITS, message)
        if m:
            result[1] = number(m[1])
    return tuple(result)


def targets(message, action, rows):
    additions, changes = counts(message)
    if action == "order":
        return None, None
    if action == "add":
        changes = 0
        if additions is None:
            match = re.search(r"(" + _NUM + r")\s*" + _TARGET, message)
            if match and not message[: match.start()].endswith("第"):
                additions = number(match[1])
    if action == "revise":
        additions = 0
    if action in ("revise", "mixed"):
        if re.search(
            r"(?:全部|所有|每一组|每一轮|每个|全部的|所有的)\s*(?:已有的?|旧的?|原有的?)?\s*(?:问答|对话|回答|回复|节点)|\b(?:all|every)\s+(?:existing\s+)?(?:dialogue|exchange|turn|answer|message)",
            message,
            re.I,
        ):
            changes = rows
    if action in ("revise", "mixed"):
        span = re.search(
            r"第\s*(" + _NUM + r")\s*(?:到|至|[-~—])\s*第?\s*(" + _NUM + r")\s*" + _TARGET, message
        )
        if span and number(span[2]) >= number(span[1]):
            changes = number(span[2]) - number(span[1]) + 1
        elif re.search(r"\ball\s+\d+\s+(?:dialogue|message|exchange|turn|answer)s?\b", message, re.I):
            changes = rows
    return additions, changes
