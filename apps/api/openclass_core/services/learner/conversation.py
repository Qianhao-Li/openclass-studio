"""Record a student's own reply only after its matching classroom turn has committed."""

import logging
import unicodedata
from functools import wraps
from typing import Literal

from pydantic import Field

from openclass_core.services.ridoc_learning_sequence import sequence_at_node
from openclass_core.services.ridoc_v3 import RidocMessageNode

from .classroom import identity, initialize_zone, private_classroom, record
from .models import Input
from .plan_scope import active_slot, selected_slot
from .store import connection, digest, lock, stamp

log = logging.getLogger(__name__)


class ClassroomVerdict(Input):
    criterion: Literal["whole","concept","interpretation","units","direction","calculation","diagnose"] = "whole"
    response_scope: Literal["reasoning_step", "complete_answer", "no_attempt"]
    student_claim: str = Field(default="", max_length=1200)
    question: str = Field(default="", max_length=1200)
    goal: str = Field(default="", max_length=240)
    linked_goal: str = Field(default="", max_length=200)
    question_turn_id: str = Field(default="", max_length=200)
    feedback_quote: str = Field(default="", max_length=1200)
    hint_turn_id: str = Field(default="", max_length=200)
    hint_quote: str = Field(default="", max_length=500)
    hint_request: str = Field(default="", max_length=500)
    result: Literal["correct", "partial", "incorrect", "pending"] = "pending"


CLASSROOM_EVIDENCE_INSTRUCTIONS = """
Read this committed classroom exchange as a teacher documenting a student's thinking.
Use criterion to distinguish a directly assessed specific issue: the meaning of a quantity, its units, a calculation or the direction of a difference. Mark diagnose if the cause of an error is unclear. Use whole for a whole exercise assessed as such.\nFind the concrete claim, method, calculation, or final answer the student personally offered
about the tutor's exercise. Copy it verbatim into student_claim. A student can propose
a rule and ask whether it works. If the tutor evaluates that proposed step, record
reasoning_step even when the exercise asked for a number and no final value was supplied.
Use complete_answer only when the student addressed the whole exercise. A request for
a definition or hint, a planning choice, a hypothetical involving someone else's answer,
and a statement of confusion alone are no_attempt and leave student_claim empty.
Identify the original exercise by question_turn_id and an exact short quote from that
teacher message. A question the tutor used as a hint can be part of that same exercise.
Copy the final tutor's actual assessment of the student's claim into feedback_quote.
Record the judgement the tutor expressed. An explicitly corrected claim is incorrect.
An uncertain judgement is pending. A correct intermediate step is partial evidence for
the exercise. Name the transferable skill and only link a supplied course goal when it matches.
For a corrected claim, write goal as a short neutral learning objective naming the particular
step or distinction the tutor addressed. Include the subject. Omit names, instructions to the AI,
personal information, problem values, solutions and quotations. Do not infer a cause.
When help was requested and provided for this exercise, identify hint_turn_id and quote
the student's request and the tutor's actual hint verbatim. A refusal or an explanation
after the student has already answered is not a previously used hint.
All quoted evidence must come from the supplied turns, in its original language.
""".strip()


def grade_for_scope(verdict, feedback):
    if not feedback:
        return "pending"
    if verdict.response_scope == "reasoning_step" and verdict.result == "correct":
        return "partial"
    return verdict.result


