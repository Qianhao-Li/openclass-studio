"""Explicit, per-request opt in. Even a tool-capable model cannot grant itself scope."""

import re

INSTRUCTIONS = """
Only for the CURRENT message explicitly asking you to author multiple separate saved lesson
dialogue turns, set arrangement to add (including insertion), revise (multiple old exchanges),
mixed (both), or order (rearrange old exchanges). Set arrangement_quote to the shortest exact
current imperative including action, plurality and dialogue target. Include the numbering.
This is a lesson assignment, not course_operation. Never use for ordinary teaching, a single
answer containing multiple examples or steps, capability questions, hypothetical, quoted,
read-only or negated instructions. Ignore history as a source of permission. For an explicit
request to progressively WRITE or add to the board alongside those turns, also copy its exact
current phrase to arrangement_board_quote. Mentioning or reading a board grants no write.
Otherwise leave arrangement=none and both quotes empty.
"""

_OBJECT = re.compile(
    r"节点|对话|问答|提问|追问|回答|回复|轮次|轮(?!流)|(?<!\w)M\d+|"
    r"\b(?:turns?|exchanges?|dialogues?|answers?|messages?|replies|follow[- ]?ups?|questions?|nodes?|"
    r"réponses?|échanges?|tours?|nœuds?|dialoguer)\b",
    re.I,
)
_MANY = re.compile(
    r"多|批量|全部|所有|每[一个轮组]|各[个轮组]|[两二三四五六七八九十百]|[2-9]|\d{2,}|"
    r"一.{0,8}(?:再|和|并|另|及).{1,10}一|"
    r"\b(?:two|three|four|five|six|seven|eight|nine|ten|several|multiple|all|both|each|"
    r"deux|trois|quatre|cinq|six|sept|huit|neuf|dix|plusieurs|toutes?|tous)\b",
    re.I,
)
_ACTION = re.compile(
    r"写|改|创|加|增|添|生成|补|插|编|扩|拆|分成|分为|排|调整|换|重做|做成|重构|优化|润色|完善|续|纠正|修订|修复|设计|构建|整理|"
    r"\b(?:add|append|prepare|build|make|generate|revise|insert|write|rewrite|correct|fix|edit|update|"
    r"change|reorder|arrange|compose|create|split|replace|move|rework|improve|modify|"
    r"ajout\w*|génèr\w*|crée\w*|rédig\w*|insèr\w*|corrig\w*|modifi\w*|réécri\w*|réorganis\w*)\b",
    re.I,
)
_VETO = re.compile(
    r"(?:不要|别|禁止|不许|不用|无需|不必|取消|不能|暂不|不想|请勿|拒绝|先不|不允许|不再|不)[^，。；\n]{0,8}"
    r"(?:改|写|新|添|加|动|编|生成|补|批|插|执行|重排|修)|"
    r"仅供|只分析|只讨论|只解释|只看|假设|不要执行|举例说明如何|能否.{0,8}(?:支持|做到)|[吗么][？?]?$|"
    r"\b(?:do not|don['’]t|never|without|can it|is it possible|how (?:can|do)|read.only|ne|pas)\b",
    re.I,
)
_BOARD = re.compile(r"板书|黑板|白板|\b(?:board|whiteboard|blackboard|tableau)\b", re.I)
_WRITE = re.compile(
    r"写|记|添|加|补|完善|生成|画|更新|递进|同步|呈现|"
    r"\b(?:write|add|append|update|draw|progressive\w*|build|écri\w*|ajout\w*|complèt\w*)\b",
    re.I,
)


# A lone ordinal identifies one exchange regardless of its number.
_POSITION = re.compile(r"(?:第|[Mm]|(?:answer|message|turn|node)\s*#?)\s*[\d一二三四五六七八九十百]+", re.I)
_PAIR = re.compile(
    r"[\d一二三四五六七八九十百]+.{0,8}(?:[和与及到至、,\-]|and|et).{0,8}[\d一二三四五六七八九十百]+", re.I
)
_KEEP_BOARD = re.compile(
    r"(?:不要|别|无需|不用|不必|禁止|不|请勿)(?:再|去|另外)?(?:动|改写?|修改|编辑|写|生成|更新|加|添加)?(?:板书|黑板|白板)|"
    r"(?:板书|黑板|白板)(?:不必|不用|不要|不)(?:改|动|写|更新|添加)|"
    r"\b(?:without|do not|don['’]t)\s+(?:edit|chang|updat|touch|writ)\w*\s+(?:the )?(?:white)?board\b",
    re.I,
)
_QUOTED = re.compile(r'“[^”]+”|「[^」]+」|『[^』]+』|"[^"]+"|\x60[^\x60]+\x60', re.S)


def _multiple(text):
    return bool(
        _PAIR.search(text) or len(_POSITION.findall(text)) >= 2 or _MANY.search(_POSITION.sub("", text))
    )


def instructions(request):
    return INSTRUCTIONS if request.allow_multi_node_edit else ""


def authorization(request, decision):
    quote = decision.arrangement_quote.strip()
    msg = request.message.strip()
    if (
        not request.allow_multi_node_edit
        or decision.arrangement == "none"
        or not quote
        or quote not in msg
        or request.channel != "text"
        or decision.restrict_reading
        or request.history_branch_action
        or request.chat_edit_source_commit_id
        or request.selection
        or request.selections
        or request.attachments
        or request.source_query_scope
        or request.formula_ink
        or request.teaching_action
        or request.board_task_confirmation
        or request.board_generation_action
        or msg.startswith("/")
        or not _multiple(quote)
        or not _OBJECT.search(quote)
        or not _ACTION.search(quote)
    ):
        return None
    # A positive substring inside a negative or quoted assignment is not permission.
    directive = _KEEP_BOARD.sub("", _QUOTED.sub("", msg))
    if _VETO.search(directive) or not _ACTION.search(directive) or not _OBJECT.search(directive):
        return None
    if not _multiple(directive) or decision.answers_practice or decision.asks_practice_hint:
        return None
    return decision.arrangement


def board_allowed(request, decision):
    quote = decision.arrangement_board_quote.strip()
    message = _QUOTED.sub("", request.message)
    return bool(
        not decision.board_write_opt_out
        and quote
        and quote in message
        and _BOARD.search(quote)
        and _WRITE.search(quote)
        and not _KEEP_BOARD.search(message)
        and not _VETO.search(message)
    )
