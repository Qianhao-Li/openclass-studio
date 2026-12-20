"""Reconcile private teaching signals against committed RIDOC messages, without calling a model."""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager, suppress, nullcontext

from openclass_core.learning_memory_models import LearningSignal
from openclass_core.services import workspace_state

from . import memory_schema as schema
from .store import connection, digest, encode, new_key, preferences
from .memory_store import ensure, settings
from .memory_sources import capture_facts, sources, safe_text

log = logging.getLogger(__name__)


def stage(owner, lesson, package, transaction, message):
    """Before CAS, persist only positions in the learner's own text, not a transcript."""
    from .memory import _turn, enabled

    turn = _turn(owner, lesson)
    if not turn or not turn.state["collect"] or not enabled():
        return
    sig = turn.signal
    if not sig or sig.skip or sig.private or not (sig.facts or sig.example_request):
        return
    facts = []
    for item in sig.facts:
        start = message.find(item.quote)
        if (
            start < 0
            or not safe_text(item.quote)
            or (item.topic and not safe_text(item.topic))
        ):
            continue
        facts.append([start, len(item.quote), item.model_dump(exclude={"quote"})])
    if not facts and not sig.example_request:
        return
    now = int(time.time())
    with connection(True, owner=owner) as db:
        ensure(db)
        if settings(db, owner, lesson) != turn.state:
            return
        content = dict(
            signature=digest(message),
            facts=facts,
            zone=turn.zone or preferences(db, owner)["timezone"],
            example=sig.example_request,
            topic=sig.focus if safe_text(sig.focus) else "",
        )
        event = digest([transaction, message])
        db.execute(
            """INSERT OR IGNORE INTO learner_memory_jobs VALUES(?,?,?,?,?,?,'prepared',0,?,'',?)""",
            (
                owner,
                package,
                lesson,
                event,
                schema.epoch(db, owner),
                encode(content),
                now + schema.POLL,
                now,
            ),
        )
        turn.job = (package, event)


def before_commit(owner, lesson, package, transaction, message):
    try:
        stage(owner, lesson, package, transaction, message)
    except Exception:
        log.warning("Private memory checkpoint unavailable")


def acknowledge(db, owner, lesson, job):
    if job:
        package, event = job
        db.execute(
            """UPDATE learner_memory_jobs SET state='done',payload='',lease=''
        WHERE owner_user_id=? AND package_id=? AND lesson_id=? AND event=?""",
            (owner, package, lesson, event),
        )


def claim(key, now, force):
    with connection(True, owner=key[0]) as db:
        row = db.execute(
            "SELECT * FROM learner_memory_jobs WHERE rowid=? AND owner_user_id=?",
            (key[1], key[0]),
        ).fetchone()
        if not row or row["state"] not in ("prepared", "retry", "running"):
            return None
        if row["due"] > now and (not force or row["state"] == "running"):
            return None
        ticket = new_key("lease")
        db.execute(
            "UPDATE learner_memory_jobs SET state='running',lease=?,due=? WHERE rowid=?",
            (ticket, now + schema.LEASE, key[1]),
        )
        return dict(row), ticket


def reconcile(key, now, force=False):
    from .memory import enabled

    pair = claim(key, now, force)
    if not pair:
        return
    row, ticket = pair
    owner, lesson = row["owner_user_id"], row["lesson_id"]
    body = json.loads(row["payload"])
    src = None
    try:
        store = workspace_state.get_ridoc_workspace_store()
        if store.package_id_for_lesson(owner, lesson) == row["package_id"]:
            src = next(
                (
                    s
                    for s in sources(owner, lesson)
                    if s.turn
                    and digest([s.turn, s.message]) == row["event"]
                    and digest(s.message) == body["signature"]
                ),
                None,
            )
    except Exception:
        log.info("Waiting for an available memory source")
    from .memory_sources import locked_sources

    guard = (
        locked_sources(owner, lesson, [(src.node, src.fingerprint)])
        if src
        else nullcontext(False)
    )
    with guard as valid_source, connection(True, owner=owner) as db:
        if not db.execute(
            "SELECT 1 FROM learner_memory_jobs WHERE rowid=? AND lease=? AND due>?",
            (key[1], ticket, int(time.time())),
        ).fetchone():
            return
        state = settings(db, owner, lesson)
        if (
            not enabled()
            or schema.epoch(db, owner) != row["epoch"]
            or not state["collect"]
            or state["paused"]
        ):
            db.execute("DELETE FROM learner_memory_jobs WHERE rowid=?", (key[1],))
        elif src and valid_source:
            sig = LearningSignal(
                facts=[
                    dict(meta, quote=src.message[start : start + n])
                    for start, n, meta in body["facts"]
                ],
                example_request=body["example"],
                focus=body["topic"],
            )
            capture_facts(db, owner, src, sig, zone=body["zone"])
            acknowledge(db, owner, lesson, (row["package_id"], row["event"]))
        else:
            tries = row["tries"]
            if tries < len(schema.BACKOFF):
                db.execute(
                    "UPDATE learner_memory_jobs SET state='retry',tries=tries+1,due=?,lease='' WHERE rowid=?",
                    (now + schema.BACKOFF[tries], key[1]),
                )
            else:
                # A missing, deleted or never-committed message cannot authorize any write.
                db.execute(
                    "UPDATE learner_memory_jobs SET state='cancelled',payload='',lease='' WHERE rowid=?",
                    (key[1],),
                )


def recover(*, force=False):
    from .memory import enabled

    if not enabled():
        return
    now = int(time.time())
    with connection() as db:
        if not schema.present(db):
            return
        keys = db.execute(
            """SELECT owner_user_id,rowid FROM learner_memory_jobs
          WHERE state IN ('prepared','retry','running') AND due<=? ORDER BY due LIMIT ?""",
            (2**62 if force else now, schema.BATCH),
        ).fetchall()
    for key in keys:
        try:
            reconcile(key, now, force)
        except Exception:
            log.warning("Private memory reconciliation deferred")


def sweep():
    with connection(True) as db:
        if not schema.present(db):
            return
        now = int(time.time())
        db.execute(
            "DELETE FROM learner_memory_jobs WHERE state IN ('done','cancelled') AND created<?",
            (now - 86400,),
        )
        db.execute("DELETE FROM learner_memory_revisions WHERE valid_until<=?", (now,))
        db.execute(
            "DELETE FROM learner_memory_signals WHERE occurred<?",
            (now - schema.SIGNAL_DAYS * 86400,),
        )
        db.execute("DELETE FROM learner_memory_dismissals WHERE until<=?", (now,))
        if schema.present(db, "learner_memory_deadlines"):
            db.execute("DELETE FROM learner_memory_deadlines WHERE expires<=?", (now,))


async def worker():
    import anyio

    steps = 0
    while True:
        try:
            await anyio.to_thread.run_sync(recover)
            if steps % 450 == 0:
                await anyio.to_thread.run_sync(sweep)
        except Exception:
            log.warning("Private memory maintenance deferred")
        steps += 1
        await asyncio.sleep(schema.POLL)


@asynccontextmanager
async def maintenance():
    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
