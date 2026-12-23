"""Resolve user instructions about presentation after the normal board write gate."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from openclass_core.models import BoardFormExclusion, BoardFragmentPreference, BoardPresentationDirectives
from .fragment_preferences import (
    PLAIN, NO, STYLE, TABLE_ONLY, VISUAL_REQUEST, excluded_forms, named_forms, merge_rules, names_match, permits, scoped_rules, scope_intro,
)


QUOTED = re.compile(
    r"""(?:\x60{3}[\s\S]*?\x60{3}|“[^”]*”|「[^」]*」|『[^』]*』|«[^»]*»|"[^"]*"|(?<!\w)'[^'\n]+'(?!\w))"""
)
CONTROLLED_LIST = (
    r"(?:(?:可(?:以)?|能)(?:操作|排序|筛选|过滤|勾选)的?(?:数据|排序|比较|对照)?(?:表格?|列表)"
    r"|(?:sortable|filterable|editable|selectable)\s+(?:data\s+)?(?:table|list)s?\b)"
)
REQUEST_LIST = re.compile(
    r"(?:追加|添加|插入|制作|生成|展示|提供|做)\s*(?:一?[个张份])?(?:新的?)?\s*" + CONTROLLED_LIST
    + r"|\b(?:add|append|insert|build|show|create|make|provide)\s+(?:(?:a|an|the)\s+)?" + CONTROLLED_LIST,
    re.I,
)
VETO_LIST = re.compile(
    r"(?:不要|不用|无需|别|请勿|不需要).{0,16}" + CONTROLLED_LIST
    + r"|\b(?:do\s+not|don['’]t|never|no)\s+.{0,20}" + CONTROLLED_LIST,
    re.I,
)
VISUAL = r"(?:可视化|图表|图解|示意图|关系图|结构图|架构图|流程图|曲线|思维导图|滑块|模拟|演示|模型图|图像|地图|图示|动画|互动|交互|画图|配图|图形|图|charts?|graphs?|diagrams?|figures?|plots?|visuali[sz]ations?|maps?|sliders?|animations?|simulations?|interactive|schémas?|graphiques?|visuels?)"
REQUEST = re.compile(
    r"(?:画|绘|做|生成|添加|插入|制作|用|显示|需要|提供|展示|希望|想要).{0,28}"
    + VISUAL
    + r"|\b(?:draw|show|make|create|add|render|plot|use|build|trace|crée|ajoute|montre)\b.{0,36}\b"
    + VISUAL
    + r"|(?:可视化|画图|绘图|visualize|visualise)(?:一下|\s|$)",
    re.I,
)
VETO = re.compile(
    r"(?:只(?:要|用|写)|仅(?:需|用|要))\s*(?:纯)?(?:文字|文本)|(?:不要|不用|无需|别|不需要|禁止|请勿).{0,12}"
    + VISUAL
    + r"|\b(?:plain text only|text only|only text|no (?:visuals?|diagrams?|charts?|graphics?)|sans (?:schéma|visuel)|texte seulement)\b",
    re.I,
)
MENTION = re.compile(
    r"(?:解释|翻译|分析|讨论|解读|描述)(?:一下)?(?:这|那|此|如何|怎么)|(?:如何|怎么|怎样|是否).{0,10}(?:画|生成|绘制)|(?:给|为|读取|看)(?:这|那|已有的?).{0,8}图|"
    r"\b(?:explain|translate|describe|discuss|how (?:to|do|can)|what is|should (?:I|we))\b",
    re.I,
)
_ORDINAL = re.compile(
    r"第\s*([一二三四五六七八九十\d]+)\s*[小节章节段部分]+|\b(?:section|part|step|étape|partie)\s+(\d+)", re.I
)


def ordinal(text):
    match = _ORDINAL.search(text)
    if not match:
        return None
    number = match[1] or match[2]
    if number.isdecimal():
        return int(number)
    digits = "零一二三四五六七八九"
    if "十" in number:
        front, end = number.split("十", 1)
        if (not front or front in digits) and (not end or end in digits):
            return 10 * (digits.index(front) if front else 1) + (digits.index(end) if end else 0)
    return digits.index(number) if number in digits else None


