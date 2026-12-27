"""An image in this message is independent of the account's library."""
import base64
from types import SimpleNamespace

import pytest

from openclass_core.models import ChatRequest, TurnDecision, SourceQueryRef, SourceQueryScope
from openclass_core.services import source_retrieval_policy as policy, teaching_attachments, workspace_state
from openclass_core.services.existing_board.workflow import process_existing_board_workflow
from openclass_core.services.original_source_delivery import validate_original_source_call
from openclass_core.services.teaching_policy import bind_teaching_decision
from openclass_core.models import AIModelSelection, ChatAttachmentRef, SourceIngestionRecord, CoursePackage, WorkspaceState
from openclass_core.services import chat_attachments
from openclass_core.services.lesson_factory import create_empty_lesson
from openclass_core.services.rich_document import build_document
from PIL import Image
import io
import hashlib


TEST_USER_ID = "local"
FULL_BOARD_SENTINEL = "Content outside the image question"


def _model():
    return AIModelSelection(provider="openai_codex", model="test", access_method="chatgpt_subscription")


@pytest.fixture
def workflow_store(tmp_path, monkeypatch):
    lesson = create_empty_lesson("Current image")
    lesson.board_document = build_document(title="Test", document_id=lesson.board_document.id,
                                           content_text=FULL_BOARD_SENTINEL)
    lesson.history_graph.commits[0].snapshot = lesson.board_document
    package = CoursePackage(title="Test", summary="", lessons=[lesson], active_lesson_id=lesson.id)
    state = WorkspaceState(packages=[package], active_package_id=package.id)
    monkeypatch.setattr(workspace_state, "load_workspace_for_user", lambda *a, **kw: state)
    monkeypatch.setattr(workspace_state, "save_lesson_for_user_if_head", lambda *a, **kw: True)
    return SimpleNamespace(path=tmp_path/"runtime.sqlite3"), lesson


def _source(monkeypatch, tmp_path, *, mime="image/png", content=None, owner="owner", package="package"):
    if content is None:
        buffer = io.BytesIO()
        Image.new("RGB", (3, 2), (7, 29, 61)).save(buffer, format="PNG")
        content = buffer.getvalue()
    path = tmp_path / "original"
    path.write_bytes(content)
    source = SourceIngestionRecord(id="attachment", owner_user_id=owner, package_id=package,
        title="Original", file_name="original.png" if mime.startswith("image/") else "original.pdf",
        mime_type=mime, size_bytes=len(content), status="ready",
        metadata={"content_hash": hashlib.sha256(content).hexdigest()})
    access = []
    def get_source(**kwargs):
        access.append(kwargs)
        return source if kwargs == {"owner_user_id": owner, "package_id": package, "source_id": source.id} else None
    test_store = SimpleNamespace(get_source=get_source)
    monkeypatch.setattr(chat_attachments, "source_evidence_store", test_store)
    monkeypatch.setattr("openclass_core.services.source_evidence_store.source_evidence_store", test_store)
    monkeypatch.setattr(chat_attachments, "source_download_path", lambda _source: path)
    monkeypatch.setattr("openclass_core.services.source_ingestion_service.source_download_path", lambda _source: path)
    reference = ChatAttachmentRef(source_ingestion_id=source.id, name=source.file_name, mime_type=mime,
        kind="image" if mime.startswith("image/") else "file", status="ready")
    return source, reference, path, access