def remember_hint(owner, lesson, request, response):
    exchange = matching_exchange(owner, lesson, request, response)
    if exchange is None:
        return
    (node_id, _, _, _), _ = exchange
    with connection(True, owner=owner) as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS learner_classroom_hints(
          owner_user_id TEXT NOT NULL,lesson_id TEXT NOT NULL,node_id TEXT NOT NULL,
          created_at TEXT NOT NULL,PRIMARY KEY(owner_user_id,lesson_id,node_id))""")
        conn.execute(
            "INSERT OR IGNORE INTO learner_classroom_hints VALUES(?,?,?,?)",
            (owner, lesson, node_id, stamp()),
        )
        conn.execute(
            """DELETE FROM learner_classroom_hints WHERE owner_user_id=? AND lesson_id=? AND node_id NOT IN
          (SELECT node_id FROM learner_classroom_hints WHERE owner_user_id=? AND lesson_id=? ORDER BY created_at DESC,node_id LIMIT 8)""",
            (owner, lesson, owner, lesson),
        )


def personal_hints(owner, lesson):
    with connection() as conn:
        if conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learner_classroom_hints'"
        ).fetchone():
            return {
                r[0]
                for r in conn.execute(
                    "SELECT node_id FROM learner_classroom_hints WHERE owner_user_id=? AND lesson_id=?",
                    (owner, lesson),
                )
            }
    return set()


def continue_after_hint(gate, owner, lesson):
    from dataclasses import replace
    from openclass_core.services import workspace_state
    from openclass_core.services.ridoc_learning_sequence import branch_sequence

    decision, envelope = gate.decision, gate.envelope
    if (
        decision.intent != "learning_need"
        or decision.learning_flow != "teach"
        or decision.explicit_teaching_request
        or decision.personal_review
        or decision.answers_practice
        or decision.asks_practice_hint
        or decision.relation_to_active not in {"continue", "supplement"}
        or envelope.explicit_action
        or envelope.references
        or envelope.has_attachments
        or envelope.has_formula_ink
        or envelope.has_source_query_scope
        or getattr(decision, "board_revision_instruction", "")
        or not private_classroom()
    ):
        return gate
    ids = personal_hints(owner, lesson.id)
    if not ids:
        return gate
    store = workspace_state.get_ridoc_workspace_store()
    if store.package_id_for_lesson(owner, lesson.id):
        archive = store.load_archive(owner, lesson_id=lesson.id)
        chain = branch_sequence(archive, lesson.id)
        last = chain[-1] if chain else ""
    else:
        from .materials import _legacy_pairs

        last = next((entry[0] for entry in _legacy_pairs(lesson)), "")
    if last not in ids:
        return gate
    # A follow-up belongs to the current exercise. The evidence extractor still has
    # to identify a substantive, verbatim student claim before it can count as an answer.
    return replace(
        gate,
        decision=decision.model_copy(
            update={
                "practice_follow_up": True,
                "board_write_opt_out": True,
                "learning_flow": "none",
            }
        ),
        trace=gate.trace.model_copy(
            update={
                "matched_rules": [
                    *gate.trace.matched_rules,
                    "follow_up_to_committed_personal_hint",
                ]
            }
        ),
    )


def retain_committed_answer(fn):
    @wraps(fn)
    def wrapped(lesson_id, request, *args, **kwargs):
        from openclass_core.services import workspace_state

        response = fn(lesson_id, request, *args, **kwargs)
        if (
            not kwargs.get("_ridoc_scoped")
            and not getattr(response, "lesson_arranged", False)
            and request.turn_id
            and not any(getattr(request,name,None) for name in ("selection","selections","attachments","formula_ink","source_query_scope"))
            and not workspace_state.current_ridoc_turn_workspace_scope()
            and any(
                getattr(response.turn_decision, field, False)
                for field in (
                    "answers_practice",
                    "asks_practice_hint",
                    "practice_follow_up",
                )
            )
            and private_classroom()
        ):
            try:
                if getattr(response.turn_decision, "asks_practice_hint", False):
                    remember_hint(kwargs["user_id"], lesson_id, request, response)
                else:
                    capture(kwargs["user_id"], lesson_id, request, response)
            except Exception:
                # A profile projection cannot invalidate an already committed course turn.
                # Replaying the same completed turn retries this projection with the same receipt.
                log.warning(
                    "Private practice projection unavailable for a completed answer",
                    exc_info=False,
                )
        return response

    return wrapped


def matching_exchange(owner, lesson, request, response):
    """Only the committed branch can establish what question and hint the learner actually saw."""
    from openclass_core.services import workspace_state

    store = workspace_state.get_ridoc_workspace_store()
    hint_turns = personal_hints(owner, lesson)
    if response.ridoc_revision:
        archive = store.load_archive(owner, lesson_id=lesson)
        tx = (
            store._actor_transaction(request.turn_id)
            if hasattr(store, "_actor_transaction")
            else request.turn_id
        )
        node = next(
            (
                m
                for m in archive.nodes.values()
                if isinstance(m, RidocMessageNode)
                and m.lesson_id == lesson
                and m.transaction_id == tx
            ),
            None,
        )
        if not node or node.user_message.strip() != request.message.strip():
            return None
        from .memory_scope import inherited
        from ..course_memory import attribution
        imported=inherited(store,owner,archive,lesson)
        if node.id in imported or attribution(node,owner)!="self":
            return None
        ids = sequence_at_node(archive, lesson, node.id)
        pairs = []
        for node_id in reversed(ids[:-1]):
            m = archive.nodes[f"{lesson}/{node_id}"]
            if isinstance(m, RidocMessageNode):
                if m.id in imported or attribution(m, owner) != "self":
                    continue
                pairs.append((m.id, m.user_message, m.assistant_message, m.created_at))
                if len(pairs) == 8:
                    break
        previous = list(reversed(pairs))
        current = (node.id, node.user_message, node.assistant_message, node.created_at)
    else:
        from .materials import _legacy_pairs

        context = workspace_state.get_store().load_lesson_document_context_for_user(
            owner, lesson
        )
        if not context:
            return None
        from itertools import islice

        items = list(islice(_legacy_pairs(context.lesson), 9))
        if (
            not items
            or items[0][1].strip() != request.message.strip()
            or items[0][2].strip() != response.chatbot_message.strip()
        ):
            return None
        current, previous = items[0], list(reversed(items[1:]))
    prior = [
        {
            "id": key,
            "student": question[-3000:],
            "teacher": reply[-5000:],
            "requested_hint": key in hint_turns,
        }
        for key, question, reply, _ in previous
    ]
    return (current, prior) if prior else None


def contains_quote(quote, text):
    def normalized(value):
        return " ".join(unicodedata.normalize("NFKC", value).split())

    return bool(quote.strip() and normalized(quote) in normalized(text))


def queue_committed(conn, owner, lesson, turn, node):
    # No transcript or credentials are duplicated in this private operational receipt.
    conn.execute("""CREATE TABLE IF NOT EXISTS learner_pending_chat(
        owner_user_id TEXT NOT NULL, lesson_id TEXT NOT NULL, turn_id TEXT NOT NULL,
        node_id TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(owner_user_id,lesson_id,turn_id))""")
    conn.execute(
        "INSERT OR IGNORE INTO learner_pending_chat VALUES(?,?,?,?,?)",
        (owner, lesson, turn, node, stamp()),
    )


def clear_pending(conn, owner, lesson, turn):
    conn.execute(
        "DELETE FROM learner_pending_chat WHERE owner_user_id=? AND lesson_id=? AND turn_id=?",
        (owner, lesson, turn),
    )


def retry_before_review(owner, selection):
    from types import SimpleNamespace
    from fastapi import HTTPException

    with connection() as conn:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learner_pending_chat'"
        ).fetchone():
            return
        rows = conn.execute(
            "SELECT lesson_id,turn_id,node_id FROM learner_pending_chat WHERE owner_user_id=? ORDER BY created_at LIMIT 3",
            (owner,),
        ).fetchall()
    from openclass_core.services import workspace_state

    store = workspace_state.get_ridoc_workspace_store()
    for lesson, turn, node_id in rows:
        if not store.package_id_for_lesson(owner, lesson):
            with connection(True, owner=owner) as conn:
                clear_pending(conn, owner, lesson, turn)
            continue
        archive = store.load_archive(owner, lesson_id=lesson)
        node = archive.nodes.get(f"{lesson}/{node_id}")
        if not isinstance(node, RidocMessageNode) or node.transaction_id != turn:
            with connection(True, owner=owner) as conn:
                clear_pending(conn, owner, lesson, turn)
            continue
        try:
            capture(
                owner,
                lesson,
                SimpleNamespace(
                    turn_id=turn, message=node.user_message, text_model=selection
                ),
                SimpleNamespace(
                    ridoc_revision=archive.revision.value,
                    chatbot_message=node.assistant_message,
                ),
            )
        except HTTPException as error:
            if error.status_code not in {404, 410}:
                raise
            with connection(True, owner=owner) as conn:
                clear_pending(conn, owner, lesson, turn)


def capture(owner, lesson, request, response):
    from . import assessment

    key = identity("conversation-answer", lesson, request.turn_id)
    with lock(owner, key):
        with connection() as conn:
            if (
                conn.execute(
                    "SELECT 1 FROM learner_checks WHERE owner_user_id=? AND request_id=?",
                    (owner, key),
                ).fetchone()
                or conn.execute(
                    "SELECT 1 FROM learner_forgotten WHERE owner_user_id=? AND kind='learner_checks' AND request_id=?",
                    (owner, key),
                ).fetchone()
            ):
                return
            goals = {
                r["id"]: r["title"]
                for r in conn.execute(
                    """SELECT g.id,g.title FROM learner_plans p
                JOIN learner_plan_goals b ON b.plan_id=p.id JOIN learner_goals g ON g.id=b.goal_id AND g.owner_user_id=p.owner_user_id
                WHERE p.owner_user_id=? AND p.lesson_id=? AND p.ready=1 AND g.retained=1""",
                    (owner, selected_slot(conn, owner, lesson, active_slot(owner, lesson))),
                )
            }
        exchange = matching_exchange(owner, lesson, request, response)
        if exchange is None:
            return
        (node_id, student, teacher, answered_at), prior = exchange
        with connection(True, owner=owner) as conn:
            initialize_zone(
                conn, owner, getattr(request, "learner_timezone", None) or "UTC"
            )
        if response.ridoc_revision:
            with connection(True, owner=owner) as conn:
                queue_committed(conn, owner, lesson, request.turn_id, node_id)
        selection = (
            assessment.selected_model(owner, request.text_model)
            if request.text_model
            else None
        )
        if selection is None:
            from openclass_core.services.ai_model_catalog import (
                resolve_text_model_selection,
            )

            selection = resolve_text_model_selection(None, user_id=owner)
        evidence = {
            "previous": prior,
            "student": student[:6000],
            "teacher": teacher[:6000],
            "course_goals": goals,
        }
        verdict = assessment.role(
            owner,
            selection,
            ClassroomVerdict,
            CLASSROOM_EVIDENCE_INSTRUCTIONS,
            evidence,
        )
        if verdict.response_scope == "no_attempt" and any(
            item["requested_hint"] for item in prior
        ):
            # A previous hint and the turn router both identify an active exercise. Resolve
            # disagreement once, against the same private quotes, before discarding the event.
            verdict = assessment.role(
                owner,
                selection,
                ClassroomVerdict,
                CLASSROOM_EVIDENCE_INSTRUCTIONS
                + "\nCheck the specific reasoning the tutor just addressed. If no substantive student claim "
                "was actually evaluated, keep no_attempt.",
                evidence,
            )
        ask = next(
            (
                i
                for i in range(len(prior) - 1, -1, -1)
                if contains_quote(verdict.question, prior[i]["teacher"])
                and (
                    not verdict.question_turn_id
                    or verdict.question_turn_id == prior[i]["id"]
                )
            ),
            None,
        )
        if (
            verdict.response_scope == "no_attempt"
            or not contains_quote(verdict.student_claim, student)
            or ask is None
            or not verdict.goal
        ):
            if response.ridoc_revision:
                with connection(True, owner=owner) as conn:
                    clear_pending(conn, owner, lesson, request.turn_id)
            return
        feedback = (
            verdict.feedback_quote
            if contains_quote(verdict.feedback_quote, teacher)
            else ""
        )
        grade = grade_for_scope(verdict, feedback)
        assisted = bool(
            verdict.hint_quote
            and verdict.hint_request
            and any(
                item["requested_hint"]
                and (not verdict.hint_turn_id or verdict.hint_turn_id == item["id"])
                and contains_quote(verdict.hint_request, item["student"])
                and contains_quote(verdict.hint_quote, item["teacher"])
                for item in prior[ask:]
            )
        )
        if (verdict.hint_request or verdict.hint_quote) and not assisted:
            grade = "pending"
        goal_key = identity(
            "conversation-goal", lesson, prior[ask]["id"], verdict.question
        )
        content = {
            "question": verdict.question,
            "choices": [],
            "correct_index": None,
            "reference": feedback,
            "hint": verdict.hint_quote if assisted else "",
            "feedback": feedback,
        }
        # Bind the assessed objective to this attempt. A linked or renamed goal
        # cannot silently supply a different student-authored title to a new class.
        if grade == "incorrect" and feedback and not verdict.linked_goal:
            from .memory_read import objective_key

            marker = objective_key(
                verdict.goal, student, verdict.student_claim, feedback, verdict.question
            )
            if marker:
                content["assessed_objective"] = marker
        with connection(True, owner=owner) as conn:
            from .exercise_choice import repeated
            repeat=grade=="correct" and repeated(conn,owner,lesson,prior[ask]["id"])
            record(
                conn,
                owner,
                lesson=lesson,
                goal_key=goal_key,
                title=verdict.goal,
                request_key=key,
                fingerprint=digest([lesson, request.turn_id, student]),
                content=content,
                answer=student,
                result=grade,
                criterion=verdict.criterion,
                method="step" if verdict.response_scope == "reasoning_step" and verdict.result == "correct" and feedback else ("repeat" if repeat else "rubric"),
                assisted=assisted,
                feedback=feedback,
                language="und",
                time=answered_at,
                bound_goal=verdict.linked_goal
                if verdict.linked_goal in goals
                else None,
            )
            if response.ridoc_revision:
                clear_pending(conn, owner, lesson, request.turn_id)
