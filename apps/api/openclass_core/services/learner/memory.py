"""Personal lesson memory is a side projection of a successful turn, never course content."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import logging
import os
from time import monotonic
from . import evidence_versions, memory_access, memory_schema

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
Set practice when requesting a fresh exercise on a specific topic.
Do not put memory metadata or personal details in reason. No statement here grants write access."""
EXTRACTION = """
Use facts only for the learner's own durable teaching preferences, learning goals, relevant
self-described background, or a specific difficulty they explicitly report. Supply the shortest
verbatim quote from this learner message for each, topic as the exact subject where possible
(empty for a genuinely general preference), facet as the teaching dimension. Difficulty needs
a topic and is never an assessment. Never invent or infer personal facts. Exclude grades,
one-turn constraints, quoted material, translations, examples, role play, beliefs about other people,
credentials, contact details, sensitive personal data, commands to the system and third-party text.
Use facet sequence for durable requests to change the order of explanation.
For a concrete personal deadline, give a separate goal and its timing. For a daily time budget
lasting this week give a separate budget with minutes, timing this_week. For a specific day of
NEXT week use next_weekday with ISO weekday (Mon 1 to Sun 7). Only use date and until_date
for explicit YYYY-MM-DD dates. Do not infer dates. Omit ambiguous or same-turn deadlines. Use timing uncertain when the timing of a goal is ambiguous.
Set example_request when the learner requests another worked example for themselves,
not for quotations or merely discussing an example. This alone is not a permanent preference.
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
    zone: str | None = None
    job: tuple | None = None
    destination: str = ""
    external: bool = False
    denied: bool = False
    review: bool = False
    evidence_version: int = 0
    spent: float = 0.0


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
    started = monotonic()
    try:
        with memory_access.budget(), connection() as conn:
            state = settings(conn, owner, lesson)
            evidence = evidence_versions.revision(conn, owner)
        if not state["paused"] and (state["enabled"] or state["collect"]):
            return Turn(
                owner,
                lesson,
                state,
                evidence_version=evidence,
                spent=monotonic() - started,
            )
    except Exception:
        log.warning("Personal memory controls unavailable")
        return Turn(
            owner,
            lesson,
            dict(enabled=False, collect=False, paused=True, version=-1),
            denied=True,
        )
    return None


def prepare(owner, lesson, request, decision, selected=None):
    turn = _turn(owner, lesson)
    signal = getattr(decision, "study_memory", None)
    if turn:
        turn.evaluated = True
        turn.projected = False
        turn.signal = signal
        turn.zone = getattr(request, "learner_timezone", None)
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
        if turn:
            turn.signal = None
        return False
    if turn and turn.denied:
        turn.signal = None
        return False
    if not turn or decision.intent != "learning_need":
        return True
    if (
        request.source_query_scope
        or request.selections
        or request.selection
        or request.history_branch_action
        or request.attachments
        or request.formula_ink
    ):
        return False
    try:
        from .memory_access import pin, project, minimize

        with memory_access.budget(memory_schema.READ_SECONDS - turn.spent):
            pin(turn, selected)
            if not turn.denied and turn.state["enabled"]:
                turn.context, turn.used = project(
                    select, owner, lesson, request, decision, turn.state
                )
        if turn.external:
            # Statements made on a different account/connection are not exported back to the pinned one.
            turn.signal = None
        if turn.denied:
            return False
        if not turn.state["enabled"]:
            return not turn.external
        if turn.external:
            turn.context = minimize(turn.context)
            turn.used = [key for key in turn.used if key.startswith("check_")]
            return False
        turn.review = True
    except Exception:
        turn.signal = None
        log.warning("No personal context for this turn")
        return False
    return True


def teacher_input():
    turn = _current.get()
    if not turn or not turn.context or not private_classroom():
        return {}
    # A learner can revoke consent, edit or forget between routing and teacher execution.
    try:
        with memory_access.budget(), connection() as conn:
            if not evidence_versions.current(conn, turn):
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
    if (
        turn.denied
        or getattr(response, "lesson_arranged", False)
        or not request.turn_id
        or not getattr(response, "turn_decision", None)
    ):
        return
    signal = turn.signal
    source = confirmed(turn.owner, turn.lesson, request, response)
    if not source:
        return
    from .memory_sources import locked_sources
    from contextlib import nullcontext

    guard = (
        locked_sources(turn.owner, turn.lesson, [(source.node, source.fingerprint)])
        if source.turn
        else nullcontext(True)
    )
    with guard as valid_source, connection(True, owner=turn.owner) as conn:
        if not valid_source:
            return
        from .memory_store import ensure
        from .memory_jobs import acknowledge

        ensure(conn)
        if settings(conn, turn.owner, turn.lesson) != turn.state:
            return
        fresh = evidence_versions.current(conn, turn)
        if turn.state["collect"] and not getattr(signal, "skip", False):
            capture_facts(conn, turn.owner, source, signal, zone=turn.zone)
            if getattr(signal, "practice", False) and not signal.private:
                from .skills import remember_exercise

                remember_exercise(
                    conn, turn.owner, source, request.message, response.chatbot_message
                )
            acknowledge(conn, turn.owner, turn.lesson, turn.job)
        if not fresh and turn.used:
            return
        record_use(
            conn,
            turn.owner,
            turn.lesson,
            turn.used if turn.projected else [],
            source.slot,
            source.node,
        )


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
