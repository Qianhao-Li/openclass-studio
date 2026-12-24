"""Overlap a frozen board increment with the next independent lecture.

Workers have private copies of draft state. Only the lease holder writes the job,
and the normal, in-order review and RIDOC transaction still own publication.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from copy import copy, deepcopy
from threading import BoundedSemaphore, RLock

from openclass_core.services.ai_call_budget import current_ai_call_budget

from .budget import _limit
from .lesson_materials import current_units


# At most one additional provider call per job and two per service process.
_extra = BoundedSemaphore(2)


def can_overlap(job):
    d = job.data
    count = len(d["steps"])
    if (not count or not d.get("total") or count >= d["total"] or not d.get("board")
            or d["action"] != "add" or d.get("repair") or d.get("board_originals")
            or d.get("board_timeouts") or d.get("sizing_attempts") or d.get("single_board_timeout") is not None
            or d.get("plan", {}).get("revisions") or current_ai_call_budget() is not None
            or _limit("OPENCLASS_LESSON_CONCURRENCY", 2, 2) == 1):
        return False
    step = d["steps"][-1]
    if (step.get("kind") != "lecture" or not step.get("board_goal", "").strip()
            or step.get("replace") or step.get("after") is not None):
        return False
    units = current_units(job)
    if not all(units.get(str(i), {}).get("independent") for i in (count - 1, count)):
        return False
    missing = [i for i, s in enumerate(d["steps"]) if s.get("board_goal", "").strip() and str(i) not in d["boards"]]
    return missing == [count - 1]


def synchronized(callback):
    if callback is None:
        return None
    lock = RLock()

    def emit(event):
        with lock:
            return callback(event)
    return emit


def _private(job):
    part = copy(job)
    part.data = deepcopy(job.data)
    part.turn = copy(job.turn)
    part.turn.job = part
    part.turn.work_keys = set()
    # A worker never holds a writer lease or publishes individual chat turns.
    part.save = lambda stage: job.check()
    part.check = job.check
    return part


def overlap(job, board, dialogue):
    """Save either successful side even if the other provider fails."""
    if not can_overlap(job) or not _extra.acquire(blocking=False):
        return False
    try:
        job.check()
        job.save("board")
        draft = job.data
        index = str(len(draft["steps"]) - 1)
        failure = None
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="lesson-draft") as pool:
            futures = {}
            for name, fn in (("board", board), ("dialogue", dialogue)):
                part = _private(job)
                futures[pool.submit(copy_context().run, fn, part)] = (name, part)
            for future in as_completed(futures):
                name, part = futures[future]
                job.turn.work_keys.update(part.turn.work_keys)
                try:
                    future.result()
                except Exception as error:
                    failure = failure or error
                    if name == "board" and "single_board_timeout" in part.data:
                        draft["single_board_timeout"] = part.data["single_board_timeout"]
                        job.save("board")
                    continue
                job.check()
                if name == "dialogue":
                    for key in ("steps", "batches", "sizing_attempts", "size", "dialogue_timeouts"):
                        if key in part.data:
                            draft[key] = part.data[key]
                else:
                    for key in ("boards", "stage_figures", "pending_figures"):
                        if index in part.data.get(key, {}):
                            draft.setdefault(key, {})[index] = part.data[key][index]
                job.save("board" if name == "dialogue" else "dialogue")
        if failure:
            raise failure
        return True
    finally:
        _extra.release()
