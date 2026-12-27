"""Resolve saved course material live, within the actor's personal workspace and branch."""

from dataclasses import dataclass

from openclass_core.services import workspace_state
from openclass_core.services.board_heading_outline import (
    build_board_heading_teaching_units,
)
from openclass_core.services.rich_document import document_to_markdown
from openclass_core.services.ridoc_learning_sequence import branch_sequence
from openclass_core.services.ridoc_v3 import RidocMessageNode
from openclass_core.services.ridoc_workspace_store import (
    course_store_mode,
    current_branch_document,
)

from .models import MaterialRef
from .store import conflict, digest, missing


@dataclass(frozen=True)
class Material:
    ref: MaterialRef
    label: str
    body: str
    lesson_title: str
    date: str
    kind: str

    def summary(self):
        return {
            "material": self.ref.model_dump(),
            "title": self.label,
            "lesson_title": self.lesson_title,
            "date": self.date,
            "kind": self.kind,
        }


def owned_lesson(owner, lesson_id):
    store = workspace_state.get_ridoc_workspace_store()
    package_id = store.package_id_for_lesson(owner, lesson_id)
    if package_id:
        package = store.load_package(owner, lesson_id=lesson_id)
        return next(item for item in package.lessons if item.id == lesson_id)
    if course_store_mode() != "ridoc_required":
        context = workspace_state.get_course_store().load_lesson_document_context_for_user(
            owner, lesson_id
        )
        if context:
            return context.lesson
    raise missing()


def _legacy_pairs(lesson):
    graph = lesson.history_graph
    branch = graph.branches[graph.current_branch]
    nodes = {c.id: c for c in graph.commits}
    if branch.learning_node_ids:
        active = reversed(branch.learning_node_ids)
    else:
        chain = []
        seen = set()
        key = branch.head_commit_id
        while key in nodes and key not in seen:
            seen.add(key)
            chain.append(key)
            parents = nodes[key].parent_ids
            key = parents[0] if parents else ""
        active = iter(chain)
    for key in active:
        node = nodes.get(key)
        if node:
            q, a = node.metadata.get("user_message"), node.metadata.get("assistant_message")
            if isinstance(q, str) and isinstance(a, str) and q.strip() and a.strip():
                yield key, q, a, node.created_at


def materials(owner, lesson_id, *, repository=None):
    store = workspace_state.get_ridoc_workspace_store()
    archive = None
    if repository:
        try:
            archive = workspace_state.get_repository_store().working_archive(repository, owner)
        except KeyError:
            raise missing() from None
    elif store.package_id_for_lesson(owner, lesson_id):
        archive = store.load_archive(owner, lesson_id=lesson_id)
    if archive:
        if lesson_id not in archive.package.lessons:
            raise missing()
        lesson = archive.package.lessons[lesson_id]
        document = current_branch_document(archive, lesson_id)
        nodes = (
            archive.nodes[f"{lesson_id}/{key}"] for key in reversed(branch_sequence(archive, lesson_id))
        )
        pairs = (
            (n.id, n.user_message, n.assistant_message, n.created_at)
            for n in nodes
            if isinstance(n, RidocMessageNode)
        )
    else:
        lesson = owned_lesson(owner, lesson_id)
        document = lesson.board_document
        pairs = _legacy_pairs(lesson)
    result = []

    def append(key, label, body, at, kind):
        # Long sections become independently selectable passages. Each key authenticates
        # its exact text again before it is sent to a model or used as an answer key.
        chunks = [body[i : i + 4500] for i in range(0, len(body), 4500)] or [""]
        for i, chunk in enumerate(chunks):
            if not chunk.strip():
                continue
            display = label if len(chunks) == 1 else f"{label} ({i + 1}/{len(chunks)})"
            ref = MaterialRef(lesson_id=lesson.id, key=f"{key}:{i}", digest=digest([display, chunk]))
            result.append(Material(ref, display, chunk, lesson.title, at, kind))

    for node, q, a, date in pairs:
        append("m:" + node, q, a, date, "conversation")
    units, _ = build_board_heading_teaching_units(document_to_markdown(document))
    for unit in units:
        append(
            f"s:{unit.heading_order_index}",
            " › ".join(unit.heading_path),
            unit.board_excerpt,
            lesson.updated_at,
            "section",
        )
    return result


def resolve(owner, ref, *, repository=None):
    if isinstance(ref, dict):
        ref = MaterialRef.model_validate(ref)
    match = next(
        (item for item in materials(owner, ref.lesson_id, repository=repository) if item.ref == ref),
        None,
    )
    if match is None:
        raise conflict("The saved passage changed. Select the current passage or practice by goal.")
    return match
