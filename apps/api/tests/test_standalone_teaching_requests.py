import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from openclass_core.models import AIModelSelection, ChatRequest
from openclass_core.services import chat_turn_gate


@pytest.mark.parametrize("case", json.loads((Path(__file__).parent/"fixtures"/"standalone_teaching_requests.json").read_text()))
def test_standalone_question_needs_a_current_teaching_instruction(monkeypatch, case):
    parsed = {
        "intent": "learning_need", "learning_flow": "teach", "explicit_teaching_request": True,
        "teaching_request_phrase": case["phrase"], "board_input_basis": "self_contained_concept",
        "concept_observation": {"subject": case["subject"], "question": "What changes?"},
        "reason": "Check the current request.",
    }
    model = AIModelSelection(provider="openai_codex", model="test-model", access_method="chatgpt_subscription")
    result = SimpleNamespace(output_parsed=parsed, activity=[])
    adapter = SimpleNamespace(parse_structured=lambda **_: result)
    monkeypatch.setattr(chat_turn_gate, "resolve_text_model_selection", lambda *a, **k: model)
    monkeypatch.setattr(chat_turn_gate, "build_ai_execution_adapter", lambda *a, **k: adapter)
    gate = chat_turn_gate.evaluate_turn_gate(ChatRequest(message=case["message"]), lesson_id="lesson", user_id="user")
    assert gate.decision.learning_flow == "teach"
    assert gate.decision.explicit_teaching_request is case["explicit"]
