from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException


_SCHEMA = """
CREATE TABLE IF NOT EXISTS learner_goals (
    id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    title TEXT NOT NULL, origin_lesson TEXT NOT NULL, material_json TEXT, created_at TEXT NOT NULL,
    session_id TEXT NOT NULL DEFAULT '', retained INTEGER NOT NULL DEFAULT 1, saved_repository TEXT,
    UNIQUE(owner_user_id,request_id)
);
CREATE TABLE IF NOT EXISTS learner_checks (
    id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    goal_id TEXT NOT NULL REFERENCES learner_goals(id) ON DELETE CASCADE,
    lesson_id TEXT NOT NULL, mode TEXT NOT NULL, content_json TEXT NOT NULL, model_json TEXT, language TEXT NOT NULL,
    question_key TEXT NOT NULL, created_at TEXT NOT NULL, hint_used INTEGER NOT NULL DEFAULT 0,
    answer TEXT, answered_at TEXT, result TEXT, method TEXT, feedback TEXT, version INTEGER NOT NULL DEFAULT 0,
    UNIQUE(owner_user_id,request_id)
);
CREATE INDEX IF NOT EXISTS learner_checks_history ON learner_checks(owner_user_id,goal_id,answered_at,id);
CREATE TABLE IF NOT EXISTS learner_corrections (
    check_id TEXT NOT NULL REFERENCES learner_checks(id) ON DELETE CASCADE, owner_user_id TEXT NOT NULL,
    version INTEGER NOT NULL, result TEXT NOT NULL, method TEXT NOT NULL, feedback TEXT NOT NULL,
    changed_at TEXT NOT NULL, PRIMARY KEY(check_id,version)
);
CREATE TABLE IF NOT EXISTS learner_plans (
    id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, request_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    title TEXT NOT NULL, lesson_id TEXT NOT NULL, package_id TEXT NOT NULL, course_mode TEXT NOT NULL,
    ready INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
    UNIQUE(owner_user_id,request_id), UNIQUE(owner_user_id,lesson_id)
);
CREATE TABLE IF NOT EXISTS learner_plan_goals (
    plan_id TEXT NOT NULL REFERENCES learner_plans(id) ON DELETE CASCADE,
    goal_id TEXT NOT NULL REFERENCES learner_goals(id) ON DELETE CASCADE,
    position INTEGER NOT NULL, owner_user_id TEXT NOT NULL, PRIMARY KEY(plan_id,goal_id)
);
CREATE TABLE IF NOT EXISTS learner_session_choices (
    owner_user_id TEXT NOT NULL, session_id TEXT NOT NULL, PRIMARY KEY(owner_user_id, session_id)
);
CREATE TABLE IF NOT EXISTS learner_forgotten (
    owner_user_id TEXT NOT NULL, kind TEXT NOT NULL, request_id TEXT NOT NULL,
    PRIMARY KEY(owner_user_id,kind,request_id)
);
CREATE TABLE IF NOT EXISTS learner_preferences (
    owner_user_id TEXT PRIMARY KEY, personalize INTEGER NOT NULL, daily_limit INTEGER NOT NULL,
    teaching_preference TEXT NOT NULL, timezone TEXT NOT NULL, version INTEGER NOT NULL
);
"""
_LOCKS = [Lock() for _ in range(97)]


def lock(owner, key):
    return _LOCKS[hash((owner, str(key))) % len(_LOCKS)]


def stamp():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return sha256(encode(value).encode()).hexdigest()


def new_key(prefix):
    return f"{prefix}_{uuid4().hex}"


def missing():
    return HTTPException(404, "This learning record is unavailable.")


def conflict(message):
    return HTTPException(409, message)


@contextmanager
def connection(write=False, *, owner=None):
    # Use the active installation's private business store. Courses, source data and
    # credentials have separate authorities. Tests and local Studio use their own path.
    from openclass_core.services import workspace_state

    path = Path(workspace_state.DATABASE_PATH)
    scope = workspace_state.learning_session_scope.get()
    guard = scope.ridoc_store.sessions.lock(scope.session_id) if write and scope else nullcontext()
    with guard:
        if write and scope:
            scope.ridoc_store.sessions.require_active(scope.session_id, scope.owner_user_id)
        with _database(path, write, owner) as conn:
            yield conn


