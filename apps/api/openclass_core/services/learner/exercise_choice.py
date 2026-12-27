"""Select one new exercise locally, in one model call without forwarding previous exercises."""

import logging

from . import skills, memory_access, evidence_versions
from .store import connection

SEPARATOR = "<alternative-exercise>"
log = logging.getLogger(__name__)


def fresh_request(payload):
    context = payload.get("teaching_context") or {}
    return bool(context.get("practice_request"))


def instructions(payload):
    if not fresh_request(payload):
        return ""
    return """
The learner requested one new exercise. For local selection only, draft two standalone
candidate exercises with different contexts, numbers and representations, separated by the
literal line <alternative-exercise>. Do not number or label the candidates. Each must work
on its own. Only one will be shown. Never mention history or provide a solution unless asked.
"""


def choose(text, payload, question):
    if not fresh_request(payload):
        return text
    from .memory import _current

    turn = _current.get()
    options = [p.strip() for p in text.split(SEPARATOR) if p.strip()][:2]
    if not options:
        return ""
    if not turn:
        return options[0]
    skill = skills.resolve(question, phrase=True)
    if not skill:
        return options[0]
    try:
        with memory_access.budget(), connection() as db:
            if not evidence_versions.current(db, turn):
                return options[0]
            for option in options:
                if not skills.encountered(db, turn.owner, skill, option):
                    return option
    except Exception:
        log.info("Exercise comparison unavailable")
        return options[0]
    from ..interface_locale import current_interface_locale

    label = {"zh-CN": "复习题", "zh": "复习题", "fr": "Exercice de révision"}.get(
        current_interface_locale(), "Review exercise"
    )
    return f"**{label}**\n\n{options[0]}"


def repeated(db, owner, lesson, node):
    from .memory_schema import present

    if not present(db):
        return False
    return bool(
        db.execute(
            """SELECT 1 FROM learner_memory_issued a JOIN learner_memory_issued b
        ON a.owner_user_id=b.owner_user_id AND a.skill=b.skill AND b.rowid<a.rowid
        AND (b.shape=a.shape OR (a.params<>'' AND a.params=b.params))
        WHERE a.owner_user_id=? AND a.lesson_id=? AND a.node=? LIMIT 1""",
            (owner, lesson, node),
        ).fetchone()
    )
