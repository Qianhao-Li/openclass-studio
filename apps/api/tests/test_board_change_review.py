import json
from types import SimpleNamespace

import pytest

from openclass_core.models import BoardDocument
from openclass_core.services.board_browser_review import inspect_board
from openclass_core.services.board_change_review import BoardValidationError, board_format_review, review_board_change
from openclass_core.services.latex_validation import document_formulas
from openclass_core.services.rich_document import build_document, rebuild_document_from_content_json
from openclass_core.services.rich_document.reopen_projection import restore_board_math
from openclass_core.services.ridoc_v3 import RidocDocumentNode
from test_ridoc_learning_sequence import Course


def board_with_text(text):
    return rebuild_document_from_content_json(BoardDocument(title="Board"), {"type": "doc", "content": [
        {"type": "paragraph", "attrs": {"blockId": "equation"}, "content": [{"type": "text", "text": text}]},
    ]})


def test_checks_and_repairs_valid_source_without_a_model():
    original = r"\begin{aligned}\mathrm{2Na+Cl_2}&\rightarrow\mathrm{2NaCl}\\ x&=2\end{aligned}"
    draft = board_with_text(original)
    with board_format_review():
        saved = review_board_change(BoardDocument(title="Board"), draft)
    assert document_formulas(saved) == ((original, True),)
    assert saved.content_json["content"][0]["attrs"]["blockId"] == "equation"
    assert inspect_board(saved)["math"] == [{"block": 0, "latex": original, "display": True, "error": ""}]
    assert draft.content_json["content"][0]["content"][0]["text"] == original


def test_fenced_and_inline_source_examples_remain_literal():
    example = "\\[\n\\frac{x}{2}\n\\]"
    draft = build_document(title="Board", content_text=(
        f"Show the source \x60$2x+1$\x60.\n\n\x60\x60\x60latex\n{example}\n\x60\x60\x60\n\n"
        "$3x-1$ is the formula."
    ))
    saved = review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert saved == draft
    assert saved.content_json["content"][1]["content"][0]["text"] == example
    assert document_formulas(saved) == (("3x-1", False),)


@pytest.mark.parametrize("latex", [
    r"\mathrm{SnO_2+2NaOH\xrightarrow{焙烧}Na_2SnO_3+H_2O}",
    r"\mathrm{2NH_4VO_3\xrightarrow{煅烧}V_2O_5+2NH_3\uparrow+H_2O\uparrow}",
    r"\mathrm{2NaCl(l)\xrightarrow{电解}2Na+Cl_2\uparrow}",
    r"\mathrm{A\xleftarrow[冷却]{加热，过滤}B}",
])
def test_repairs_complete_formulas_with_localized_arrow_labels(latex):
    draft = board_with_text(latex)
    with board_format_review():
        saved = review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert document_formulas(saved) == ((latex, True),)
    assert document_formulas(restore_board_math(draft)) == ((latex, True),)
    assert inspect_board(saved)["math"] == [{"block": 0, "latex": latex, "display": True, "error": ""}]


def test_localized_annotations_inside_roman_math_remain_in_the_formula():
    source = r"\mathrm{a_1+b\,(少量)\longrightarrow c_{\text{终态}}}"
    draft = build_document(title="Board", content_text="前文。\n\n$$\n" + source + "\n$$\n\n后文。")
    with board_format_review():
        saved = review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert document_formulas(saved) == ((source.replace(r"\,", " "), True),)
    assert inspect_board(saved)["math"][0]["error"] == ""
    assert [node["type"] for node in saved.content_json["content"]] == ["paragraph", "blockMath", "paragraph"]


def test_raw_roman_math_ends_before_the_surrounding_prose():
    source = r"\mathrm{E_{初}=E_{末}\,\text{（测量）}}"
    restored = build_document(title="Board", content_text="读数为" + source + "，请作比较。")
    assert document_formulas(restored) == ((source.replace(r"\,", " "), False),)
    pieces = restored.content_json["content"][0]["content"]
    assert [piece.get("text") for piece in pieces] == ["读数为", None, "，请作比较。"]


