import pytest
from fastapi import HTTPException

from openclass_core.models import CoursePackage
from openclass_core.services import history_feedback as local
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.ridoc_v3 import new_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore
from openclass_core.services.studio_state import StudioStateStore


def test_feedback_is_private_idempotent_and_outside_saved_lesson(tmp_path, monkeypatch):
    workspace = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "courses.sqlite3")
    monkeypatch.setattr(local, "get_ridoc_workspace_store", lambda: workspace)
    lesson = create_empty_lesson("Lesson with notes")
    archive = new_ridoc_v3(CoursePackage(title="Book", summary="", lessons=[lesson]))
    workspace.import_archive("local", archive)
    course = workspace.package_path("local", archive.package.id)
    before = course.read_bytes()
    state = StudioStateStore(tmp_path / "profile")
    node = archive.package.lessons[lesson.id].node_order[0]
    args = ("local", lesson.id, node)
    comment = local.Comment(operation="post-once", body="One note")
    for _ in range(2):
        assert local.feedback(state, *args, comment) == ["One note"]
    with pytest.raises(HTTPException) as conflict:
        local.feedback(state, *args, local.Comment(operation="post-once", body="Changed"))
    assert conflict.value.status_code == 409
    for actor, key in [("other", node), ("local", "missing")]:
        with pytest.raises(HTTPException) as missing:
            local.feedback(state, actor, lesson.id, key, comment)
        assert missing.value.status_code == 404
    for value in (1, -1, 0):
        local.feedback(state, *args, local.Vote(value=value))
        saved = local.summary(StudioStateStore(tmp_path / "profile"), "local", lesson.id)
        assert saved[node]["count"] == 1 and saved[node].get("vote", 0) == value
    assert course.read_bytes() == before
