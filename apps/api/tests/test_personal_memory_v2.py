"""Portable memory controls use only the local Studio database."""

from datetime import datetime, timezone

from openclass_core.learning_memory_models import LearningFact
from openclass_core.services import workspace_state
from openclass_core.services.learner import (
    memory_lifecycle,
    memory_read,
    memory_store as store,
    skills,
)
from openclass_core.services.learner import memory_jobs


def test_local_undo_and_calendar(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_state, "DATABASE_PATH", tmp_path / "local.sqlite3")
    user = "learner"
    store.update_settings(
        user, store.Settings(expected_version=0, enabled=True, collect=True)
    )
    key = store.change(
        user, None, store.NoteInput(kind="preference", content="Short answers")
    )["id"]
    store.change(
        user,
        key,
        store.NoteInput(
            kind="preference", content="Start with a table", expected_version=1
        ),
    )
    memory_lifecycle.restore(user, key, 2)
    assert memory_read.dashboard(user, None)["notes"][0]["content"] == "Short answers"
    store.change(user, key, version=3)
    memory_jobs.recover(force=True)
    assert not memory_read.dashboard(user, None)["notes"]
    deadline = memory_lifecycle.expiry(
        LearningFact(kind="budget", quote="this week", timing="this_week", minutes=30),
        "2026-12-17T00:00:00+00:00",
        "Asia/Shanghai",
    )
    assert (
        datetime.fromtimestamp(deadline, timezone.utc).isoformat()
        == "2026-12-20T16:00:00+00:00"
    )
    assert skills.resolve("weighted average") == skills.resolve("加权平均")
    assert (
        skills.resolve("slope")
        in skills.catalog()[1][skills.resolve("velocity-time graph")]["requires"]
    )
