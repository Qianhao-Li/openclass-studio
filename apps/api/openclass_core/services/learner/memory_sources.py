"""Derive facts only from committed learner text. A source edit invalidates its projection."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import re
import time

from openclass_core.services import workspace_state
from openclass_core.services.course_memory import attribution
from openclass_core.services.ridoc_learning_sequence import branch_sequence
from openclass_core.services.ridoc_v3 import RidocMessageNode

from .materials import _legacy_pairs, owned_lesson
from .memory_store import forget
from .skill_match import normalized
from .store import digest, new_key, stamp


@dataclass(frozen=True)
class Source:
    lesson: str
    node: str
    message: str
    occurred: str
    turn: str
    slot: str = ""
    previous: str = ""

    @property
    def fingerprint(self):
        return digest([self.lesson, self.node, self.message])


def sources(owner, lesson, *, limit=None):
    store = workspace_state.get_ridoc_workspace_store()
    if store.package_id_for_lesson(owner, lesson):
        archive = store.load_archive(owner, lesson_id=lesson)
        ids = branch_sequence(archive, lesson)
        from .memory_scope import inherited, branch_slot

        received = inherited(store, owner, archive, lesson)
        slot = branch_slot(archive, lesson)
        for idx in range(
            len(ids) - 1, max(-1, len(ids) - limit - 1) if limit else -1, -1
        ):
            key = ids[idx]
            node = archive.nodes[f"{lesson}/{key}"]
            if (
                isinstance(node, RidocMessageNode)
                and key not in received
                and node.assistant_source != "manual"
                and attribution(node, owner) == "self"
                and node.assistant_message.strip()
            ):
                yield Source(
                    lesson,
                    key,
                    node.user_message,
                    node.created_at,
                    node.transaction_id,
                    slot,
                    ids[idx - 1] if idx else "",
                )
    else:
        from openclass_core.services.ridoc_workspace_store import course_store_mode

        if course_store_mode() == "ridoc_required":
            return
        # Only a newly completed local turn can create a legacy note. No inferred authors on import.
        for key, msg, _, at in _legacy_pairs(owned_lesson(owner, lesson)):
            yield Source(lesson, key, msg, at, "")


@contextmanager
def locked_sources(owner, lesson, expected):
    """Hold the native history lock through the private write, never across model work."""
    from ..ridoc_lock import ridoc_file_lock

    if not expected:
        yield False
        return
    store = workspace_state.get_ridoc_workspace_store()
    with store._lock:
        package = store.package_id_for_lesson(owner, lesson)
        if not package:
            yield False
            return
        with ridoc_file_lock(store.package_path(owner, package)):
            remaining = set(expected)
            for source in sources(owner, lesson):
                remaining.discard((source.node, source.fingerprint))
                if not remaining:
                    break
            yield not remaining


def confirmed(owner, lesson, request, response):
    if not request.turn_id or not response.chatbot_message.strip():
        return None
    for source in sources(owner, lesson, limit=8):
        if source.turn == request.turn_id or (
            not source.turn and not response.ridoc_revision
        ):
            if source.message.strip() == request.message.strip():
                return source
            return None
    return None


def verified(owner, rows, max_lessons=8):
    # Re-open by owner and the currently visible path. Do not rely on cached node ids alone.
    seen = {}
    from .memory_access import remaining, read_deadline

    for row in rows:
        if read_deadline() and not remaining():
            break
        lesson = row["lesson_id"]
        if not lesson:
            yield row
            continue
        if lesson not in seen:
            if len(seen) >= max_lessons:
                continue
            try:
                seen[lesson] = {s.node: s.fingerprint for s in sources(owner, lesson)}
            except Exception:
                # Unavailable course, concurrent edit or revoked access: withhold the note.
                seen[lesson] = {}
        if seen[lesson].get(row["node_id"]) == row["fingerprint"]:
            yield row


def safe_text(text):
    # Do not infer personal identifiers, contact details, credentials or tool directives.
    # A validated, standalone ISO study date contains eight digits but is not a phone number.
    from datetime import date

    def mask_date(match):
        try:
            date.fromisoformat(match[0])
        except ValueError:
            return match[0]
        return "DATE"

    checked = re.sub(r"(?<![\d-])\d{4}-\d{2}-\d{2}(?![\d-])", mask_date, text or "")
    return bool(
        text
        and len(text) <= 180
        and not re.search(
            r"[<>\x00-\x1f@]|(?:https?|file)://|\d(?:[ +().-]*\d){6}|[a-zA-Z0-9_/-]{32,}",
            checked,
        )
    )


def capture_facts(conn, owner, source, signal, *, historical=False, zone=None):
    if not signal or getattr(signal, "private", False):
        return 0
    from .memory_store import ensure, suppress
    from .memory_lifecycle import expiry, observe, backup
    from .store import preferences

    ensure(conn)
    observe(conn, owner, source, signal)
    event_zone = zone
    zone = zone or preferences(conn, owner)["timezone"]
    saved = 0
    for item in signal.facts:
        quote = item.quote.strip()
        topic = item.topic.strip()
        if (
            not safe_text(quote)
            or quote not in source.message
            or (topic and not safe_text(topic))
            or (item.kind == "difficulty" and not topic)
        ):
            continue
        # One deletion must also block a differently worded extraction from the same event.
        key = digest([source.lesson, source.node, item.kind, normalized(quote)])
        suppressed_source = digest([source.lesson, source.node, item.kind])
        if conn.execute(
            """SELECT 1 FROM learner_forgotten WHERE owner_user_id=? AND kind='memory'
            AND request_id IN (?,?)""",
            (owner, key, suppressed_source),
        ).fetchone():
            continue
        old = conn.execute(
            """SELECT * FROM learner_memory_notes WHERE owner_user_id=? AND kind=?
            AND topic=? COLLATE NOCASE AND facet=? ORDER BY recorded_at DESC LIMIT 12""",
            (owner, item.kind, topic, item.facet),
        ).fetchall()
        if any(
            row["source_key"] == key
            or (
                normalized(row["content"]) == normalized(quote)
                and (row["expires_at"] is None or row["expires_at"] > time.time())
            )
            for row in old
        ):
            continue
        until = expiry(item, source.occurred, zone)
        if until is not None and until <= time.time():
            continue
        if item.kind in ("goal", "budget") and item.timing != "unspecified":
            from .deadlines import propose

            if not historical or event_zone:
                propose(conn, owner, source, item, key, zone, until)
            continue
        key_id, version = new_key("mem"), 1
        # Keep identity across replacements. Pinned, hand-entered settings win.
        if (
            item.kind in ("preference", "budget")
            and (item.facet != "other" or item.kind == "budget")
            and old
        ):
            if (
                historical
                or old[0]["recorded_at"] >= source.occurred
                or any(not n["node_id"] for n in old)
            ):
                continue
            key_id, version = old[0]["id"], old[0]["version"] + 1
            backup(conn, owner, old[0])
            suppress(conn, owner, old[0])
            conn.execute(
                "DELETE FROM learner_memory_notes WHERE owner_user_id=? AND id=?",
                (owner, key_id),
            )
            for row in old[1:]:
                forget(conn, owner, row)
        cur = conn.execute(
            """INSERT OR IGNORE INTO learner_memory_notes
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                key_id,
                owner,
                source.lesson,
                source.node,
                source.fingerprint,
                key,
                item.kind,
                topic,
                item.facet,
                quote,
                source.occurred or stamp(),
                version,
                until,
            ),
        )
        saved += cur.rowcount
    return saved
