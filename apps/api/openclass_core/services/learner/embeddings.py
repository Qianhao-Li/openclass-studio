"""Reuse local ONNX weights; a failed or busy optional vector path preserves text matches."""

from __future__ import annotations

import atexit
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import hashlib
import json
import logging
import os
import selectors
import subprocess
import threading
from pathlib import Path

log = logging.getLogger(__name__)
_runner = Path(__file__).resolve().parents[5] / "integrations/learner-retrieval/rank.mjs"
_guard = threading.Lock()
_worker = None
_model = None


def _directory():
    default = Path(
        os.getenv("OPENCLASS_ANYTHINGLLM_STORAGE_DIR", "~/.local/share/openclass/anythingllm")
    ).expanduser()
    value = os.getenv("OPENCLASS_LEARNER_EMBEDDING_DIR")
    path = Path(value).expanduser() if value else default / "models/MintplexLabs/multilingual-e5-small"
    return path if path.is_absolute() and (path / "onnx/model_quantized.onnx").is_file() else None


def _stop():
    global _worker
    if _worker is not None:
        _worker.kill()
        _worker.wait()
        _worker.stdin.close()
        _worker.stdout.close()
        _worker = None


atexit.register(_stop)


def _call(payload):
    _worker.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
    _worker.stdin.flush()
    with selectors.DefaultSelector() as readable:
        readable.register(_worker.stdout, selectors.EVENT_READ)
        if not readable.select(40):
            raise TimeoutError("Local embedding time budget reached")
    return json.loads(_worker.stdout.readline())


def forget_vectors(owner):
    with _guard:
        if _worker is None or _worker.poll() is not None:
            return
        try:
            _call({"forget": _scope(owner)})
        except (OSError, ValueError):
            _stop()


def _scope(owner):
    return hashlib.sha256(owner.encode()).hexdigest()


def dense_ranks(query, passages, *, owner):
    global _worker, _model
    path = _directory()
    if not path or not passages or not _guard.acquire(timeout=0.75):
        return [], False
    try:
        if _worker is None or _worker.poll() is not None or _model != path:
            _stop()
            _worker = subprocess.Popen(
                ["node", str(_runner), str(path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={
                    k: os.environ[k]
                    for k in ("PATH", "HOME", "TMPDIR", "SystemRoot")
                    if k in os.environ
                },
            )
            _model = path
        ranking = _call({"query": query, "passages": passages, "scope": _scope(owner)})
        if not isinstance(ranking, list) or any(
            type(i) is not int or not 0 <= i < len(passages) for i in ranking
        ):
            raise ValueError("Invalid embedding worker response")
        return ranking, True
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        _stop()
        log.warning("Local learner embedding unavailable (%s)", type(error).__name__)
        return [], False
    finally:
        _guard.release()


# Loading the optional model can outlast a chat turn's retrieval allowance. Keep
# that worker warm, never queue a backlog, and never reuse another query's response.
_chat_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="course-lookup")
_chat_slot = threading.BoundedSemaphore(1)


def bounded_dense_ranks(query, passages, *, owner, wait_seconds=1.5):
    if not _directory() or not _chat_slot.acquire(blocking=False):
        return [], False
    try:
        job = _chat_worker.submit(dense_ranks, query, passages, owner=owner)
    except RuntimeError:
        _chat_slot.release()
        return [], False
    slot = _chat_slot
    job.add_done_callback(lambda _: slot.release())
    try:
        return job.result(timeout=wait_seconds)
    except FutureTimeout:
        return [], False
