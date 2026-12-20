"""The same action boundary is used by the editor, BoardEditor and re-opened documents."""

from copy import deepcopy

import pytest
from openclass_core.format_models import FormatPlan, FormatStep
from openclass_core.models import DocumentPageSettings
from openclass_core.services.formatting.operations import apply_plan
from openclass_core.services.rich_document import build_document, export_docx
from openclass_core.services.rich_document.word_import import import_word


@pytest.mark.parametrize(
    ("positive", "negative", "question"),
    [
        (
            "把全部二级标题改为黑体",
            "不要把全部二级标题改为黑体",
            "如何把全部二级标题改为黑体？",
        ),
        ("将正文设置成双栏，栏间距 8 毫米", "只介绍双栏排版的优缺点", "双栏是什么？"),
        (
            "Set the document font to Arial",
            "Don't set the document font to Arial",
            "How do I set the document font to Arial?",
        ),
    ],
)
def test_format_routing(positive, negative, question):
    from openclass_core.services.formatting.intent import formatting_request

    assert formatting_request(positive)
    assert not formatting_request(negative)
    assert not formatting_request(question)


def step(name, value, target="all", **kwargs):
    return FormatStep(property=name, value=str(value), target=target, **kwargs)


def run(doc, *steps, **kwargs):
    return apply_plan(doc, FormatPlan(steps=list(steps)), **kwargs)


def article():
    return build_document(
        title="Test",
        content_text="# Intro\n\nOverview\n\n## Design\n\nSample text and **bold**.\n\nOther text",
    )


def test_bound_rich_edit():
    doc = article()
    raw = deepcopy(doc.content_json)
    after = run(doc, step("color", "#204060", text="text"), allowed={3})
    assert after.content_json["content"][:3] == raw["content"][:3]
    assert after.content_json["content"][4] == raw["content"][4]
    assert doc.content_json == raw
    assert after.content_json["content"][3]["content"][1]["text"] == "text"
    assert after.content_text == doc.content_text
    with pytest.raises(ValueError):
        run(doc, step("columns", "2"), allowed={3})
    with pytest.raises(ValueError):
        run(doc, step("color", "red;display:none"))
    with pytest.raises(ValueError):
        run(doc, step("bold", "true", text="text"))


def test_sections_and_word(tmp_path):
    from openclass_core.services.html_document_export import standalone_html
    from docx import Document
    from docx.oxml.ns import qn

    d = run(
        article(),
        step("sectionColumns", 2, start=2),
        step("spanColumns", "true", start=4),
        step("column_gap_mm", 7),
        step("fontSize", "12pt", "h2"),
    )
    assert standalone_html(d).count("<section data-flow=") == 3
    path = export_docx(d, tmp_path / "flow.docx")
    assert [
        s._sectPr.find(qn("w:cols")).get(qn("w:num")) for s in Document(path).sections
    ] == ["1", "2", "1"]
    restored = import_word(path, title=d.title)
    assert round(restored.page_settings.column_gap_mm) == 7
    assert [
        n.get("attrs", {}).get("sectionColumns")
        for n in restored.content_json["content"]
        if n.get("attrs", {}).get("sectionColumns")
    ] == [2, 1]


def test_reusable_template_and_preflight():
    from openclass_core.services.formatting.layout import inspect_layout
    from openclass_core.services.formatting.preview import FormatPreview, preview

    doc = run(
        article(),
        step("fontSize", "12pt", "body"),
        step("leading", "1.5", "body"),
        step("header_text", "do not copy"),
        step("saveTemplate", "Compact"),
    )
    assert "do not copy" not in doc.page_settings.style_templates[0].model_dump_json()
    edited = run(doc, step("fontSize", "10px", "body"))
    restored = run(edited, step("applyTemplate", "Compact"))
    assert "16px" in restored.content_html
    assert inspect_layout(restored)
    result = preview(FormatPreview(action="repair", document=restored))
    assert result["content"]["content"][0]["attrs"]["keepNext"]
    assert not result["issues"]
    assert not restored.content_json["content"][0]["attrs"].get("keepNext")
    assert "style_templates" not in DocumentPageSettings().model_dump()


def test_nested_template_rejected():
    from openclass_core.format_models import StyleTemplate
    from openclass_core.services.formatting.preview import FormatPreview, preview

    with pytest.raises(ValueError):
        preview(
            FormatPreview(
                document=article(),
                action="importTemplate",
                template=StyleTemplate(
                    name="unsafe", steps=[step("applyTemplate", "unsafe")]
                ),
            )
        )


def test_preserve_formula_and_rich_objects():
    from openclass_core.services.rich_document import upgrade_markdown_like_document

    before = build_document(
        title="Demo",
        content_text="# Topic\n\nRead $x^2$ and **remember**.\n\n| A | B |\n|---|---|\n| 1 | 2 |",
    )
    after = run(
        before,
        step("color", "#335577", "h1"),
        step("italic", "true", "body"),
        step("cellFill", "#DEEFFE", "tableHeader"),
    )
    reopened = upgrade_markdown_like_document(after)
    assert reopened.content_json == after.content_json
    assert "inlineMath" in str(reopened.content_json)
    assert "#DEEFFE" in str(reopened.content_json)


