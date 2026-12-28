"""Real Pi tools, retained artifacts and browser rendering with a scripted final provider."""

import json
from types import SimpleNamespace

import pytest

from openclass_core.services.interactive_visuals import composition_author as oc
from openclass_core.services.interactive_visuals.assets import parse_artifact
from openclass_core.services.interactive_visuals.presentation_drafting import (
    CAPABILITIES,
    render_component,
    PresentationDraft,
)
from openclass_core.services.interactive_visuals.presentation_interaction import interaction_choice
from openclass_core.services.interactive_visuals.presentation_reflection import PresentationChoice
from test_course_work_v3 import pair
from test_native_classroom import chat, classroom, local_preferences
from test_presentation_reflection import choice

TREE = dict(kind="tree", nodes=[{"id": "A", "right": "B"}, {"id": "C"}, {"id": "B", "left": "C"}])
CURVE = dict(
    kind="curve",
    formula="a*x^2-3*x+1",
    x=[-2, 3],
    y=[-2, 7],
    parameters=[dict(name="a", initial=2, min=-2, max=2, step=0.1)],
)
WAVE = dict(kind="wave", formula="sin(x-t)", x=[0, 12], y=[-1.5, 1.5], duration=6.28)
BARS = dict(kind="bars", unit="s", rows=[dict(label="First", value=20), dict(label="Second", value=35)])


def figure(value, title="Explore"):
    return dict(
        title=title,
        description="Observe the result",
        purpose="Understand the change",
        engine="json-render",
        payload_json=json.dumps(value),
    )


def show(value, title="Explore"):
    return ("illustrate", dict(markdown="Observe the relationship.", figure=figure(value, title)))


def blocks(doc):
    return [n["attrs"] for n in doc.content_json["content"] if n["type"] == "interactiveVisualBlock"]


@pytest.mark.parametrize("available", [True, False])
def test_solid_geometry_guidance_preserves_static_sections(classroom, monkeypatch, available):
    monkeypatch.setenv("OPENCLASS_INTERACTIVE_VISUALS_ENABLED", str(available).lower())
    send, calls = classroom
    section = {
        "root": "plot",
        "elements": {
            "plot": {"type": "OCPlane", "props": {"label": "Section"}, "children": ["face"]},
            "face": {"type": "OCPolygon", "props": {"points": [[30, 120], [130, 20], [230, 120]]}},
        },
    }
    _, doc, nodes = send("在板书画四面体的三角形截面，只要二维静态图。",
                         show(section, "Section"), chat("已画出截面。"))
    prompt = calls[0][1]
    assert "rotatable 3D" in prompt and "static" in prompt
    assert ("connected edges or faces" in prompt) is available
    assert ("missing_behavior" in str(calls[0][2].model_json_schema())) is available
    assert len(calls) == 2 and len(blocks(doc)) == 1
    assert [n.kind for n in nodes] == ["C", "M", "C"]


def test_geometry_explanation_without_board_edit_has_no_illustration_tool(classroom):
    send, calls = classroom
    _, doc, nodes = send("只在聊天里解释如何观察二面角，不要改板书。",
                         chat("沿公共棱观察垂直截面。"), board_visual_mode="on_request")
    assert "Use_illustrate" not in str(calls[0][2].model_json_schema())
    assert not blocks(doc) and len(calls) == 1
    assert [n.kind for n in nodes] == ["C", "M"]


def test_curve_labels_do_not_change_formula_or_erase_a_small_signal():
    formula = "sin(2*x+0.7853981633974483)"
    request = dict(kind="curve", formula=formula, x=[-1, 3], y=[-2, 2], marks=[1.1780972450961724])
    items = oc.compile_payload(request, "Observe")["elements"]
    assert items["curve"]["props"]["formula"] == formula
    assert items["formula"]["type"] == "OCMath"
    assert r"\frac{\pi}{4}" in items["formula"]["props"]["tex"]
    assert items["value0"]["props"]["text"] == "(3π/8, ≈0)"
    small = oc.compile_payload(dict(request, formula="1e-16"), "Observe")["elements"]
    assert small["value0"]["props"]["text"].endswith("1e-16)")