def _initialize(conn):
    conn.execute("BEGIN IMMEDIATE")
    for statement in _SCHEMA.split(";"):
        if statement.strip():
            conn.execute(statement)
    # Additive upgrades also accept profiles made with the early practice schema.
    fields = {row[1] for row in conn.execute("PRAGMA table_info(learner_goals)")}
    for name, definition in (
        ("session_id", "TEXT NOT NULL DEFAULT ''"),
        ("retained", "INTEGER NOT NULL DEFAULT 1"),
        ("saved_repository", "TEXT"),
    ):
        if name not in fields:
            conn.execute(f"ALTER TABLE learner_goals ADD COLUMN {name} {definition}")
    if "owner_user_id" not in {r[1] for r in conn.execute("PRAGMA table_info(learner_plan_goals)")}:
        conn.execute("ALTER TABLE learner_plan_goals ADD COLUMN owner_user_id TEXT")
        conn.execute(
            "UPDATE learner_plan_goals SET owner_user_id=(SELECT owner_user_id FROM learner_plans WHERE id=plan_id)"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS learner_goal_scope ON learner_goals(owner_user_id,retained,session_id)"
    )
    conn.execute("CREATE TABLE IF NOT EXISTS learner_schema(version INTEGER PRIMARY KEY)")
    conn.execute("INSERT OR IGNORE INTO learner_schema VALUES (2)")
    conn.commit()


@contextmanager
def _database(path, write, owner):
    from .memory_access import read_deadline, remaining
    bounded_read = read_deadline()
    # SQLite busy waits can overshoot the requested timeout. Reserve the rest
    # of the turn budget for validation. Ordinary course writes keep their timeout.
    wait = min(0.05, remaining()) if bounded_read else 15
    conn = sqlite3.connect(path, timeout=wait)
    if bounded_read:
        conn.set_progress_handler(lambda: int(remaining() <= 0), 5000)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        ready = conn.execute("SELECT 1 FROM sqlite_master WHERE name='learner_schema'").fetchone()
        version = conn.execute("SELECT max(version) FROM learner_schema").fetchone()[0] if ready else 0
        if version > 2:
            raise RuntimeError("The learning profile requires a newer application version.")
        if version < 2:
            _initialize(conn)
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write and owner:
            from . import memory_schema, evidence_versions
            if memory_schema.present(conn) and memory_schema.present(conn,"learner_memory_schema"):
                evidence_versions.enroll(conn,owner)
        yield conn
        conn.commit()
    finally:
        conn.close()


def visible(owner):
    from openclass_core.services import workspace_state

    scope = workspace_state.learning_session_scope.get()
    if scope is None:
        return "g.retained=1", ()
    if scope.owner_user_id != owner:
        raise missing()
    return "g.session_id=?", (scope.session_id,)


def owned(conn, table, owner, key):
    assert table in {"learner_goals", "learner_checks", "learner_plans"}
    row = conn.execute(f"SELECT * FROM {table} WHERE owner_user_id=? AND id=?", (owner, key)).fetchone()
    if row is None:
        raise missing()
    if table != "learner_plans":
        goal_id = key if table == "learner_goals" else row["goal_id"]
        clause, args = visible(owner)
        if not conn.execute(
            f"SELECT 1 FROM learner_goals g WHERE g.id=? AND g.owner_user_id=? AND {clause}",
            (goal_id, owner, *args),
        ).fetchone():
            raise missing()
    return row


def receipt(conn, table, owner, request):
    assert table in {"learner_goals", "learner_checks", "learner_plans"}
    if conn.execute(
        "SELECT 1 FROM learner_forgotten WHERE owner_user_id=? AND kind=? AND request_id=?",
        (owner, table, str(request.request_id)),
    ).fetchone():
        raise HTTPException(410, "This record was forgotten.")
    row = conn.execute(
        f"SELECT * FROM {table} WHERE owner_user_id=? AND request_id=?",
        (owner, str(request.request_id)),
    ).fetchone()
    if row:
        owned(conn, table, owner, row["id"])
    if row and row["fingerprint"] != digest(request.model_dump(mode="json")):
        raise conflict("This request was already used with different content.")
    return row


def attempts(conn, owner, goal_id):
    return conn.execute(
        """SELECT id,question_key,hint_used,result,method,answered_at FROM learner_checks
        WHERE owner_user_id=? AND goal_id=? AND answered_at IS NOT NULL ORDER BY answered_at,id""",
        (owner, goal_id),
    ).fetchall()


def preferences(conn, owner):
    row = conn.execute("SELECT * FROM learner_preferences WHERE owner_user_id=?", (owner,)).fetchone()
    return (
        {
            "personalize": bool(row["personalize"]),
            "daily_limit": row["daily_limit"],
            "teaching_preference": row["teaching_preference"],
            "timezone": row["timezone"],
            "version": row["version"],
        }
        if row
        else {
            "personalize": True,
            "daily_limit": 10,
            "teaching_preference": "",
            "timezone": "UTC",
            "version": 0,
        }
    )
