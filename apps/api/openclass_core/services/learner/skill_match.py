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


def describes(topic, text):
    """Allow an intervening qualification in a compound CJK topic, preserving both parts."""
    if matches(topic, text):
        return True
    phrase = normalized(topic)
    if not re.fullmatch(r"[\u3400-\u9fff]{5,16}", phrase):
        return False
    value = normalized(text)
    return any(
        re.search(
            re.escape(phrase[:i]) + r"[^。！？\n]{1,32}" + re.escape(phrase[i:]), value
        )
        for i in range(2, len(phrase) - 1)
    )


def lesson_candidates(conn, owner, terms):
    """The owner's current index supplies navigation hints, never a grade or a quotation."""
    if (
        not terms
        or not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ridoc_lesson_index'"
        ).fetchone()
    ):
        return set()
    return {
        row["lesson_id"]
        for row in conn.execute(
            """SELECT DISTINCT l.lesson_id,l.title FROM ridoc_lesson_index l
           JOIN learner_goals g ON l.owner_user_id=g.owner_user_id AND l.lesson_id=g.origin_lesson
           WHERE l.owner_user_id=? AND g.retained=1 AND EXISTS(
             SELECT 1 FROM learner_checks c WHERE c.goal_id=g.id AND c.owner_user_id=g.owner_user_id
               AND c.answered_at IS NOT NULL AND c.result NOT IN ('void','pending') AND c.method!='step'
           )""",
            (owner,),
        )
        if any(describes(t, row["title"]) for t in terms)
    }
