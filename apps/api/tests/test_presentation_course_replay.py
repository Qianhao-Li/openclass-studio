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
    store = RidocWorkspaceStore(tmp_path / "courses", tmp_path / "index.sqlite")
    lesson = create_empty_lesson("Observed values")
    package = CoursePackage(title="Observed values", summary="", lessons=[lesson])
    base = store.create_from_package("author", package)
    archive = store.load_archive("author", package_id=package.id)
    req = ChatRequest(message="Explain the recorded observations.", board_visual_mode="proactive")
    doc = build_document(
        title="Observed values",
        document_id=lesson.board_document.id,
        content_text="# Observed values\n\nA is 3 and B is 9, measured in the same units.",
    )
    adapter = Author()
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
        assert result.content_json["content"][-1]["type"] == "interactiveVisualBlock"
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
