"""The same authoring contract must carry different mechanisms without affecting ordinary requests."""
import pytest

from openclass_core.models import ConceptObservation
from openclass_core.services.interactive_visuals.concept_illustration import eligible_observation
from openclass_core.services.interactive_visuals.concept_scene import ConceptScene


@pytest.mark.parametrize(("message", "subject", "accepted"), [
    ("为什么两轮反向转动？", "两轮", True),
    ("用一句话说明时间单位。", "两轮", False),
    ("翻译引文：“为什么两轮反向转动？”", "两轮", False),
    ("怎样从两端的朝向理解排列？", "两端", True),
    ("原文写着“比较两端的朝向”，帮我校对。", "两端", False),
    ("下列三组共有多少项？", "两端", False),
])
def test_ground_observation_in_the_learners_question(message, subject, accepted):
    hint = ConceptObservation(subject=subject, question="两端相向还是背向？")
    assert bool(eligible_observation(hint, message)) is accepted


def scene_data():
    return {
        "title": "同一作用与两个系统",
        "description": "虚线框划出系统，箭头分别作用于甲和乙。",
        "view": "switch",
        "symbols": [
            {"id": "a", "label": "甲", "shape": "box", "color": "blue"},
            {"id": "b", "label": "乙", "shape": "box", "color": "teal"},
        ],
        "panels": [
            {"label": title, "caption": caption, "objects": [
                {"symbol": "a", "at": [32, 53]}, {"symbol": "b", "at": [65, 53]}],
             "arrows": [{"start": [30, 52], "end": [10, 52], "label": "乙对甲"},
                        {"start": [68, 52], "end": [92, 52], "label": "甲对乙"}],
             "regions": [{"label": title, "start": [18, 27], "end": [right, 75]}]}
            for title, caption, right in [
                ("只选甲", "乙对甲的作用是外力。", 45),
                ("同时选甲乙", "两个相互作用均为内力。", 80),
            ]
        ],
    }


def test_scene_keeps_direction_readout_and_text_in_a_portable_document():
    from copy import deepcopy
    data = scene_data()
    data["panels"][0]["caption"] += '<script>test()</script>'
    scene = ConceptScene.model_validate(data)
    spec = scene.component()
    assert spec.engine == "mcp-app"
    html = spec.payload["html"]
    assert "<script" not in html and "&lt;script&gt;" in html
    assert html.count('type="radio"') == 2 and html.count("<svg") == 2
    assert '乙对甲的作用是外力' in html and '两个相互作用均为内力' in html
    bad = deepcopy(data)
    bad["panels"][1]["objects"][0]["symbol"] = "unknown"
    with pytest.raises(ValueError):
        ConceptScene.model_validate(bad)
    bad = deepcopy(data)
    bad["panels"][1]["regions"] = bad["panels"][0]["regions"]
    with pytest.raises(ValueError):
        ConceptScene.model_validate(bad)


class Adapter:
    supports_source_visual_tools = False

    def __init__(self, scene, reviews=(True,), correction=None):
        self.scene = scene
        self.reviews = iter(reviews)
        self.correction = correction
        self.calls = []

    def parse_structured(self, *, schema, user_prompt, allow_live_web_search=False, **kwargs):
        import json
        from types import SimpleNamespace
        assert not allow_live_web_search
        payload = json.loads(user_prompt)
        self.calls.append(schema.__name__)
        if schema.__name__ == "ConceptIllustrationDraft":
            return SimpleNamespace(output_parsed={"paragraph": payload["passages"][0]["paragraph"],
                                  "scene_json": json.dumps(self.scene, ensure_ascii=False)})
        assert payload["browser"] and not payload["layout_problem"]
        accepted = next(self.reviews)
        return SimpleNamespace(output_parsed={"approved": accepted, "reason": "Checked the visible boundary and the prose",
                             "corrected_scene_json": json.dumps(self.correction) if self.correction and not accepted else ""})


