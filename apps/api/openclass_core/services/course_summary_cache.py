"""Derived Pi data. RIDOC supplies every public exchange in the session."""

from __future__ import annotations

import hashlib
import json
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import sqlite3


def digest(*values: object) -> str:
    encoded = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


SCHEMA = """CREATE TABLE IF NOT EXISTS pi_course_checkpoints (
    owner_user_id TEXT NOT NULL, package_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
    epoch INTEGER NOT NULL, kind TEXT NOT NULL, anchor TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY(owner_user_id, package_id, lesson_id, epoch, kind, anchor))"""
_FILTER = "owner_user_id=? AND package_id=? AND lesson_id=? AND epoch=? AND kind=?"


@dataclass(frozen=True)
class Checkpoints:
    path: Path
    owner: str
    package: str
    lesson: str
    epoch: int

    @property
    def identity(self):
        return self.owner, self.package, self.lesson, self.epoch

    def get(self, kind: str, anchor: str):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                f"SELECT payload FROM pi_course_checkpoints WHERE {_FILTER} AND anchor=?",
                (*self.identity, kind, anchor),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def summary_fragments(self):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(f"SELECT anchor,payload FROM pi_course_checkpoints WHERE {_FILTER} "
                              "ORDER BY rowid DESC LIMIT 16", (*self.identity, "summary_fragment"))
            return {key: json.loads(value) for key, value in rows}

    def items(self, kind, anchors):
        result = {}
        with closing(sqlite3.connect(self.path)) as db:
            for start in range(0, len(anchors), 400):
                batch = anchors[start : start + 400]
                placeholders = ",".join("?" for _ in batch)
                rows = db.execute(
                    f"SELECT anchor,payload FROM pi_course_checkpoints WHERE {_FILTER} AND anchor IN ({placeholders})",
                    (*self.identity, kind, *batch),
                )
                result.update((key, json.loads(value)) for key, value in rows)
        return result

    def put(self, kind: str, anchor: str, value) -> None:
        # A deletion invalidates and purges checkpoints in the same SQLite transaction.
        # A late model response must not recreate payloads in an obsolete epoch.
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.execute(
                """INSERT OR REPLACE INTO pi_course_checkpoints SELECT ?,?,?,?,?,?,?
                WHERE ? = (SELECT COALESCE(SUM(epoch),0) FROM ridoc_context_epochs
                    WHERE (owner_id=? OR ?=1) AND scope_id=? AND lesson_id=?)""",
                (
                    *self.identity,
                    kind,
                    anchor,
                    json.dumps(value, ensure_ascii=False, separators=(",", ":")),
                    self.epoch,
                    self.owner,
                    int(self.package.startswith("repository:")),
                    self.package,
                    self.lesson,
                ),
            )
            if kind == "summary_fragment":
                db.execute(f"""DELETE FROM pi_course_checkpoints WHERE {_FILTER} AND rowid NOT IN
                               (SELECT rowid FROM pi_course_checkpoints WHERE {_FILTER}
                                ORDER BY rowid DESC LIMIT 16)""", (*self.identity, kind, *self.identity, kind))
