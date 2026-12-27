"""Local display choices apply to named information inside an authorized board write."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from openclass_core.models import BoardFragmentPreference, BoardPresentationClause

PLAIN = re.compile(
    r"(?:只|仅)(?:需|要)?(?:用|以|在|写|保留为|保留在)?(?:一[句话段行]|几句)?(?:普通|纯|简短的?|常规)?(?:正文|文字|文本)"
    r"|(?:写成|写为|表述为|作为|放在|保留在)(?:一句|一段)?(?:普通|纯)?(?:正文|文字)(?:中|里)?"
    r"|\b(?:only (?:use )?(?:plain )?text|(?:plain )?text only|prose only|texte seulement|uniquement (?:en )?texte)\b",
    re.I,
)
NO = re.compile(
    r"不要|不用|无需|别|禁止|请勿|不能|不需要|不要再|\b(?:never|without|no|do not|don['’]t|sans)\b", re.I
)
STYLE = re.compile(
    r"特殊(?:的)?(?:效果|展示|呈现)|富(?:组件|展示)|样式|卡片|图卡|特别效果|单列卡|special (?:effects?|visuals?)|rich (?:visuals?|components?)",
    re.I,
)
TABLE = re.compile(r"普通表格|列表格|表格|data table|tableau|\btables?\b", re.I)
TABLE_ONLY = re.compile(
    r"(?:只|仅)(?:需|要|用|保留|列在|放在|使用)?(?:用)?(?:一张)?(?:普通|原生|简短的)?表格"
    r"|\b(?:only (?:in|as|use)\s+(?:a |the )?(?:plain )?table|(?:plain )?table only|uniquement (?:en |dans un )?tableau)\b",
    re.I,
)
IMAGE = re.compile(r"照片|肖像|图片|配图|合照|人像|photographs?|portraits?|photos?|\bimages?\b", re.I)
CHART = re.compile(
    r"坐标图|函数图像|折线|柱状|条形|饼图|散点|直方|趋势图|画图|绘图|图表|图形|用图|进.{0,3}图|成图|画出来|画出|作图|绘制|chart|graph|\bplot|graphiqu",
    re.I,
)
INTERACTIVE = re.compile(r"互动|交互|滑块|动画|interactive|slider|animation|interactif", re.I)
VISUAL_REQUEST = re.compile(
    r"(?:请|可以|允许|需要|用|给|继续|希望|想要|要求|单独|直接|要|也可|应)\s*(?:(?:用|单独|真实|可靠|一个|一张|这种)\s*)*(?:画|绘|折线|柱状|条形|图|配图|作图|放在|展示|显示|添加|使用)|\b(?:show|display|plot|chart|graph|draw|use|include|allow|affiche[rz]?|trac[eé]r?)\b",
    re.I,
)
GLUE = re.compile(
    r"^(?:请|再|也|要|也可|只|把|将|我|让我|先|今天|本次|这次|按(?:年|季|月|周|日|小时|分钟)(?:度)?|所有(?:数据|内容)?|全部(?:数据|内容)?|整[篇页个份].*|全文|这一页|任何(?:数据|内容)?|每个|the board|all(?: data)?|everything|please|just|all figures)$",
    re.I,
)
ANAPHORA = re.compile(
    r"^(?:它|此项|该项|这项|这组(?:数据)?|该组(?:数据)?|这台|这个指标|该指标|它的读数|其(?:数据|读数)?|it|that (?:metric|item)|these data)$",
    re.I,
)
SUBJECT_MODIFIER = re.compile(
    r"(?:的?部分|这(?:一)?[组项台行列]|这一指标|这个指标|这组数据|这一部分|的数据)$"
)
SUBJECT_START = re.compile(r"^(?:(?:对于|针对|关于|至于|其中|现在|另请|请把|请将|只把|单就|把|将|对|请)\s*)+")
EXPLANATION = re.compile(
    r"^(?:为什么|如何|怎么|解释.{0,5}句|讨论.{0,5}说法|\s*(?:why|how|explain (?:the|this) (?:phrase|line|sentence)))",
    re.I,
)
AFTER_STYLE = re.compile(
    r"(?:\b(?:for|of|about)\s+|(?:比较|展示|表示|标出|保留|列出|描绘|显示|呈现|介绍))\s*(.{1,74}?)\s*$", re.I
)
BEFORE_EN = re.compile(
    r"^(?:please\s+)?(?:show|display|render|keep|present|leave|use)\s+(.+?)\s+(?:in|as|using|with|out of)\s+",
    re.I,
)
GLOBAL = re.compile(
    r"^(?:本次|这次|本页|请)?\s*(?:所有|全部|整页|全篇|整篇|全文|一律|任何|都仅|都只|all (?:data|content)|everything)",
    re.I,
)


def norm(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def names_match(subject, text):
    name, value = norm(subject), norm(text)
    if not name or not value:
        return False
    if name.isascii():
        return bool(re.search(r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])", value))
    return name in value


def _subject(raw):
    name = SUBJECT_START.sub("", raw.strip(' 「」“”"『』:：')).strip()
    name = re.sub(
        r"(?:现在)?(?:也|就|请|就请|则|仍然|仍|应该|可以|需要|也可以|也可|单独|只)$", "", name
    ).strip()
    name = SUBJECT_MODIFIER.sub("", name).strip()
    if (
        not name
        or len(name) > 64
        or GLUE.fullmatch(name)
        or GLOBAL.match(name)
        or re.search(r"[。！？，；：]|(?:教我|让我|我想|内容只|原题|引文|有人说)", name)
    ):
        return ""
    return name


def scope_intro(clause):
    match = re.fullmatch(
        r"(?:对于|针对|关于|至于|就|for\s+|as for\s+|pour\s+|quant à\s+)(.{1,68})", clause, re.I
    )
    return _subject(match[1]) if match else ""


def named_forms(clause):
    return {kind for pattern, kind in ((CHART, "chart"), (IMAGE, "image"), (INTERACTIVE, "interactive"), (TABLE, "table"))
            if pattern.search(clause)}


def excluded_forms(clause):
    negative = NO.search(clause)
    if not negative or EXPLANATION.search(clause) or PLAIN.search(clause) or STYLE.search(clause):
        return set()
    return named_forms(clause[negative.start():])


def _form(clause):
    if (m := TABLE_ONLY.search(clause)) and not NO.search(clause[:m.start()]):
        return m, "table", True
    if m := PLAIN.search(clause):
        return m, "all", False
    negative = NO.search(clause)
    found = [
        (pattern, name)
        for pattern, name in [
            (STYLE, "rich"),
            (CHART, "chart"),
            (IMAGE, "image"),
            (INTERACTIVE, "interactive"),
            (TABLE, "table"),
        ]
        if pattern.search(clause)
    ]
    if not found:
        return None
    if negative:
        medium = "rich" if STYLE.search(clause) else found[0][1]
        return negative, medium, False
    positive = VISUAL_REQUEST.search(clause)
    if positive:
        return positive, found[0][1], True
    return None


def scoped_rules(clause, previous_subject="", hints: Iterable[BoardPresentationClause] = ()):
    """Hints from the existing turn router must point back to a learner-authored directive."""
    if EXPLANATION.search(clause):
        return []
    form = _form(clause)
    if form is None:
        return []
    match, medium, allow = form
    if GLOBAL.match(clause):
        return []
    candidates = [
        h.subject
        for h in hints
        if h.instruction.strip() in clause
        and _subject(h.subject)
        and (names_match(h.subject, clause) or norm(h.subject) == norm(previous_subject))
    ]
    prefix = _subject(clause[: match.start()])
    en = BEFORE_EN.match(clause)
    if en:
        prefix = _subject(en[1].removeprefix("the "))
    if not candidates and prefix:
        candidates = [prefix]
    if not candidates:
        after = AFTER_STYLE.search(clause[match.start() :])
        if after:
            candidates = [_subject(after[1])]
        else:
            obj = re.search(
                r"(?:不要|不用|不要给|别给|不用给)(?:把|将|给)?(.{1,44}?)(?:加特殊|放进|画成|做成|做成图|配图|作图)",
                clause,
            )
            if obj:
                candidates = [_subject(obj[1])]
    if (
        not any(candidates)
        and previous_subject
        and (negative_complement(clause) or TABLE.search(clause) or PLAIN.search(clause))
    ):
        candidates = [previous_subject]
    result = []
    for raw in candidates:
        for part in re.split(r"\s+and\s+|和|以及|、", raw):
            name = _subject(part)
            if ANAPHORA.fullmatch(name):
                name = previous_subject
            if name and not GLUE.fullmatch(name):
                if medium == "table" and allow and TABLE_ONLY.search(clause):
                    result.append(BoardFragmentPreference(subject=name, medium="rich", allow=False))
                result.append(BoardFragmentPreference(subject=name, medium=medium, allow=allow))
    return result


def negative_complement(clause):
    return bool(NO.match(clause) and not GLOBAL.match(clause))


def merge_rules(previous, updates):
    rules = {(norm(r.subject), r.medium): r for r in previous}
    for rule in updates:
        if rule.medium == "all" and not rule.allow:
            rules = {k: v for k, v in rules.items() if k[0] != norm(rule.subject)}
        rules[(norm(rule.subject), rule.medium)] = rule
    return list(rules.values())


def permits(rules, labels, media):
    for subject in {norm(r.subject) for r in rules}:
        if not any(names_match(subject, label) for label in labels):
            continue
        choices = {r.medium: r.allow for r in rules if norm(r.subject) == subject}
        for kind in media:
            default = choices.get("all", True)
            if kind != "table":
                default = choices.get("rich", default)
            if not choices.get(kind, default):
                return False
    return True