@pytest.mark.parametrize(("formula", "parameter", "expected"), [
    ("abs(x^2-cos(x)-c^2)-c", "c", r"y=\left|x^{2}-\cos\left(x\right)-c^{2}\right|-c"),
    ("(x+1)^2-4*exp(x-1)-k*x", "k", r"y=\left(x+1\right)^{2}-4 e^{x-1}-k x"),
    ("sqrt(1+x^2)/(1+a*x)", "a", r"y=\frac{\sqrt{1+x^{2}}}{\left(1+a x\right)}"),
])
def test_plot_caption_typesets_the_same_expression_as_the_live_curve(formula, parameter, expected):
    payload = dict(CURVE, formula=formula, parameters=[dict(CURVE["parameters"][0], name=parameter)])
    items = oc.compile_payload(payload, "Explore")["elements"]
    assert items["formula"]["type"] == "OCMath"
    assert items["formula"]["props"] == {"display": True, "tex": expected}
    assert items["curve"]["props"]["formula"] == formula
    assert items["curve"]["props"]["parameters"][parameter] == {"$state": "/" + parameter}


def test_two_branch_comparison_keeps_short_lines_and_both_children():
    root = "库存及两种不同的入库情况"
    request = dict(kind="tree", nodes=[
        dict(id="root", label=root, left="a", right="b"),
        dict(id="a", label="转入一种货品"), dict(id="b", label="转入另一种货品"),
    ])
    items = oc.compile_payload(request, "Compare")["elements"]
    assert items["plane"]["props"]["width"] <= 320
    assert items["n0"]["props"]["label"].replace("\n", "") == root
    assert items["n1"]["props"]["at"][0] < items["n0"]["props"]["at"][0] < items["n2"]["props"]["at"][0]


@pytest.mark.parametrize("valid", [False, True])
def test_optional_same_turn_upgrade_keeps_one_usable_figure(classroom, pair, valid):
    send, calls = classroom
    fixed = dict(CURVE, formula="2*x^2-3*x+1", parameters=[])

    def replace(data):
        (entry,) = data["observations"][-1]["result"]["visuals"]
        return dict(component_id=entry["component_id"],
                    replacement=figure(CURVE if valid else dict(CURVE, formula="x*x")))

    _, doc, nodes = send(
        "在板书讲一个具体的二次函数，再说明系数的影响。", show(fixed),
        ("read_board", {}), ("revise_visual", replace), chat("观察这幅图。"),
    )
    (block,) = blocks(doc)
    store, package = pair
    book = store.load_archive("owner", package_id=package.id)
    spec = parse_artifact(book.assets[block["artifactHash"]], block["artifactHash"]).spec
    assert spec.payload["state"] == ({"a": 2} if valid else {})
    assert [n.kind for n in nodes] == ["C", "M", "C"]
    assert len(calls) == 4


def test_registry_and_geometry():
    assert len(oc.catalog()) == 92
    assert all(k + " " in oc.guide() for k in oc.catalog())
    assert "OCCurve" in oc.guide(["math"]) and "OCEdge" not in oc.guide(["math"])
    tree = oc.compile_payload(TREE, "Structure")["elements"]
    at = {v["props"]["label"]: v["props"]["at"] for v in tree.values() if v["type"] == "OCNode"}
    assert at["A"][0] < at["B"][0] and at["C"][0] < at["B"][0]
    assert at["A"][1] < at["B"][1] < at["C"][1]
    plot = oc.compile_payload(
        dict(kind="curve", formula="2*x^2-3*x+1", x=[-1, 3], y=[-2, 4], marks=[0.5, 1]), "Find zeros"
    )
    assert plot["elements"]["value0"]["props"]["text"] == "(0.5, 0)"
    assert plot["elements"]["value1"]["props"]["text"] == "(1, 0)"


@pytest.mark.parametrize(
    "value",
    [
        {"kind": "tree", "nodes": [{"id": "a", "left": "a"}]},
        {"kind": "tree", "nodes": [{"id": "a", "left": "b", "right": "b"}, {"id": "b"}]},
        {"kind": "tree", "nodes": [{"id": "a", "right": "missing"}]},
        {"kind": "tree", "nodes": [{"id": "a"}, {"id": "b"}]},
        dict(CURVE, formula="x*x"),
        dict(WAVE, formula="sin(x)"),
        dict(WAVE, formula="process.exit(1)"),
        dict(BARS, rows=[dict(label="A", value="missing")]),
        {
            "root": "r",
            "elements": {"r": {"type": "OCText", "props": {"text": "a"}, "on": {"click": "write"}}},
        },
    ],
)
def test_invalid_author_input_never_becomes_a_program(value):
    with pytest.raises(ValueError):
        oc.compile_payload(value, "Invalid")