def test_local_recognition_preserves_coefficients_and_the_surrounding_text():
    draft = board_with_text(r"Use $2x-\frac{3}{4} 中文解释。")
    saved = review_board_change(BoardDocument(title="Board"), draft)
    assert document_formulas(saved) == ((r"2x-\frac{3}{4}", False),)
    assert [node.get("text", "") for node in saved.content_json["content"][0]["content"]] == ["Use ", "", " 中文解释。"]


def test_unfinished_latex_is_preserved_as_text(tmp_path):
    course = Course(tmp_path)
    source = r"Use $2x-\unknowncommand{3}{4} 中文解释。"
    course.write("commit_turn", transaction_id="bad-board", user_message="Generate",
                 assistant_message="Check the expression.", document=board_with_text(source))
    saved = course.store.load_package("owner", package_id=course.package.id).lessons[0].board_document
    assert r"2x-\unknowncommand{3}{4}" in saved.content_text and "中文解释。" in saved.content_text


def test_tracks_duplicate_formula_occurrences_and_retains_the_dropped_source():
    draft = build_document(title="Board", content_text="$3x-1$\n")
    draft = draft.model_copy(update={"content_text": "$3x-1$\n\nAgain $3x-1$."})
    with pytest.raises(BoardValidationError) as caught:
        review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert caught.value.draft.content_text == draft.content_text
    assert [(issue.code, issue.source_line, issue.excerpt) for issue in caught.value.issues] == [
        ("missing_formula", 3, "3x-1"),
    ]


def test_long_math_does_not_require_a_layout_pass(monkeypatch):
    from openclass_core.services import board_change_review as review
    monkeypatch.setattr(review, "_inspect", lambda *_: pytest.fail("No layout pass"))
    formula = "+".join(["100x"] * 180)
    draft = build_document(title="Board", content_text="Inline $" + formula + "$")
    saved = review_board_change(BoardDocument(title="Board"), draft)
    assert (formula, False) in document_formulas(saved)


def test_review_preserves_projected_table_math_and_recognizes_explicit_ratios():
    inline = {"type": "inlineMath", "attrs": {"latex": r"\mathrm{X}_2"}}
    def cell(kind, contents):
        return {"type": kind, "content": [{"type": "paragraph", "content": contents}]}
    table = {"type": "table", "content": [
        {"type": "tableRow", "content": [cell("tableHeader", [{"type": "text", "text": "Reading"}])]},
        {"type": "tableRow", "content": [cell("tableCell", [inline, {"type":"text","text":" / "}, inline])]},
    ]}
    draft = rebuild_document_from_content_json(BoardDocument(title="Board"), {"type": "doc", "content": [
        {"type":"paragraph","content":[{"type":"text","text":r"Read \(2:5\) at 12:30."}]}, table]})
    with board_format_review():
        saved = review_board_change(BoardDocument(title="Board"), draft, authored=True)
    formulas = document_formulas(saved)
    assert formulas.count((r"\mathrm{X}_2", False)) == 2
    assert ("2:5", False) in formulas and ("12:30", False) not in formulas
    assert saved.content_json["content"][0]["content"][-1]["text"] == " at 12:30."


def test_missing_authored_table_formula_still_blocks_the_change():
    source = "| Header |\n| --- |\n| $" + r"\mathrm{X}_2" + "$ |"
    draft = board_with_text("Only a sentence.").model_copy(update={"content_text":source})
    with pytest.raises(BoardValidationError) as problem:
        review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert any(i.code=="missing_formula" and i.excerpt==r"\mathrm{X}_2" for i in problem.value.issues)


