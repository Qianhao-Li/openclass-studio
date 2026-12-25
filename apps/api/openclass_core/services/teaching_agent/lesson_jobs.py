"""Resumable planning and writing, outside RIDOC. Only a live worker holds the scope lock."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from pydantic import Field

from openclass_core.services.codex_app_server import CodexTurnCancelledError
from openclass_core.services.ridoc_v3 import RidocV3ConflictError

from .budget import _limit
from .checkpoints import digest
from .workspace import Input


class Control(Input):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    action: Literal["pause", "discard"]


def _location(store, owner, package, lesson):
    scope = digest(
        [
            type(store).__name__,
            owner,
            getattr(store, "actor_user_id", owner),
            getattr(store, "repository_id", ""),
            package,
            lesson,
        ]
    )
    return Path(store.database_path).with_suffix(".teaching-drafts.sqlite3"), scope


@contextmanager
def _database(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS lesson_arrangement (
                scope TEXT PRIMARY KEY, id TEXT NOT NULL, revision TEXT NOT NULL,
                status TEXT NOT NULL, expires REAL NOT NULL, body TEXT NOT NULL)""")
            yield db
    finally:
        db.close()


def _lock(path, scope):
    # An OS lock is released even after a crash. Never infer liveness from a timeout.
    directory = path.with_suffix(".lesson-workers")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    file = (directory / scope).open("a+b")
    try:
        if os.name == "nt":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return file
    except (BlockingIOError, PermissionError):
        file.close()
        return None


def _row(db, scope):
    return db.execute(
        "SELECT * FROM lesson_arrangement WHERE scope=? AND expires>?", (scope, time.time())
    ).fetchone()


def _progress(row, state, draft_step=None):
    body = json.loads(row["body"])
    steps = body.get("steps", [])
    boards = body.get("boards", {})
    if body.get("native") and body.get("stage") != "saving":
        parts = body.get("parts", {})
        steps = [parts[i] for i in sorted(parts, key=int)]
        boards = {str(i): part["markdown"] for i, part in enumerate(steps) if part.get("markdown")}
    cache = body.get("section_drafts")
    if cache:
        from .lesson_sections import join_boards

        # Numbers belong to the teaching plan, never to worker completion order.
        steps, boards = [], {}
        for i, count in enumerate(cache["counts"]):
            steps.append(cache["lectures"].get(str(i), {"prompt": "", "answer": ""}))
            chunks = [cache["parts"][f"{i}/{j}"]["text"] for j in range(count)
                      if f"{i}/{j}" in cache["parts"]]
            if chunks:
                boards[str(i)] = join_boards(chunks)
    # First and most recent exchanges have stable ordinals while further
    # batches arrive. Never project internal goals, diagnostics or programs.
    from openclass_core.services.diagram_policy import text_figure

    def excerpt(text):
        if not text or text_figure(text) or "board-ui-" in text:
            return ""
        if draft_step is not None or len(text) <= 1800:
            return text
        end = text.rfind("\n\n", 700, 1800)
        return text[:end if end > 0 else 1800].rstrip() + "…"

    indices = sorted({0, *range(max(0, len(steps) - 2), len(steps))}) if steps else []
    if boards:
        indices = sorted(set(indices) | {max(map(int, boards))})
    if cache:
        available = [i for i, step in enumerate(steps) if str(i) in boards or step["answer"]]
        indices = sorted(set(available[:1] + available[-2:]))
    if draft_step is not None:
        indices = [draft_step - 1] if 1 <= draft_step <= len(steps) else []
    drafts = []
    for index in indices:
        if not 0 <= index < len(steps):
            continue
        step = steps[index]
        answer, board = excerpt(step["answer"]), excerpt(boards.get(str(index)))
        if answer or board:
            drafts.append(dict(number=index + 1, prompt=excerpt(step["prompt"])[:150], answer=answer, board=board))
    return dict(
        id=row["id"],
        status=state,
        stage=body.get("stage", "planning"),
        skill=body.get("skill", False),
        total=body.get("total"),
        done=len(cache["lectures"]) if cache else len(steps),
        batches=body.get("batches", 0),
        board_steps=len(cache["parts"]) if cache else len(boards),
        revision=row["revision"],
        drafts=drafts,
        **({"available_steps": [i + 1 for i in available]} if cache else {}),
        board_total=sum(cache["counts"]) if cache else sum(bool(step.get("board_goal", "").strip()) for step in steps),
        reviewed=min(len(steps), body.get("review_at", 0)),
        preview=[(d["prompt"] or f"M{d['number']}")[:120] + " · " + d["answer"][:240] for d in drafts[-3:]],
    )


def status(owner, lesson, control=None, *, draft_step=None):
    from openclass_core.services import workspace_state
    from openclass_core.services.lesson_access import authorize_lesson

    package = authorize_lesson(owner, lesson)
    if not package:
        return None
    store = workspace_state.get_ridoc_workspace_store()
    path, scope = _location(store, owner, package, lesson)
    if not path.exists():
        return None
    with _database(path) as db:
        if control:
            db.execute("BEGIN IMMEDIATE")
        row = _row(db, scope)
        if not row or (control and row["id"] != control.id):
            if control:
                raise RidocV3ConflictError("This lesson task is no longer active.")
            return None
        state = row["status"]
        if state == "completed":
            return _progress(row, state, draft_step)
        probe = _lock(path, scope)
        if probe:
            probe.close()
            if state == "discard":
                return None
            state = "paused"
        if control:
            if state == "committing":
                raise RidocV3ConflictError("The lesson is already being saved.")
            if state == "paused":
                if control.action == "discard":
                    db.execute("DELETE FROM lesson_arrangement WHERE scope=? AND id=?", (scope, row["id"]))
                    return None
            elif state != "discard":
                state = control.action
                db.execute(
                    "UPDATE lesson_arrangement SET status=? WHERE scope=? AND id=?", (state, scope, row["id"])
                )
        return _progress(row, state, draft_step)


