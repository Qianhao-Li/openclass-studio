from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import threading
from openclass_core.services.interactive_visuals.models import InteractiveVisualArtifact
from openclass_core.services.interactive_visuals.runtime import ROOT, sandbox_document

_SLOTS = threading.BoundedSemaphore(2)


class VisualRuntimeValidationError(ValueError):
    """Keep untrusted runtime text out of the application's error/audit logs."""
    def __init__(self, detail: str):
        super().__init__("Interactive visualization failed browser validation")
        self.detail = detail[:1600]


def verify_artifact(artifact: InteractiveVisualArtifact, *, is_cancelled=None, evidence_sink=None) -> InteractiveVisualArtifact:
    waiting = time.monotonic()
    while not _SLOTS.acquire(timeout=.25):
        if is_cancelled and is_cancelled(): raise ValueError("Interactive generation was cancelled")
        if time.monotonic() - waiting >= 30: raise RuntimeError("Interactive verifier is busy; retry later")
    try:
        return _verify_artifact(artifact, is_cancelled=is_cancelled, evidence_sink=evidence_sink)
    finally:
        _SLOTS.release()


def _verify_artifact(artifact: InteractiveVisualArtifact, *, is_cancelled=None, evidence_sink=None) -> InteractiveVisualArtifact:
    """Untrusted code is evaluated only in a disposable network-denied browser."""
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Interactive validation requires Node.js and Chromium")
    payload = json.dumps({"html": sandbox_document(artifact), "spec": artifact.spec.model_dump(mode="json"),
                          "coverage": [b.model_dump(mode="json") for b in artifact.source.coverage]})
    # Do not pass provider secrets into the verifier process.
    env = {key: value for key, value in os.environ.items()
           if key in {"PATH", "HOME", "TMPDIR", "SYSTEMROOT", "PLAYWRIGHT_BROWSERS_PATH"}}
    process = subprocess.Popen(
        [node, str(ROOT / "scripts/validate-interactive-visual.mjs")],
        cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True,
    )
    start = time.monotonic()
    try:
        try:
            output, error = process.communicate(payload, timeout=.25)
        except subprocess.TimeoutExpired:
            while True:
                if is_cancelled and is_cancelled():
                    raise ValueError("Interactive generation was cancelled")
                if time.monotonic() - start >= 30:
                    raise ValueError("Interactive validation exceeded 30 seconds")
                try:
                    output, error = process.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    pass
        try:
            result = json.loads(output)
        except ValueError:
            raise RuntimeError("Interactive verifier unavailable; install Chromium with npx playwright install chromium") from None
        if process.returncode or result.get("error"):
            raise VisualRuntimeValidationError(str(result.get("error") or "Interactive validation failed"))
        if evidence_sink is not None:
            evidence_sink.update(result.get("content_evidence", {}))
        return artifact.model_copy(update={"preview_png": result["preview_png"], "layout_notes": result.get("layout_notes", [])})
    finally:
        if process.poll() is None:
            import signal
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
