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
from .store import connection, digest, lock, stamp

log = logging.getLogger(__name__)


class ClassroomVerdict(Input):
    is_answer: bool
    question: str = Field(default="", max_length=1200)
    goal: str = Field(default="", max_length=240)
    linked_goal: str = Field(default="", max_length=200)
    question_turn_id: str = Field(default="", max_length=200)
    feedback_quote: str = Field(default="", max_length=1200)
    hint_quote: str = Field(default="", max_length=500)
    hint_request: str = Field(default="", max_length=500)
    result: Literal["correct", "partial", "incorrect", "pending"] = "pending"


def retain_committed_answer(fn):
    @wraps(fn)
    def wrapped(lesson_id, request, *args, **kwargs):
        from openclass_core.services import workspace_state

        response = fn(lesson_id, request, *args, **kwargs)
        if (
            not kwargs.get("_ridoc_scoped")
            and request.turn_id
            and not workspace_state.current_ridoc_turn_workspace_scope()
            and getattr(response.turn_decision, "answers_practice", False)
            and private_classroom()
        ):
            try:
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
        ids = sequence_at_node(archive, lesson, node.id)
        pairs = []
        for node_id in reversed(ids[:-1]):
            m = archive.nodes[f"{lesson}/{node_id}"]
            if isinstance(m, RidocMessageNode):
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
        {"id": key, "student": question[-3000:], "teacher": reply[-5000:]}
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
                    (owner, lesson),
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
        verdict = assessment.role(
            owner,
            selection,
            ClassroomVerdict,
            """Extract evidence only if the final student's own reply actually attempts an earlier teacher exercise.
Clarifications, requests for hints, quoted third-party work, planning replies and hypothetical examples are not answers.
Identify the existing question_turn_id and copy the shortest complete question verbatim from that teacher message, keeping punctuation. Copy a verbatim quote of the
final teacher's assessment. Use its judgement; if it does not establish correctness, return pending. Set goal to the
specific transferable skill. Only link an existing goal if this exercise tests that exact skill.
For an assisted answer, quote both the student's actual prior hint request and the hint the teacher supplied
in response about THIS question. A request alone or feedback after the answer does not count. Otherwise leave both empty.""",
            {
                "previous": prior,
                "student": student[:6000],
                "teacher": teacher[:6000],
                "course_goals": goals,
            },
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
        if not verdict.is_answer or ask is None or not verdict.goal:
            if response.ridoc_revision:
                with connection(True, owner=owner) as conn:
                    clear_pending(conn, owner, lesson, request.turn_id)
            return
        feedback = (
            verdict.feedback_quote
            if contains_quote(verdict.feedback_quote, teacher)
            else ""
        )
        grade = verdict.result if feedback else "pending"
        assisted = bool(
            verdict.hint_quote
            and verdict.hint_request
            and any(
                contains_quote(verdict.hint_request, item["student"])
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
        with connection(True, owner=owner) as conn:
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
                method="rubric",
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
