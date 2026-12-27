"""Source figure authoring keeps the learner's model and cancellation on long diagram drafts."""
from time import monotonic
from types import SimpleNamespace

import pytest

from openclass_core.services.ai_call_budget import AICallBudget, bind_ai_call_budget
from openclass_core.services.ai_execution_adapter import PiAIExecutionAdapter
from openclass_core.services.original_visual_groups import GroupRedrawDraft
from openclass_core.services.original_visual_preparation import AssessedVisualInspection, OriginalVisualReview
from openclass_core.services import pi_agent_runtime


@pytest.mark.parametrize(("schema", "expected"), [
    (AssessedVisualInspection, True),
    (GroupRedrawDraft, True),
    (OriginalVisualReview, False),
])
def test_source_figure_authoring_uses_board_call_lifetime(monkeypatch, schema, expected):
    adapter = PiAIExecutionAdapter(owner_user_id="owner", provider="openai_codex",
                                   model="gpt-6-astra", reasoning_effort="max")
    captured = {}
    def parse(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(output_parsed={}, activity=[])
    monkeypatch.setattr(adapter._client, "parse", parse)
    def cancelled():
        return False
    adapter.parse_structured(system_prompt="Check a diagram", user_prompt="{}", schema=schema, is_cancelled=cancelled)
    assert captured.get("long_running", False) is expected
    assert captured["is_cancelled"] is cancelled and captured["schema"] is schema


def test_figure_call_outlives_ten_minutes_but_respects_an_explicit_budget(monkeypatch):
    monkeypatch.delenv("OPENCLASS_PI_REQUEST_TIMEOUT_SECONDS", raising=False)
    assert pi_agent_runtime._pi_request_timeout_seconds(long_running=True) is None
    assert pi_agent_runtime._pi_request_timeout_seconds() == 600
    with bind_ai_call_budget(AICallBudget(monotonic()+45, 4096, 16000)):
        assert 0 < pi_agent_runtime._pi_request_timeout_seconds(long_running=True) <= 45