@dataclass(frozen=True)
class PresentationPolicy:
    permitted: bool
    explicit: bool
    text_only: frozenset[int]
    requested: frozenset[int]
    restricted: bool
    fragments: tuple[BoardFragmentPreference, ...] = ()
    named_requests_only: bool = False
    plain_document: bool = False

    excluded_forms: tuple[BoardFormExclusion, ...] = ()
    section: int = 0

    def for_section(self, section):
        return replace(self, section=section) if self.excluded_forms and section != self.section else self

    def allows_medium(self, labels, media):
        denied = {r.medium for r in self.excluded_forms if r.section in (None, self.section)}
        return not denied.intersection(media) and permits(self.fragments, labels, media)

    def permits_fragment(self, labels, media):
        if not self.permitted or not self.allows_medium(labels, media):
            return False
        if self.named_requests_only:
            return any(rule.allow and (rule.medium in media or rule.medium == "rich")
                       and any(names_match(rule.subject, label) for label in labels) for rule in self.fragments)
        return True

    def allows_section(self, section):
        return (
            self.permitted
            and section not in self.text_only
            and (not self.restricted or section in self.requested)
        )


def section_level(levels):
    if len(levels) > 1 and levels[0] < min(levels[1:]):
        return min(levels[1:])
    return min(levels, default=1)


def markdown_sections(text):
    """Match editor heading order while ignoring Markdown examples and transport fences."""
    offsets, headings = 0, []
    fence = ""
    for line in text.splitlines(keepends=True):
        raw = line.strip()
        marker = re.match(r"^(\x60{3,}|~{3,})", raw)
        if marker:
            if not fence:
                fence = marker[1]
            elif raw.startswith(fence) and not raw.strip(fence[0]):
                fence = ""
        elif not fence and (heading := re.match(r"^(#{1,6})\s+(.+)", raw)):
            headings.append((offsets, len(heading[1]), heading[2]))
        offsets += len(line)
    level = section_level([h[1] for h in headings])
    sections = [(0, 0)]
    for position, rank, label in headings:
        if rank == level:
            sections.append((position, ordinal(label) or sections[-1][1] + 1))
    return sections


# A whole-turn restriction may still allow native equations and tables.
# Match a complete list, not a phrase nested inside a local subject or quote.
_NATIVE_LIST = re.compile(
    r"(?:^|(?<=[。！？.!?；;\n]))\s*(?:这一轮|这轮|本轮|本次|这次|全文|整篇|整节课|整份板书)?\s*"
    r"(?:请\s*)?(?:只|仅)(?:需要?|要|使用|用|保留|允许)(?:普通|纯|原生)?(?:文字|文本|正文)"
    r"(?:(?:\s*[、,，和与及]\s*|\s+)(?:(?:(?!图|和|与|及)[\u3400-\u9fff]){0,4}公式|算式|原生表格|表格|表))+(?=\s*(?:$|[。！；;\n]|[，,]\s*(?:暂不|不|无需|别|请勿)))"
    r"|(?:^|(?<=[.!?;\n]))\s*(?:please\s+)?(?:use\s+only|only\s+use)\s+(?:plain\s+)?text"
    r"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)(?:equations?|formulas?|tables?))+(?=\s*(?:$|[.;!?\n]))"
    r"|(?:^|(?<=[.!?;\n]))\s*(?:utilise[rz]?|emploie|employez)\s+(?:seulement|uniquement)\s+(?:du\s+)?texte"
    r"(?:(?:\s*,\s*|\s+et\s+)(?:des\s+)?(?:équations?|formules?|tableaux?))+(?=\s*(?:$|[.;!?\n]))",
    re.I,
)


def _outside_quotes(message):
    def replace_quote(match):
        text = match[0][1:-1]
        # A quoted metric name can identify a scope. Imperatives inside quotations are inert.
        contains_instruction = any(pattern.search(text) for pattern in (
            REQUEST, REQUEST_LIST, VETO, VETO_LIST, NO, PLAIN, VISUAL_REQUEST,
        ))
        return " " if len(text) > 72 or contains_instruction else text
    return QUOTED.sub(replace_quote, message or "")


