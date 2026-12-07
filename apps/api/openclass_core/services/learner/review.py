"""One explicit plan binds an ordered set of private goals to a new local course."""

import sqlite3

from openclass_core.models import CoursePackage
from openclass_core.services import workspace_state
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.ridoc_v3 import RidocV3ConflictError
from openclass_core.services.ridoc_workspace_store import course_store_mode

from .policy import project
from .store import (
    attempts,
    conflict,
    connection,
    digest,
    lock,
    new_key,
    owned,
    preferences,
    receipt,
    stamp,
)


def _reserve(owner, req):
    with connection(True, owner=owner) as conn:
        row = receipt(conn, "learner_plans", owner, req)
        if row:
            return row
        for goal_id in req.goals:
            owned(conn, "learner_goals", owner, goal_id)
        key = new_key("plan")
        conn.execute(
            "INSERT INTO learner_plans VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                owner,
                str(req.request_id),
                digest(req.model_dump(mode="json")),
                req.title,
                new_key("lesson_review"),
                new_key("package"),
                course_store_mode(),
                0,
                stamp(),
            ),
        )
        conn.executemany(
            "INSERT INTO learner_plan_goals VALUES(?,?,?,?)",
            [(key, goal_id, i, owner) for i, goal_id in enumerate(req.goals)],
        )
        return owned(conn, "learner_plans", owner, key)


def _existing(owner, row):
    lesson_id = row["lesson_id"]
    if row["course_mode"] != "legacy":
        store = workspace_state.get_ridoc_workspace_store()
        found = store.package_id_for_lesson(owner, lesson_id)
        if found or row["ready"]:
            return found
        # A crash can land between the native file replacement and its index
        # transaction. Recover only the exact empty course reserved by this plan.
        from openclass_core.services.rich_document import is_document_empty
        from openclass_core.services.ridoc_lock import ridoc_file_lock
        from openclass_core.services.ridoc_v3 import read_ridoc_v3
        from openclass_core.services.ridoc_workspace_store import (
            current_branch_document,
        )

        path = store.package_path(owner, row["package_id"])
        if path.is_file():
            with store._lock, ridoc_file_lock(path):
                archive = read_ridoc_v3(path)
                if (
                    archive.package.id != row["package_id"]
                    or archive.package.lesson_order != [lesson_id]
                    or archive.package.kind != "standalone"
                    or archive.package.title != row["title"]
                    or len(archive.nodes) != 1
                    or not is_document_empty(current_branch_document(archive, lesson_id))
                ):
                    raise conflict("The recovered course does not match this review plan.")
                store._upsert_index(owner, path, archive)
                return archive.package.id
        return None
    context = workspace_state.get_course_store().load_lesson_document_context_for_user(owner, lesson_id)
    return context.package_id if context else None


def start(owner, req):
    # Both stores get their stable identifiers before course creation. A retry after a
    # successful course write finds that exact lesson, even if no receipt was returned.
    with lock(owner, req.request_id):
        row = _reserve(owner, req)
        package_id = _existing(owner, row)
        if not package_id:
            if row["ready"]:
                raise conflict("The review course was removed. Start a new review plan.")
            if row["course_mode"] != course_store_mode():
                raise conflict("Course storage changed. Start a new review plan.")
            lesson = create_empty_lesson(row["title"])
            lesson.id = row["lesson_id"]
            lesson.teaching_guide.lesson_id = lesson.id
            try:
                if row["course_mode"] == "legacy":
                    record = workspace_state.get_course_store().create_lesson_for_user(
                        owner, lesson, target_package_id=None, branch_from_lesson_id=None
                    )
                else:
                    course = CoursePackage(
                        id=row["package_id"],
                        title=lesson.title,
                        summary="",
                        lessons=[lesson],
                        active_lesson_id=lesson.id,
                        open_lesson_ids=[lesson.id],
                        workspace_tab_order=[lesson.id],
                        storage_kind="ridoc",
                        package_kind="standalone",
                    )
                    record = workspace_state.get_ridoc_workspace_store().create_from_package(
                        owner, course
                    )
                package_id = record.package_id
            except (RidocV3ConflictError, sqlite3.IntegrityError):
                package_id = _existing(owner, row)
                if not package_id:
                    raise
        with connection(True, owner=owner) as conn:
            conn.execute(
                "UPDATE learner_plans SET ready=1,package_id=? WHERE id=? AND owner_user_id=?",
                (package_id, row["id"], owner),
            )
        return {"plan_id": row["id"], "lesson_id": row["lesson_id"], "package_id": package_id}


def context_for_intake(owner, lesson_id):
    # An imported course with identical lesson IDs carries no plan binding for its recipient.
    if not lesson_id.startswith("lesson_review_"):
        return None
    if (
        workspace_state.current_repository_workspace_scope()
        or workspace_state.learning_session_scope.get()
    ):
        return None
    with connection() as conn:
        goals = conn.execute(
            """SELECT g.id,g.title FROM learner_plans p JOIN learner_plan_goals b ON p.id=b.plan_id
                  JOIN learner_goals g ON g.id=b.goal_id AND p.owner_user_id=g.owner_user_id
                  WHERE p.owner_user_id=? AND p.lesson_id=? AND p.ready=1 ORDER BY b.position""",
            (owner, lesson_id),
        ).fetchall()
        if not goals:
            return None
        prefs = preferences(conn, owner)
        result = {"review_goals": [g["title"] for g in goals]}
        if prefs["personalize"]:
            result["observations"] = [
                {
                    "goal": g["title"],
                    "evidence_count": state["evidence_count"],
                    "status": state["state"],
                }
                for g in goals
                if (state := project(attempts(conn, owner, g["id"]), timezone_name=prefs["timezone"]))[
                    "evidence_count"
                ]
            ]
            result["stated_teaching_preference"] = prefs["teaching_preference"]
        return result
