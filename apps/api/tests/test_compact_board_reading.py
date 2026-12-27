import pytest

from openclass_core.services.blank_board_intake import BlankBoardTurnDecision, evaluate_blank_board_decision
from openclass_core.services.board_heading_outline import build_board_heading_teaching_units
from openclass_core.services.compact_board_reading import prepare_compact_answer
from openclass_core.services.rich_document import build_document, document_to_markdown


def frozen_request(topic, single_sentence=False):
    decision = BlankBoardTurnDecision(
        intent="learning_need", teaching_type="knowledge_point", learning_content=topic,
        content_is_specific=True, chatbot_message="Ready.", reason="Focused request.",
        teaching_plan="Answer the supplied question.", single_sentence=single_sentence,
    )
    return evaluate_blank_board_decision(decision, previous_requirement=None).requirement


def test_single_sentence_written_as_a_heading_is_an_authorizable_paragraph():
    requirement = frozen_request("How long is the journey?", single_sentence=True)
    original = build_document(title="Journey", content_text="# The journey takes **two hours**.")
    prepared, goal = prepare_compact_answer(original, requirement)
    previous = original.content_json["content"][0]
    assert requirement.output_preference == "single_sentence" and goal == requirement.learning_content
    assert previous["type"] == "heading"
    assert prepared.content_json["content"] == [{"type": "paragraph", "content": previous["content"]}]
    units, _ = build_board_heading_teaching_units(document_to_markdown(prepared))
    assert len(units) == 1 and "two hours" in units[0].board_excerpt


@pytest.mark.parametrize(("wording", "body"), [
    ("Read a quotation that says ‘use one sentence’", "# The quotation"),
    ("Write a lesson, with a one-sentence introduction", "# Introduction\n\nA sentence.\n\n## Results\n\nThe results."),
    ("Explain a sequence using only text", "An explanation without figures."),
])
def test_partial_quoted_and_plain_instructions_preserve_their_board_shape(wording, body):
    original = build_document(title="Lesson", content_text=body)
    prepared, goal = prepare_compact_answer(original, frozen_request(wording))
    assert prepared is original and goal == ""


def test_plain_single_sentence_body_keeps_its_existing_document():
    requirement = frozen_request("What is the reading?", single_sentence=True)
    original = build_document(title="Reading", content_text="The display reads 12 V.")
    prepared, goal = prepare_compact_answer(original, requirement)
    assert prepared is original and goal == requirement.learning_content
