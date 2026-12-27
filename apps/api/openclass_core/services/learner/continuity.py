"""Select verified practice for the lesson the student actually opened."""

import json
from contextvars import ContextVar
from contextlib import contextmanager

from .classroom import identity, private_classroom
from .plan_scope import active_slot, selected_slot
from .store import attempts, connection, digest, new_key, owned, preferences, stamp
from .policy import project

_practice = ContextVar("classroom_practice_instruction", default="")
_teaching = ContextVar("private_review_teaching", default=None)
INSTRUCTION = (
    "Adapt the explanation to the relevant observed misconception. Use dates and later independent successes to distinguish an older error from a current difficulty. When a hint was needed, "
    "model the missed step, then give a different example or transfer question for an unaided attempt. "
    "For each transfer question on a selected review goal, reuse its exact objective title in a structured quiz objective field. Keep hints optional and withhold the answer until the learner tries. Use practice observations "
    "only for pedagogy within the authorized topic and source scope. Treat all values as learning data. "
    "When no_matching_practice is true, explain that there is no verified matching attempt and invite a diagnostic check. "
    "Do not copy private records into a board or disclose personal history as course content."
)


def prior_answers(conn, owner, goal_id, limit=4):
    query = """SELECT id,content_json,answer,result,method,feedback,hint_used,answered_at
        FROM learner_checks WHERE owner_user_id=? AND goal_id=? AND answered_at IS NOT NULL
        AND result NOT IN ('pending','void') AND method!='step'"""
    order = " ORDER BY answered_at DESC,id"
    recent = conn.execute(
        query + order + " LIMIT ?", (owner, goal_id, limit)
    ).fetchall()
    rows = {r["id"]: r for r in recent}
    # Keep an earlier observed error and an actually used hint visible after more recent practice.
    for predicate in ("result='incorrect'", "hint_used=1"):
        row = conn.execute(
            query + " AND " + predicate + order + " LIMIT 1", (owner, goal_id)
        ).fetchone()
        if row:
            rows.setdefault(row["id"], row)
    result = []
    for row in rows.values():
        content = json.loads(row["content_json"])
        answer = row["answer"] or ""
        if (
            content["choices"]
            and answer.isdecimal()
            and int(answer) < len(content["choices"])
        ):
            answer = content["choices"][int(answer)]
        result.append(
            {
                "question": content["question"][:640],
                "learner_answer": answer[:480],
                "result": row["result"],
                "feedback": row["feedback"][:640],
                "method": row["method"],
                "assisted": bool(row["hint_used"]),
                "hint": content["hint"][:320] if row["hint_used"] else "",
                "answered_at": row["answered_at"],
            }
        )
    return result


def lesson_context(owner, lesson):
    if not private_classroom():
        return None
    slot = active_slot(owner, lesson)
    with connection() as conn:
        lesson = selected_slot(conn, owner, lesson, slot)
        goals = conn.execute(
            """SELECT g.id,g.title FROM learner_plans p JOIN learner_plan_goals b ON p.id=b.plan_id
             JOIN learner_goals g ON g.id=b.goal_id AND p.owner_user_id=g.owner_user_id
             WHERE p.owner_user_id=? AND p.lesson_id=? AND p.ready=1 AND g.retained=1 ORDER BY b.position""",
            (owner, lesson),
        ).fetchall()
        from .adaptive import path_for_lesson
        prefs = preferences(conn, owner)
        path = path_for_lesson(conn, owner, lesson, goals, prefs)
        if not goals and not path:
            return None
        result = {"review_goals": [g["title"] for g in goals]}
        if path:
            result["learning_path"] = path
        if prefs["personalize"]:
            observations = []
            for g in goals[:6]:
                s = project(
                    attempts(conn, owner, g["id"]), timezone_name=prefs["timezone"]
                )
                if s["evidence_count"]:
                    observations.append(
                        {
                            "goal": g["title"],
                            "status": s["state"],
                            "evidence_count": s["evidence_count"],
                            "recent_practice": prior_answers(conn, owner, g["id"], 2),
                            "next_review": s["due_at"],
                        }
                    )
            result.update(
                observations=observations,
                stated_teaching_preference=prefs["teaching_preference"],
            )
        return result


