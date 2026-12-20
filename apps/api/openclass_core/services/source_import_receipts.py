"""Crash-safe import admission. The existing source and job stores own actual results."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import copy_context
from pathlib import Path

from fastapi import HTTPException

from openclass_core.services.account_source_library import source_library_path

# A single API writer owns the source library. An interrupted external operation
# must be reconciled, never automatically replayed after a restart.
_PROCESS = uuid.uuid4().hex
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="source-link")
_MAX_ACCOUNT = 4
_MAX_TOTAL = 8
POLL_MS = 800


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class ImportReceipts:
    """Store opaque scope/input digests and result IDs only, outside course data."""

    def __init__(self, owner: str, package_id: str, *, session: str = "", path: Path | None = None):
        self.account = digest(owner)
        self.scope = digest([owner, package_id, session])
        library = path or source_library_path()
        self.path = library.with_name(library.name + ".source-imports.sqlite3")
        self.process = f"{os.getpid()}:{_PROCESS}"

    @contextmanager
    def _db(self, *, write=False):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("""CREATE TABLE IF NOT EXISTS imports(
                    scope TEXT, request_id TEXT, account TEXT, fingerprint TEXT,
                    kind TEXT, phase TEXT, attempt INTEGER, worker TEXT, updated REAL,
                    result TEXT, PRIMARY KEY(scope,request_id))""")
                db.execute("CREATE INDEX IF NOT EXISTS imports_active ON imports(phase,worker,account)")
                db.execute("CREATE INDEX IF NOT EXISTS imports_recent ON imports(scope,updated DESC)")
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _lookup(self, db, request_id):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", request_id):
            raise HTTPException(400, "Invalid import request ID.")
        return db.execute("SELECT * FROM imports WHERE scope=? AND request_id=?",
                          (self.scope, request_id)).fetchone()

    def _view(self, row):
        state = row["phase"]
        if row["worker"] != self.process:
            if state == "queued":
                state = "failed"
            elif state == "running":
                state = "needs_check"
        return {"import_request_id": row["request_id"], "kind": row["kind"],
                "state": state, "attempt": row["attempt"], "poll_after_ms": POLL_MS,
                **json.loads(row["result"])}

    def get(self, request_id):
        with self._db() as db:
            row = self._lookup(db, request_id)
            return self._view(row) if row else {"import_request_id": request_id, "state": "missing"}

    def pending(self, before: float = 1e15, before_id: str = ""):
        # A timestamp alone loses rows when several transitions share a clock tick.
        with self._db() as db:
            rows = db.execute("""SELECT * FROM imports WHERE scope=?
                AND (updated,request_id)<(?,?)
                AND phase IN ('running','needs_check','queued')
                ORDER BY updated DESC,request_id DESC LIMIT 51""",
                (self.scope, before, before_id)).fetchall()
        result = {"items": [self._view(r) for r in rows[:50]],
                  "next_before": rows[49]["updated"] if len(rows) > 50 else None}
        if len(rows) > 50:
            result["next_before_id"] = rows[49]["request_id"]
        return result

    def reserve(self, request_id, kind, inputs, *, retry_attempt=0):
        fingerprint = digest([kind, inputs])
        with self._db(write=True) as db:
            row = self._lookup(db, request_id)
            if row:
                if row["fingerprint"] != fingerprint:
                    raise HTTPException(409, "Import ID is already bound to different inputs.")
                current = self._view(row)
                if current["state"] != "failed" or retry_attempt != row["attempt"]:
                    return current, False
            total, own = db.execute("""SELECT count(*),sum(account=?) FROM imports
                WHERE phase IN ('queued','running') AND worker=?""", (self.account, self.process)).fetchone()
            if total >= _MAX_TOTAL or (own or 0) >= _MAX_ACCOUNT:
                raise HTTPException(429, "Too many active imports. Try again shortly.", headers={"Retry-After":"2"})
            db.execute("""INSERT OR REPLACE INTO imports VALUES (?,?,?,?,?,?,?,?,?,?)""",
                       (self.scope, request_id, self.account, fingerprint, kind, "queued",
                        row["attempt"] + 1 if row else 1, self.process, time.time(), "{}"))
            return self._view(self._lookup(db, request_id)), True

    def transition(self, ticket, previous, state, **result):
        with self._db(write=True) as db:
            changed = db.execute("""UPDATE imports SET phase=?,updated=?,result=?
                WHERE scope=? AND request_id=? AND phase=? AND attempt=? AND worker=?""",
                (state, time.time(), json.dumps(result), self.scope, ticket["import_request_id"],
                 previous, ticket["attempt"], self.process)).rowcount
            return changed == 1

    def cancel(self, request_id, attempt):
        with self._db(write=True) as db:
            row = self._lookup(db, request_id)
            if not row or attempt != row["attempt"]:
                raise HTTPException(409, "The import has changed. Check its status.")
            if self._view(row)["state"] not in {"queued", "failed", "cancelled"}:
                raise HTTPException(409, "The import has already started. Check its result.")
            db.execute("UPDATE imports SET phase='cancelled',result='{}' WHERE scope=? AND request_id=?",
                       (self.scope, request_id))
        return self.get(request_id)

    def run(self, ticket, operation):
        """Claim once. If a write might have succeeded, preserve the uncertain result."""
        if not self.transition(ticket, "queued", "running"):
            raise HTTPException(409, "The import was cancelled or replaced.")
        try:
            result = operation()
        except Exception as error:
            code = getattr(error, "status_code", None)
            from openclass_core.services.google_sources.config import GoogleSourceError
            if code is None and isinstance(error, GoogleSourceError):
                code = 400
            safe = code in {400, 401, 403, 404, 409, 413, 422, 429}
            self.transition(ticket, "running", "failed" if safe else "needs_check",
                            error_status=code or 500)
            raise
        if not self.transition(ticket, "running", "linked", **result):
            raise HTTPException(409, "The import result needs reconciliation.")
        return result

    def dispatch(self, ticket, operation):
        def execute():
            try:
                self.run(ticket, operation)
            except Exception as error:
                # Only the exception category is logged. Upstream errors can contain private URLs.
                import logging
                logging.getLogger(__name__).warning("Source import stopped (%s)", type(error).__name__)
        _POOL.submit(copy_context().run, execute)
