"""Regressions from reading saved boards. Model choices here are explicit fixtures."""

from types import SimpleNamespace
from unittest.mock import patch
import json

import pytest

from openclass_core.services.rich_document import build_document
from openclass_core.services.interactive_visuals import presentation_reflection as reflection
from openclass_core.services.interactive_visuals.presentation_data import resolve_table_chart, chart_binding
from test_presentation_reflection import context, choice


def chart(kind, labels, numbers, *, selected=None, field="Distance (m)", **extra):
    view = dict(
        table_anchor=1,
        kind=kind,
        label_column="Time (s)",
        value_column=field,
        labels=selected or labels,
        **extra,
    )
    rows = [["Time (s)", field], *[list(pair) for pair in zip(labels, numbers, strict=True)]]
    return resolve_table_chart(view, [dict(anchor=1, rows=rows)])


def test_time_and_quantity_geometry():
    for labels in (["0", "1", "10"], ["0 s", "1 s", "10 s"]):
        view = chart("line", labels, ["0", "1", "10"])
        assert view["xAxis"]["type"] == "value"
        assert view["series"][0]["data"] == [[0, 0], [1, 1], [10, 10]]
    dates = ["2026-01-01", "2026-01-03", "2026-01-31"]
    assert chart("line", dates, ["4", "6", "34"])["xAxis"]["type"] == "time"
    for labels in (["before", "after"], ["01", "02"], ["A1", "A10"]):
        assert chart("line", labels, ["4", "6"])["xAxis"]["type"] == "category"
    assert chart("bar", ["0", "1", "10"], ["1", "2", "3"])["xAxis"]["type"] == "category"
    with pytest.raises(ValueError):
        chart("line", ["0 s", "10 min"], ["4", "6"])


def test_shares_keep_the_original_denominator():
    def shares(values, **kwargs):
        return chart("pie", ["A", "B", "C"], values, field="Share (%)", **kwargs)

    assert shares(["60", "20", "20"])["series"][0]["label"]["formatter"] == "{b} {c}%"
    with pytest.raises(ValueError):
        shares(["60", "20", "20"], selected=["A", "B"])
    with pytest.raises(ValueError):
        shares(["60", "30", "20"])
    with pytest.raises(ValueError):
        chart("pie", ["A", "B", "C"], ["9", "5", "3"], selected=["A", "B"])
    assert chart("pie", ["A", "B"], ["1", "2"], field="Amount")["series"][0]["type"] == "pie"


def test_final_check_uses_changed_evidence_and_does_not_edit_again():
    doc = build_document(
        title="Course", content_text="Observations.\n\nThe quantity changes at a constant rate."
    )
    responses = []

    class Review:
        def parse_structured(self, *, schema, user_prompt, **kwargs):
            data = json.loads(user_prompt)
            responses.append(schema.__name__)
            if schema is reflection.BoardPresentationPlan:
                value = {"choices": []}
            elif schema is reflection.BoardPresentationCoverage:
                value = {
                    "complete": False,
                    "observations": [dict(goal=1, anchor=2, result="missing", evidence="No figure")],
                    "gaps": [dict(**choice(2, "scene", "Compare the readings"), outline_goal=1)],
                }
            else:
                assert data["retained"][0]["representation"]["readings"] == [1, 10]
                assert data["assembled_board"]["reading_order"][-1]["component_id"] == "new"
                value = {"observations": [dict(goal=1, anchor=2, result="readable", evidence="1 and 10")]}
            return SimpleNamespace(output_parsed=value)

    def draw(*_):
        return {
            "type": "interactiveVisualBlock",
            "attrs": {"componentId": "new", "title": "Data", "artifactHash": "0" * 64},
        }, {"readings": [1, 10]}

    with patch.object(reflection.ai_usage_logger, "log_event") as log:
        saved = reflection.reflect_presentations(
            doc,
            context=context(doc),
            capabilities={"scene": "diagram"},
            render=draw,
            allowed=lambda *_: True,
            adapter=Review(),
            owner="a",
            lesson_id="b",
            outline=[{"observation": "Read the change"}],
        )
    assert len(saved.content_json["content"]) == 3
    assert len(responses) == 3
    report = log.call_args.kwargs["observation_delivery"][0]
    assert (report["initial_review"], report["review"]) == ("missing", "readable")


def test_related_inputs_merge_only_with_shared_model_and_permitted_scope():
    from openclass_core.services.interactive_visuals.presentation_interaction import coordinated_choices

    def plan(i, name, model):
        return reflection.PresentationChoice(
            **choice(i, "calculator", "Read the output"),
            outline_goal=i,
            model_id=model,
            relationship="computed",
            adjustments=[dict(change=name, observe="Total", held_fixed=["unit rate"])],
        )

    a, b = plan(1, "Duration", "production"), plan(2, "Stations", "production")
    for pair in ([a, plan(2, "Stations", "sales")], [a, b.model_copy(update={"model_id": None})]):
        assert len(coordinated_choices(pair, {1: 1, 2: 1}, lambda *_: True)) == 2
    assert len(coordinated_choices([a, b], {1: 1, 2: 2}, lambda *_: True)) == 2
    assert len(coordinated_choices([a, b], {1: 1, 2: 1}, lambda *_: False)) == 2
    (merged,) = coordinated_choices([a, b], {1: 1, 2: 1}, lambda *_: True)
    assert merged.evidence == [1, 2] and len(merged.adjustments) == 2
    assert merged.linked_goals == [2]


