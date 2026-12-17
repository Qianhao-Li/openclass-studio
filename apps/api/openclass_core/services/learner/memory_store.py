"""Private teaching records. No changes to the v2 practice schema or to RIDOC."""

from __future__ import annotations

import json
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .store import connection, conflict, digest, encode, missing, new_key, stamp
from . import memory_schema as schema

_SCHEMA = """
CREATE TABLE IF NOT EXISTS learner_memory_settings (
 owner_user_id TEXT PRIMARY KEY, enabled INTEGER NOT NULL, collect INTEGER NOT NULL,
 version INTEGER NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learner_memory_notes (
 id TEXT PRIMARY KEY, owner_user_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
 node_id TEXT NOT NULL, fingerprint TEXT NOT NULL, source_key TEXT NOT NULL,
 kind TEXT NOT NULL, topic TEXT NOT NULL, facet TEXT NOT NULL, content TEXT NOT NULL,
 recorded_at TEXT NOT NULL, version INTEGER NOT NULL, expires_at INTEGER,
 UNIQUE(owner_user_id,source_key));
CREATE INDEX IF NOT EXISTS learner_note_read ON learner_memory_notes(owner_user_id,recorded_at DESC);
CREATE TABLE IF NOT EXISTS learner_memory_lessons (
 owner_user_id TEXT NOT NULL, lesson_id TEXT NOT NULL, paused INTEGER NOT NULL DEFAULT 0,
 used_json TEXT NOT NULL DEFAULT '[]', updated_at TEXT NOT NULL,
 PRIMARY KEY(owner_user_id,lesson_id));
CREATE TABLE IF NOT EXISTS learner_memory_imports (
 owner_user_id TEXT NOT NULL, request_id TEXT NOT NULL, token TEXT NOT NULL, added INTEGER NOT NULL,
 imported_at TEXT NOT NULL, PRIMARY KEY(owner_user_id,request_id));
CREATE TABLE IF NOT EXISTS learner_memory_schema (version INTEGER PRIMARY KEY);
INSERT OR IGNORE INTO learner_memory_schema VALUES(1);
"""


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    collect: bool
    transfer: bool | None = None
    expected_version: int = Field(ge=0)
    lesson_id: str | None = Field(default=None, min_length=1, max_length=200)
    paused: bool | None = None


class NoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["preference", "difficulty", "goal", "background", "budget"]
    expires_at: int | None = Field(default=None, gt=0, lt=253402300800)
    topic: str = Field(default="", max_length=80)
    content: str = Field(min_length=1, max_length=180)
    expected_version: int = Field(ge=0, default=0)


def available(conn):
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='learner_memory_schema'"
        ).fetchone()
    )


def ensure(conn):
    schema.install(conn)
    if not available(conn):
        for statement in _SCHEMA.split(";"):
            if statement.strip():
                conn.execute(statement)
    from .evidence_versions import install

    install(conn)


def settings(conn, owner, lesson=None):
    state = dict(enabled=False, collect=False, version=0, paused=False)
    if not available(conn):
        return state
    row = conn.execute(
        "SELECT * FROM learner_memory_settings WHERE owner_user_id=?", (owner,)
    ).fetchone()
    if row:
        state.update(
            enabled=bool(row["enabled"]),
            collect=bool(row["collect"]),
            version=row["version"],
        )
        if schema.present(conn):
            flag = conn.execute(
                "SELECT transfer FROM learner_memory_permissions WHERE owner_user_id=?",
                (owner,),
            ).fetchone()
            if flag and flag[0]:
                state["transfer"] = True
    if lesson:
        scope = conn.execute(
            "SELECT paused FROM learner_memory_lessons WHERE owner_user_id=? AND lesson_id=?",
            (owner, lesson),
        ).fetchone()
        state["paused"] = bool(scope and scope["paused"])
    return state


def update_settings(owner, req):
    from .materials import owned_lesson

    if req.paused is not None:
        if not req.lesson_id:
            raise missing()
        owned_lesson(owner, req.lesson_id)
    with connection(True, owner=owner) as conn:
        ensure(conn)
        from .evidence_versions import enroll

        enroll(conn, owner)
        current = settings(conn, owner, req.lesson_id)
        if req.expected_version != current["version"]:
            raise conflict("Learning memory settings have changed. Reopen to refresh.")
        if current["collect"] != req.collect or (
            req.paused is not None and req.paused != current["paused"]
        ):
            schema.revoke(conn, owner)
        if req.transfer is not None:
            conn.execute(
                """INSERT INTO learner_memory_permissions(owner_user_id,transfer) VALUES(?,?)
              ON CONFLICT(owner_user_id) DO UPDATE SET transfer=excluded.transfer""",
                (owner, req.transfer),
            )
            if req.transfer != current.get("transfer", False):
                schema.revoke(conn, owner)
        if not req.enabled:
            conn.execute(
                "DELETE FROM learner_memory_receipts WHERE owner_user_id=?", (owner,)
            )
            conn.execute(
                "DELETE FROM learner_memory_use WHERE owner_user_id=?", (owner,)
            )
        conn.execute(
            """INSERT INTO learner_memory_settings VALUES(?,?,?,?,?)
            ON CONFLICT(owner_user_id) DO UPDATE SET enabled=excluded.enabled,collect=excluded.collect,
            version=excluded.version,updated_at=excluded.updated_at""",
            (owner, req.enabled, req.collect, current["version"] + 1, stamp()),
        )
        if req.paused is not None:
            conn.execute(
                """INSERT INTO learner_memory_lessons(owner_user_id,lesson_id,paused,updated_at)
                VALUES(?,?,?,?) ON CONFLICT(owner_user_id,lesson_id) DO UPDATE SET
                paused=excluded.paused, used_json='[]', updated_at=excluded.updated_at""",
                (owner, req.lesson_id, req.paused, stamp()),
            )
        if not req.enabled:
            conn.execute(
                "UPDATE learner_memory_lessons SET used_json='[]' WHERE owner_user_id=?",
                (owner,),
            )
        return settings(conn, owner, req.lesson_id)


