import json
from types import SimpleNamespace

import pytest

from openclass_core.services.rich_document import build_document
from openclass_core.services.interactive_visuals.presentation_reflection import (
    BoardPresentationPlan,
    BoardPresentationCoverage,
    context_for,
    reflect_presentations,
)
from openclass_core.services.interactive_visuals.presentation_intent import section_level, ordinal


def choice(anchor, renderer, observation, *, evidence=None, position="after"):
    return dict(
        anchor=anchor,
        position=position,
        evidence=evidence or [anchor],
        observation=observation,
        alternatives=["Written explanation", "Visible relationship"],
        choice=renderer,
        rationale="Expose the relationship discussed here.",
        instruction="Depict exactly the supplied objects and quantities.",
    )


class Planner:
    def __init__(self, choices, gaps=()):
        self.choices, self.gaps, self.calls = choices, list(gaps), []

    def parse_structured(self, *, schema, user_prompt, **kwargs):
        self.calls.append((schema, json.loads(user_prompt)))
        value = (
            {"choices": self.choices}
            if schema is BoardPresentationPlan
            else {"complete": not self.gaps, "gaps": self.gaps}
        )
        return SimpleNamespace(output_parsed=value)


def context(doc, before=None):
    return context_for(
        doc,
        before.content_json["content"] if before else [],
        section_level,
        ordinal,
        lambda node: {"description": node["attrs"]["title"]},
        new_board=before is None,
    )


def run(doc, adapter, *, before=None, allowed=lambda *args: True, render=None, cancelled=None):
    def draw(plan, evidence):
        return {
            "type": "interactiveVisualBlock",
            "attrs": {
                "title": plan.observation,
                "componentId": "test-" + plan.observation,
                "artifactHash": "a" * 64,
            },
        }, {"observable": plan.observation}

    return reflect_presentations(
        doc,
        context=context(doc, before),
        capabilities={
            "scene": "Relationship",
            "experiment": "Process",
            "echarts": "Values",
            "mermaid": "Flow",
        },
        allowed=allowed,
        render=render or draw,
        adapter=adapter,
        owner="author",
        lesson_id="lesson",
        is_cancelled=cancelled,
    )


def test_multiple_distinct_representations_follow_their_supporting_passages():
    doc = build_document(
        title="Analysis",
        content_text=(
            "# Analysis\n\nValues rose from 3 to 9 across two periods.\n\n"
            "The total 10 comprises 4 from A and 6 from B.\n\n"
            "A supplies B and B supplies C."
        ),
    )
    result = run(
        doc,
        Planner(
            [
                choice(2, "echarts", "Growth"),
                choice(3, "echarts", "Shares"),
                choice(4, "mermaid", "Dependency"),
            ]
        ),
    )
    assert [b["type"] for b in result.content_json["content"]] == [
        "heading",
        "paragraph",
        "interactiveVisualBlock",
        "paragraph",
        "interactiveVisualBlock",
        "paragraph",
        "interactiveVisualBlock",
    ]
    assert [
        n for n in result.content_json["content"] if n["type"] != "interactiveVisualBlock"
    ] == doc.content_json["content"]


def test_process_can_precede_its_formula_and_coexist_with_a_structure_view():
    doc = build_document(
        title="Process",
        content_text="# Process\n\nAn object changes position continuously.\n\n$$\nx = vt\n$$",
    )
    before_formula = choice(
        3, "experiment", "Observe position through time", evidence=[2, 3], position="before"
    )
    layout = choice(2, "scene", "Identify the direction", evidence=[2, 3])
    out = run(doc, Planner([before_formula, layout])).content_json["content"]
    assert out[-2]["type"] == "interactiveVisualBlock" and out[-1]["type"] == "blockMath"
    assert sum(n["type"] == "interactiveVisualBlock" for n in out) == 2


def test_coverage_review_can_add_a_different_missing_observation():
    doc = build_document(
        title="Structure", content_text="# Structure\n\nA interacts with B, and their distances change."
    )
    adapter = Planner(
        [choice(2, "scene", "Relative placement")], [choice(2, "experiment", "Changing distance")]
    )
    result = run(doc, adapter)
    assert len(result.content_json["content"]) == 4
    assert adapter.calls[1][1]["retained"][0]["observation"] == "Relative placement"


def test_correct_text_only_decision_preserves_the_document():
    doc = build_document(title="Result", content_text="The journey takes two hours.")
    assert run(doc, Planner([choice(1, "text", "Read the duration")])) is doc


