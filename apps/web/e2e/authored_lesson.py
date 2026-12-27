"""A lecture, a student follow-up, a recap and an unmarked user question."""
import sys
from pathlib import Path

from openclass_core.models import CoursePackage
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.rich_document import build_document
from openclass_core.services.ridoc_v3 import write_ridoc_v3
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore


def build(directory):
    store = RidocWorkspaceStore(directory / "courses", directory / "index.sqlite")
    lesson = create_empty_lesson("Lecture first")
    lesson.board_document = build_document(
        title=lesson.title, document_id=lesson.board_document.id,
        content_text="## Reading a rate\n\nThree meters in one second.",
    )
    package = CoursePackage(title="A sample lesson", summary="", lessons=[lesson],
                            active_lesson_id=lesson.id, open_lesson_ids=[lesson.id])
    owner = "fixture"
    store.create_from_package(owner, package)
    turns = [
        ("external_authored_lecture", "01 · Reading a rate", "A rate compares two quantities."),
        ("external_authored_followup", "Can the time interval be zero?", "Division by zero is undefined."),
        ("external_authored_summary", "Lesson recap", "Always check the units and the interval."),
        ("external_authored", "02 · Original user text", "This older exchange is unchanged."),
    ]
    for i, (source, prompt, answer) in enumerate(turns):
        archive = store.load_archive(owner, package_id=package.id)
        store.commit_turn(
            owner_user_id=owner, package_id=package.id, lesson_id=lesson.id,
            expected_revision=archive.revision.value, transaction_id=f"lecture-{i}",
            user_message=prompt, assistant_message=answer, assistant_source=source,
            document=build_document(title=lesson.title, document_id=lesson.board_document.id,
                                    content_text="## Reading a rate\n\nSlope $f'(2)$ is **three**.") if i == 0 else None,
        )
    archive = store.load_archive(owner, package_id=package.id)
    write_ridoc_v3(archive, directory / "lesson.ridoc")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
