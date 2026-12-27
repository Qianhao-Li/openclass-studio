"""Bounded teaching workspaces: real document and browser checks, scripted model decisions."""
import json
from types import SimpleNamespace

import pytest

from openclass_core.services.codex_app_server import CodexTurnCancelledError
from openclass_core.services.rich_document import build_document
from openclass_core.services.teaching_agent.runner import Step, enabled, run
from openclass_core.services.teaching_agent.tasks import consultation, investigate, review_writing
from openclass_core.services.teaching_agent.workspace import Workspace


class Script:
    teaching_agent = True

    def __init__(self, actions):
        self.actions = iter(actions)
        self.payloads = []

    def parse_structured(self, **options):
        assert options["schema"] is Step
        self.payloads.append(json.loads(options["user_prompt"]))
        tool, args = next(self.actions)
        return SimpleNamespace(output_parsed=Step(calls=[dict(tool=tool, arguments_json=json.dumps(args))]))


def test_read_only_and_citations_are_verified():
    doc = build_document(title="Lesson", content_text="First definition.\n\nA consequence.")
    focus = SimpleNamespace(excerpt="A consequence.")
    adapter = Script([
        ("apply_patch", {"version": 0, "before": "A", "after": "The"}),
        ("deliver_candidate", {"version": 0, "passages": [1]}),
        ("find_passages", {"query": "definition"}),
        ("read_passage", {"number": 1}),
        ("deliver_candidate", {"version": 0, "passages": [1]}),
    ])
    result = investigate(adapter, doc, focus, "Check the definition")
    assert result["passages"][0]["text"] == "First definition."
    assert {x["name"] for x in adapter.payloads[0]["tools"]}.isdisjoint({"apply_patch", "read_source"})
    assert adapter.payloads[1]["observations"][0]["result"]["error"] == "unavailable_tool"
    assert adapter.payloads[2]["observations"][-1]["result"]["error"] == "unread_passage"


def test_only_this_turn_can_request_lesson_lookup(monkeypatch):
    decision = SimpleNamespace(consult_lesson="Check earlier definitions")
    assert consultation(decision, "Check earlier definitions before explaining.")
    assert not consultation(decision, "Use only my highlight.")
    assert not consultation(SimpleNamespace(), "Only explain this.")
    monkeypatch.setenv("OPENCLASS_TEACHING_WORKSPACE", "edit")
    assert enabled(Script([]), "edit") and not enabled(Script([]), "read")


def test_render_and_repair_on_new_draft_version():
    work = Workspace(goal="Check", target="one", draft="old[^1]\n\n[^1]: Lesson")
    assert work.act("apply_patch", dict(version=0, before="old[^1]",after="new"))["error"] == "protected_content_or_format"
    assert work.act("apply_patch", dict(version=0, before="old",after="new"))["version"] == 1
    assert work.act("apply_patch", dict(version=0, before="new",after="next"))["error"] == "stale_draft"
    assert "new" in work.act("inspect_draft", {})["diff"]
    assert work.act("check_draft", {})["render"] == "measured"
    assert work.act("deliver_candidate", {"version": 1})["candidate_received"]
    assert work.act("apply_patch", dict(version=1,before="new",after="bad"))["error"] == "task_closed"


def test_cancel_and_ambiguous_mutation():
    stopped = False
    work = Workspace(goal="Fix", target="", draft="x\n\nx", cancelled=lambda: stopped)
    assert work.act("apply_patch", dict(version=0, before="x", after="y"))["error"]=="ambiguous_or_missing"
    assert work.act("apply_patch", dict(version=0, before="x\n\n", after="y\n\n"))["changed"]
    stopped = True
    with pytest.raises(CodexTurnCancelledError):
        work.act("deliver_candidate", {"version":1})
    assert work.submission is None


def test_whole_draft_revisits_actual_output():
    adapter = Script([
        ("calculate", {"expression":"1.5 * (2 + 4)"}),
        ("apply_patch", {"version":0,"before":"8","after":"9"}),
        ("inspect_draft",{}),
        ("deliver_candidate",{"version":1})])
    req = SimpleNamespace(source_document_path=None, image_inputs=[], requirement=SimpleNamespace(learning_goal="Multiply"),
                          teaching_plan="Explain")
    turn = object()
    assert review_writing(adapter, req, (turn,"Total 8."), activity=None, cancelled=None) == (turn,"Total 9.")
    assert adapter.payloads[1]["observations"][0]["result"]["result"]=="9"
    assert "Total 9." in adapter.payloads[-1]["observations"][-1]["result"]["diff"]


def test_repeated_calls_return_results_until_the_model_finishes(monkeypatch):
    monkeypatch.setenv("OPENCLASS_TEACHING_MODEL_CALLS", "4")
    work = Workspace(goal="x", target="x", draft="one")
    adapter = Script([("calculate", {"expression": "foo()"})] * 26 +
                     [("deliver_candidate", {"version": 0})])
    assert run(adapter, work)
    assert work.version == 0 and len(work.calls) == 27
    assert adapter.payloads[-1]["observations"][-1]["result"]["error"] == "invalid_arithmetic"


@pytest.mark.parametrize("expression", ["2**1000", "1/0", "9e999999", "open('file')","[2]"])
def test_bounded_calculation(expression):
    work = Workspace(goal="x",target="")
    assert work.act("calculate", {"expression":expression})["error"]=="invalid_arithmetic"
