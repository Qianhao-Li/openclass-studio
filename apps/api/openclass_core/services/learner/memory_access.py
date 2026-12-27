"""Pin the actual teaching destination and bound optional source reads."""

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextvars import copy_context, ContextVar
from threading import BoundedSemaphore
from time import monotonic
from contextlib import contextmanager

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
    # Optional reads must leave room for the final permission and evidence-version check.
    timeout = max(0.0, remaining() - min(0.05, schema.READ_SECONDS * 0.25))
    if not timeout or not _CAPACITY.acquire(False):
        return default
    with budget(timeout):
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


@contextmanager
def budget(seconds=None):
    duration = remaining() if seconds is None else min(remaining(), seconds)
    if duration <= 0:
        raise TimeoutError("Teaching memory read deadline")
    token = _DEADLINE.set(monotonic() + duration)
    try:
        yield
    finally:
        _DEADLINE.reset(token)


def project(fn, *args):
    with budget():
        return fn(*args)


def identity(selection, owner=None):
    if selection is None or not getattr(selection, "provider", None):
        return ""
    access = getattr(selection, "access_method", None) or (
        "chatgpt_subscription"
        if selection.provider == "openai_codex"
        else "platform_credits"
    )
    generation = getattr(selection, "generation", None)
    connection_id = getattr(selection, "connection_id", None)
    if owner and connection_id:
        from ..codex_connections import resolve_codex_lease

        lease = resolve_codex_lease(owner, connection_id)
        if not lease:
            raise RuntimeError("Model connection is unavailable.")
        lease.check()
        generation = lease.generation
    elif owner and access == "personal_api":
        from ..pi_agent_runtime import read_pi_personal_api_key

        credential = read_pi_personal_api_key(
            owner_user_id=owner, provider=selection.provider
        )
        if not credential:
            raise RuntimeError("Model connection is unavailable.")
        generation = digest([owner, credential])
    return digest(
        [
            selection.provider,
            selection.model,
            access,
            connection_id,
            *([generation] if generation is not None else []),
        ]
    )


def pin(turn, selection):
    from .memory_store import ensure, settings

    target = identity(selection, turn.owner)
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
    from .memory import _current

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
    validate(turn, adapter)
    return turn


def validate(turn, adapter):
    from .memory import enabled

    if (
        not enabled()
        or identity(adapter, turn.owner) != turn.destination
        or getattr(adapter, "owner_user_id", None) != turn.owner
    ):
        raise RuntimeError(
            "The destination of the private lesson changed. Retry the question."
        )
    from .evidence_versions import current

    with budget(), connection() as db:
        if not current(db, turn) or not preferences(db, turn.owner)["personalize"]:
            raise RuntimeError("Learning permissions changed. Retry the question.")


_ACTIVE_SEND = ContextVar("learning_memory_send", default=None)


def guarded_call(method):
    """Keep a typed permission check alive until the last transport attempt."""
    from functools import wraps

    @wraps(method)
    def checked(self, *args, **kwargs):
        turn = check_destination(self, kwargs)
        if turn is None:
            return method(self, *args, **kwargs)
        token = _ACTIVE_SEND.set((turn, self))
        try:
            return method(self, *args, **kwargs)
        finally:
            _ACTIVE_SEND.reset(token)

    return checked


def verify_attempt():
    active = _ACTIVE_SEND.get()
    if active:
        validate(*active)
    return bool(active)