def test_reopened_ratio_keeps_citations_code_and_plain_text():
    marks = [{"type": "bold"}]
    ratio = r"\(2:5\)"
    reference = {"type": "citationRef", "attrs": {"label": "7", "anchorId": "openclass-ref-7"}}
    paragraph = {"type": "paragraph", "attrs": {"blockId": "coefficient-ratio"}, "content": [
        {"type": "text", "text": "系数比为 " + ratio + "。", "marks": marks}, reference,
    ]}
    literal = {"type": "paragraph", "content": [{"type": "text", "text": ratio, "marks": [{"type": "code"}]}]}
    time = {"type": "paragraph", "content": [{"type": "text", "text": "12:30"}]}
    escaped = {"type": "paragraph", "content": [{"type": "text", "text": r"\\(2:5\\)"}]}
    old = BoardDocument(title="Ratio", content_text="original source",
                        content_json={"type": "doc", "content": [paragraph, literal, time, escaped]})
    before = old.model_dump()

    view = restore_board_math(old)
    rebuilt, *unchanged = view.content_json["content"]
    assert rebuilt["attrs"] == paragraph["attrs"]
    assert rebuilt["content"] == [
        {"type": "text", "text": "系数比为 ", "marks": marks},
        {"type": "inlineMath", "attrs": {"latex": "2:5"}, "marks": marks},
        {"type": "text", "text": "。", "marks": marks},
        reference,
    ]
    assert unchanged == [literal, time, escaped]
    assert view.content_text == old.content_text
    assert old.model_dump() == before and restore_board_math(view) is view


def test_generated_board_keeps_the_paragraphs_around_an_unrenderable_formula(tmp_path):
    from openclass_core.services.board_generation_feedback import capture_board_repairs, current_board_repairs

    course = Course(tmp_path)
    draft = build_document(title="Board", content_text="A verified introduction.\n\n"
        "Inline $" + "+".join(["100x"] * 180) + "$.\n\nA verified example.")

    @capture_board_repairs
    def review_then_save():
        with board_format_review(authored=True):
            ready = review_board_change(BoardDocument(title="Board"), draft, recover_local=True)
        assert not current_board_repairs()
        assert "A verified introduction." in ready.content_text
        assert "A verified example." in ready.content_text
        assert ready.content_text.count("100x") == 180
        course.write("commit_turn", transaction_id="partial-board", user_message="Generate",
                     assistant_message="The board is ready.", document=ready)
        return ready

    saved = review_then_save()
    reopened = course.store.load_package("owner", package_id=course.package.id).lessons[0].board_document
    assert reopened.content_text == saved.content_text


def test_generated_symbolic_ratios_survive_review_save_and_replay(tmp_path):
    from openclass_core.services.ridoc_learning_sequence import branch_sequence, replay_sequence

    course = Course(tmp_path)
    body = r"设 $a:b$，同乘正数后得到 $(ka):(kb)$，也记作 $ka:kb$。再比较 \(m:2\)、$x:y:z$ 和 $α : β$。"
    draft = build_document(title="Board", document_id=course.lesson.board_document.id, content_text=body)
    expected = tuple((term, False) for term in ("a:b", "(ka):(kb)", "ka:kb", "m:2", "x:y:z", "α : β"))
    assert document_formulas(draft) == expected
    with board_format_review():
        saved = review_board_change(course.lesson.board_document, draft, authored=True)
    assert document_formulas(saved) == expected
    course.chat("scale", saved)
    reopened = course.store.load_package("owner", package_id=course.package.id).lessons[0].board_document
    assert document_formulas(reopened) == expected
    archive = course.archive()
    ids = branch_sequence(archive, course.lesson.id)
    assert [archive.nodes[f"{course.lesson.id}/{node}"].kind for node in ids] == ["C", "M", "C"]
    replay = replay_sequence(archive, course.lesson.id, ids)
    assert not replay["blockers"]
    assert document_formulas(replay["document"]) == expected


@pytest.mark.parametrize("text", [
    r"Plain a:b, ka:kb, x:y:z at 12:30.",
    r"Read https://example.org/a:b and C:\notes\a:b.",
    r"$ka$ and $cat$ are words. $name:value$ is a label.",
    r"Malformed $(ka:kb$ and $ka):kb$.",
    r"Escaped \$a:b\$.",
    "```latex\n$a:b$\n```",
    r"Literal `$a:b$` and `\(ka:kb\)`.",
])
def test_prose_and_code_do_not_turn_into_ratios(text):
    draft = build_document(title="Board", content_text=text)
    assert not document_formulas(draft)
    assert restore_board_math(draft) is draft


