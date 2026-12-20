"""Verify the browser's opt-in chat representation on both sides of the HTTP boundary."""
import asyncio
import gzip
import json
import zlib
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openclass_core.models import BoardDecision, ChatResponse, CoursePackage, LearningClarificationStatus
from openclass_core.routers import chat
from openclass_core.services.chat_stream_transport import chat_stream_response, final_payload
from openclass_core.services.lesson_factory import build_requirements, create_empty_lesson
from openclass_core.services.workspace_state import package_view


def lesson_result():
    lesson = create_empty_lesson("长课")
    board = lesson.board_document
    board.content_text = "核对原题 📚" * 400
    graph = lesson.history_graph
    first = graph.commits[0]
    first.snapshot = board
    branch = graph.branches[graph.current_branch]
    for number in range(55):
        step = first.model_copy(update={"id": f"m-{number}", "parent_ids": [graph.commits[-1].id]})
        graph.commits.append(step)
        branch.replay_documents[step.id] = board
    branch.head_commit_id = graph.commits[-1].id
    branch.learning_node_ids = [node.id for node in graph.commits]
    package = CoursePackage(title="Long", summary="", lessons=[lesson], active_lesson_id=lesson.id,
                            storage_kind="ridoc", ridoc_revision="a" * 64)
    return ChatResponse(
        chatbot_message="已保存。",
        lesson_arranged=True,
        board_decision=BoardDecision(action="no_change", reason="test"),
        learning_requirement_sheet=build_requirements("长课"),
        learning_clarification=LearningClarificationStatus(progress=100, label="完成", reason="test"),
        course_package=package_view(package),
        ridoc_revision=package.ridoc_revision,
    )


def test_compact_final_preserves_revision_and_all_replay_positions():
    result = lesson_result()
    before = result.model_dump(mode="json")
    compact = final_payload(result, True)
    view = compact["course_view"]
    assert len(view["document_table"]) == 1
    lesson = view["course_package"]["lessons"][0]
    graph = lesson["history_graph"]
    branch = graph["branches"][graph["current_branch"]]
    assert branch["learning_node_ids"] == [node["id"] for node in graph["commits"]]
    assert len(branch["replay_documents"]) == 55
    assert all(d == lesson["board_document"] for d in branch["replay_documents"].values())
    assert all(c["snapshot"] == lesson["board_document"] for c in graph["commits"])
    assert view["course_package"]["ridoc_revision"] == compact["ridoc_revision"] == "a" * 64
    assert "course_package" not in compact
    assert len(json.dumps(compact)) < len(json.dumps(before)) // 10
    assert final_payload(result, False) == before


@pytest.mark.parametrize(("view", "encoding", "compressed"), [
    ("chat-v1", "br, gzip, deflate", True),
    ("chat-v1", "gzip;q=0, identity", False),
    ("chat-v1", "identity", False),
    ("", "gzip", False),
    ("unknown", "gzip", False),
])
def test_negotiated_chat_route(monkeypatch, view, encoding, compressed):
    result = lesson_result()
    app = FastAPI()
    app.include_router(chat.router)
    app.dependency_overrides[chat.current_user] = lambda: SimpleNamespace(id="owner")
    monkeypatch.setattr(chat, "process_chat_on_lesson", lambda *a, **kw: result)
    with TestClient(app) as client:
        response = client.post(
            f"/api/lessons/{result.course_package.lessons[0].id}/chat/stream",
            json={"message": "continue"},
            headers={"X-OpenClass-History-View": view, "Accept-Encoding": encoding},
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers.get("content-encoding") == ("gzip" if compressed else None)
    events = response.text.strip().split("\n\n")
    assert events[0].startswith("event: phase")
    assert events[-1].startswith("event: final"), events[-1][:200]
    assert json.loads(events[-1].split("data: ", 1)[1]) == final_payload(result, view == "chat-v1")


@pytest.mark.parametrize("last", ["error", "final"])
def test_every_event_is_decodable_before_the_next_is_requested(last):
    events = [
        'event: phase\ndata: {"label":"ready"}\n\n',
        "event: heartbeat\ndata: {}\n\n",
        'event: chat_delta\ndata: {"delta":"一"}\n\n',
        'event: ' + last + '\ndata: ' + json.dumps({"message": "a" * 70000}) + '\n\n',
    ]
    decoder = zlib.decompressobj(31)
    chunks = []
    decoded = []

    async def blocks():
        for i, event in enumerate(events):
            yield event
            assert decoded == events[:i + 1]

    async def receive(message):
        if message["type"] == "http.response.body":
            chunks.append(message["body"])
            if text := decoder.decompress(message["body"]).decode():
                decoded.append(text)

    stream = chat_stream_response(blocks(), True, "gzip")
    asyncio.run(stream.stream_response(receive))
    assert decoder.eof and gzip.decompress(b"".join(chunks)).decode() == "".join(events)