def test_plain_sections_and_out_of_scope_anchors_cannot_receive_visuals():
    before = build_document(title="Board", content_text="Retained earlier content.\n\nOld explanation.")
    after = build_document(title="Board", content_text="Retained earlier content.\n\nNew explanation.")
    attempted = [
        choice(1, "scene", "Untouched"),
        choice(2, "scene", "Restricted"),
        choice(300, "scene", "Absent"),
    ]
    assert run(after, Planner(attempted), before=before, allowed=lambda *args: False) is after


def test_partial_edit_keeps_other_blocks_byte_for_byte():
    before = build_document(title="Board", content_text="Retained earlier content.\n\nOld explanation.")
    after = build_document(title="Board", content_text="Retained earlier content.\n\nNew explanation.")
    result = run(
        after,
        Planner([choice(1, "scene", "Untouched"), choice(2, "scene", "New explanation")]),
        before=before,
    )
    assert len(result.content_json["content"]) == 3
    assert result.content_json["content"][:2] == after.content_json["content"]


def test_render_failure_preserves_other_verified_visuals():
    doc = build_document(title="Two steps", content_text="First explanation.\n\nSecond explanation.")

    def draw(plan, evidence):
        if plan.anchor == 2:
            raise ValueError("Invalid diagram")
        return {
            "type": "interactiveVisualBlock",
            "attrs": {
                "title": "Verified",
                "componentId": "test-" + plan.observation,
                "artifactHash": "a" * 64,
            },
        }, {"verified": True}

    result = run(doc, Planner([choice(1, "scene", "First"), choice(2, "scene", "Second")]), render=draw)
    assert [x["type"] for x in result.content_json["content"]] == [
        "paragraph",
        "interactiveVisualBlock",
        "paragraph",
    ]


def test_cancellation_does_not_return_a_partial_document():
    doc = build_document(title="Two steps", content_text="First explanation.\n\nSecond explanation.")
    stopped = False

    def draw(plan, evidence):
        nonlocal stopped
        stopped = True
        return {"type": "interactiveVisualBlock", "attrs": {"title": "Uncommitted"}}, {}

    with pytest.raises(ValueError, match="cancelled"):
        run(doc, Planner([choice(1, "scene", "First")]), render=draw, cancelled=lambda: stopped)


def test_existing_representation_is_part_of_the_review_context():
    doc = build_document(
        title="Content",
        content_json={
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "An explanation."}]},
                {
                    "type": "interactiveVisualBlock",
                    "attrs": {"componentId": "old", "artifactHash": "a" * 64, "title": "Retained plot"},
                },
            ],
        },
    )
    adapter = Planner([choice(1, "existing", "Covered by the retained plot", evidence=[1, 2])])
    assert run(doc, adapter) is doc
    assert adapter.calls[0][1]["blocks"][1]["representation"]["description"] == "Retained plot"


def test_edit_sends_only_authorized_content_to_planning_and_review():
    original = build_document(
        title="Board", content_text="# Private heading\n\nPRIVATE_NEIGHBOR\n\nOld target."
    )
    edited = build_document(
        title="Board", content_text="# Private heading\n\nPRIVATE_NEIGHBOR\n\nNew target."
    )
    ctx = context_for(
        edited,
        original.content_json["content"],
        section_level,
        ordinal,
        lambda _: {},
        new_board=False,
        authorized_span=(edited, [2]),
    )
    adapter = Planner([choice(3, "scene", "Show the changed target", evidence=[2, 3])])
    result = reflect_presentations(
        edited,
        context=ctx,
        capabilities={"scene": "Spatial relation"},
        render=lambda *_: pytest.fail("Out-of-scope evidence was used"),
        allowed=lambda *_: True,
        adapter=adapter,
        owner="author",
        lesson_id="lesson",
    )
    assert result is edited and len(adapter.calls) == 2
    assert all(
        "PRIVATE_NEIGHBOR" not in str(payload) and "Private heading" not in str(payload)
        for _, payload in adapter.calls
    )


