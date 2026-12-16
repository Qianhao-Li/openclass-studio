"""Topic matching is conservative. Vector similarity alone never establishes a skill."""

import re
import unicodedata


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def matches(topic, text):
    needle, content = normalized(topic), normalized(text)
    if not needle:
        return False
    if re.search(r"[\u3040-\u9fff\uac00-\ud7af]", needle):
        return needle in content and (len(needle) > 1 or content == needle)
    return bool(re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", content))


def subject_terms(request, decision):
    signal = getattr(decision, "study_memory", None)
    subject = getattr(getattr(decision, "concept_observation", None), "subject", "")
    direct = [
        s
        for s in (signal.focus if signal else "", subject)
        if s and matches(s, request.message)
    ]
    if direct and signal:
        direct.extend(a for a in signal.equivalents if 1 < len(a) <= 80)
    return list(dict.fromkeys(normalized(s) for s in direct))[:5]


def applies(topic, message, terms):
    return not topic or matches(topic, message) or any(matches(topic, x) for x in terms)
