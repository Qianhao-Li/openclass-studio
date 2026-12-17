"""Pin the actual teaching destination and bound optional source reads."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextvars import copy_context, ContextVar
from threading import BoundedSemaphore
from time import monotonic

from . import memory_schema as schema
from .store import connection, digest, preferences

_DEADLINE = ContextVar("learner_read_deadline", default=0.0)
_READERS = ThreadPoolExecutor(max_workers=3, thread_name_prefix="memory-verify")
_CAPACITY = BoundedSemaphore(3)


def remaining():
    deadline = _DEADLINE.get()
    return max(0, deadline - monotonic()) if deadline else schema.READ_SECONDS


def read_deadline():
    return _DEADLINE.get()


def bounded(fn, *args, default=None):
    """Never queue work behind a stuck archive read. No worker writes."""
    timeout = remaining()
    if not timeout or not _CAPACITY.acquire(False):
        return default
    context = copy_context()
    try:
        work = _READERS.submit(context.run, fn, *args)
    except Exception:
        _CAPACITY.release()
        raise
    work.add_done_callback(lambda _: _CAPACITY.release())
    try:
        return work.result(timeout)
    except TimeoutError:
        work.cancel()
        return default


def project(fn, *args):
    token = _DEADLINE.set(monotonic() + schema.READ_SECONDS)
    try:
        return fn(*args)
    finally:
        _DEADLINE.reset(token)


def identity(selection):
    if selection is None or not getattr(selection, "provider", None):
        return ""
    access = getattr(selection, "access_method", None) or (
        "chatgpt_subscription"
        if selection.provider == "openai_codex"
        else "platform_credits"
    )
    return digest(
        [
            selection.provider,
            selection.model,
            access,
            getattr(selection, "connection_id", None),
        ]
    )


def pin(turn, selection):
    from .memory_store import ensure, settings

    target = identity(selection)
    turn.destination = target
    if not target:
        return

    def read(db):
        return db.execute(
            "SELECT destination FROM learner_memory_permissions WHERE owner_user_id=?",
            (turn.owner,),
        ).fetchone()

    with connection() as db:
        bound = read(db) if schema.present(db) else None
    if not bound or not bound[0]:
        with connection(True, owner=turn.owner) as db:
            ensure(db)
            if settings(db, turn.owner, turn.lesson) != turn.state:
                turn.denied = True
                return
            db.execute(
                """INSERT INTO learner_memory_permissions(owner_user_id,destination) VALUES(?,?)
                ON CONFLICT(owner_user_id) DO UPDATE SET destination=excluded.destination WHERE destination=''""",
                (turn.owner, target),
            )
            bound = read(db)
    turn.external = bound[0] != target
    turn.denied = turn.external and not turn.state.get("transfer")


def minimize(context):
    """Only transferable actions and aggregate progress. No raw goal, statement, or quoted answer."""
    if not context:
        return None
    clean = {}
    if context.get("practice"):
        clean["practice"] = [
            {k: p[k] for k in ("next", "state", "independent_days")}
            for p in context["practice"]
        ]
    if "prerequisites" in context:
        clean["prerequisites"] = [
            {"role": "prerequisite", "state": s["state"]}
            for s in context["prerequisites"]
        ]
    if "target_state" in context:
        clean["target_state"] = context["target_state"]
    return clean or None


def check_destination(adapter, kwargs):
    from .memory import _current, enabled
    from .memory_store import settings

    turn = _current.get()
    if not turn or not turn.destination:
        return
    payload = kwargs.get("user_prompt", "")
    if not isinstance(payload, str) or not any(
        f'"{key}"' in payload for key in ("teaching_context", "personal_review")
    ):
        return
    if not turn.projected and not turn.review:
        return
    if (
        not enabled()
        or identity(adapter) != turn.destination
        or getattr(adapter, "owner_user_id", None) != turn.owner
    ):
        raise RuntimeError(
            "The destination of the private lesson changed. Retry the question."
        )
    with connection() as db:
        if (
            settings(db, turn.owner, turn.lesson) != turn.state
            or not preferences(db, turn.owner)["personalize"]
        ):
            raise RuntimeError("Learning permissions changed. Retry the question.")
