"""Use real task, document and authorization boundaries for multi-turn local edits."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from openclass_core.models import BoardTaskRequirementSheet, ChatRequest, TurnDecision, SourceQueryRef, SourceQueryScope
from openclass_core.services import workspace_state
from openclass_core.services.existing_board.confirmation import bind_pending_task_reply
from openclass_core.services.existing_board.workflow import process_existing_board_workflow
from openclass_core.services.history import current_head_commit
from openclass_core.services.rich_document import build_document, rebuild_document_from_content_json
from openclass_core.services.teaching_policy import bind_teaching_decision
from openclass_core.models import BoardExplanationDirective
from openclass_core.services.existing_board.task_manager import BoardTaskManagerDraft
from openclass_core.services.existing_board.mutation_planner import MutationPlannerModelDraft
from test_current_chat_images import workflow_store, _model

TEST_USER_ID = "owner"

def _draft(**updates: object) -> BoardTaskManagerDraft:
    payload: dict[str, object] = {
        "action": "explain",
        "target_hint": "Target",
        "location_kind": "target_range",
        "question_or_topic": "Explain the resolved target",
        "special_interaction_requirements": "none",
        "extent": "section",
        "destination": "current_lesson",
        "topic_relation": "current_document",
        "relation_to_active": "none",
        "missing_items": [],
        "reason": "The task fields are complete.",
    }
    payload.update(updates)
    return BoardTaskManagerDraft.model_validate(payload)


def _mutation_draft(**updates: object) -> MutationPlannerModelDraft:
    payload: dict[str, object] = {
        "operations": [
            {
                "operation_id": "edit_target",
                "action": "edit",
                "binding": {"kind": "target_range", "position": "replace"},
                "content_markdown": "Rewritten paragraph.",
            }
        ],
        "extent": "paragraph",
        "destination": "current_lesson",
        "topic_relation": "current_document",
        "requires_confirmation": False,
        "reason": "The bounded edit is ready.",
    }
    payload.update(updates)
    return MutationPlannerModelDraft.model_validate(payload)


class RecordingAdapter:
    def __init__(
        self,
        draft: BoardTaskManagerDraft,
        *,
        directive_status: str = "approved",
        mutation_draft: MutationPlannerModelDraft | None = None,
    ) -> None:
        self.draft = draft
        self.directive_status = directive_status
        self.mutation_draft = mutation_draft
        self.parse_calls: list[dict[str, object]] = []
        self.text_calls: list[dict[str, object]] = []

    def parse_structured(self, **kwargs):
        self.parse_calls.append(kwargs)
        if kwargs["schema"] is BoardTaskManagerDraft:
            parsed = self.draft
        elif kwargs["schema"] is MutationPlannerModelDraft:
            if self.mutation_draft is None:
                raise AssertionError("A mutation draft was not configured")
            parsed = self.mutation_draft
        elif kwargs["schema"] is BoardExplanationDirective:
            payload = json.loads(str(kwargs["user_prompt"]))
            excerpt = payload["resolved_target"]["excerpt"]
            parsed = (
                BoardExplanationDirective(
                    status="approved",
                    target_summary="resolved target",
                    target_excerpt=excerpt,
                    teaching_instruction="explain only the authorized excerpt",
                    constraints=["stay inside the directive"],
                )
                if self.directive_status == "approved"
                else BoardExplanationDirective(
                    status=self.directive_status,
                    clarification_question="model generated boundary clarification",
                    reason="the Board Manager needs a narrower boundary",
                )
            )
        else:
            raise AssertionError(f"Unexpected schema: {kwargs['schema']}")
        return SimpleNamespace(output_parsed=parsed, activity=[])

    def complete_text(self, **kwargs):
        self.text_calls.append(kwargs)
        payload = json.loads(str(kwargs["user_prompt"]))
        mode = payload.get("response_mode")
        if mode is None:
            return SimpleNamespace(
                output_text="model generated destination completion",
                activity=[],
            )
        messages = {
            "task_clarification": "model generated one clarification question",
            "future_action_status": "model generated pending-stage status",
            "confirmation_required": "model generated confirmation request",
            "confirmation_declined": "model generated cancellation acknowledgement",
            "mutation_completed": "model generated mutation completion",
            "approved_bounded_explanation": "model generated bounded explanation",
            "directive_status_only": "model generated directive status",
        }
        return SimpleNamespace(output_text=messages[mode], activity=[])


cases = json.loads((Path(__file__).parent / "fixtures/board_task_continuity.json").read_text())
TITLE = "现场记录"
BODY = "水位计读数连续上升，需要核实趋势。"
OTHER = "流速计记录了不同数值。"
TEXT = "第一次读数为七。\n\n第二次读数为九。\n\n第三次读数为十。\n\n因此水位在上升。"


@pytest.fixture(autouse=True)
def standalone_preferences(monkeypatch):
    from openclass_core.services.google_sources import board_scope, board_context
    monkeypatch.setattr(board_scope, "auto_source_retrieval_enabled", lambda *a: False)
    monkeypatch.setattr(board_context, "auto_source_retrieval_enabled", lambda *a: False)


def prepared(workflow_store, *, repeated=False):
    store, lesson = workflow_store
    workspace = workspace_state.load_workspace_for_user(TEST_USER_ID)
    package, lesson = workspace_state.find_lesson_package(workspace, lesson.id)
    doc = build_document(title=lesson.title, document_id=lesson.board_document.id,
        content_text=f"# 观察\n\n## {TITLE}\n\n{BODY}\n\n## 另一节\n\n{BODY if repeated else OTHER}")
    tree = doc.content_json
    tree["content"].insert(2, {"type":"image", "attrs":{
        "src":"https://example.org/reading.jpg", "alt":"水位图"}})
    lesson.board_document = rebuild_document_from_content_json(doc, tree)
    current_head_commit(lesson).snapshot = lesson.board_document
    return lesson


@pytest.mark.parametrize(("message", "expected"), cases["replies"])
def test_pending_local_reply(monkeypatch, message, expected):
    task = BoardTaskRequirementSheet(confirmation_status="awaiting", requested_action="edit",
        content_extent="paragraph", location_status="resolved", document_destination="current_lesson",
        base_document_hash="a"*64, target_location={"source":"board","lesson_id":"lesson","segment_id":"one"})
    state = SimpleNamespace(runtime_snapshot=SimpleNamespace(board_task_requirements=task), commit_metadata={})
    monkeypatch.setattr(workspace_state, "load_lesson_runtime_state_for_user", lambda *a: state)
    def bind(**changes):
        req = ChatRequest(message=message, **changes)
        return bind_pending_task_reply(req, user_id="owner", lesson_id="lesson").board_task_confirmation
    assert bind() == expected
    assert bind(teaching_action="restart") is None
    task.requested_action = "delete"
    assert bind() is None
    task.requested_action = "edit"
    task.content_extent = "whole_board"
    assert bind() is None
    task.content_extent, task.document_destination = "paragraph", "new_lesson"
    assert bind() is None


@pytest.mark.parametrize(("hint","match"), cases["locations"])
def test_only_the_intended_body_can_be_bound(workflow_store, hint, match):
    from openclass_core.services.existing_board.passage_target import resolve_passage
    lesson = prepared(workflow_store)
    result = resolve_passage(lesson, hint, message=hint)
    assert result is not None
    assert (result.focus.excerpt if result.focus else None) == (BODY if match else None)


@pytest.mark.parametrize(("topic", "prose"), cases["prose"])
def test_requested_prose_replacement_does_not_trigger_unsolicited_figures(topic, prose):
    from openclass_core.services.existing_board.passage_target import prose_replacement
    task = BoardTaskRequirementSheet(requested_action="edit", content_extent="paragraph",
        document_destination="current_lesson", question_or_topic=topic, location_status="resolved",
        target_location={"source":"board", "kind":"paragraph"})
    assert prose_replacement(task) == prose
    task.requested_action = "write"
    assert not prose_replacement(task)


def test_distinguish_duplicate_paragraphs_by_verified_heading(workflow_store):
    from openclass_core.services.existing_board.passage_target import resolve_passage
    lesson = prepared(workflow_store, repeated=True)
    hint = cases["locations"][0][0]
    assert resolve_passage(lesson, hint, message=hint).focus.order_start == 3
    assert not resolve_passage(lesson, "以“水位计读数连续上升”开头的那一段", message="").focus


def editor(hint, content=TEXT, review=True):
    model = _mutation_draft(requires_confirmation=review)
    model.operations[0].content_markdown = content
    return RecordingAdapter(_draft(action="edit",target_hint=hint,extent="paragraph",
        question_or_topic="扩写为四段，讲清趋势。"), mutation_draft=model)


def execute(lesson, adapter, message, **kwargs):
    return process_existing_board_workflow(lesson.id, ChatRequest(message=message),
        user_id=TEST_USER_ID, adapter=adapter, selected_model=_model(), **kwargs)


def test_write_teach_and_preserve_surroundings(workflow_store):
    lesson = prepared(workflow_store)
    before = lesson.board_document.content_json["content"]
    hint = cases["locations"][0][0]
    adapter = editor(hint)
    result = execute(lesson, adapter, "请直接修改板书，把"+hint+"扩写为四段，完成后讲解。", explicit_teaching_request=True)
    assert result.board_task_phase == "consumed" and result.board_decision.action != "no_change"
    after = result.course_package.lessons[-1].board_document.content_json["content"]
    assert after[:3] == before[:3] and after[-2:] == before[-2:]
    assert len(after) == len(before) + 3
    approved = json.loads(adapter.text_calls[-1]["user_prompt"])["board_explanation_directive"]["target_excerpt"]
    assert all(p in approved for p in TEXT.split("\n\n"))
    assert OTHER not in approved and "水位图" not in approved


def test_pending_heading_from_older_version_recovers_its_quoted_paragraph(workflow_store):
    from openclass_core.services.existing_board.focus_resolver import FocusResolver
    from openclass_core.services.existing_board.mutation_plan import board_document_hash
    store, lesson = workflow_store
    prepared(workflow_store)
    workspace = workspace_state.load_workspace_for_user(TEST_USER_ID)
    _, lesson = workspace_state.find_lesson_package(workspace, lesson.id)
    wrong = FocusResolver().resolve(lesson, target_text=TITLE, content_extent="paragraph").focus
    assert wrong.kind == "heading"
    hint = cases["locations"][0][0]
    lesson.board_task_requirements = BoardTaskRequirementSheet(
        requested_action="edit", target_hint=hint, target_location=wrong, location_status="resolved",
        location_kind="target_range", confirmation_status="awaiting", content_extent="paragraph",
        document_destination="current_lesson", topic_relation="current_document", progress=100,
        question_or_topic="扩写为四段。", base_document_hash=board_document_hash(lesson.board_document))
    from openclass_core.services.history import snapshot_lesson_runtime
    current_head_commit(lesson).runtime_snapshot = snapshot_lesson_runtime(lesson)
    req = ChatRequest(message="没错，开始工作，完成后讲解。", board_task_confirmation="confirm")
    adapter = editor(hint)
    result = process_existing_board_workflow(lesson.id, req, user_id=TEST_USER_ID, adapter=adapter, selected_model=_model())
    assert result.board_task_phase == "consumed"
    assert result.chatbot_message == "model generated bounded explanation"
    editor_payload = json.loads(adapter.parse_calls[0]["user_prompt"])
    assert editor_payload["resolved_target"]["excerpt"] == BODY
    assert all(x in adapter.text_calls[-1]["user_prompt"] for x in TEXT.split("\n\n"))
    assert TITLE in result.course_package.lessons[-1].board_document.content_text


def test_accepted_offer_reaches_planner_and_only_the_changed_passage_reaches_teacher(workflow_store):
    lesson = prepared(workflow_store)
    model = editor(TITLE)
    offer = "我建议扩写现场记录中的读数变化，保留原图。要我写入并讲解吗？"
    result = execute(lesson, model, "请看我添加的附件。", accepted_expansion=(offer, "没错，开始工作"),
                     explicit_teaching_request=True)
    assert result.board_task_phase == "consumed"
    assert json.loads(model.parse_calls[0]["user_prompt"])["accepted_expansion"] == {
        "invitation":offer, "acceptance":"没错，开始工作"}
    assert offer not in model.parse_calls[1]["user_prompt"]
    assert OTHER not in model.text_calls[-1]["user_prompt"]
    assert TEXT.split("\n\n")[-1] in model.text_calls[-1]["user_prompt"]


def test_no_change_replans_once_without_double_save(workflow_store):
    lesson = prepared(workflow_store)
    adapter = editor(cases["locations"][0][0], BODY, review=False)
    parse = adapter.parse_structured
    calls = []
    def generate(**kwargs):
        from openclass_core.services.existing_board.mutation_planner import MutationPlannerModelDraft
        if kwargs["schema"] is MutationPlannerModelDraft:
            calls.append(kwargs["system_prompt"])
            if len(calls) == 2:
                adapter.mutation_draft.operations[0].content_markdown = TEXT
        return parse(**kwargs)
    adapter.parse_structured = generate
    result = execute(lesson, adapter, "请修改板书，扩写"+cases["locations"][0][0])
    assert len(calls) == 2 and "unchanged" in calls[-1]
    assert result.board_task_phase == "consumed"
    assert result.course_package.lessons[-1].board_document.content_text.count("第一次读数") == 1


@pytest.mark.parametrize("explicit,cancelled,other_error,raises", [
    (False,False,False,False), (True,False,False,True),
    (False,True,False,True), (False,False,True,True),
])
def test_optional_unreadable_pdf_does_not_poison_a_board_goal(monkeypatch, explicit, cancelled, other_error, raises):
    from openclass_core.services import source_retrieval_policy as policy
    from openclass_core.services.source_retrieval_service import SourceRetrievalError
    from openclass_core.services.google_sources.config import GoogleSourceError, UnavailablePDFRegion
    from openclass_core.services.google_sources.board_context import source_context_provider
    from openclass_core.services.google_sources import board_context
    from openclass_core.services import source_retrieval_service
    monkeypatch.setattr(policy, "auto_source_retrieval_enabled", lambda *args: True)
    monkeypatch.setattr(board_context, "auto_source_retrieval_enabled", lambda *args: True)
    def read(**kw):
        cause = GoogleSourceError("identity changed") if other_error else UnavailablePDFRegion("unsafe crop")
        raise SourceRetrievalError("cannot deliver") from cause
    monkeypatch.setattr(source_retrieval_service, "source_retrieval_service",
                        SimpleNamespace(retrieve=read, evidence_store=SimpleNamespace(path=None)))
    monkeypatch.setattr(policy, "decide_source_access",lambda **kw: pytest.fail("repeated discovery"))
    scope = SourceQueryScope(mode="source", refs=[
        SourceQueryRef(source_ingestion_id="s",source_content_hash="a"*64)]) if explicit else None
    optional = None if explicit else policy.SourceAccessPlan(
        mode="automatic", decision=policy.SourceAccessDecision(action="search",query="concept"))
    provide = source_context_provider(owner_user_id="owner", lesson_id="lesson", package_id="package",
        question="Explain", adapter=object(), frozen_scope=True, optional_plan=optional,
        source_scope=scope, is_cancelled=lambda:cancelled)
    if raises:
        with pytest.raises(SourceRetrievalError):
            provide(None)
    else:
        assert not provide(None)
        assert not optional.grounding and not optional.original_delivery
