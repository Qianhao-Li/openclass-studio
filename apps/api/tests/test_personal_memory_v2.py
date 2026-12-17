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


def test_expired_claim_is_recoverable_by_normal_poll_within_a_minute(tmp_path, monkeypatch):
    from openclass_core.services import workspace_state as ws
    from openclass_core.services.learner import memory_schema as schema, memory_store
    from openclass_core.services.learner.memory_jobs import claim
    from openclass_core.services.learner.store import connection as connect

    monkeypatch.setattr(ws, "DATABASE_PATH", tmp_path / "recovery.sqlite3")
    with connect(True, owner="owner") as db:
        memory_store.ensure(db)
        row = db.execute(
            "INSERT INTO learner_memory_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("owner", "pkg", "lesson", "turn", 1, "{}", "prepared", 0, 100, "", 100),
        )
        key = ("owner", row.lastrowid)
    _, first = claim(key, 100, False)
    assert not claim(key, 100 + schema.LEASE - 1, True)
    for elapsed in range(1, 60, schema.POLL):
        recovered = claim(key, 100 + elapsed, False)
        if recovered:
            assert recovered[1] != first
            assert not claim(key, 100 + elapsed, False)
            break
    else:
        raise AssertionError("An abandoned claim blocked every poll for one minute")
    assert schema.LEASE + schema.POLL < 60


def test_busy_wait_is_short_only_during_optional_memory(tmp_path, monkeypatch):
    from openclass_core.services import workspace_state as ws
    from openclass_core.services.learner import memory_access, store as learner_store

    monkeypatch.setattr(ws, "DATABASE_PATH", tmp_path / "profile.sqlite3")
    with learner_store.connection(True, owner="owner") as db:
        assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 15000
    with memory_access.budget(), learner_store.connection() as db:
        assert 0 <= db.execute("PRAGMA busy_timeout").fetchone()[0] <= 50
    with memory_access.budget(0.025), learner_store.connection() as db:
        assert 0 <= db.execute("PRAGMA busy_timeout").fetchone()[0] <= 25
    with learner_store.connection() as db:
        assert db.execute("PRAGMA busy_timeout").fetchone()[0] == 15000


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


def test_private_review_survives_rename_not_recreation(tmp_path, monkeypatch):
    from test_ridoc_learning_sequence import Course
    from openclass_core.services.learner import classroom, continuity
    from openclass_core.services.learner import store as db

    c = Course(tmp_path)
    monkeypatch.setattr(workspace_state, "DATABASE_PATH", c.store.database_path)
    monkeypatch.setattr(workspace_state, "RIDOC_WORKSPACE_STORE", c.store)
    monkeypatch.setattr(workspace_state, "get_ridoc_workspace_store", lambda: c.store)
    base = c.chat("base")
    c.branch("side", base)
    with db.connection(True, owner="owner") as conn:
        k = classroom.classroom_goal(
            conn, "owner", c.lesson.id, "question", "Practice variations", db.stamp()
        )
    continuity.bind_goals("owner", c.lesson.id, "Review", [k])
    c.write("rename_branch", old_name="side", new_name="draft")
    assert "Practice variations" in str(continuity.lesson_context("owner", c.lesson.id))
    c.switch("main")
    c.write("delete_branch", name="draft")
    c.branch("side", base)
    assert not continuity.lesson_context("owner", c.lesson.id)
