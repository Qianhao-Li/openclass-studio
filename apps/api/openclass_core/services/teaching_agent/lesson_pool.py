"""Admission for independent lesson workers. Existing model, wallet and job guards still apply."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import copy_context
import logging
import json
from threading import Condition, Event
from time import monotonic

from .budget import _limit
from .checkpoints import digest

_changed = Condition()
_active = Counter()


def limits():
    # Leave capacity for interactive work. The provider may enforce a tighter limit.
    shared = _limit("OPENCLASS_LESSON_WORKERS", 8, 32)
    account = _limit("OPENCLASS_LESSON_WORKERS_PER_ACCOUNT", 8, shared)
    account = min(account, shared)
    return min(_limit("OPENCLASS_LESSON_CONCURRENCY", 8, 16), account), account, shared


def capacity(job):
    """A user preference can lower service limits, never grant parallelism or editing."""
    requested = getattr(getattr(job.turn, "request", None), "lesson_concurrency", None)
    maximum = limits()[0]
    return min(maximum, requested) if requested is not None else maximum


def _release(owner):
    with _changed:
        _active[owner] -= 1
        if not _active[owner]:
            del _active[owner]
        _changed.notify_all()


@contextmanager
def _drain(stopping):
    try:
        yield
    finally:
        # Tell in-flight adapters before the executor waits for their processes.
        stopping.set()


def run(job, ready, work, accept, stopping=None):
    """Only the invoking thread schedules, checkpoints and merges. Never queue unbounded futures."""
    context = job.turn.context
    owner = getattr(context, "actor_user_id", None) or context.owner_user_id
    _, account, shared = limits()
    cap = capacity(job)
    if stopping is None:
        stopping = Event()
    pending = {}
    first_error = None
    started = monotonic()
    launched = peak = completed = 0
    try:
        with ThreadPoolExecutor(max_workers=cap, thread_name_prefix="lesson-unit") as executor, _drain(stopping):
            while True:
                job.check()
                while len(pending) < cap:
                    job.check()
                    with _changed:
                        if _active[owner] >= account or sum(_active.values()) >= shared:
                            if pending:
                                break
                            _changed.wait(timeout=0.25)
                            continue
                        _active[owner] += 1
                    try:
                        key = ready()
                        if key is None:
                            _release(owner)
                            break
                        future = executor.submit(copy_context().run, work, key)
                    except BaseException:
                        _release(owner)
                        raise
                    pending[future] = key
                    launched += 1
                    peak = max(peak, len(pending))
                if not pending:
                    break
                finished, _ = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                for future in finished:
                    key = pending.pop(future)
                    _release(owner)
                    job.check()
                    try:
                        result = future.result()
                    except Exception as exc:
                        # Preserve successful peers. Never blindly replay a failed or billed call.
                        if first_error is None:
                            first_error = exc
                    else:
                        accept(key, result)
                        completed += 1
            if first_error is not None:
                raise first_error
    finally:
        for future in pending:
            _release(owner)
        logging.getLogger("uvicorn.error").info("%s", json.dumps({
            "event": "openclass_lesson_pool", "group": digest(getattr(job, "id", ""))[:12],
            "launched": launched, "peak": peak, "completed": completed,
            "elapsed_ms": round((monotonic() - started) * 1000, 1),
        }))