def render_fixture(*, adapter=None, decline=False):
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.interactive_visuals.concept_illustration import illustrate_concept
    goal = ConceptObservation(subject="相互作用", question="相同的一对作用分别属于哪个系统？")
    doc = build_document(title="系统", content_text="# 选择系统\n\n两物体的相互作用分别作用在不同的物体上。改变边界会改变力的分类。\n\n结论仍由条件决定。")
    stored = []
    def retain(owner, spec):
        stored.append(spec)
        return "a" * 64
    adapter = adapter or Adapter(scene_data())
    result = illustrate_concept(doc, goal=goal, owner="owner", adapter=adapter, retain=retain,
        allowed=lambda section, labels, view: not decline)
    return doc, result, stored, adapter


def test_real_browser_and_independent_review_precede_placement():
    before, result, stored, adapter = render_fixture()
    blocks = result.content_json["content"]
    assert [n["type"] for n in blocks] == ["heading","paragraph","interactiveVisualBlock","paragraph"]
    assert blocks[0:2]+blocks[3:] == before.content_json["content"]
    assert stored[0].payload["allowedTools"] == []
    assert adapter.calls == ["ConceptIllustrationDraft","ConceptIllustrationReview"]


def test_a_declined_or_excluded_diagram_preserves_the_board():
    before, result, stored, adapter = render_fixture(adapter=Adapter(scene_data(), [False]))
    assert result is before and stored == []
    before, result, stored, adapter = render_fixture(decline=True)
    assert result is before and adapter.calls == []


def test_a_corrected_scene_must_be_checked_again():
    from copy import deepcopy
    corrected = deepcopy(scene_data())
    corrected["panels"][0]["caption"] = "只取甲时，来自乙的力穿过系统边界。"
    before, result, stored, adapter = render_fixture(adapter=Adapter(scene_data(), [False,False], corrected))
    assert result is before and not stored and adapter.calls.count("ConceptIllustrationReview") == 2


def test_composite_orientation_and_long_arrow_labels_survive_compilation():
    d = {"title":"两个方向", "description":"同一双瓣图形转过半周。",
         "symbols":[{"id":"unit","label":"非对称双瓣","shape":"group","parts":[
             {"x":-0.5,"y":0,"r":0.7,"color":"blue"},{"x":0.5,"y":0,"r":0.35,"color":"orange"}]}],
         "panels":[{"label":"并排比较","caption":"大的蓝瓣在左右两次分别朝外。",
            "objects":[{"symbol":"unit","at":[27,50],"angle":0,"show_label":False},
                       {"symbol":"unit","at":[73,50],"angle":180,"show_label":False}],
            "arrows":[{"start":[35,28],"via":[50,5],"end":[65,28],"label":"从第一种取向转到第二种取向的方向"}]}]}
    fig = ConceptScene.model_validate(d)
    from openclass_core.services.interactive_visuals.concept_scene_preview import inspect_scene
    html = fig.component().payload["html"]
    assert "rotate(180)" in html and "<ol>" in html
    preview = inspect_scene(html, "compare", 1, images=True)
    assert preview["usable"] and preview["readings"][0]["glyphs"] >= 6
    assert len(preview["images"]) == 1


def test_inspection_obeys_cancellation_before_a_model_call():
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.codex_app_server import CodexTurnCancelledError
    from openclass_core.services.interactive_visuals.concept_illustration import illustrate_concept
    adapter = Adapter(scene_data())
    doc = build_document(title="Relation", content_text="Two members exchange the same quantity.")
    with pytest.raises(CodexTurnCancelledError):
        illustrate_concept(doc, goal=ConceptObservation(subject="members", question="Which member receives each quantity?"),
                           owner="owner", adapter=adapter, allowed=lambda *a: True, retain=lambda *a: None,
                           is_cancelled=lambda: True)
    assert not adapter.calls
