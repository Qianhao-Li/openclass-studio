from openclass_core.services.learner import (
    classroom,
    memory_store,
    memory_access,
    memory_lifecycle,
    memory_sources,
    skills,
    records,
    evidence_versions,
    store,
)
from openclass_core.services import workspace_state
from openclass_core.learning_memory_models import LearningSignal
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace


def test_account_local_revision_and_grades(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_state, "DATABASE_PATH", tmp_path / "profile.sqlite3")
    memory_store.update_settings(
        "client", memory_store.Settings(enabled=True, collect=True, expected_version=0)
    )
    with store.connection(True, owner="client") as db:
        before = evidence_versions.revision(db, "client")
        key = classroom.record(
            db,
            "client",
            lesson="lid",
            goal_key="A",
            title="Slope",
            request_key="r",
            fingerprint="q",
            content=dict(
                question="Find slope", choices=[], hint="", reference="", feedback=""
            ),
            answer="wrong",
            result="incorrect",
            method="key",
            assisted=False,
            feedback="Try again",
            language="en",
            time=store.stamp(),
        )
        after = evidence_versions.revision(db, "client")
        assert before < after
    first = skills.overview("client")["checks"][0]
    assert first["skill"] == ""
    skills.approve(
        "client",
        key,
        "linear.slope",
        "",
        first["version"],
        first["fingerprint"],
        "direction",
    )
    state = next(
        x for x in skills.overview("client")["skills"] if x["id"] == "linear.slope"
    )
    assert not state["days"] and state["criteria"][0]["criterion"] == "direction"
    records.forget_check("client", key)
    assert not skills.overview("client")["checks"]
    with store.connection() as db:
        assert evidence_versions.revision(db, "client") > after
        assert evidence_versions.revision(db, "second") == 0


def test_local_plans_require_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_state, "DATABASE_PATH", tmp_path / "learn.sqlite3")
    memory_store.update_settings(
        "user", memory_store.Settings(enabled=True, collect=True, expected_version=0)
    )
    now = datetime.now(timezone.utc)
    due = (now + timedelta(days=7)).date().isoformat()
    event = memory_sources.Source(
        "lesson", "node", f"Exam {due}", now.isoformat(), "turn"
    )
    signal = LearningSignal(
        facts=[dict(kind="goal", quote=event.message, timing="date", until_date=due)]
    )
    with store.connection(True, owner="user") as db:
        memory_sources.capture_facts(db, "user", event, signal, zone="UTC")
        assert not memory_store.recent(db, "user")
        assert (
            db.execute("SELECT count(*) FROM learner_memory_deadlines").fetchone()[0]
            == 1
        )
    assert memory_access.identity(
        SimpleNamespace(provider="test", model="demo", generation=1)
    ) != memory_access.identity(
        SimpleNamespace(provider="test", model="demo", generation=2)
    )
