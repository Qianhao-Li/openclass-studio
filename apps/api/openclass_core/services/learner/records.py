import json
from collections import defaultdict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from openclass_core.services.learning_session_context import learning_session_scope

from . import materials
from .policy import project
from .plan_scope import active_slot, selected_slot
from .store import (
    attempts,
    conflict,
    connection,
    digest,
    encode,
    new_key,
    owned,
    preferences,
    receipt,
    stamp,
    visible,
)


def goal_view(row, evidence, timezone_name):
    usable = (
        not row["session_id"] or learning_session_scope.get() is not None or row["saved_repository"]
    )
    last = next((r for r in reversed(evidence) if r["result"] not in {"pending","void"} and r["method"] != "step"), None)
    return {
        "id": row["id"],
        "last_result": last["result"] if last else None,
        "last_hint_used": bool(last and last["hint_used"]),
        "title": row["title"],
        "lesson_id": row["origin_lesson"],
        "material": json.loads(row["material_json"]) if row["material_json"] and usable else None,
        "created_at": row["created_at"],
        **project(evidence, timezone_name=timezone_name),
    }


def add_goal(owner, req, timezone=None):
    # The response to a committed request can be lost just before a course changes.
    # Replay the private receipt without reopening a superseded source passage.
    with connection() as conn:
        old = receipt(conn, "learner_goals", owner, req)
        if old:
            return goal_view(old, attempts(conn, owner, old["id"]), preferences(conn, owner)["timezone"])
    materials.owned_lesson(owner, req.lesson_id)
    if req.material:
        materials.resolve(owner, req.material)
    scope = learning_session_scope.get()
    session_id = scope.session_id if scope else ""
    with connection(True, owner=owner) as conn:
        row = receipt(conn, "learner_goals", owner, req)
        if row is None:
            key = new_key("goal")
            if timezone and len(timezone) <= 100 and not scope:
                try:
                    local_zone = ZoneInfo(timezone).key
                except (ValueError, ZoneInfoNotFoundError):
                    local_zone = "UTC"
                conn.execute(
                    "INSERT OR IGNORE INTO learner_preferences VALUES(?,1,10,'',?,0)",
                    (owner, local_zone),
                )
            retained = not scope or bool(
                conn.execute(
                    "SELECT 1 FROM learner_session_choices WHERE owner_user_id=? AND session_id=?",
                    (owner, session_id),
                ).fetchone()
            )
            conn.execute(
                """INSERT INTO learner_goals(id,owner_user_id,request_id,fingerprint,title,origin_lesson,
                         material_json,created_at,session_id,retained) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    owner,
                    str(req.request_id),
                    digest(req.model_dump(mode="json")),
                    req.title,
                    req.lesson_id,
                    encode(req.material.model_dump()) if req.material else None,
                    stamp(),
                    session_id,
                    retained,
                ),
            )
            row = owned(conn, "learner_goals", owner, key)
        return goal_view(row, attempts(conn, owner, row["id"]), preferences(conn, owner)["timezone"])


def check_view(row):
    content = json.loads(row["content_json"])
    item = {
        "id": row["id"],
        "goal_id": row["goal_id"],
        "lesson_id": row["lesson_id"],
        "mode": row["mode"],
        "question": content["question"],
        "choices": content["choices"],
        "has_hint": bool(content["hint"]),
        "hint": content["hint"] if row["hint_used"] else None,
        "created_at": row["created_at"],
        "version": row["version"],
        "result": row["result"],
        "answered_at": row["answered_at"],
    }
    if row["answered_at"]:
        item.update(
            answer=row["answer"],
            feedback=row["feedback"],
            method=row["method"],
            reference=content["reference"],
        )
    return item


def overview(owner, lesson_id=None):
    slot = active_slot(owner, lesson_id)
    with connection() as conn:
        clause, args = visible(owner)
        rows = conn.execute(
            f"SELECT * FROM learner_goals g WHERE owner_user_id=? AND {clause} ORDER BY created_at DESC,id",
            (owner, *args),
        ).fetchall()
        evidence = defaultdict(list)
        for item in conn.execute(
            f"""SELECT c.id,c.goal_id,c.question_key,c.hint_used,c.result,c.method,c.answered_at
                FROM learner_checks c JOIN learner_goals g ON g.id=c.goal_id WHERE c.owner_user_id=? AND {clause}
                AND c.answered_at IS NOT NULL ORDER BY answered_at,c.id""",
            (owner, *args),
        ):
            evidence[item["goal_id"]].append(item)
        prefs = preferences(conn, owner)
        goals = [goal_view(row, evidence[row["id"]], prefs["timezone"]) for row in rows]
        slot = selected_slot(conn, owner, lesson_id, slot)
        plan = (
            conn.execute(
                """SELECT id,title FROM learner_plans WHERE owner_user_id=? AND lesson_id=? AND ready=1""",
                (owner, slot),
            ).fetchone()
            if lesson_id
            else None
        )
        bound = (
            [
                r[0]
                for r in conn.execute(
                    "SELECT goal_id FROM learner_plan_goals WHERE plan_id=? ORDER BY position",
                    (plan["id"],),
                )
            ]
            if plan
            else []
        )
        due = sorted((g for g in goals if g["due"]), key=lambda g: (g["due_at"], g["id"]))
        scope = learning_session_scope.get()
        keeping = bool(
            scope
            and conn.execute(
                "SELECT 1 FROM learner_session_choices WHERE owner_user_id=? AND session_id=?",
                (owner, scope.session_id),
            ).fetchone()
        )
        recent = max(
            (rows[-1] for rows in evidence.values() if rows),
            key=lambda r: (r["answered_at"], r["id"]),
            default=None,
        )
        return {
            "recent_goal_id": recent["goal_id"] if recent else None,
            "goals": goals,
            "due_ids": [g["id"] for g in due[: prefs["daily_limit"]]],
            "due_total": len(due),
            "keeping": keeping,
            "plan": {"id": plan["id"], "title": plan["title"], "goals": bound} if plan else None,
            "preferences": prefs,
        }


def detail(owner, goal_id):
    with connection() as conn:
        goal = owned(conn, "learner_goals", owner, goal_id)
        rows = conn.execute(
            "SELECT * FROM learner_checks WHERE goal_id=? AND owner_user_id=? ORDER BY created_at DESC,id",
            (goal_id, owner),
        )
        return {
            "goal": goal_view(
                goal, attempts(conn, owner, goal_id), preferences(conn, owner)["timezone"]
            ),
            "checks": [check_view(r) for r in rows],
        }


def forget(owner, goal_id):
    with connection(True, owner=owner) as conn:
        row = owned(conn, "learner_goals", owner, goal_id)
        conn.execute(
            "INSERT INTO learner_forgotten VALUES(?,?,?)", (owner, "learner_goals", row["request_id"])
        )
        conn.execute("DELETE FROM learner_goals WHERE owner_user_id=? AND id=?", (owner, goal_id))
        # Each plan binding and every attempt/correction is removed by the same transaction.
    from .embeddings import forget_vectors

    forget_vectors(owner)
    return {"forgotten": True}


def forget_check(owner, check_id):
    with connection(True, owner=owner) as conn:
        row = owned(conn, "learner_checks", owner, check_id)
        conn.execute(
            "INSERT INTO learner_forgotten VALUES(?,?,?)", (owner, "learner_checks", row["request_id"])
        )
        conn.execute("DELETE FROM learner_checks WHERE owner_user_id=? AND id=?", (owner, check_id))
    from .embeddings import forget_vectors

    forget_vectors(owner)
    return {"forgotten": True}


def set_preferences(owner, req):
    try:
        ZoneInfo(req.timezone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise HTTPException(422, "Unknown time zone.") from exc
    with connection(True, owner=owner) as conn:
        current = preferences(conn, owner)
        if current["version"] != req.expected_version:
            raise conflict("Learning preferences changed. Reload and retry.")
        conn.execute(
            """INSERT INTO learner_preferences VALUES(?,?,?,?,?,?) ON CONFLICT(owner_user_id) DO UPDATE SET
                     personalize=excluded.personalize,daily_limit=excluded.daily_limit,
                     teaching_preference=excluded.teaching_preference,timezone=excluded.timezone,version=excluded.version""",
            (
                owner,
                req.personalize,
                req.daily_limit,
                req.teaching_preference,
                req.timezone,
                current["version"] + 1,
            ),
        )
        return preferences(conn, owner)
