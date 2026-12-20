from __future__ import annotations

import json
import pytest

from openclass_core.models import ChatRequest, SelectionRef
from openclass_core.services.course_context import ContextPlan
from openclass_core.services.course_context_projection import CourseInputs, SUMMARY, bind_inputs, selected_board_context
from openclass_core.services.course_context_refs import exchange_digest, resolve_reference, saved_references
from openclass_core.services.ridoc_chat_context import request_with_authoritative_conversation
from openclass_core.services.ridoc_learning_sequence import branch_sequence
from openclass_core.services.ridoc_v3 import RidocV3ConflictError
from test_ridoc_learning_sequence import Course, document
from test_ridoc_history_order import reorder


def test_reordered_question_keeps_its_original_predecessor_and_document(tmp_path):
    course = Course(tmp_path)
    premise = course.chat("Plan A fixes the price at 17")
    cost = course.chat("Calculate the cost of that plan")
    changed = course.chat("Switch to variable prices", document("Version two"))
    archive = course.archive()
    ids = branch_sequence(archive, course.lesson.id)
    reorder(course, [*ids[:2], *ids[3:], cost])
    plan = ContextPlan(course.archive(), course.lesson.id, ChatRequest(message="Explain the cost"))
    origin = plan.origin(cost)
    assert origin["original_preceding_question"]["node"] == premise
    assert origin["reading_predecessor"] != premise
    assert origin["document_at_answer"] != origin["document_at_reading_position"] == plan.current_document
    assert plan.current_change == changed


def test_selected_sibling_quote_is_exact_and_does_not_open_the_rest_of_the_path(tmp_path):
    course = Course(tmp_path)
    shared = course.chat("Common introduction")
    course.chat("Main-only observation")
    course.branch("separate", shared)
    source = course.chat("Sibling-only premise A99")
    hidden = course.chat("NEVER-IN-OTHER-PATH")
    course.switch("main")
    request = ChatRequest(message="Use the selected premise", selection=SelectionRef(
        kind="chat", lesson_id=course.lesson.id, source_commit_id=source,
        excerpt="answer Sibling-only premise A99", course_relation="uses"))
    archive = course.archive()
    prepared = request_with_authoritative_conversation(request, archive, course.lesson.id)
    inputs = prepared._course_inputs
    evidence = inputs.evidence(inputs.exchange_ids, 4096)
    assert [e["text"] for e in evidence["selected"]] == [request.selection.excerpt]
    assert not evidence["selected"][0]["on_path"] and evidence["selected"][0]["relation"] == "uses"
    assert hidden not in str(evidence) and "NEVER-IN-OTHER-PATH" not in str(evidence)
    inputs.record(evidence)
    course.write("commit_turn", transaction_id="follow", user_message="Apply it", assistant_message="Done",
                 decision_metadata=inputs.metadata())
    archive = course.archive()
    node = archive.nodes[f"{course.lesson.id}/{branch_sequence(archive, course.lesson.id)[-1]}"]
    ref, = saved_references(node)
    assert resolve_reference(ref, archive.nodes[f"{course.lesson.id}/{source}"]) == request.selection.excerpt
    reopened = ContextPlan(archive, course.lesson.id, ChatRequest(message="Continue"))
    assert reopened.origin(node.id)["cited_modules"][0]["available"] is False
    assert "Sibling-only" not in str(reopened.evidence("premise", (), budget=4096))
    with pytest.raises(RidocV3ConflictError):
        ContextPlan(archive, course.lesson.id, request.model_copy(update={"selection":
            request.selection.model_copy(update={"lesson_id": "another-lesson"})}))


def test_whole_node_uses_saved_text_and_historical_document_is_board_scoped(tmp_path):
    course = Course(tmp_path)
    word = course.chat("Read the earlier exchange")
    change = course.chat("Make the table", document("BOARD BODY CANARY"))
    request = ChatRequest(message="Refer to my selection", selections=[
        SelectionRef(kind="chat", segment_id=word, excerpt="unverified client contents"),
        SelectionRef(kind="chat", segment_id=change, excerpt="unverified client contents"),
    ])
    prepared = request_with_authoritative_conversation(request, course.archive(), course.lesson.id)
    assert "unverified" not in str(prepared.selections)
    inputs = prepared._course_inputs
    facts = inputs.evidence(inputs.exchange_ids, 4096)
    assert "BOARD BODY CANARY" not in str(facts)
    with bind_inputs(inputs):
        assert "BOARD BODY CANARY" in str(selected_board_context())
    assert "BOARD BODY CANARY" not in str(inputs.metadata())