def directives(message, previous: BoardPresentationDirectives | None = None, hints=()):
    learner = _outside_quotes(message)
    native_lists = list(_NATIVE_LIST.finditer(learner))
    preserve_tables = any(re.search(r"表|\b(?:tables?|tableaux?)\b", m[0], re.I) for m in native_lists)
    if native_lists:
        learner = _NATIVE_LIST.sub("只用文字", learner)
    valid_hints = [h for h in hints if h.instruction.strip() in learner and h.subject.strip() in learner]
    clauses = re.split(r"([，,。！？!?;；.\n]|但是|不过|\bbut\b|\bmais\b)", learner, flags=re.I)
    forbidden, requested = set(), set()
    blanket_veto = plain_all = explicit_all = named_request = False
    updates = []
    form_rules = {(r.section, r.medium): r for r in previous.excluded_forms} if previous else {}
    subject = ""
    for i in range(0, len(clauses), 2):
        clause = clauses[i].strip()
        if not clause:
            continue
        if i and clauses[i-1] not in {",", "，"}:
            subject = ""
        intro = scope_intro(clause)
        if intro and not (NO.search(clause) or PLAIN.search(clause) or VISUAL_REQUEST.search(clause)):
            subject = intro
            continue
        section = ordinal(clause)
        scoped = scoped_rules(clause, subject, valid_hints) if section is None else []
        if scoped:
            updates.extend(scoped)
            subject = scoped[-1].subject
            named_request |= any(r.allow and r.medium != "table" for r in scoped)
        elif forms := excluded_forms(clause):
            if section is not None and section < 1:
                continue
            for medium in forms:
                form_rules[(section, medium)] = BoardFormExclusion(medium=medium, section=section)
            # A turn consisting solely of a negative preference asks for no new figure.
            # In a teaching request the same preference suppresses just its named forms.
            negative = NO.search(clause)
            if (section is None and len([c for c in clauses[::2] if c.strip()]) == 1 and negative
                    and re.fullmatch(r"(?:今天|本次|这次|请|please|today|cette fois)?\s*", clause[:negative.start()], re.I)
                    and not re.search(r"但是|并且|另外|同时|让我|\band\b", clause[negative.end():], re.I)):
                blanket_veto = True
        elif VETO.search(clause) or VETO_LIST.search(clause) or PLAIN.search(clause) or (TABLE_ONLY.search(clause) and not NO.search(clause)) or (NO.search(clause) and STYLE.search(clause)):
            if section is None:
                blanket_veto = True
                plain_all |= bool(PLAIN.search(clause))
            else:
                forbidden.add(section)
        elif (REQUEST.search(clause) or REQUEST_LIST.search(clause)) and not MENTION.search(clause):
            for medium in named_forms(clause):
                form_rules.pop((section, medium), None)
            if section is None:
                explicit_all = True
            else:
                requested.add(section)
    if previous and not (explicit_all or blanket_veto or named_request):
        requested, forbidden = (
            (set(previous.requested_sections) - forbidden) | requested,
            (set(previous.text_only_sections) - requested) | forbidden,
        )
        explicit_all, blanket_veto = previous.request_all, previous.text_only_all
        named_request = previous.named_request
        plain_all = previous.plain_prose_all
    if native_lists:
        blanket_veto = True
        plain_all = not preserve_tables
    fragments = merge_rules(previous.fragments if previous else [], updates)
    if not (explicit_all or blanket_veto or requested or forbidden or fragments or form_rules):
        return None
    return BoardPresentationDirectives(request_all=explicit_all, text_only_all=blanket_veto,
        requested_sections=sorted(requested), text_only_sections=sorted(forbidden),
        fragments=fragments, named_request=named_request, plain_prose_all=plain_all, excluded_forms=list(form_rules.values()))


def resolve_directives(mode, value):
    value = value or BoardPresentationDirectives()
    requested, forbidden = value.requested_sections, value.text_only_sections
    explicit_all, blanket_veto = value.request_all, value.text_only_all
    explicit = explicit_all or bool(requested) or value.named_request
    limited = bool(requested) and not explicit_all and (mode == "on_request" or blanket_veto)
    permitted = (mode == "proactive" or explicit) and (not blanket_veto or limited)
    # Turn-only constraints must not persist as course-level exclusions.
    exclusions = tuple(value.excluded_forms)
    if blanket_veto and not permitted and not value.plain_prose_all:
        exclusions += tuple(BoardFormExclusion(medium=m) for m in ("image", "chart", "interactive"))
    return PresentationPolicy(permitted, explicit, frozenset(forbidden), frozenset(requested), limited,
        tuple(value.fragments), bool(mode == "on_request" and value.named_request and not explicit_all and not requested), value.plain_prose_all and not limited, exclusions)


def resolve(mode, message):
    return resolve_directives(mode, directives(message))