@pytest.mark.parametrize(
    "name,relation,adjust,clock,want",
    [
        ("scene", "spatial", False, False, "scene"),
        ("scene", "spatial", True, False, oc.ENGINE),
        ("scene", "computed", True, False, "calculator"),
        ("scene", "process", False, False, "experiment"),
        ("existing", "process", False, True, "existing"),
        ("quiz", "process", True, False, "quiz"),
        (oc.ENGINE, "process", False, False, oc.ENGINE),
        (oc.ENGINE, "spatial", True, False, oc.ENGINE),
        (oc.ENGINE, "computed", True, False, oc.ENGINE),
        (oc.ENGINE, "spatial", False, False, oc.ENGINE),
    ],
)
def test_selection(name, relation, adjust, clock, want):
    plan = PresentationChoice(
        **choice(1, name, "Observe"),
        relationship=relation,
        existing_anchor=2 if clock else None,
        adjustments=[dict(change="parameter", observe="visible result")] if adjust else [],
    )
    out = interaction_choice(plan, [], {2: {"representation": {"timeline": {"duration": 20}}}}, CAPABILITIES)
    assert out.choice == want
    if name == oc.ENGINE:
        extra = plan.model_copy(
            update={"missing_behavior": "Conditional entry through an aperture after a collision"}
        )
        assert interaction_choice(extra, [], {}, CAPABILITIES).choice == "experiment"
        assert interaction_choice(extra, [], {}, {oc.ENGINE: "registered"}).choice == "text"


def test_classroom_draw_and_revise_same_figure(classroom, pair):
    send, calls = classroom
    _, doc, nodes = send("在板书讲二次项系数变化时的图像。", show(CURVE), chat("调节 a。"))
    assert calls[-1][0]["observations"][-1]["result"].get("applied"), calls[-1][0]["observations"][-1][
        "result"
    ]
    assert [n.kind for n in nodes] == ["C", "M", "C"]
    (original,) = blocks(doc)
    assert "json-render" in calls[0][1]

    def revise(data):
        (entry,) = data["observations"][-1]["result"]["visuals"]
        assert entry["defaults"]["a"] == 2
        return {"component_id": entry["component_id"], "state_json": '{"a":0}'}

    _, after, nodes = send(
        "把刚才图的 a 默认值改成 0。", ("read_board", {}), ("revise_visual", revise), chat("已更改。")
    )
    (current,) = blocks(after)
    assert (
        original["componentId"] == current["componentId"]
        and original["artifactHash"] != current["artifactHash"]
    )
    assert [n.kind for n in nodes] == ["C", "M", "C", "M", "C"]
    store, pkg = pair
    book = store.load_archive("owner", package_id=pkg.id)
    for attrs, expected in [(original, 2), (current, 0)]:
        art = parse_artifact(book.assets[attrs["artifactHash"]], attrs["artifactHash"])
        assert art.spec.payload["state"]["a"] == expected
        assert art.spec.payload["elements"]["curve"]["props"]["formula"] == CURVE["formula"]
    _, protected, _ = send(
        "在板书中改成 1。",
        ("revise_visual", {"component_id": current["componentId"], "state_json": '{"a":1}'}),
        chat("请确定图形。"),
    )
    assert blocks(protected) == [current] and calls[-1][0]["observations"][-1]["result"]["error"]


def test_classroom_wave_tree_and_readonly(classroom):
    send, calls = classroom
    _, doc, _ = send(
        "写一节课，讲行波和树形结构。", [show(WAVE, "Motion"), show(TREE, "Family")], chat("观察两幅图。")
    )
    assert len(blocks(doc)) == 2, calls[-1][0]["observations"][-2:]
    _, saved, _ = send("只在聊天里回答，不要改板书。", chat("可以。"), board_visual_mode="on_request")
    assert blocks(doc) == blocks(saved)
    assert "Use_illustrate" not in str(calls[-1][2].model_json_schema())


def test_caption_with_old_value_is_reviewed_without_changing_protected_text(classroom):
    send, calls = classroom
    request = show(CURVE)
    request[1]["figure"]["description"] = "Initial a = 2. Keep the intercept."
    _, doc, _ = send("Add an adjustable curve to the board.", request, chat("Ready."))
    (block,) = blocks(doc)
    args = {"component_id": block["componentId"], "state_json": '{"a":0}'}
    replacement = "Move a to see the changing curve. Keep the intercept."
    _, after, nodes = send(
        "Set the default to zero. Keep the prose unchanged.",
        ("read_board", {}),
        ("revise_visual", args),
        ("revise_visual", {**args, "description": replacement}),
        chat("Done."),
    )
    result = calls[-1][0]["observations"]
    assert "previous value" in result[-2]["result"]["error"]
    assert result[-1]["result"]["changed_defaults"] == {"a": 0}
    assert result[-1]["result"]["description"] == replacement
    assert [n.kind for n in nodes] == ["C", "M", "C", "M", "C"]
    assert after.content_text == doc.content_text
    assert blocks(after)[0]["componentId"] == block["componentId"]
    assert blocks(after)[0]["artifactHash"] != block["artifactHash"]
