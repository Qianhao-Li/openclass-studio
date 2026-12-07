"""Bind the optional diagram to a locally authorized, frozen board write."""
from hashlib import sha256
import os
from pathlib import Path
import re

from ..staged_board_assets import current_staged_board_assets
from ..teaching_policy import current_teaching_decision
from .assets import artifact_bytes
from .components import ComponentArtifact
from .concept_illustration import eligible_observation, illustrate_concept

_DECLINES = re.compile(r"(?:只|仅)(?:需|要)?(?:用|写)?(?:一[句段行]话?|纯)?(?:文字|文本|正文)|(?:不要|无需|不用|别|禁止|请勿|不画|不绘)(?:.{0,10}图|画图|插图|动画|互动)|\b(?:text only|only text|without (?:a |any )?(?:diagram|visuals?)|no (?:diagrams?|graphics?|visuals?)|texte seulement|sans schéma)\b", re.I)
_REQUEST = re.compile(r"(?:画|绘制|添加|展示|给出).{0,8}(?:图|示意)|\b(?:draw|illustrate|diagram|schéma)\b", re.I)


def section_level(levels):
    if len(levels) > 1 and levels[0] < min(levels[1:]):
        return min(levels[1:])
    return min(levels, default=1)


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


def _permitted(request):
    from .concept_illustration import _QUOTED
    message = _QUOTED.sub(" ", request.message)
    return (os.getenv("OPENCLASS_BOARD_GENUI_ENABLED", "true").casefold() in {"true", "1", "yes"}
            and not _DECLINES.search(message)
            and (request.board_visual_mode != "on_request" or _REQUEST.search(message)))


def freeze_observation(requirement, request, *, retry):
    if requirement is not None and not retry:
        decision = current_teaching_decision()
        hint = decision.concept_observation if decision and not decision.board_write_opt_out else None
        requirement.concept_observation = eligible_observation(hint, request.message) if _permitted(request) else None


def add_frozen_illustration(document, requirement, request, *, owner, lesson_id, adapter, on_activity, is_cancelled):
    stage = current_staged_board_assets()
    if not requirement or not stage or stage.owner_user_id != owner or not _permitted(request):
        return document

    def retain(_owner, spec):
        js = (Path(__file__).parent / "static" / "concept-document.js").read_bytes()
        script_hash = sha256(js).hexdigest()
        resource = ComponentArtifact(spec=spec, dependencies={"script": script_hash})
        raw = artifact_bytes(resource)
        digest = sha256(raw).hexdigest()
        stage.figure_payloads[digest] = {digest: raw, script_hash: js}
        return digest

    return illustrate_concept(document, goal=requirement.concept_observation, owner=owner, adapter=adapter,
                              allowed=lambda section, labels, view: True, retain=retain, on_activity=on_activity,
                              is_cancelled=is_cancelled, lesson_id=lesson_id)