def test_measured_and_share_views_follow_revised_cells():
    from openclass_core.services.interactive_visuals.chart_semantics import update_special_chart
    from copy import deepcopy

    old = ("Distance", ["0", "1", "10"], [0, 1, 10])
    new = ("Distance", ["0", "2", "10"], [0, 2, 10])
    raw = chart("line", old[1], [str(n) for n in old[2]])
    updated = deepcopy(raw)
    assert update_special_chart(raw, updated, old, new, "m", 3)
    assert updated["series"][0]["data"] == [[0, 0], [2, 2], [10, 10]]
    a = ("Share", ["A", "B", "C"], [60, 20, 20])
    b = ("Share", ["C", "B", "A"], [25, 20, 55])
    original = chart("pie", a[1], ["60", "20", "20"], field="Share (%)")
    revised = deepcopy(original)
    assert update_special_chart(original, revised, a, b, "%", 3)
    assert revised["series"][0]["data"][0] == {"name": "C", "value": 25}
    with pytest.raises(ValueError):
        update_special_chart(original, revised, a, b, "%", 4)
    with pytest.raises(ValueError):
        update_special_chart(original, revised, a, ("Share", a[1], [55, 20, 20]), "%", 3)
    table = build_document(
        title="Shares", content_text="|Source|Share (%)|\n|---|---|\n|A|60|\n|B|20|\n|C|20|"
    )
    _, binding = chart_binding(
        table.content_json["content"][0],
        dict(table_anchor=1, kind="pie", label_column="Source", value_column="Share (%)", labels=a[1]),
        "table",
    )
    assert binding["unit"] == "%" and len(binding["points"]) == 3


def test_process_without_independent_controls_and_prediction_have_different_actions():
    from openclass_core.services.interactive_visuals.presentation_interaction import interaction_choice

    caps = {"experiment": "timeline", "scene": "structure", "quiz": "predict"}
    goal = [{"needs_process": True}]
    plan = reflection.PresentationChoice(**choice(1, "scene", "Intermediate location"), outline_goal=1)
    assert interaction_choice(plan, goal, {}, caps).choice == "experiment"
    assert interaction_choice(plan, [], {}, caps).choice == "scene"
    assert interaction_choice(plan.model_copy(update={"choice": "quiz"}), goal, {}, caps).choice == "quiz"


def test_unavailable_recheck_cannot_invent_a_success_or_lose_the_board():
    doc = build_document(title="Values", content_text="A and B differ.")

    class Reviewer:
        def parse_structured(self, *, schema, **kwargs):
            if schema is reflection.BoardPresentationPlan:
                return SimpleNamespace(output_parsed={"choices": []})
            if schema is reflection.BoardPresentationCoverage:
                return SimpleNamespace(
                    output_parsed={
                        "complete": False,
                        "observations": [dict(goal=1, anchor=1, result="missing", evidence="No diagram")],
                        "gaps": [dict(**choice(1, "scene", "Compare"), outline_goal=1)],
                    }
                )
            raise TimeoutError

    def draw(*_):
        return {
            "type": "interactiveVisualBlock",
            "attrs": {"componentId": "new", "title": "Diagram", "artifactHash": "b" * 64},
        }, {}

    with patch.object(reflection.ai_usage_logger, "log_event") as log:
        saved = reflection.reflect_presentations(
            doc,
            context=context(doc),
            capabilities={"scene": "diagram"},
            render=draw,
            allowed=lambda *_: True,
            adapter=Reviewer(),
            owner="a",
            lesson_id="b",
            outline=[{}],
        )
    assert len(saved.content_json["content"]) == 2
    assert log.call_args.kwargs["observation_delivery"][0]["review"] == "unassessed"


def test_summary_distinguishes_failed_repairs_from_unmeasured_history():
    from pathlib import Path
    from runpy import run_path

    score = run_path(str(Path(__file__).parents[3] / "scripts" / "score-board-presentations.py"))["score"]
    sample = dict(
        event_type="board_presentation_reflection",
        payload=dict(
            status="completed",
            observation_delivery=[
                dict(review="readable"),
                dict(
                    initial_review="missing",
                    review="explained",
                    revised=True,
                    task="vary",
                    interactive=True,
                    operated=True,
                ),
                dict(initial_review="missing", review="missing", revised=True),
                dict(initial_review="readable", review="unassessed", revised=True),
            ],
        ),
    )
    summary = score([sample, dict(event_type="other")])
    assert summary["counts"]["goals"] == 4
    assert summary["counts"]["initial_unknown"] == 1
    assert summary["counts"]["repaired"] == 1
    assert summary["counts"]["finally_answerable"] == 2
    assert summary["by_task"]["vary"]["interactive_evidenced"] == 1