@pytest.mark.parametrize("message", [
    "请看我添加的附件。",
    "Please see the attachment I added.",
    "Regarde la pièce jointe que j'ai ajoutée.",
    "这张截图中的符号表示什么？",
])
def test_existing_board_current_image_is_actually_delivered(workflow_store, monkeypatch, tmp_path, message):
    store, lesson = workflow_store
    workspace = workspace_state.load_workspace_for_user(TEST_USER_ID)
    package, _ = workspace_state.find_lesson_package(workspace, lesson.id)
    source, ref, path, _ = _source(monkeypatch, tmp_path, owner=TEST_USER_ID, package=package.id)
    source.file_name = ref.name = "截屏2025-01-02 12.34.56.png"
    request, context = teaching_attachments.prepare_teaching_attachments(
        ChatRequest(message=message, attachments=[ref]), user_id=TEST_USER_ID, package_id=package.id)
    monkeypatch.setattr(policy, "auto_source_retrieval_enabled", lambda *_: True)
    monkeypatch.setattr(policy, "source_evidence_store", SimpleNamespace(
        path=store.path, list_sources=lambda **kw: [source, SimpleNamespace(title="Other", file_name="Other.pdf")]))
    observed = []
    def complete(**kw):
        assert FULL_BOARD_SENTINEL not in kw["user_prompt"]
        assert kw["preserve_image_bytes"] is True
        assert [base64.b64decode(value.split(",", 1)[1]) for value in kw["image_inputs"]] == [path.read_bytes()]
        validate_original_source_call(user_prompt=kw["user_prompt"], image_inputs=kw["image_inputs"],
                                      source_delivery=kw["source_delivery"])
        observed.append(kw["source_delivery"].image_manifest[0]["source_id"])
        return SimpleNamespace(output_text="A blue area.", activity=[])

    turn = TurnDecision(intent="learning_need", learning_flow="teach", board_input_basis="attachment",
                        relation_to_active="unresolved", reason="Current image")
    adapter = SimpleNamespace(complete_text=complete, parse_structured=lambda **kw: pytest.fail(
        "An image question must not require a board task or a library lookup"))
    with bind_teaching_decision(turn), teaching_attachments.bind_teaching_attachments(context):
        response = process_existing_board_workflow(
            lesson.id, request, user_id=TEST_USER_ID, adapter=adapter, selected_model=_model())
    assert response.chatbot_message == "A blue area."
    assert observed == ["attachment"]
    assert not response.decision_trace.document_changed and response.decision_trace.board_access == "forbidden"
    _, saved = workspace_state.find_lesson_package(workspace_state.load_workspace_for_user(TEST_USER_ID), lesson.id)
    assert saved.board_document.content_text == lesson.board_document.content_text


@pytest.mark.parametrize("message, controls", [
    ("把截图添加到板书。", {}),
    ("用讲义里的图和附件对照。", {}),
    ("请对比附件与教材第三章。", {}),
    ("Compare with manual.pdf page 4", {}),
    ("请看我添加的附件。", {"interaction_mode": "direct_edit"}),
    ("请看我添加的附件。", {"teaching_action": "continue"}),
    ("请看我添加的附件。", {"source_query_scope": SourceQueryScope(mode="source", refs=[
        SourceQueryRef(source_ingestion_id="book", source_content_hash="a"*64)])}),
])
def test_current_image_must_not_displace_other_inputs(monkeypatch, tmp_path, message, controls):
    monkeypatch.setattr(policy, "auto_source_retrieval_enabled", lambda *_: False)
    _, ref, _, _ = _source(monkeypatch, tmp_path)
    req, context = teaching_attachments.prepare_teaching_attachments(
        ChatRequest(message=message, attachments=[ref], **controls), user_id="owner", package_id="package")
    turn = TurnDecision(intent="learning_need", learning_flow="teach", board_input_basis="attachment", reason="test")
    with teaching_attachments.bind_teaching_attachments(context):
        assert not teaching_attachments.current_image_question(req, turn, user_id="owner", package_id="package")


def test_automatic_retrieval_does_not_require_library_choice_for_verified_image(monkeypatch, tmp_path):
    source, ref, _, _ = _source(monkeypatch, tmp_path)
    req, context = teaching_attachments.prepare_teaching_attachments(
        ChatRequest(message="请看我添加的附件。", attachments=[ref]), user_id="owner", package_id="package")
    monkeypatch.setattr(policy, "auto_source_retrieval_enabled", lambda *_: True)
    monkeypatch.setattr(policy, "source_available_for_query", lambda src: True)
    store = SimpleNamespace(path=None, list_sources=lambda **kw: [source, SimpleNamespace(title="Other")])
    calls = []
    def decide(**kw):
        calls.append(kw["user_prompt"])
        return SimpleNamespace(output_parsed=policy.SourceAccessDecision(
            action="read", explicit_source_request=True, readonly_source_question=True), activity=[])
    adapter = SimpleNamespace(parse_structured=decide)
    def resolve(message):
        return policy.decide_source_access(owner_user_id="owner", package_id="package", store=store,
                                           adapter=adapter, message=message, structure_store=object())
    turn = TurnDecision(intent="learning_need", learning_flow="teach", board_input_basis="attachment", reason="test")
    with bind_teaching_decision(turn), teaching_attachments.bind_teaching_attachments(context):
        plan = resolve(req.message)
        assert plan.mode == "none" and not plan.clarification and not calls
        assert resolve("请对照教材第三章").clarification
        assert resolve("Compare with Other").clarification
    assert resolve("Read the source").clarification
    assert len(calls) == 3


def test_ambiguous_file_does_not_claim_a_chapter_was_requested():
    from openclass_core.services.google_sources.catalog_scope import resolve_catalog_refs
    from openclass_core.services.interface_locale import interface_locale_context

    with interface_locale_context("zh-CN"):
        for number in (None, 3):
            refs, message = resolve_catalog_refs(sources=[object(), object()], structure_store=None,
                                                 chapter_number=number)
            assert not refs and "文件名" in message
            assert ("章" in message) == (number is not None)