def test_exact_selection_and_repeat_do_not_rewrite_the_board():
    d = article()
    selection = {"allowed": {3}, "exact": {3: (7, 11)}}
    args = [
        step("bold", "true"),
        step("fontSize", "12pt"),
        step("highlight", "#FFBBCC"),
    ]
    changed = run(d, *args, **selection)
    assert changed.content_json["content"][3]["content"][1]["text"] == "text"
    assert changed.content_json["content"][3]["content"][0] == {
        "type": "text",
        "text": "Sample ",
    }
    assert run(changed, *args, **selection) == changed
    unchanged = deepcopy(changed)
    with pytest.raises(ValueError):
        run(
            changed, step("bold", "false"), step("color", "url(untrusted)"), **selection
        )
    assert unchanged == changed


def test_table_cell_scope_and_properties():
    d = build_document(title="A", content_text="| A | B |\n|---|---|\n| 1 | 2 |")
    changed = run(
        d,
        step("cellFill", "#AACCEE", row=1, column=0),
        step("columnWidth", 96, column=1),
    )
    r = changed.content_json["content"][0]["content"]
    assert r[1]["content"][0]["attrs"]["cellFill"] == "#AACCEE"
    assert all(row["content"][1]["attrs"]["colwidth"] == [96] for row in r)
    assert not r[1]["content"][1]["attrs"].get("cellFill")
    assert not r[0]["content"][0].get("attrs", {}).get("cellFill")


def test_paragraph_styles_and_format_painter_preserve_body():
    d = article()
    marked = run(d, step("leading", "18pt", start=1), step("color", "#336699", start=1))
    painted = run(marked, step("copyFormat", "1", start=4))
    assert painted.content_json["content"][4]["attrs"]["leading"] == "18pt"
    assert (
        painted.content_json["content"][4]["content"][0]["marks"][0]["attrs"]["color"]
        == "#336699"
    )
    assert painted.content_text == d.content_text


@pytest.mark.parametrize(
    ("positive", "negative", "question"),
    [
        (
            "请在本页应用以下排版，保持原文字句不变。正文行距 1.5 倍。",
            "本页不要应用以下排版。",
            "请问在本页如何应用以下排版？",
        ),
        (
            "请给我把选中段落的行距改为两倍。",
            "不要改动选中段落的行距。",
            "怎样设置两倍行距？",
        ),
    ],
)
def test_format_directives_in_course_chat(positive, negative, question):
    from openclass_core.services.formatting.intent import formatting_request

    assert formatting_request(positive)
    assert not formatting_request(negative)
    assert not formatting_request(question)


def test_format_routing_needs_current_turn_evidence():
    from openclass_core.models import TurnDecision
    from openclass_core.services.formatting.intent import current_format_request

    text = "Passe les titres en bleu."
    decision = TurnDecision(
        intent="learning_need", document_format_quote=text, reason="style"
    )
    assert current_format_request(text, decision)
    assert not current_format_request("Bonjour", decision)
    assert not current_format_request(
        text, decision.model_copy(update={"board_write_opt_out": True})
    )


def test_multiple_appearance_excerpts_are_verified_before_freeze():
    from openclass_core.services.formatting.intent import grounded_style_request

    message = "分为甲、乙两节，使用二级标题。每组观察十次。用A4纸，栏距7毫米。"
    assert (
        grounded_style_request(
            message, "分为甲、乙两节，使用二级标题。用A4纸，栏距7毫米。"
        )
        == "分为甲、乙两节，使用二级标题。\n用A4纸，栏距7毫米。"
    )
    assert not grounded_style_request(message, "用A4纸，栏距14毫米。")
    assert not grounded_style_request("只解释列的含义。", "用A4纸，栏距7毫米。")
    assert (
        grounded_style_request(
            "Use blue headings. Keep the numbers. Set line spacing to 1.5.",
            "Use blue headings. Set line spacing to 1.5.",
        )
        == "Use blue headings.\nSet line spacing to 1.5."
    )


def test_typography_enriches_only_the_frozen_work_request():
    from types import SimpleNamespace

    from openclass_core.models import TurnDecision
    from openclass_core.services.formatting.intent import freeze_appearance

    class State(SimpleNamespace):
        def model_copy(self, *, update):
            return State(**{**vars(self), **update})

    text = "Create an outline. Use two columns."
    turn = TurnDecision(
        intent="learning_need",
        document_format_quote="Use two columns.",
        reason="requested",
    )
    original = State(
        requirement=State(format_request=""),
        teaching_plan="Write the draft.",
        ready_for_board=True,
    )
    after = freeze_appearance(original, turn, text, False)
    assert after.requirement.format_request == turn.document_format_quote
    assert after.teaching_plan.endswith(turn.document_format_quote)
    assert original.requirement.format_request == ""
    assert freeze_appearance(original, turn, text, True) is original
    assert freeze_appearance(original, turn, "Hello", False) is original
    assert (
        freeze_appearance(
            original, turn.model_copy(update={"board_write_opt_out": True}), text, False
        )
        is original
    )
