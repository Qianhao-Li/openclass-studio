"""Serialize a fully authorized Studio view with one copy of each board."""
from hashlib import sha256

from pydantic_core import to_json

from openclass_core.models import BoardDocument, CoursePackageView
from openclass_core.services.course_document_delta import encode_board


def compact_course_payload(course: CoursePackageView) -> dict:
    # Exclude snapshots before dumping. Long conversations often reference one board many times.
    graph_exclude = {"commits": {"__all__": {"snapshot"}}, "branches": {"__all__": {"replay_documents"}}}
    payload = course.model_dump(mode="json", exclude={
        "lessons": {"__all__": {"board_document": True, "history_graph": graph_exclude}},
    })
    documents = {}
    identities = {}
    previous = None

    def reference(board: BoardDocument):
        nonlocal previous
        key = identities.get(id(board))
        if key is None:
            value = board.model_dump(mode="json")
            raw = to_json(value)
            key = sha256(raw).hexdigest()
            if key not in documents:
                documents[key] = encode_board(previous, value, len(raw))
                previous = (key, value)
            identities[id(board)] = key
        return {"$history_document_ref": key}

    for lesson, target in zip(course.lessons, payload["lessons"], strict=True):
        target["board_document"] = reference(lesson.board_document)
        graph = target["history_graph"]
        for commit, item in zip(lesson.history_graph.commits, graph["commits"], strict=True):
            item["snapshot"] = reference(commit.snapshot)
        for name, branch in lesson.history_graph.branches.items():
            graph["branches"][name]["replay_documents"] = {node: reference(doc) for node, doc in branch.replay_documents.items()}
    return {"course_package": payload, "document_table": documents, "document_order": list(documents)}
