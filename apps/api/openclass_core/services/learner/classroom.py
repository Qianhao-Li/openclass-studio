"""Turn a student's actual classroom answers into private, replayable practice evidence."""

from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from pydantic import Field, StrictBool


from .models import Identifier, Input
from .plan_scope import active_slot, selected_slot
from .store import conflict, connection, digest, encode, missing, new_key, stamp


class QuizAnswer(Input):
    question_id: Identifier
    choice: int = Field(ge=0, le=127, strict=True)
    hint_used: StrictBool = False


class QuizSubmission(Input):
    request_id: UUID
    artifact_hash: str = Field(pattern="^[0-9a-f]{64}$")
    component_id: Identifier
    answers: list[QuizAnswer] = Field(min_length=1, max_length=64)
    timezone: str = Field(default="UTC", max_length=100)
    language: str = Field(default="en", min_length=2, max_length=64)


def private_classroom():
    from openclass_core.services import workspace_state

    return not (
        workspace_state.current_repository_workspace_scope()
        or workspace_state.learning_session_scope.get()
    )


def board_nodes(node):
    yield node
    for child in node.get("content", []):
        yield from board_nodes(child)


def identity(*parts):
    return str(uuid5(NAMESPACE_URL, "openclass:classroom:" + encode(parts)))


def initialize_zone(conn, owner, zone):
    try:
        name = ZoneInfo(zone).key
    except (ValueError, ZoneInfoNotFoundError):
        name = "UTC"
    conn.execute(
        "INSERT OR IGNORE INTO learner_preferences VALUES(?,1,10,'',?,0)", (owner, name)
    )


def classroom_goal(conn, owner, lesson, goal_key, title, time):
    if conn.execute(
        "SELECT 1 FROM learner_forgotten WHERE owner_user_id=? AND kind='learner_goals' AND request_id=?",
        (owner, goal_key),
    ).fetchone():
        raise HTTPException(410, "This goal was forgotten.")
    goal = conn.execute(
        "SELECT id FROM learner_goals WHERE owner_user_id=? AND request_id=?",
        (owner, goal_key),
    ).fetchone()
    goal_id = goal["id"] if goal else new_key("goal")
    if not goal:
        conn.execute(
            """INSERT INTO learner_goals(id,owner_user_id,request_id,fingerprint,title,origin_lesson,created_at)
                     VALUES(?,?,?,?,?,?,?)""",
            (goal_id, owner, goal_key, digest(title), title[:240], lesson, time),
        )
    return goal_id


