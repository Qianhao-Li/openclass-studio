"""Proposed time limits never enter teaching input before a separate learner decision."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import time
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from fastapi import HTTPException
from .store import connection, conflict, missing, new_key, stamp, digest
from . import memory_schema as schema
from .memory_store import bump, settings, suppress
from .memory_sources import verified, safe_text


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action: Literal["accept", "dismiss"]
    expected_version: int = Field(ge=0)
    last_day: date | None = None
    content: str | None = Field(None, min_length=1, max_length=180)


def propose(db, owner, source, item, key, zone, until):
    if not until or until <= time.time() or not source.node:
        return
    if item.kind == "budget" and not item.minutes:
        return
    db.execute(
        """INSERT OR IGNORE INTO learner_memory_deadlines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            owner,
            new_key("limit"),
            source.lesson,
            source.node,
            source.fingerprint,
            key,
            item.kind,
            item.topic,
            item.quote.strip(),
            zone,
            source.occurred,
            until,
            item.minutes,
        ),
    )


def candidates(owner):
    with connection() as db:
        if (
            not schema.present(db, "learner_memory_deadlines")
            or not settings(db, owner)["collect"]
        ):
            return []
        rows = db.execute(
            """SELECT d.* FROM learner_memory_deadlines d WHERE owner_user_id=?
        AND expires>? AND NOT EXISTS (SELECT 1 FROM learner_memory_lessons l
        WHERE l.owner_user_id=d.owner_user_id AND l.lesson_id=d.lesson_id AND l.paused=1)
        ORDER BY occurred DESC,id LIMIT 40""",
            (owner, int(time.time())),
        ).fetchall()
    return [
        dict(
            id=r["id"],
            kind=r["kind"],
            content=r["content"],
            topic=r["topic"],
            zone=r["zone"],
            minutes=r["minutes"],
            last_day=datetime.fromtimestamp(r["expires"] - 1, ZoneInfo(r["zone"]))
            .date()
            .isoformat(),
        )
        for r in verified(owner, rows, 40)
    ]


def decide(owner, key, req):
    with connection() as db:
        if not schema.present(db, "learner_memory_deadlines"):
            raise missing()
        row = db.execute(
            "SELECT * FROM learner_memory_deadlines WHERE owner_user_id=? AND id=?",
            (owner, key),
        ).fetchone()
    if not row or not next(verified(owner, [row]), None):
        raise missing()
    content = req.content if req.content is not None else row["content"]
    if not safe_text(content):
        raise HTTPException(422, "Review the proposed study goal")
    expiry = row["expires"]
    if req.last_day is not None:
        if req.last_day == date.max:
            raise HTTPException(422, "Invalid end date")
        expiry = int(
            datetime.combine(
                req.last_day + timedelta(days=1),
                datetime.min.time(),
                ZoneInfo(row["zone"]),
            ).timestamp()
        )
    from .memory_sources import locked_sources

    expected = [(row["node_id"], row["fingerprint"])]
    with (
        locked_sources(owner, row["lesson_id"], expected) as valid,
        connection(True, owner=owner) as db,
    ):
        if not valid:
            raise missing()
        state = settings(db, owner, row["lesson_id"])
        if (
            not state["collect"]
            or state["paused"]
            or state["version"] != req.expected_version
        ):
            raise conflict("Review the current learning settings")
        if (
            min(row["expires"], expiry) <= time.time()
            or not db.execute(
                "DELETE FROM learner_memory_deadlines WHERE owner_user_id=? AND id=? AND source_key=?",
                (owner, key, row["source_key"]),
            ).rowcount
        ):
            raise conflict("This proposal expired or has already been reviewed")
        if req.action == "accept":
            if row["kind"] == "budget":
                # One effective budget per topic. Independent exam dates are untouched.
                from .memory_store import forget

                for prior in db.execute(
                    "SELECT * FROM learner_memory_notes WHERE owner_user_id=? AND kind='budget' AND topic=? COLLATE NOCASE",
                    (owner, row["topic"]),
                ).fetchall():
                    forget(db, owner, prior)
            db.execute(
                """INSERT INTO learner_memory_notes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_key("mem"),
                    owner,
                    row["lesson_id"],
                    row["node_id"],
                    row["fingerprint"],
                    row["source_key"],
                    row["kind"],
                    row["topic"],
                    "other",
                    content,
                    stamp(),
                    1,
                    expiry,
                ),
            )
        suppress(db, owner, row)
        bump(db, owner)
        return {"active": req.action == "accept", "expires_at": expiry}
