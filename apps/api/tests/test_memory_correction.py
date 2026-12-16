"""Only a teacher-assessed skill may specialize the next local lesson."""

from openclass_core.services import workspace_state
from openclass_core.services.learner import classroom, memory_read, store


def test_practice_step_is_derived_from_the_assessed_objective_only(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace_state, "DATABASE_PATH", tmp_path / "lesson.sqlite3")
    title = "Mathematics: Slope using a consistent difference order"
    assert not memory_read.objective_key("Slope example 12345")
    assert not memory_read.objective_key(title, title)
    assert not memory_read.objective_key("Contact tutor@example.test for slope")
    owner = "local-learner"
    with store.connection(True, owner=owner) as conn:
        key = classroom.record(
            conn, owner, lesson="first", goal_key="skill", title=title,
            request_key="try", fingerprint="once",
            content={
                "question": "Find the slope",
                "choices": [],
                "assessed_objective": memory_read.objective_key(title),
            },
            answer="not shared", result="incorrect", method="rubric",
            assisted=False, feedback="private feedback", language="en", time=store.stamp()
        )
        path, evidence = memory_read.skill_history(conn, owner, ["slope"])
        assert path[0]["objective"] == title and evidence == [key]
        assert "not shared" not in str(path) and "private feedback" not in str(path)
        assert memory_read.skill_history(conn, "another-learner", ["slope"]) == ([], [])
        conn.execute("UPDATE learner_checks SET method='self' WHERE id=?", (key,))
        assert "objective" not in memory_read.skill_history(conn, owner, ["slope"])[0][0]