def record(
    conn,
    owner,
    *,
    lesson,
    goal_key,
    title,
    request_key,
    fingerprint,
    content,
    answer,
    result,
    method,
    assisted,
    feedback,
    language,
    time,
    bound_goal=None,
    criterion="whole",
):
    forgotten = conn.execute(
        "SELECT 1 FROM learner_forgotten WHERE owner_user_id=? AND ((kind='learner_checks' AND request_id=?) OR (kind='learner_goals' AND request_id=?))",
        (owner, request_key, goal_key),
    ).fetchone()
    if forgotten:
        raise HTTPException(410, "This practice record was forgotten.")
    existing = conn.execute(
        "SELECT * FROM learner_checks WHERE owner_user_id=? AND request_id=?",
        (owner, request_key),
    ).fetchone()
    if existing:
        if existing["fingerprint"] != fingerprint:
            raise conflict("This submission already has a different answer.")
        return existing["id"]
    if bound_goal:
        from .store import owned

        goal_id = owned(conn, "learner_goals", owner, bound_goal)["id"]
    else:
        goal_id = classroom_goal(conn, owner, lesson, goal_key, title, time)
    question_key = digest(" ".join(content["question"].casefold().split()))
    seen = conn.execute(
        """SELECT 1 FROM learner_checks WHERE owner_user_id=? AND goal_id=? AND question_key=?
                         AND answered_at IS NOT NULL AND result NOT IN ('pending','void')""",
        (owner, goal_id, question_key),
    ).fetchone()
    check_id = new_key("check")
    conn.execute(
        """INSERT INTO learner_checks(id,owner_user_id,request_id,fingerprint,goal_id,lesson_id,mode,
                 content_json,language,question_key,created_at,hint_used,answer,answered_at,result,method,feedback,version)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
        (
            check_id,
            owner,
            request_key,
            fingerprint,
            goal_id,
            lesson,
            "choice" if content["choices"] else "written",
            encode(content),
            language,
            question_key,
            time,
            int(assisted),
            answer,
            time,
            result,
            "repeat" if seen and result == "correct" else method,
            feedback,
        ),
    )
    from .skills import infer
    infer(conn, owner, check_id, title, content["question"], trusted=method == "rubric", criterion=criterion)
    return check_id


class QuizHint(Input):
    artifact_hash: str = Field(pattern="^[0-9a-f]{64}$")
    component_id: Identifier
    question_id: Identifier
    timezone: str = Field(default="UTC", max_length=100)
    language: str = Field(default="en", min_length=2, max_length=64)


def quiz_questions(owner, lesson, component, artifact):
    from openclass_core.services import workspace_state
    from openclass_core.services.ridoc_workspace_store import current_branch_document
    from . import materials

    if not private_classroom():
        raise missing()
    store = workspace_state.get_ridoc_workspace_store()
    archive = (
        store.load_archive(owner, lesson_id=lesson)
        if store.package_id_for_lesson(owner, lesson)
        else None
    )
    document = (
        current_branch_document(archive, lesson)
        if archive
        else materials.owned_lesson(owner, lesson).board_document
    )
    nodes = [
        n
        for n in board_nodes(document.content_json)
        if n.get("type") == "interactiveVisualBlock"
        and n.get("attrs", {}).get("componentId") == component
        and n["attrs"].get("artifactHash") == artifact
    ]
    if len(nodes) != 1:
        raise conflict("The quiz has changed. Reopen the current lesson.")
    from openclass_core.services.interactive_visuals.assets import parse_artifact

    if archive is None or artifact not in archive.assets:
        raise missing()
    art = parse_artifact(archive.assets[artifact], artifact)
    spec = getattr(art, "spec", None)
    payload = getattr(spec, "payload", None)
    if (
        getattr(spec, "engine", "") != "activity"
        or not isinstance(payload, dict)
        or payload.get("kind") != "quiz"
    ):
        raise missing()
    return payload.get("questions", [])


def question_content(q):
    return {
        **{k:q[k].strip() for k in ("skill_id","item_family") if isinstance(q.get(k),str) and 0<len(q[k].strip())<=120},
        "question": q["prompt"],
        "choices": q["choices"],
        "correct_index": q["answer"],
        "reference": q["choices"][q["answer"]],
        "hint": q.get("hint", ""),
        "feedback": q["explanation"],
    }


def linked_objective(conn, owner, lesson, question):
    objective = question.get("objective")
    if not isinstance(objective, str) or not objective.strip():
        return None
    matches = conn.execute(
        """SELECT g.id FROM learner_plans p JOIN learner_plan_goals b ON p.id=b.plan_id
       JOIN learner_goals g ON g.id=b.goal_id AND g.owner_user_id=p.owner_user_id WHERE p.owner_user_id=?
       AND p.lesson_id=? AND p.ready=1 AND g.retained=1 AND g.title=? LIMIT 2""",
        (owner, selected_slot(conn, owner, lesson, active_slot(owner, lesson)), objective.strip()),
    ).fetchall()
    return matches[0]["id"] if len(matches) == 1 else None


def reveal_board_hint(owner, lesson, req):
    questions = quiz_questions(owner, lesson, req.component_id, req.artifact_hash)
    question = next((q for q in questions if q["id"] == req.question_id), None)
    if not question or not question.get("hint"):
        raise missing()
    now = stamp()
    gkey = identity(
        "board-goal", lesson, req.component_id, question["id"], question["prompt"]
    )
    key = identity(
        "board-hint", lesson, req.component_id, req.artifact_hash, req.question_id
    )
    with connection(True, owner=owner) as conn:
        initialize_zone(conn, owner, req.timezone)
        gid = linked_objective(conn, owner, lesson, question) or classroom_goal(
            conn,
            owner,
            lesson,
            gkey,
            question.get("objective") or question["prompt"],
            now,
        )
        conn.execute(
            """INSERT OR IGNORE INTO learner_checks(id,owner_user_id,request_id,fingerprint,goal_id,lesson_id,mode,
           content_json,language,question_key,created_at,hint_used) VALUES(?,?,?,?,?,?,?,?,?,?,?,1)""",
            (
                new_key("check"),
                owner,
                key,
                digest(key),
                gid,
                lesson,
                "choice",
                encode(question_content(question)),
                req.language,
                digest(" ".join(question["prompt"].casefold().split())),
                now,
            ),
        )
    return {"hint": question["hint"]}


def board_quiz(owner, lesson, req):
    if not private_classroom():
        raise missing()
    fingerprint = digest([lesson, req.model_dump(mode="json")])
    keys = [
        identity("board-answer", str(req.request_id), i)
        for i in range(len(req.answers))
    ]
    with connection() as conn:
        cached = conn.execute(
            "SELECT id,fingerprint FROM learner_checks WHERE owner_user_id=? AND request_id=?",
            (owner, keys[0]),
        ).fetchone()
        if cached:
            if cached["fingerprint"] != fingerprint:
                raise conflict(
                    "This quiz was already submitted with different answers."
                )
            return {"saved": len(keys)}
    questions = quiz_questions(owner, lesson, req.component_id, req.artifact_hash)
    if [a.question_id for a in req.answers] != [q.get("id") for q in questions]:
        raise conflict("The question list has changed.")
    now = stamp()
    with connection(True, owner=owner) as conn:
        initialize_zone(conn, owner, req.timezone)
        for key, answer, q in zip(keys, req.answers, questions, strict=True):
            choices, correct = q.get("choices"), q.get("answer")
            if (
                not isinstance(choices, list)
                or type(correct) is not int
                or not 0 <= correct < len(choices)
                or answer.choice >= len(choices)
            ):
                raise HTTPException(422, "Invalid quiz answer.")
            content = question_content(q)
            hint_key = identity(
                "board-hint", lesson, req.component_id, req.artifact_hash, q["id"]
            )
            hinted = conn.execute(
                "SELECT id FROM learner_checks WHERE owner_user_id=? AND request_id=? AND hint_used=1 AND answered_at IS NULL",
                (owner, hint_key),
            ).fetchone()
            record(
                conn,
                owner,
                lesson=lesson,
                goal_key=identity(
                    "board-goal", lesson, req.component_id, q["id"], q["prompt"]
                ),
                title=q.get("objective") or q["prompt"],
                request_key=key,
                fingerprint=fingerprint,
                content=content,
                answer=str(answer.choice),
                result="correct" if answer.choice == correct else "incorrect",
                method="key",
                assisted=bool(hinted),
                feedback=q["explanation"],
                language=req.language,
                time=now,
                bound_goal=linked_objective(conn, owner, lesson, q),
            )
            if hinted:
                conn.execute(
                    "DELETE FROM learner_checks WHERE id=? AND answered_at IS NULL",
                    (hinted["id"],),
                )
    return {"saved": len(keys)}
