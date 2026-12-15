"""Reuse local ONNX weights; a failed or busy optional vector path preserves text matches."""

from __future__ import annotations

import atexit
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


def _call(payload, timeout=40):
    _worker.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
    _worker.stdin.flush()
    with selectors.DefaultSelector() as readable:
        readable.register(_worker.stdout, selectors.EVENT_READ)
        if not readable.select(timeout):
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


def dense_ranks(query, passages, *, owner, timeout=40):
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
        ranking = _call({"query": query, "passages": passages, "scope": _scope(owner)}, timeout)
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
