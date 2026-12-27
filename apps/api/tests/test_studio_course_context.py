import json
from types import SimpleNamespace

from openclass_core.models import AIModelSelection, ChatRequest, TurnDecision
from openclass_core.services import chat_service, chat_turn_gate, workspace_state
from openclass_core.services.course_context_refs import saved_references
from openclass_core.services.course_store import SqliteCourseStore
from test_ridoc_learning_sequence import Course


def test_studio_chat_recalls_parameter_outside_summary_after_reopen(tmp_path, monkeypatch):
    course = Course(tmp_path)
    monkeypatch.setenv("OPENCLASS_COURSE_STORE_MODE", "ridoc_required")
    monkeypatch.setattr(workspace_state, "DATABASE_PATH", course.store.database_path)
    monkeypatch.setattr(workspace_state, "STORE", SqliteCourseStore(course.store.database_path))
    monkeypatch.setattr(workspace_state, "RIDOC_WORKSPACE_STORE", course.store)
    original = course.chat("The torsion index is QX-184.")
    for i in range(12):
        course.chat("Discussion " + str(i) + " unrelated material" * 24)

    class Transport:
        context_window = 4096
        supports_live_web_search = False
        summaries = 0
        answers = []

        def parse_structured(self, **kwargs):
            return SimpleNamespace(activity=[], output_parsed=TurnDecision(intent="ordinary_chat", reason="follow-up"))

        def complete_text(self, *, user_prompt, **kwargs):
            payload = json.loads(user_prompt)
            if "earlier_summary" in payload:
                self.summaries += 1
                return SimpleNamespace(activity=[], output_text="The course discussed calibration.")
            self.answers.append(payload["conversation"])
            return SimpleNamespace(activity=[], output_text="Read from the original question.")

    adapter = Transport()
    selection = AIModelSelection(provider="openai_codex", model="fixture", access_method="chatgpt_subscription")
    monkeypatch.setattr(chat_turn_gate, "resolve_text_model_selection", lambda *args, **kwargs: selection)
    monkeypatch.setattr(chat_turn_gate, "build_ai_execution_adapter", lambda *args, **kwargs: adapter)
    def send(key):
        req = ChatRequest(message="Find the torsion index", session_id="local", turn_id=key, input_event_id=key,
                          expected_ridoc_revision=course.archive().revision.value)
        return chat_service.process_chat_on_lesson(course.lesson.id, req, user_id="owner")
    assert send("read-index").chatbot_message
    count = adapter.summaries
    assert count > 0 and "QX-184" in str(adapter.answers[-1])
    committed = next(n for n in course.archive().nodes.values() if n.transaction_id == "read-index")
    assert any(ref.node_id == original for ref in saved_references(committed))
    chat_service._clear_idempotency_state_for_tests()
    assert send("reopen-index").chatbot_message and "QX-184" in str(adapter.answers[-1])
    assert adapter.summaries <= count + 1
