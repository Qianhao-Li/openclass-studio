"""Private Studio reactions and comments live in local state outside course files."""
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from openclass_core.services.workspace_state import get_ridoc_workspace_store


class Comment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    body: str = Field(min_length=1, max_length=10000)
    operation: str = Field(min_length=8, max_length=80)


class Vote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Literal[-1, 0, 1]


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS history_comments(
        owner TEXT, lesson TEXT, node TEXT, operation TEXT, body TEXT NOT NULL,
        PRIMARY KEY(owner,lesson,node,operation))""")
    db.execute("""CREATE TABLE IF NOT EXISTS history_votes(
        owner TEXT, lesson TEXT, node TEXT, value INTEGER NOT NULL CHECK(value IN (-1,1)),
        PRIMARY KEY(owner,lesson,node))""")


def _nodes(owner, lesson):
    store = get_ridoc_workspace_store()
    if not store.package_id_for_lesson(owner, lesson):
        raise HTTPException(404, "Course not found")
    archive = store.load_archive(owner, lesson_id=lesson)
    return set(archive.package.lessons[lesson].node_order)


def summary(state, owner, lesson):
    nodes = _nodes(owner, lesson)
    result = {}
    with state.connection() as db:
        for node, count in db.execute("""SELECT node,count(*) FROM history_comments
            WHERE owner=? AND lesson=? GROUP BY node""", (owner, lesson)):
            if node in nodes:
                result[node] = {"count": count}
        for node, value in db.execute("SELECT node,value FROM history_votes WHERE owner=? AND lesson=?", (owner, lesson)):
            if node in nodes:
                result.setdefault(node, {})["vote"] = value
    return result


def feedback(state, owner, lesson, node, action=None):
    if node not in _nodes(owner, lesson):
        raise HTTPException(404, "Course node not found")
    key = (owner, lesson, node)
    with state.transaction() as db:
        if isinstance(action, Vote):
            if action.value:
                db.execute("""INSERT INTO history_votes VALUES(?,?,?,?)
                    ON CONFLICT(owner,lesson,node) DO UPDATE SET value=excluded.value""", (*key, action.value))
            else:
                db.execute("DELETE FROM history_votes WHERE owner=? AND lesson=? AND node=?", key)
            return {"vote": action.value}
        if isinstance(action, Comment):
            db.execute("INSERT OR IGNORE INTO history_comments VALUES(?,?,?,?,?)", (*key, action.operation, action.body))
            stored = db.execute("""SELECT body FROM history_comments
                WHERE owner=? AND lesson=? AND node=? AND operation=?""", (*key, action.operation)).fetchone()
            if stored[0] != action.body:
                raise HTTPException(409, "This comment changed. Reopen the discussion.")
        return [row[0] for row in db.execute("""SELECT body FROM history_comments
            WHERE owner=? AND lesson=? AND node=? ORDER BY rowid""", key)]
