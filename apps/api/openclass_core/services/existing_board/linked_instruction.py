"""Extend an existing edit to declared views only with a learner-authored instruction."""

import re

_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|«[^»]*»|\x60[^\x60]*\x60')
_REFRESH = re.compile(
    r"同步(?:更新)?|重算|重新计算|更新.{0,12}(?:图|差值|关联)|"
    r"\b(?:update|refresh|recalculate|sync)\b.{0,32}\b(?:charts?|plots?|results?|differences?|linked|dependents?)\b|"
    r"(?:recalculer|recalculez|actualiser|actualisez).{0,28}(?:graphiques?|résultats?|écarts?)",
    re.I,
)
_LIMIT = re.compile(
    r"不要|不用|不必|仅(?:改|修改)|只(?:改|修改)|如果|假设|"
    r"\b(?:never|only|without|if|suppose|pas|seulement|si)\b|\bdo not\b|don't",
    re.I,
)


def requests_linked_refresh(message: str, evidence: str) -> bool:
    authored = _QUOTED.sub("", message)
    return bool(
        evidence.strip()
        and evidence in authored
        and _REFRESH.search(evidence)
        and not _LIMIT.search(authored)
    )
