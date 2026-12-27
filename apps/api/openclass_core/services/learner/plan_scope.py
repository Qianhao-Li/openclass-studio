"""Address private review plans without adding learner data to the RIDOC graph."""

from .store import digest


def plan_slot(lesson, graph, branch_name):
    if branch_name == "main":
        return lesson
    branch = graph.branches[branch_name]
    return "review-branch-" + digest(
        [lesson, branch_name, branch.creation_order, branch.base_node_id]
    )


def active_slot(owner, lesson):
    from ..course_context_projection import current_inputs
    from .. import workspace_state

    if not lesson:
        return None
    inputs = current_inputs()
    if inputs and inputs.plan.lesson_id == lesson and inputs.plan.actor == owner:
        return inputs.plan.review_slot
    store = workspace_state.get_ridoc_workspace_store()
    if not store.package_id_for_lesson(owner, lesson):
        return lesson
    archive = store.load_archive(owner, lesson_id=lesson)
    graph = archive.package.lessons[lesson]
    return plan_slot(lesson, graph, graph.current_branch)


def selected_slot(conn, owner, lesson, slot):
    # A deliberately created review course shares its original syllabus across branches.
    # Ad hoc selections in an existing lesson are local to the active branch.
    if slot and slot != lesson:
        row = conn.execute(
            """SELECT lesson_id FROM learner_plans WHERE owner_user_id=? AND ready=1 AND
               ((lesson_id=? AND course_mode='branch') OR
                (lesson_id=? AND course_mode NOT IN ('existing','branch')))
               ORDER BY (course_mode='branch') DESC LIMIT 1""",
            (owner, slot, lesson),
        ).fetchone()
        return row["lesson_id"] if row else None
    return slot


def edit_plan_branch(
    store, owner, package, lesson, revision, edit, name, successor=None
):
    """Follow a verified rename and retire the branch binding on deletion, never the attempts."""
    from .memory_schema import present
    from .classroom import identity

    # Keep readers out until the course CAS and private binding reconciliation complete.
    with store._lock:
        archive = store.load_archive(owner, package_id=package)
        graph = archive.package.lessons.get(lesson)
        if graph is None or name not in graph.branches:
            return store.mutate(owner, package, revision, edit)
        old = plan_slot(lesson, graph, name)
        result = store.mutate(owner, package, revision, edit)
        new = None
        if successor:
            saved = store.load_archive(owner, package_id=package)
            new = plan_slot(lesson, saved.package.lessons[lesson], successor)
        with store._connect() as db:
            if not present(db, "learner_plans"):
                return result
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            if new:
                # A previously deleted branch may have left a legacy binding at the new name.
                db.execute(
                    """DELETE FROM learner_plans WHERE owner_user_id=? AND lesson_id=?
                    AND course_mode='branch'""",
                    (owner, new),
                )
                db.execute(
                    """UPDATE learner_plans SET lesson_id=?,request_id=?,fingerprint=?
                    WHERE owner_user_id=? AND lesson_id=? AND course_mode='branch'""",
                    (new, identity("review-here", new), digest([new]), owner, old),
                )
            else:
                db.execute(
                    """DELETE FROM learner_plans WHERE owner_user_id=? AND lesson_id=?
                    AND course_mode='branch'""",
                    (owner, old),
                )
            db.commit()
        return result
