"""Reversible preferences, local-calendar constraints and unconfirmed example requests."""

import json
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal
from fastapi import HTTPException

from . import memory_schema as schema
from .store import connection, conflict, digest, encode, missing, new_key, stamp


def expiry(item, occurred, zone):
    timing = getattr(item, "timing", "unspecified")
    if timing in ("turn_only", "uncertain"):
        return 0
    if item.kind == "budget" and (not item.minutes or timing == "unspecified"):
        return 0
    at = datetime.fromisoformat(occurred)
    if timing == "unspecified":
        ttl = {"goal": 90, "difficulty": 60, "background": 180}.get(item.kind)
        return int(at.timestamp() + ttl * 86400) if ttl else None
    try:
        tz = ZoneInfo(zone)
        day = at.astimezone(tz).date()
        monday = day - timedelta(days=day.weekday())
        if timing == "this_week":
            end = monday + timedelta(days=7)
        elif timing == "next_weekday" and item.weekday:
            end = monday + timedelta(days=7 + item.weekday)
        elif timing == "date" and item.until_date in item.quote:
            end = date.fromisoformat(item.until_date) + timedelta(days=1)
        else:
            return 0
        return int(datetime.combine(end, datetime.min.time(), tz).timestamp())
    except (TypeError, ValueError, ZoneInfoNotFoundError, OverflowError):
        return 0


def backup(db, owner, row):
    """An edit preserves one previous value. Erasure never enters this path."""
    db.execute(
        """INSERT OR REPLACE INTO learner_memory_revisions VALUES(?,?,?,?,?)""",
        (
            owner,
            row["id"],
            row["version"] + 1,
            encode(dict(row)),
            int(time.time()) + schema.UNDO_DAYS * 86400,
        ),
    )


def restore(owner, key, version):
    from .memory_sources import verified
    from .memory_store import note, ensure, bump

    with connection() as db:
        if not schema.present(db):
            raise missing()
        current = note(db, owner, key)
        if current["version"] != version:
            raise conflict("Memory changed")
        saved = db.execute(
            """SELECT prior FROM learner_memory_revisions WHERE owner_user_id=?
        AND note_id=? AND version=? AND valid_until>?""",
            (owner, key, version, time.time()),
        ).fetchone()
        if not saved:
            raise missing()
        old = json.loads(saved["prior"])
    if (old["expires_at"] and old["expires_at"] <= time.time()) or not next(
        verified(owner, [old]), None
    ):
        raise missing()
    with connection(True, owner=owner) as db:
        ensure(db)
        now = note(db, owner, key)
        if (
            now["version"] != version
            or not db.execute(
                """DELETE FROM learner_memory_revisions
          WHERE owner_user_id=? AND note_id=? AND version=? AND prior=? AND valid_until>?""",
                (owner, key, version, saved["prior"], time.time()),
            ).rowcount
        ):
            raise conflict("Memory changed")
        # Preserve the old source identity for verification, suppress the replacement on replay.
        from .memory_store import suppress

        suppress(db, owner, now)
        db.execute(
            """UPDATE learner_memory_notes SET lesson_id=?,node_id=?,fingerprint=?,source_key=?,
        kind=?,topic=?,facet=?,content=?,recorded_at=?,expires_at=?,version=version+1
        WHERE owner_user_id=? AND id=?""",
            (
                old["lesson_id"],
                old["node_id"],
                old["fingerprint"],
                old["source_key"],
                old["kind"],
                old["topic"],
                old["facet"],
                old["content"],
                stamp(),
                old["expires_at"],
                owner,
                key,
            ),
        )
        bump(db, owner)
        return {"id": key, "version": version + 1}


def observe(db, owner, source, signal):
    from .memory_sources import safe_text

    if not getattr(signal, "example_request", False) or not source.previous:
        return
    category = signal.focus if safe_text(signal.focus) else ""
    t = int(datetime.fromisoformat(source.occurred).timestamp())
    if t < time.time() - schema.SIGNAL_DAYS * 86400:
        return
    previous = db.execute(
        """SELECT question FROM learner_memory_signals WHERE
        owner_user_id=? AND lesson_id=? AND node=?""",
        (owner, source.lesson, source.previous),
    ).fetchone()
    question = previous[0] if previous else digest([source.lesson, source.previous])
    if db.execute(
        """SELECT 1 FROM learner_memory_dismissals WHERE owner_user_id=?
        AND topic=? AND until>?""",
        (owner, category, t),
    ).fetchone():
        return
    db.execute(
        """INSERT OR IGNORE INTO learner_memory_signals VALUES(?,?,?,?,?,?,?)""",
        (
            owner,
            category,
            source.lesson,
            source.node,
            source.fingerprint,
            question,
            t,
        ),
    )


def suggestions(owner):
    from .memory_sources import verified
    from .memory_store import settings

    with connection() as db:
        if not schema.present(db) or not settings(db, owner)["collect"]:
            return []
        rows = db.execute(
            """SELECT lesson_id,node AS node_id,topic,fingerprint,question FROM learner_memory_signals s
        WHERE owner_user_id=? AND occurred>=? AND NOT EXISTS(SELECT 1 FROM learner_memory_dismissals d
            WHERE d.owner_user_id=s.owner_user_id AND d.topic=s.topic AND d.until>?)
        AND NOT EXISTS(SELECT 1 FROM learner_memory_notes n WHERE n.owner_user_id=s.owner_user_id
            AND n.kind='preference' AND n.topic=s.topic AND n.facet='example' AND (n.expires_at IS NULL OR n.expires_at>?))
        ORDER BY occurred DESC LIMIT 80""",
            (owner, time.time() - schema.SIGNAL_DAYS * 86400, time.time(), time.time()),
        ).fetchall()
    groups = {}
    for r in verified(owner, rows, 30):
        groups.setdefault(r["topic"], set()).add(r["question"])
    return [
        dict(id=digest([owner, k, sorted(v)]), topic=k, count=len(v))
        for k, v in groups.items()
        if len(v) >= 2
    ][:4]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = Field(ge=0)
    action: Literal["accept", "dismiss"]
    content: str = Field(default="", max_length=180)
    topic: str = Field(default="", max_length=80)


def decide(owner, key, req):
    from .memory_store import settings, bump

    item = next((s for s in suggestions(owner) if s["id"] == key), None)
    if not item:
        raise missing()
    with connection(True, owner=owner) as db:
        state = settings(db, owner)
        if not state["collect"] or state["version"] != req.expected_version:
            raise conflict("Review the new suggestions first")
        if req.action == "accept":
            if not req.content:
                raise HTTPException(422, "A teaching preference is required")
            db.execute(
                "INSERT INTO learner_memory_notes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_key("mem"),
                    owner,
                    "",
                    "",
                    "",
                    digest(["confirmed", key]),
                    "preference",
                    req.topic,
                    "example",
                    req.content,
                    stamp(),
                    1,
                    None,
                ),
            )
        db.execute(
            "DELETE FROM learner_memory_signals WHERE owner_user_id=? AND topic=?",
            (owner, item["topic"]),
        )
        db.execute(
            "INSERT OR REPLACE INTO learner_memory_dismissals VALUES(?,?,?)",
            (owner, item["topic"], int(time.time()) + schema.DISMISS_DAYS * 86400),
        )
        bump(db, owner)
        return {"saved": req.action == "accept"}