def test_checked_replacement_is_local_and_declined_replacement_preserves_verified_figure():
    class Reviewer(Planner):
        def parse_structured(self, *, schema, user_prompt, **kwargs):
            if schema is not BoardPresentationCoverage:
                return super().parse_structured(schema=schema, user_prompt=user_prompt, **kwargs)
            return SimpleNamespace(
                output_parsed={
                    "complete": False,
                    "revisions": [
                        {
                            "component_id": "v2",
                            "reason": "Improve the first case",
                            "replacement": choice(2, "scene", "Corrected"),
                        },
                        {
                            "component_id": "v3",
                            "reason": "Try another representation",
                            "replacement": choice(3, "scene", "Unavailable"),
                        },
                    ],
                }
            )

    doc = build_document(title="Board", content_text="# Board\n\nA moves.\n\nB rotates.")
    adapter = Reviewer([choice(2, "scene", "First"), choice(3, "scene", "Second")])

    def render(plan, evidence):
        if plan.observation == "Unavailable":
            raise ValueError("Unverified")
        return {
            "type": "interactiveVisualBlock",
            "attrs": {
                "title": plan.observation,
                "componentId": f"v{plan.anchor}",
                "artifactHash": "a" * 64,
            },
        }, {"title": plan.observation}

    result = run(doc, adapter, render=render)
    assert [
        n["attrs"]["title"]
        for n in result.content_json["content"]
        if n["type"] == "interactiveVisualBlock"
    ] == ["Corrected", "Second"]


def test_native_chart_uses_actual_table_cells_and_rejects_ambiguous_categories():
    from openclass_core.services.interactive_visuals.presentation_data import (
        resolve_table_chart,
        chart_binding,
    )

    evidence = [
        {
            "anchor": 3,
            "rows": [["period", "amount (USD)"], ["2022", "3"], ["2023", "7"], ["Q1 only", "2"]],
        }
    ]
    payload = {
        "table_anchor": 3,
        "kind": "bar",
        "label_column": "period",
        "value_column": "amount (USD)",
        "labels": ["2022", "2023"],
        "unit": "USD",
    }
    option = resolve_table_chart(payload, evidence)
    assert option["series"][0]["data"] == [3, 7] and option["xAxis"]["data"] == ["2022", "2023"]
    doc = build_document(
        title="Data",
        content_text="| period | amount (USD) |\n|---|---|\n| 2022 | 3 |\n| 2023 | 7 |\n| Q1 only | 2 |",
    )
    table = doc.content_json["content"][0]
    linked, binding = chart_binding(table, payload, "sample")
    assert len(binding["points"]) == 2 and linked != table and binding["unit"] == "USD"
    evidence[0]["rows"].append(["2022", "4"])
    with pytest.raises(ValueError):
        resolve_table_chart(payload, evidence)


def test_prewrite_decisions_are_in_the_writers_brief_and_the_whole_board_review():
    from openclass_core.services.interactive_visuals.presentation_planning import (
        BoardPresentationOutline,
        plan_outline,
        writer_outline,
    )

    observations = [
        {
            "step": "Movement",
            "observation": "Where is the object halfway through?",
            "preferred_form": "playable process before the equation",
            "alternative": "two stills",
            "check": "The midpoint of the trajectory is visible.",
        }
    ]

    class Outline:
        def parse_structured(self, *, schema, user_prompt, **kwargs):
            assert schema is BoardPresentationOutline
            assert json.loads(user_prompt)["goal"] == "Explain the process"
            return SimpleNamespace(output_parsed={"goals": observations})

    goals = plan_outline(Outline(), {"goal": "Explain the process"}, lesson_id="lesson")
    assert goals == observations and observations[0]["check"] in writer_outline(goals)
    doc = build_document(title="Board", content_text="The object moves to a new position.")
    adapter = Planner([])
    reflect_presentations(
        doc,
        context=context(doc),
        capabilities={},
        allowed=lambda *_: True,
        render=None,
        adapter=adapter,
        owner="author",
        lesson_id="lesson",
        outline=goals,
    )
    assert all(payload["outline"] == observations for _, payload in adapter.calls)


def test_adjustable_relationships_get_a_working_model_across_topics():
    from openclass_core.services.interactive_visuals.presentation_reflection import PresentationChoice
    from openclass_core.services.interactive_visuals.presentation_interaction import interaction_choice

    # A capacity relationship and a spatial construction use the same decision path.
    for change, response in [("staff on duty", "queue length"), ("separation", "shape")]:
        edits = [{"change": change, "observe": response, "held_fixed": ["other conditions"]}]
        outline = [{"adjustments": edits}]
        candidate = PresentationChoice(**choice(1, "scene", response), outline_goal=1)
        resolved = interaction_choice(candidate, outline, {}, {"scene": "", "experiment": ""})
        assert resolved.choice == "experiment"
        assert resolved.adjustments[0].observe == response
        unsupported = candidate.model_copy(update={"adjustments": []})
        assert interaction_choice(unsupported, outline, {}, {"experiment": ""}).choice == "scene"

    static = PresentationChoice(**choice(1, "echarts", "Compare recorded years"))
    assert interaction_choice(static, [], {}, {"experiment": ""}).choice == "echarts"