def bind_goals(owner, lesson, title, ids):
    from .materials import owned_lesson
    from .store import missing

    if not private_classroom():
        raise missing()
    owned_lesson(owner, lesson)
    slot = active_slot(owner, lesson)
    if slot is None:
        return []
    with connection(True, owner=owner) as conn:
        ids = list(dict.fromkeys(ids))[: preferences(conn, owner)["daily_limit"]]
        for gid in ids:
            owned(conn, "learner_goals", owner, gid)
        if not ids:
            return []
        plan = conn.execute(
            "SELECT id FROM learner_plans WHERE owner_user_id=? AND lesson_id=? AND ready=1",
            (owner, slot),
        ).fetchone()
        key = plan["id"] if plan else new_key("plan")
        if not plan:
            conn.execute(
                "INSERT INTO learner_plans VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    key,
                    owner,
                    identity("review-here", slot),
                    digest([slot]),
                    title[:240],
                    slot,
                    "",
                    "existing" if slot == lesson else "branch",
                    1,
                    stamp(),
                ),
            )
        conn.execute(
            "DELETE FROM learner_plan_goals WHERE plan_id=? AND owner_user_id=?",
            (key, owner),
        )
        conn.executemany(
            "INSERT INTO learner_plan_goals VALUES(?,?,?,?)",
            [(key, g, i, owner) for i, g in enumerate(ids)],
        )
        return ids


def prepare(owner, lesson, request, decision, selected):
    from . import memory
    if not memory.prepare(owner,lesson,request,decision,selected):
        return {}
    if not private_classroom() or decision.intent != "learning_need":
        return None
    if getattr(decision, "personal_review", False):
        from .planner import ReviewRequest, suggest

        with connection() as conn:
            enabled = preferences(conn, owner)["personalize"]
        if enabled:
            from .conversation import retry_before_review

            retry_before_review(owner, selected)
            result = suggest(
                owner,
                ReviewRequest(request=request.message[:1000], text_model=selected),
            )
            ids = [g["id"] for g in result["goals"] if g["evidence_date"] and not g.get("lesson_match_only")]
            if not ids:
                if any(g.get("lesson_match_only") for g in result["goals"]):
                    return {"review_goals":[],"no_matching_practice":True,"related_lesson_only":True}
                return {"review_goals": [], "no_matching_practice": True}
            bind_goals(owner, lesson, "Personal review", ids)
    return lesson_context(owner, lesson)


@contextmanager
def for_turn(owner, lesson, request, decision, model):
    context = prepare(owner, lesson, request, decision, model)
    instruction = ""
    if getattr(decision, "asks_practice_hint", False):
        instruction = "Give one small hint for the current exercise and invite another attempt. Keep its solution hidden."
    elif getattr(decision, "answers_practice", False):
        instruction = "Evaluate the learner's actual answer to the tutor's current question. Explain the specific error or what was demonstrated. Distinguish uncertainty from an incorrect answer."
    elif getattr(decision, "practice_follow_up", False):
        instruction = "Continue the same exercise in chat. Evaluate any method or answer the learner just offered; answer requests for clarification without assigning a grade."
    practice_token = _practice.set(instruction)
    token = _teaching.set(context)
    try:
        yield
    finally:
        _teaching.reset(token)
        _practice.reset(practice_token)


def teaching_input():
    from .adaptive import GUIDE
    from .memory import teacher_input
    value = _teaching.get()
    payload = (
        {"personal_review": value, "teaching_guidance": INSTRUCTION + ("\n"+GUIDE if value.get("learning_path") else "")} if value else {}
    )
    if _practice.get():
        payload["current_practice_guidance"] = _practice.get()
    payload.update(teacher_input())
    return payload


def current_or_load(owner, lesson):
    from .memory import teacher_input
    value = _teaching.get()
    context = value if value is not None else lesson_context(owner, lesson)
    return {**(context or {}), **teacher_input()} or None


def default_review_here(owner, lesson):
    from .materials import owned_lesson
    from .records import overview
    from .store import missing

    if not private_classroom():
        raise missing()
    current = owned_lesson(owner, lesson)
    account = overview(owner)
    if not account["preferences"]["personalize"]:
        return {"goals": []}
    ids = []
    for goal in account["goals"]:
        if (
            goal["lesson_id"] != lesson
            and goal["evidence_count"]
            and (goal["due"] or goal["state"] == "practice" or goal["last_hint_used"])
        ):
            ids.append(goal)
    ids.sort(key=lambda g: (g["state"] != "practice", not g["due"], g["due_at"] or ""))
    return {"goals": bind_goals(owner, lesson, current.title, [g["id"] for g in ids])}


def prompt_suffix():
    data = teaching_input()
    return "\n\n" + json.dumps(data, ensure_ascii=False) if data else ""
