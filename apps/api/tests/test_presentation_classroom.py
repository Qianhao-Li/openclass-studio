"""Reader-level checks for the writer's scoped, composed draft."""

import json
from types import SimpleNamespace

import pytest

from openclass_core.services.interactive_visuals.presentation_planning import PresentationGoal, writer_outline
from openclass_core.services.interactive_visuals.presentation_reflection import (
    BoardPresentationPlan, BoardPresentationCoverage, reflect_presentations,
)
from openclass_core.services.rich_document import build_document
from test_presentation_reflection import choice, context


def moment(task):
    return PresentationGoal(
        step="Compare observed readings", observation="Which period had the largest increase?",
        preferred_form="labelled chart", alternative="exact values in a table",
        check="Read two consecutive full periods", moment={
            "reading_task": task, "initial_view": "The first complete reporting period",
            "action": "Compare complete periods", "outcome": "The later reading is larger",
            "basis": "The supplied counts", "placement": "Beside the conclusion",
        },
    ).model_dump(mode="json", exclude_defaults=True)


@pytest.mark.parametrize("task, expected", [("trend", "echarts"), ("lookup", None), ("explain", None)])
def test_selection_follows_the_reading_task_and_the_review_sees_its_result(task, expected):
    doc = build_document(title="Records", content_text=(
        "# Observations\n\n| Period | Completed |\n|---|---|\n| First | 12 |\n| Second | 19 |\n| Partial | 7 |"
    ))
    goal = moment(task)
    assert goal["moment"]["placement"] in writer_outline([goal])
    cases, review_results = [], []
    selection = {"table_anchor": 2, "kind": "bar", "label_column": "Period",
                 "value_column": "Completed", "labels": ["First", "Second"], "unit": ""}
    class Adapter:
        def parse_structured(self, *, schema, user_prompt, **kwargs):
            data = json.loads(user_prompt)
            if schema is BoardPresentationPlan:
                return SimpleNamespace(output_parsed={"choices": [{
                    **choice(2, "existing", "Which period was larger?"), "outline_goal": 1,
                    "existing_anchor": 2, "table_view": selection,
                }]})
            assert schema is BoardPresentationCoverage
            reading = data["assembled_board"]
            assert [x["width"] for x in reading["layout"]["viewports"]][-1] == 360
            assert [r["kind"] for r in reading["reading_order"]] == (
                ["heading", "table", "interactiveVisualBlock"] if expected else ["heading", "table"]
            )
            assert data["blocks"][1]["rows"][-1] == ["Partial", "7"]
            review_results.append(True)
            return SimpleNamespace(output_parsed={"complete": True, "observations": [
                {"goal": 1, "anchor": 2, "result": "readable", "evidence": "12 and 19"}]})
    def draw(plan, evidence):
        cases.append(plan.choice)
        return {"type": "interactiveVisualBlock", "attrs": {"componentId": "comparison",
                "artifactHash": "a"*64, "title": "Complete periods"}}, {"table_selection": selection}
    result = reflect_presentations(doc, context=context(doc), capabilities={"echarts": "magnitudes"},
        allowed=lambda *args: True, render=draw, adapter=Adapter(), owner="author", lesson_id="lesson", outline=[goal])
    assert review_results == [True]
    assert cases == ([expected] if expected else [])
    assert [n["type"] for n in result.content_json["content"]].count("interactiveVisualBlock") == int(bool(expected))


def test_review_can_move_a_verified_figure_before_the_explanation_without_regeneration():
    doc = build_document(title="Direction", content_text="First view.\n\nMechanism.\n\nConclusion.")
    rendered, reviews = [], []
    class Adapter:
        def parse_structured(self, *, schema, user_prompt, **kwargs):
            if schema is BoardPresentationPlan:
                return SimpleNamespace(output_parsed={"choices": [choice(3, "scene", "Initial orientation")]})
            reading = json.loads(user_prompt)["assembled_board"]
            reviews.append(reading["reading_order"][-1]["component_id"])
            return SimpleNamespace(output_parsed={"complete": False, "revisions": [
                {"component_id": "scene-one", "reason": "The explanation uses the diagram earlier.",
                 "move_to": 2, "position": "before"}]})
    def draw(plan, evidence):
        rendered.append(plan.anchor)
        return {"type": "interactiveVisualBlock", "attrs": {"componentId": "scene-one",
                "artifactHash": "b"*64, "title": "Orientation"}}, {}
    result = reflect_presentations(doc, context=context(doc), capabilities={"scene": "geometry"},
        allowed=lambda *args: True, render=draw, adapter=Adapter(), owner="author", lesson_id="lesson")
    assert reviews == ["scene-one"] and rendered == [3]
    assert result.content_json["content"][1]["attrs"]["componentId"] == "scene-one"


def test_computed_and_spatial_relationships_choose_different_supported_controls():
    from openclass_core.services.interactive_visuals.presentation_reflection import PresentationChoice
    from openclass_core.services.interactive_visuals.presentation_interaction import interaction_choice

    caps = {"experiment": "spatial movement", "calculator": "dependent readings"}
    for relationship, selected in [("computed", "calculator"), ("spatial", "experiment"), ("process", "experiment")]:
        plan = PresentationChoice(**choice(1, "scene", "Observed change"), relationship=relationship,
                                  adjustments=[{"change": "input", "observe": "outcome"}])
        assert interaction_choice(plan, [], {}, caps).choice == selected
