"""Measure the board projection with an offline Chromium process."""

from __future__ import annotations

import atexit
from functools import lru_cache
import json
import os
from queue import Empty, Queue
import shutil
import subprocess
import tempfile
import threading

from openclass_core.models import BoardDocument
from openclass_core.services.config import ROOT_DIR
from openclass_core.services.html_document_export import _safe_document_body
from openclass_core.services.rich_document import tiptap_doc_to_html


class BoardBrowserUnavailable(ValueError):
    pass


_script = ROOT_DIR / "scripts/check-board-layout.mjs"
_stylesheet = ROOT_DIR / "packages/studio-ui/src/app/globals.css"
_page_layout = ROOT_DIR / "packages/studio-ui/src/components/course-studio/page-layout.json"
_lock = threading.Lock()
_worker: subprocess.Popen[bytes] | None = None
_worker_owner: int | None = None
_replies: Queue[bytes] | None = None


def _close_worker() -> None:
    global _worker, _worker_owner, _replies
    worker, owner = _worker, _worker_owner
    _worker = None
    _worker_owner = None
    _replies = None
    if worker is not None and owner == os.getpid():
        if worker.stdin:
            worker.stdin.close()
        try:
            worker.wait(timeout=1)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=1)
        if worker.stdout:
            worker.stdout.close()


atexit.register(_close_worker)


def _start_worker() -> subprocess.Popen[bytes]:
    node = shutil.which("node")
    if node is None:
        raise BoardBrowserUnavailable("The board browser is unavailable.")
    # The browser process needs its executable, fonts and profile directory.
    # It does not inherit model credentials or request-scoped source access.
    environment = {
        key: value for key, value in os.environ.items()
        if key.upper() in {"PATH", "HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP",
                   "SYSTEMROOT", "LANG", "LC_ALL", "PLAYWRIGHT_BROWSERS_PATH", "OPENCLASS_TEST_CHROME_CHANNEL",
                   "XDG_CACHE_HOME", "LD_LIBRARY_PATH"}
    }
    environment["TMPDIR"] = tempfile.gettempdir()
    return subprocess.Popen(
        [node, os.fspath(_script), os.fspath(_stylesheet), os.fspath(_page_layout)],
        cwd=ROOT_DIR, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def _read_replies(worker: subprocess.Popen[bytes], replies: Queue[bytes]) -> None:
    assert worker.stdout is not None
    try:
        for line in worker.stdout:
            replies.put(line)
    finally:
        replies.put(b"")


@lru_cache(maxsize=16)
def _inspect_projection(markup: str, settings: str) -> dict:
    global _worker, _worker_owner, _replies
    message = json.dumps({"html": markup, "settings": json.loads(settings)}, ensure_ascii=False)
    with _lock:
        try:
            if _worker is None or _worker_owner != os.getpid() or _worker.poll() is not None:
                _close_worker()
                _worker = _start_worker()
                _worker_owner = os.getpid()
                _replies = Queue()
                threading.Thread(target=_read_replies, args=(_worker, _replies), daemon=True).start()
            assert _worker.stdin is not None and _worker.stdout is not None
            data = (message + "\n").encode()
            while data:
                data = data[os.write(_worker.stdin.fileno(), data):]
            assert _replies is not None
            # The complete cumulative board is checked, including every math
            # center. Give long documents a bounded budget proportional to work.
            nodes = markup.count("data-latex=") + markup.count("data-checked-block=")
            reply = _replies.get(timeout=min(120, 14 + nodes // 18))
            if not reply:
                raise OSError("The board browser disconnected")
            report = json.loads(reply)
            if report.get("unavailable"):
                raise OSError("The board browser could not render the document")
            return report
        except (Empty, OSError, ValueError, subprocess.SubprocessError) as exc:
            _close_worker()
            raise BoardBrowserUnavailable("The board browser could not finish checking the draft.") from exc


def inspect_board(document: BoardDocument, *, responsive: bool = False) -> dict:
    blocks = document.content_json.get("content") or []
    html = "".join(
        f'<div data-checked-block="{index}">'
        + _safe_document_body(tiptap_doc_to_html({"type": "doc", "content": [block]}))
        + "</div>"
        for index, block in enumerate(blocks)
    )
    # Use the structured document directly. The HTML export intentionally
    # repairs older files during rendering and would hide an incomplete conversion.
    settings = document.page_settings.model_dump(mode="json")
    from .formatting.layout import sections
    counts = [count for count,_ in sections(document)]
    if 2 in counts:
        settings["columns"] = 2
        settings["single_blocks"] = [i for i,c in enumerate(counts) if c==1]
    if responsive:
        settings["responsive_review"] = True
    return _inspect_projection(html, json.dumps(settings))