def test_restore_delimited_ratio_between_adjacent_words():
    old = board_with_text("将$a:b$缩放到$ka:kb$即可。")
    original = old.model_dump()
    projected = restore_board_math(old)
    assert document_formulas(projected) == (("a:b", False), ("ka:kb", False))
    assert projected.content_text == old.content_text
    assert old.model_dump() == original
    assert restore_board_math(projected) is projected


def test_plain_edit_preserves_formula_blocks_without_launching_a_browser(monkeypatch):
    from openclass_core.services import board_change_review as review
    text = "交付周期为七天。\n\n函数 $x^2+1$"
    before = build_document(title="Notes", content_text=text)
    after = build_document(title="Notes", document_id=before.id, content_text=text.replace("七", "五"))
    monkeypatch.setattr(review, "inspect_board", lambda *_: pytest.fail("No layout change"))
    assert review_board_change(before, after, authored=True) is after
    assert document_formulas(before) == document_formulas(after)


def test_a_text_edit_cannot_hide_a_character_figure():
    original = board_with_text("value")
    target = board_with_text("x ───── y").model_copy(update={"id": original.id})
    with pytest.raises(BoardValidationError):
        review_board_change(original, target, authored=True)


def test_manual_save_does_not_select_or_request_a_model(monkeypatch):
    from openclass_core.routers import documents
    from openclass_core.services import ai_model_catalog
    monkeypatch.setattr(ai_model_catalog, "resolve_text_model_selection",
                        lambda *a, **kw: pytest.fail("Manual edits must stay local"))
    def save(*args, **kwargs):
        return review_board_change(BoardDocument(title="Board"), board_with_text(r"Use $2x-\unknowncommand{3}{4} 中文解释。"))
    monkeypatch.setattr(documents, "_commit_document_request", save)
    saved = documents._save_document_request("demo", SimpleNamespace(format_review_model=object()), "owner")
    assert r"\unknowncommand" in saved.content_text


@pytest.mark.parametrize("text", [r"Before $x=2$ then $\unknowncommand{7}$ after.", r"$$\unknowncommand{7}$$"])
def test_one_failed_formula_preserves_its_source_in_saved_document(tmp_path, text):
    from openclass_core.services.board_generation_feedback import capture_board_repairs, current_board_repairs
    course = Course(tmp_path)
    draft = build_document(title="Board", content_text=text)

    @capture_board_repairs
    def save():
        with board_format_review(authored=True):
            result = review_board_change(BoardDocument(title="Board"), draft, authored=True, recover_local=True)
        assert not current_board_repairs()
        course.write("commit_turn", transaction_id="literal", user_message="Generate",
                     assistant_message="Check the expression.", document=result)

    save()
    saved = course.store.load_package("owner", package_id=course.package.id).lessons[0].board_document
    assert r"\unknowncommand{7}" in saved.content_text
    assert any(r"\unknowncommand{7}" in latex for latex, _ in document_formulas(saved))
    if "Before" in text:
        assert "Before" in saved.content_text and "after." in saved.content_text
        assert ("x=2", False) in document_formulas(saved)


def test_only_explicit_validation_runs_katex(monkeypatch):
    from openclass_core.services import board_change_review as review, latex_validation as lv
    monkeypatch.setattr(review, "_inspect", lambda *_: pytest.fail("ordinary text and formulas are not layout edits"))
    monkeypatch.setattr(lv, "_valid", {})
    orig = lv.subprocess.run
    calls = []

    def render(*args, **kwargs):
        import json
        calls.append(json.loads(kwargs["input"]))
        return orig(*args, **kwargs)

    monkeypatch.setattr(lv.subprocess, "run", render)
    empty = BoardDocument(title="Board")
    doc = build_document(title="Board", content_text="本周。\n\n斜率为 $f'(2)$。再写一次 $f'(2)$。")
    checked = review_board_change(empty, doc, authored=True)
    assert not calls
    lv.validate_document_math(checked)
    after = build_document(title="Board", content_text=doc.content_text + "\n\n$x=3$")
    lv.validate_document_math(review_board_change(checked, after, authored=True))
    assert calls == [[["f'(2)", False]], [["x=3", False]]]