def clear_receipts(conn, owner):
    if schema.present(conn, "learner_memory_receipts"):
        conn.execute(
            "DELETE FROM learner_memory_receipts WHERE owner_user_id=?", (owner,)
        )
    if schema.present(conn):
        conn.execute("DELETE FROM learner_memory_use WHERE owner_user_id=?", (owner,))
    conn.execute(
        "UPDATE learner_memory_lessons SET used_json='[]' WHERE owner_user_id=?",
        (owner,),
    )


def bump(conn, owner):
    conn.execute(
        "UPDATE learner_memory_settings SET version=version+1,updated_at=? WHERE owner_user_id=?",
        (stamp(), owner),
    )
    clear_receipts(conn, owner)


def note(conn, owner, key):
    if available(conn):
        row = conn.execute(
            "SELECT * FROM learner_memory_notes WHERE id=? AND owner_user_id=?",
            (key, owner),
        ).fetchone()
        if row:
            return row
    raise missing()


def suppress(conn, owner, row):
    if row["node_id"]:
        conn.execute(
            "INSERT OR IGNORE INTO learner_forgotten VALUES(?,?,?)",
            (owner, "memory", digest([row["lesson_id"], row["node_id"], row["kind"]])),
        )
    conn.execute(
        "INSERT OR IGNORE INTO learner_forgotten VALUES(?,?,?)",
        (owner, "memory", row["source_key"]),
    )


def forget(conn, owner, row):
    suppress(conn, owner, row)
    conn.execute(
        "DELETE FROM learner_memory_revisions WHERE owner_user_id=? AND note_id=?",
        (owner, row["id"]),
    )
    conn.execute(
        "DELETE FROM learner_memory_signals WHERE owner_user_id=? AND topic=?",
        (owner, row["topic"]),
    )
    conn.execute(
        "DELETE FROM learner_memory_issued WHERE owner_user_id=? AND lesson_id=?",
        (owner, row["lesson_id"]),
    )
    conn.execute(
        "DELETE FROM learner_memory_notes WHERE owner_user_id=? AND id=?",
        (owner, row["id"]),
    )


def change(owner, key, req=None, *, version=None):
    with connection(True, owner=owner) as conn:
        ensure(conn)
        if key:
            row = note(conn, owner, key)
            if row["version"] != (req.expected_version if req else version):
                raise conflict("This memory changed. Reopen to refresh.")
            if req:
                from .memory_lifecycle import backup

                backup(conn, owner, row)
                suppress(conn, owner, row)
                conn.execute(
                    "DELETE FROM learner_memory_notes WHERE owner_user_id=? AND id=?",
                    (owner, key),
                )
            else:
                forget(conn, owner, row)
        if req:
            expiry = req.expires_at
            if key and "expires_at" not in req.model_fields_set:
                expiry = row["expires_at"]
            if (req.kind == "budget" and not expiry) or (
                expiry is not None and expiry <= time.time()
            ):
                raise conflict("Select a future end date")
            facet = row["facet"] if key and row["kind"] == req.kind else "other"
            key = key or new_key("mem")
            conn.execute(
                """INSERT INTO learner_memory_notes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    owner,
                    "",
                    "",
                    "",
                    digest([key, req.expected_version]),
                    req.kind,
                    req.topic,
                    facet,
                    req.content,
                    stamp(),
                    req.expected_version + 1,
                    expiry,
                ),
            )
        bump(conn, owner)
        return {"id": key, "deleted": req is None}


def recent(conn, owner, limit=160):
    if not available(conn):
        return []
    return [
        dict(row)
        for row in conn.execute(
            """SELECT * FROM learner_memory_notes WHERE owner_user_id=?
        AND (expires_at IS NULL OR expires_at>?) ORDER BY recorded_at DESC,id LIMIT ?""",
            (owner, int(time.time()), limit),
        )
    ]


def record_use(conn, owner, lesson, entries, slot="", node=""):
    ensure(conn)
    conn.execute(
        """INSERT INTO learner_memory_receipts VALUES(?,?,?,?,?)
        ON CONFLICT(owner_user_id,lesson_id,slot,node) DO UPDATE SET used=excluded.used""",
        (owner, lesson, slot or lesson, node if slot else "", encode(entries)),
    )


def last_use(conn, owner, lesson, slot="", node=""):
    if not lesson or not schema.present(conn):
        return []
    table = (
        "learner_memory_receipts"
        if schema.present(conn, "learner_memory_receipts")
        else "learner_memory_use"
    )
    row = conn.execute(
        f"""SELECT used FROM {table} WHERE owner_user_id=? AND lesson_id=? AND slot=? AND node=?""",
        (owner, lesson, slot or lesson, node),
    ).fetchone()
    return json.loads(row[0]) if row else []