class Job:
    def __init__(self, turn, *, action, board, skill, model, resume=None):
        self.turn = turn
        c = turn.context
        self.path, self.scope = _location(c.store, c.owner_user_id, c.package_id, c.lesson_id)
        self.file = _lock(self.path, self.scope)
        if not self.file:
            raise RidocV3ConflictError("Another lesson composition is still running.")
        self.id = secrets.token_hex(16)
        self.finished = False
        self.keep_days = _limit("OPENCLASS_LESSON_DRAFT_DAYS", 7, 365)
        try:
            with _database(self.path) as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM lesson_arrangement WHERE expires<=?", (time.time(),))
                row = _row(db, self.scope)
                existing = bool(row and row["status"] not in {"completed", "discard"})
                if existing:
                    self.data = json.loads(row["body"])
                    same_turn = (
                        self.data["turn"] == turn.request.turn_id
                        and self.data["message"] == turn.request.message
                    )
                    if resume not in (row["id"], "latest") and not same_turn:
                        raise RidocV3ConflictError(
                            "Resume or discard the unfinished lesson before starting another."
                        )
                    if (
                        row["revision"] != turn.revision
                        or self.data["binding"] != turn.key
                        or self.data["model"] != model
                        or self.data["epoch"] != c.epoch
                    ):
                        raise RidocV3ConflictError(
                            "The lesson, branch or model changed. Restore the original selection or discard the draft."
                        )
                    self.id = row["id"]
                    old = self.data["turn"]
                    if old != turn.request.turn_id:
                        previous = c.store.runtime_turn(
                            owner_user_id=c.owner_user_id,
                            package_id=c.package_id,
                            lesson_id=c.lesson_id,
                            turn_id=old,
                        )
                        if previous and previous["state"] == "pending":
                            c.store.clear_runtime_turn(
                                owner_user_id=c.owner_user_id,
                                package_id=c.package_id,
                                lesson_id=c.lesson_id,
                                turn_id=old,
                            )
                elif resume:
                    raise RidocV3ConflictError("No matching unfinished lesson is available.")
                else:
                    self.data = dict(
                        binding=turn.key,
                        epoch=c.epoch,
                        message=turn.request.message,
                        model=model,
                        action=action,
                        board=board,
                        skill=skill,
                        steps=[],
                        boards={},
                        batches=0,
                        stage="planning",
                    )
                self.data["turn"] = turn.request.turn_id
                db.execute(
                    "INSERT OR REPLACE INTO lesson_arrangement VALUES (?,?,?,?,?,?)",
                    (self.scope, self.id, turn.revision, "running", self.expiry(), self.encode()),
                )
            turn.job = self
        except BaseException:
            self.file.close()
            raise

    def expiry(self):
        return time.time() + 86400 * self.keep_days

    def encode(self):
        return json.dumps(self.data, ensure_ascii=False, separators=(",", ":"))

    def check(self):
        self.turn.check()
        with _database(self.path) as db:
            row = db.execute(
                "SELECT id,status FROM lesson_arrangement WHERE scope=?", (self.scope,)
            ).fetchone()
        if not row or row["id"] != self.id or row["status"] in ("pause", "discard"):
            raise CodexTurnCancelledError("Lesson composition interrupted.")

    def save(self, stage):
        self.data["stage"] = stage
        with _database(self.path) as db:
            changed = db.execute(
                """UPDATE lesson_arrangement SET body=?,expires=?
                WHERE scope=? AND id=? AND status IN ('running','pause')""",
                (self.encode(), self.expiry(), self.scope, self.id),
            )
            if changed.rowcount != 1:
                raise CodexTurnCancelledError("Lesson draft discarded.")
        self.check()

    def committing(self):
        self.check()
        if getattr(self, "original", None):
            self.original.validate_current()
        with _database(self.path) as db:
            if (
                db.execute(
                    "UPDATE lesson_arrangement SET status='committing' WHERE scope=? AND id=? AND status='running'",
                    (self.scope, self.id),
                ).rowcount
                != 1
            ):
                raise CodexTurnCancelledError("Lesson task stopped before commit.")

    def complete(self, revision):
        self.finished = True
        with _database(self.path) as db:
            db.execute(
                "UPDATE lesson_arrangement SET status='completed',body=?,revision=? WHERE scope=? AND id=?",
                (json.dumps({"stage": "completed"}), revision, self.scope, self.id),
            )

    def close(self):
        try:
            if not self.finished:
                with _database(self.path) as db:
                    db.execute(
                        "DELETE FROM lesson_arrangement WHERE scope=? AND id=? AND status='discard'",
                        (self.scope, self.id),
                    )
                    db.execute(
                        "UPDATE lesson_arrangement SET status='paused' WHERE scope=? AND id=? AND status!='completed'",
                        (self.scope, self.id),
                    )
        except sqlite3.Error:
            logging.getLogger(__name__).warning("Lesson job cleanup deferred")
        finally:
            self.file.close()
