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
An explicit request to create an entire lesson or use openclass-course to generate a lesson is an
add assignment even without a count. Quote the command literally. An explanation of the skill, a
syllabus, or a request to discuss possible lessons does not constitute a writing assignment.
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
    r"写|改|创|加|增|添|生成|补|插|编|扩|拆|分成|分为|排|调整|换|移动|移到|移至|重做|做成|重构|优化|润色|完善|续|纠正|修订|修复|设计|构建|整理|"
    r"\b(?:add|append|prepare|build|make|generate|revise|insert|write|rewrite|correct|fix|edit|update|"
    r"change|move|reorder|arrange|compose|create|split|replace|rework|improve|modify|"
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
_POSITION = re.compile(r"(?:第|[Mm]|(?:answer|message|turn|node)\s*#?)\s*([\d一二三四五六七八九十百]+)", re.I)
_PAIR = re.compile(
    r"[\d一二三四五六七八九十百]+.{0,8}(?:[和与及到至、,\-]|and|et).{0,8}[\d一二三四五六七八九十百]+", re.I
)
# The same opt-out protects the editor and is excluded from node-only decisions.
_DOCUMENT = r"(?:板书|黑板|白板|文档|讲义|正文)"
_LEAVE = r"(?:不要|别|无需|不用|不必|禁止|请勿|不)(?:再|去|另外)?"
_CHANGE = r"(?:动|改[动写]?|更改|修改|编辑|写|生成|更新|添加|加)"
_KEEP_BOARD = re.compile(
    rf"{_LEAVE}{_CHANGE}?(?:我的|这个|当前|这份)?{_DOCUMENT}|"
    rf"{_DOCUMENT}{_LEAVE}{_CHANGE}|"
    r"\b(?:without|do not|don['’]t)\s+(?:edit|chang|updat|touch|writ)\w*\s+(?:the )?(?:white)?board\b",
    re.I,
)
_QUOTED = re.compile(r'“[^”]+”|「[^」]+」|『[^』]+』|"[^"]+"|\x60[^\x60]+\x60', re.S)


def _node_directive(text):
    # Keep a negation if its scope also includes another target.
    def standalone(match):
        suffix = match.string[match.end():].lstrip()
        return match[0] if suffix.startswith(("和", "及", "、", "与", "以及", "and ")) else ""
    return _KEEP_BOARD.sub(standalone, _QUOTED.sub("", text))


def _multiple(text):
    return bool(
        _PAIR.search(text) or len(_POSITION.findall(text)) >= 2 or _MANY.search(_POSITION.sub("", text))
    )


def instructions(request):
    return INSTRUCTIONS if request.allow_multi_node_edit else ""


_COURSE = re.compile(
    r"openclass[-_ ]course(?:-skill)?|(?:课程生成|批量制课|制课)(?:的)?\s*(?:skill|技能)|(?:一整节|一整堂|完整的?一节|整节|全套的?一节|一节完整的?)课(?:程)?|(?:complete|full|entire)\s+lesson|(?:cours|leçon)\s+compl(?:et|ète)",
    re.I,
)
_MAKE = re.compile(
    r"生成|制作|编写|创建|编排|设计(?:一|完整)|制课|写出|产出|调用|做一|(?:create|generate|write|compose|make|build|crée\w*|génèr\w*|rédig\w*)\b",
    re.I,
)
_RESUME = re.compile(
    r"(?:/resume-lesson\s+([a-f0-9]{32})(?: (?:show|hide))?|继续(?:上次的?|上次未完成的?)?(?:课程编排|编排课程|制课|编排)|resume (?:the )?lesson (?:composition|editing)|reprendre la composition)[。.!]?",
    re.I,
)


def whole_lesson(text):
    directive = _node_directive(text).strip()
    return bool(
        _COURSE.search(directive)
        and _MAKE.search(directive)
        and not _VETO.search(directive)
        and not re.search(
            r"^(?:请问|请解释|我|想知道|请)?(?:如何|怎么|介绍|示例)|只(?:生成|要|写)[^，。]{0,8}(?:目录|大纲|计划)|\bhow\b|[?？]$",
            directive,
            re.I,
        )
    )


def eligible(request):
    return (
        request.allow_multi_node_edit
        and request.channel == "text"
        and not (
            request.history_branch_action
            or request.chat_edit_source_commit_id
            or request.selection
            or request.selections
            or request.attachments
            or request.source_query_scope
            or request.formula_ink
            or request.teaching_action
            or request.board_task_confirmation
            or request.board_generation_action
        )
    )


def resume_code(request):
    match = _RESUME.fullmatch(request.message.strip())
    return (match[1] or "latest") if match and eligible(request) else None


def authorization(request, decision, *, single_target=None):
    quote = decision.arrangement_quote.strip()
    msg = request.message.strip()
    # A single explicitly named exchange authorizes only that operation and position.
    def requested(text):
        if single_target is None:
            return _multiple(text)
        from .long_plan import counts, number
        if decision.arrangement == "add" and single_target == 0:
            return counts(text)[0] == 1
        if decision.arrangement == "revise" and single_target:
            positions = _POSITION.findall(text)
            return len(positions) == 1 and number(positions[0]) == single_target
        return False

    if (
        request.allow_multi_node_edit
        and whole_lesson(msg)
        and decision.arrangement in ("add", "mixed")
        and quote
        and quote in msg
        and decision.intent == "learning_need"
        and not decision.restrict_reading
        and not (decision.answers_practice or decision.asks_practice_hint)
    ):
        from .lesson_materials import selected

        if not eligible(request) and (
            request.channel != "text"
            or request.history_branch_action
            or request.chat_edit_source_commit_id
            or request.teaching_action
            or request.board_task_confirmation
            or request.board_generation_action
            or not selected(request)
        ):
            return None
        return decision.arrangement if decision.arrangement in ("add", "mixed") else "add"
    if (
        not request.allow_multi_node_edit
        or decision.arrangement == "none"
        or not quote
        or quote not in msg
        or request.channel != "text"
        or decision.restrict_reading
        or request.history_branch_action
        or request.chat_edit_source_commit_id
        or request.formula_ink
        or request.teaching_action
        or request.board_task_confirmation
        or request.board_generation_action
        or msg.startswith("/")
        or not requested(quote)
        or not _OBJECT.search(quote)
        or not _ACTION.search(quote)
    ):
        return None
    if request.selection or request.selections or request.attachments or request.source_query_scope:
        from .lesson_materials import selected

        # Explicit batch creation can use verified sources without a special
        # course keyword. Do not extend this to revisions or unbound attachments.
        if (decision.arrangement != "add" or decision.intent != "learning_need"
                or not selected(request) or quote not in _QUOTED.sub("", msg)):
            return None
    # A positive substring inside a negative or quoted assignment is not permission.
    directive = _node_directive(msg)
    if _VETO.search(directive) or not _ACTION.search(directive) or not _OBJECT.search(directive):
        return None
    if not requested(directive) or decision.answers_practice or decision.asks_practice_hint:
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