def test_role_budget_preserves_summary_and_recovers_an_old_parameter(tmp_path):
    course = Course(tmp_path)
    first = course.chat("The calibration factor is 惯量738")
    for i in range(18):
        course.chat(f"independent later observation {i}")
    prepared = request_with_authoritative_conversation(ChatRequest(message="Find calibration"),
                                                        course.archive(), course.lesson.id)
    inputs = prepared._course_inputs
    inputs.summary = "Keep both parts in metric units"
    from openclass_core.models import ConversationTurn
    turns = [ConversationTurn(role="assistant", content=SUMMARY + inputs.summary), *prepared.conversation]
    result = inputs.role_turns(turns, limit=12)
    assert len(result) <= 12
    assert inputs.summary in result[0].content and "惯量738" in result[0].content and first in result[0].content
    assert "independent later observation 17" in result[-1].content

def test_portable_reference_keeps_exact_unicode_range_after_save_and_reopen(tmp_path):
    from pathlib import Path
    from openclass_core.services.ridoc_v3 import read_ridoc_v3, write_ridoc_v3
    from openclass_core.services.course_context_refs import saved_references, resolve_reference
    source = Path(__file__).parent / "fixtures/course-context.ridoc"
    archive = read_ridoc_v3(source)
    saved = tmp_path / "saved.ridoc"
    write_ridoc_v3(archive, saved)
    reopened = read_ridoc_v3(saved)
    lesson = reopened.package.lesson_order[0]
    plan = ContextPlan(reopened, lesson, ChatRequest(message="use case A"))
    derived = next(n for n in plan.nodes.values() if n.transaction_id == "derived")
    ref, = saved_references(derived)
    assert ref.relation == "uses" and resolve_reference(ref, plan.nodes[ref.node_id]) == "Δp = 17 Pa "
    from openclass_core.services.ridoc_v34_references import reference_impact
    impacts = reference_impact(reopened, lesson, ref.node_id)
    assert any(row["referrer_id"] == derived.id and "course_uses" in row["roles"] for row in impacts)
    assert not any(n.transaction_id == "Assumption B has pressure 41 Pa." for n in plan.nodes.values())

def test_board_block_survives_an_unrelated_edit_and_detects_target_rewrite(tmp_path):
    from openclass_core.services.course_context_blocks import board_fingerprint
    from openclass_core.services.ridoc_workspace_store import current_branch_document
    course = Course(tmp_path)
    board = current_branch_document(course.archive(), course.lesson.id)
    block = board.content_json["content"][0]
    receipt = {"version": 1, "lesson_id": course.lesson.id, "document_id": board.id,
               "document_fingerprint": board_fingerprint(board.content_json),
               "targets": [{"path": [0], "kind": "text", "start": 0, "end": 1,
                            "node_hash": board_fingerprint(block), "block_id": "a"}]}
    identity = course.write("commit_turn", transaction_id="explain", user_message="Explain this block",
                            assistant_message="It defines our assumption.", decision_metadata={"board_reply_location": receipt})
    for i, (doc, expected) in enumerate([(document("A", "Unrelated edit"), "unchanged"),
                                          (document("Rewritten", "Unrelated edit"), "changed")]):
        course.write("commit_document", transaction_id=f"edit-{i}", document=doc)
        inputs = ContextPlan(course.archive(), course.lesson.id, ChatRequest(message="Explain again"))
        target = inputs.evidence("Explain", [identity], budget=4096)["exchanges"][0]["board_targets"]
        assert target == [{"block_id":"a", "version":receipt["targets"][0]["node_hash"], "status":expected}]
        assert "Unrelated edit" not in str(target)
