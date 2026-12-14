"""Exercise the ordinary materializer with an actual retained component and course transaction."""

import hashlib
import json
from types import SimpleNamespace

from openclass_core.models import ChatRequest, CoursePackage
from openclass_core.services.lesson_factory import create_empty_lesson, build_requirements
from openclass_core.services.rich_document import build_document
from openclass_core.services.interactive_visuals.local_presentation import add_initial_presentations
from openclass_core.services.interactive_visuals.presentation_reflection import (
    BoardPresentationPlan,
    BoardPresentationCoverage,
)
from openclass_core.services.interactive_visuals.presentation_drafting import (
    PresentationDraft,
    PresentationReview,
)
from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore
from openclass_core.services.ridoc_v3 import validate_ridoc_v3
from openclass_core.services.staged_board_assets import stage_board_assets
from test_presentation_reflection import choice


class Author:
    supports_source_visual_tools = False

    def __init__(self):
        self.calls = []

    def parse_structured(self, *, schema, **kwargs):
        self.calls.append(schema)
        values = {
            BoardPresentationPlan: {"choices": [choice(2, "echarts", "Compare observations")]},
            PresentationDraft: {
                "title": "Observed values",
                "description": "A is 3 and B is 9, in the same units.",
                "payload_json": json.dumps(
                    {
                        "xAxis": {"type": "category", "data": ["A", "B"]},
                        "yAxis": {"type": "value", "name": "count"},
                        "series": [{"type": "bar", "data": [3, 9]}],
                    }
                ),
            },
            PresentationReview: {"approved": True, "reason": "Values, labels and visible bars agree."},
            BoardPresentationCoverage: {"complete": True, "gaps": []},
        }
        return SimpleNamespace(output_parsed=values[schema])


def test_proactive_materializer_saves_reflection_and_all_resources_atomically(tmp_path):
    _round_trip(tmp_path, Author(), "Observed values", "A is 3 and B is 9, measured in the same units.")


def _round_trip(tmp_path, adapter, title, passage, *, position=-1):
    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "index.sqlite")
    lesson = create_empty_lesson(title)
    package = CoursePackage(title=title, summary="", lessons=[lesson])
    base = store.create_from_package("author", package)
    archive = store.load_archive("author", package_id=package.id)
    req = ChatRequest(message="Explain the recorded observations.", board_visual_mode="proactive")
    doc = build_document(
        title=title,
        document_id=lesson.board_document.id,
        content_text=f"# {title}\n\n{passage}",
    )
    with stage_board_assets(owner_user_id="author", archive=archive) as stage:
        requirement = build_requirements(req.message)
        result = add_initial_presentations(
            doc,
            requirement,
            req,
            owner="author",
            lesson_id=lesson.id,
            adapter=adapter,
            on_activity=None,
            is_cancelled=None,
        )
        assert result.content_json["content"][position]["type"] == "interactiveVisualBlock"
        payloads = stage.document_payloads(result)
        store.commit_turn(
            owner_user_id="author",
            package_id=package.id,
            lesson_id=lesson.id,
            expected_revision=base.revision,
            transaction_id="reflected-presentation",
            user_message=req.message,
            assistant_message="Compare the two observations.",
            document=result,
            resource_refs=list(payloads),
            asset_payloads=payloads,
        )
    reopened = store.load_archive("author", package_id=package.id)
    validate_ridoc_v3(reopened)
    assert all(
        reopened.assets[h] == v and hashlib.sha256(v).hexdigest() == h for h, v in payloads.items()
    )
    assert adapter.calls == [
        BoardPresentationPlan,
        PresentationDraft,
        PresentationReview,
        BoardPresentationCoverage,
    ]

class CapacityAuthor(Author):
    def __init__(self):
        super().__init__()
        self.gestures = []
        self.reviewed = []

    def parse_structured(self, *, schema, user_prompt, **kwargs):
        self.calls.append(schema)
        payload = json.loads(user_prompt)
        if schema is BoardPresentationPlan:
            plan = choice(2, "scene", "How do workstations and hours affect capacity?")
            plan.update(relationship="computed", adjustments=[
                {"change": "Stations", "observe": "Jobs per day", "held_fixed": ["Hours", "Rate"]},
                {"change": "Hours", "observe": "Jobs per day", "held_fixed": ["Stations", "Rate"]},
            ])
            response = {"choices": [plan]}
        elif schema is PresentationDraft:
            response = {"title": "Daily capacity", "description": "Each station handles 6 jobs per hour.",
                        "payload_json": json.dumps({"kind": "calculator", "locale": "en", "inputs": [
                            {"id": "n", "label": "Stations", "min": 1, "max": 4, "step": 1, "initial": 2},
                            {"id": "h", "label": "Hours", "min": 2, "max": 8, "step": 1, "initial": 4}],
                            "outputs": [{"label": "Jobs per day", "expression": "6*n*h", "unit": "jobs", "digits": 0}]})}
        elif schema is PresentationReview:
            self.gestures = payload["rendered"].get("interactions", [])
            self.joint = payload["rendered"]["combined"]
            response = {"approved": not payload["problem"], "reason": payload["problem"] or "Verified readings"}
        else:
            self.reviewed = payload["assembled_board"]["reading_order"]
            response = {"complete": True}
        return SimpleNamespace(output_parsed=response)


def test_two_independent_controls_persist_with_their_verified_readings(tmp_path):
    adapter = CapacityAuthor()
    _round_trip(tmp_path, adapter, "Daily capacity", "Each station handles 6 jobs per hour. Initially 2 stations work for 4 hours.")
    assert {g["name"] for g in adapter.gestures} == {"Stations", "Hours"}
    for gesture in adapter.gestures:
        held = 4 if gesture["name"] == "Stations" else 2
        assert "48 jobs" in gesture["before"]
        assert f"{int(gesture['to']) * held * 6} jobs" in gesture["after"]
    changed = [int(item["to"]) for item in adapter.joint["inputs"]]
    assert adapter.joint["after"][0]["value"] == f"{6*changed[0]*changed[1]} jobs"
    assert adapter.reviewed[-1]["kind"] == "interactiveVisualBlock"


def test_predict_before_the_answer_uses_real_feedback_and_retry(tmp_path):
    class QuizAuthor(Author):
        def parse_structured(self, *, schema, user_prompt, **kwargs):
            self.calls.append(schema)
            data = json.loads(user_prompt)
            if schema is BoardPresentationPlan:
                answer = {"choices":[choice(2,"quiz","Which labelled record is larger?")]}
            elif schema is PresentationDraft:
                answer = dict(title="Predict",description="Compare A and B.",payload_json=json.dumps({
                    "kind":"quiz","locale":"en","questions":[{"id":"q","prompt":"Which reading is larger?",
                    "choices":["A","B"],"answer":1,"explanation":"Nine exceeds three."}]}))
            elif schema is PresentationReview:
                self.proof = data["rendered"]
                answer = {"approved":True,"reason":"Checked"}
            else:
                self.order = data["assembled_board"]["reading_order"]
                answer = {"complete":True}
            return SimpleNamespace(output_parsed=answer)
    author = QuizAuthor()
    _round_trip(tmp_path,author,"Compare","A is 3 and B is 9.", position=1)
    assert author.order[1]["kind"] == "interactiveVisualBlock"
    assert "Nine exceeds" not in author.proof["initial"]["text"]
    assert [a["feedback"][0] for a in author.proof["feedback"]] == ["✗","✓"]