def test_existing_static_view_or_playback_cannot_cover_two_independent_inputs():
    from openclass_core.services.interactive_visuals.presentation_reflection import PresentationChoice
    from openclass_core.services.interactive_visuals.presentation_interaction import interaction_choice

    edits = [{"change": "progress", "observe": "path"}, {"change": "capacity", "observe": "waiting time"}]
    plan = PresentationChoice(**choice(1, "existing", "Explore the process"),
                              adjustments=edits, existing_anchor=2, existing_controls=["timeline","capacity"])
    choices = {"experiment": "", "scene": ""}
    formerly_static = {2: {"representation": {"title": "Final state"}}}
    assert interaction_choice(plan, [], formerly_static, choices).choice == "experiment"
    timing_only = {2: {"representation": {"timeline": {"duration": 10}}}}
    assert interaction_choice(plan, [], timing_only, choices).choice == "experiment"
    timing_only[2]["representation"]["controls"] = [{"id": "capacity", "observable": "wait"}]
    assert interaction_choice(plan, [], timing_only, choices).choice == "existing"


def test_preference_still_applies_when_a_reflected_goal_is_promoted_to_interactive():
    doc = build_document(title="Operating hours", content_text="With demand fixed, capacity affects waiting time.")
    candidate = {**choice(1, "scene", "Read waiting time"),
                 "adjustments": [{"change": "capacity", "observe": "waiting time"}]}
    seen = []
    def permitted(section, labels, choice):
        seen.append(choice)
        return choice != "experiment"
    assert run(doc, Planner([candidate]), allowed=permitted) is doc
    assert seen == ["experiment"]


def test_complex_planning_and_review_respect_selected_effort_and_outer_deadline(monkeypatch):
    import time
    from openclass_core.services.ai_call_budget import AICallBudget, bind_ai_call_budget, current_ai_call_budget
    from openclass_core.services.interactive_visuals.model_call import interactive_model_call

    monkeypatch.delenv("OPENCLASS_INTERACTIVE_MODEL_TIMEOUT_SECONDS", raising=False)
    adapter = SimpleNamespace(reasoning_effort="max")
    with interactive_model_call(adapter) as selected:
        assert 1190 < selected.remaining_seconds() <= 1200
    parent = AICallBudget(time.monotonic() + 42, 2000, 5000)
    with bind_ai_call_budget(parent), interactive_model_call(adapter) as bounded:
        assert current_ai_call_budget() is bounded
        assert bounded.deadline_monotonic == parent.deadline_monotonic
        assert bounded.max_output_tokens == 2000 and bounded.max_output_chars == 5000
    monkeypatch.setenv("OPENCLASS_INTERACTIVE_MODEL_TIMEOUT_SECONDS", "90")
    with interactive_model_call(adapter) as configured:
        assert 85 < configured.remaining_seconds() <= 90


def test_failed_simulation_tries_a_checked_interactive_alternative_with_the_same_input():
    doc = build_document(title="Capacity", content_text="Output equals capacity multiplied by active hours.")
    choice_data = {**choice(1, "experiment", "Control output"),
                   "adjustments":[{"change":"capacity","observe":"output","held_fixed":["active hours"]}]}
    attempts = []
    def materialize(plan, evidence):
        attempts.append((plan.choice,plan.adjustments[0].observe))
        if plan.choice == "experiment":
            raise ValueError("Incomplete plan")
        return {"type":"interactiveVisualBlock","attrs":{"componentId":"accepted","artifactHash":"a"*64,
                "title":"Change capacity"}},{"interactions":[{"from": 2,"to": 6}]}
    result = reflect_presentations(doc, context=context(doc), capabilities={"experiment":"", "openui":""},
        allowed=lambda *args: True,render=materialize,adapter=Planner([choice_data]),owner="author",lesson_id="lesson")
    assert attempts == [("experiment","output"),("openui","output")]
    assert result.content_json["content"][-1]["attrs"]["componentId"] == "accepted"
