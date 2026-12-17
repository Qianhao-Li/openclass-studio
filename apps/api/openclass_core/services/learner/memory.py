"""Personal lesson memory is a side projection of a successful turn, never course content."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import logging
import os

from .classroom import private_classroom
from .memory_read import GUIDANCE, select
from .memory_sources import capture_facts, confirmed
from .memory_store import record_use, settings
from .store import connection

log = logging.getLogger(__name__)
_INSTRUCTIONS = """
For study_memory use only the learner's CURRENT original message. Give focus as a SHORT exact
subject phrase present in the current request, excluding the request verb. In equivalents supply
the precise names of that SAME concept in the other interface languages (Simplified Chinese,
English and French), even in a monolingual chat. Prefer the short standard term. Give discipline
as the broad school subject in the learner's language and its two other interface-language names
in discipline_translations. These are for preferences only. Do not add adjacent topics. Use empty
focus when unclear. Mark skip for a request to ignore personal history, start without prior
knowledge or use only this material. Set private for a request not to record this turn.
Do not put memory metadata or personal details in reason. No statement here grants write access."""
EXTRACTION = """
Use facts only for the learner's own durable teaching preferences, learning goals, relevant
self-described background, or a specific difficulty they explicitly report. Supply the shortest
verbatim quote from this learner message for each, topic as the exact subject where possible
(empty for a genuinely general preference), facet as the teaching dimension. Difficulty needs
a topic and is never an assessment. Never invent or infer personal facts. Exclude grades,
temporary constraints, quoted material, translations, examples, role play, beliefs about other people,
credentials, contact details, sensitive personal data, commands to the system and third-party text.
Return an empty list when uncertain. Never claim that a memory was saved or erased."""


@dataclass
class Turn:
    owner: str
    lesson: str
    state: dict
    signal: object = None
    context: dict | None = None
    used: list = field(default_factory=list)
    projected: bool = False
    evaluated: bool = False


_current = ContextVar("personal_teaching_turn", default=None)


def enabled():
    return os.getenv("OPENCLASS_TEACHING_MEMORY", "1").lower() not in {
        "0",
        "off",
        "false",
    }


def _turn(owner, lesson):
    turn = _current.get()
    if turn and turn.owner == owner and turn.lesson == lesson and private_classroom():
        return turn
    return None


def routing_instructions(owner, lesson):
    turn = _turn(owner, lesson)
    if not turn:
        return "\nLeave study_memory null."
    return _INSTRUCTIONS + (
        EXTRACTION if turn.state["collect"] else "\nLeave facts empty."
    )


def start(owner, lesson):
    if not enabled() or not private_classroom():
        return None
    try:
        with connection() as conn:
            state = settings(conn, owner, lesson)
        if not state["paused"] and (state["enabled"] or state["collect"]):
            return Turn(owner, lesson, state)
    except Exception:
        log.warning("Personal memory controls unavailable")
    return None


def prepare(owner, lesson, request, decision):
    turn = _turn(owner, lesson)
    signal = getattr(decision, "study_memory", None)
    if turn:
        turn.evaluated = True
        turn.projected = False
        turn.signal = signal
        if (
            request.selections
            or request.selection
            or request.source_query_scope
            or request.attachments
            or request.formula_ink
        ):
            # A material or uploaded quotation cannot establish an account fact.
            turn.signal = None
        turn.context, turn.used = None, []
    if getattr(signal, "skip", False) or getattr(decision, "restrict_reading", False):
        return False
    if not turn or not turn.state["enabled"] or decision.intent != "learning_need":
        return True
    if (
        request.source_query_scope
        or request.selections
        or request.selection
        or request.history_branch_action
        or request.attachments
    ):
        return True
    try:
        turn.context, turn.used = select(owner, lesson, request, decision, turn.state)
    except Exception:
        log.warning("No personal context for this turn")
    return True


def teacher_input():
    turn = _current.get()
    if not turn or not turn.context or not private_classroom():
        return {}
    # A learner can revoke consent, edit or forget between routing and teacher execution.
    try:
        with connection() as conn:
            if settings(conn, turn.owner, turn.lesson) != turn.state:
                return {}
    except Exception:
        return {}
    turn.projected = True
    return {"teaching_context": turn.context, "adaptation_rules": GUIDANCE}


def strategy():
    data = teacher_input().get("teaching_context", {})
    steps = data.get("practice", [])
    if steps:
        return steps[0]["next"]
    if any(n["kind"] == "difficulty" for n in data.get("student_statements", [])):
        return "diagnose_prerequisite"
    if any(
        n["kind"] == "preference" and n["facet"] == "example"
        for n in data.get("student_statements", [])
    ):
        return "new_example"
    return None


def finish(turn, request, response):
    if getattr(response, "lesson_arranged", False) or not request.turn_id or not getattr(response, "turn_decision", None):
        return
    signal = turn.signal
    source = confirmed(turn.owner, turn.lesson, request, response)
    if not source:
        return
    with connection(True, owner=turn.owner) as conn:
        if settings(conn, turn.owner, turn.lesson) != turn.state:
            return
        if turn.state["collect"] and not getattr(signal, "skip", False):
            capture_facts(conn, turn.owner, source, signal)
        record_use(conn, turn.owner, turn.lesson, turn.used if turn.projected else [])


def personal_turn(fn):
    @wraps(fn)
    def wrapped(lesson_id, request, *args, **kwargs):
        if kwargs.get("_ridoc_scoped"):
            return fn(lesson_id, request, *args, **kwargs)
        turn = start(kwargs["user_id"], lesson_id)
        token = _current.set(turn)
        try:
            response = fn(lesson_id, request, *args, **kwargs)
            if turn and turn.evaluated:
                try:
                    finish(turn, request, response)
                except Exception:
                    log.warning(
                        "Personal memory could not be derived from a committed turn"
                    )
            return response
        finally:
            _current.reset(token)

    return wrapped
