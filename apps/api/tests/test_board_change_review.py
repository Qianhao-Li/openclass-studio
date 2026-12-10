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
    with board_format_review(lambda: pytest.fail("No model is needed for complete TeX.")):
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
    with board_format_review(lambda: pytest.fail("The original formula can render")):
        saved = review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert document_formulas(saved) == ((latex, True),)
    assert document_formulas(restore_board_math(draft)) == ((latex, True),)
    assert inspect_board(saved)["math"] == [{"block": 0, "latex": latex, "display": True, "error": ""}]


def test_localized_annotations_inside_roman_math_remain_in_the_formula():
    source = r"\mathrm{a_1+b\,(少量)\longrightarrow c_{\text{终态}}}"
    draft = build_document(title="Board", content_text="前文。\n\n$$\n" + source + "\n$$\n\n后文。")
    with board_format_review(lambda: pytest.fail("This complete equation needs no model repair")):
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


class ReviewAdapter:
    def __init__(self, excerpt):
        self.excerpt = excerpt
        self.calls = []

    def parse_structured(self, *, user_prompt, **kwargs):
        self.calls.append(json.loads(user_prompt))
        return SimpleNamespace(output_parsed={"edits": [{"index": 0, "excerpts": [self.excerpt]}]})


def test_mixed_text_reviewer_gets_browser_evidence_and_selects_original_spans():
    source = r"$2x-\frac{3}{4}"
    draft = board_with_text("Use " + source + " 中文解释。")
    adapter = ReviewAdapter(source)
    with board_format_review(lambda: adapter):
        saved = review_board_change(BoardDocument(title="Board"), draft)
    assert adapter.calls[0][0]["displayed"] == draft.content_json["content"][0]["content"][0]["text"]
    assert adapter.calls[0][0]["block"] == 1
    assert document_formulas(saved) == ((r"2x-\frac{3}{4}", False),)
    assert [node.get("text", "") for node in saved.content_json["content"][0]["content"]] == ["Use ", "", " 中文解释。"]


def test_reviewer_cannot_change_coefficients_or_submit_a_partial_history_action(tmp_path):
    course = Course(tmp_path)
    draft = board_with_text(r"Use $2x-\frac{3}{4} 中文解释。")
    adapter = ReviewAdapter(r"$9x-\frac{3}{4}")
    archive = course.store.package_path("owner", course.package.id)
    before = archive.read_bytes()
    with board_format_review(lambda: adapter), pytest.raises(BoardValidationError) as caught:
        course.write("commit_turn", transaction_id="bad-board", user_message="Generate",
                     assistant_message="Done", document=draft)
    assert caught.value.detail()["draft"]["content_json"] == draft.content_json
    assert caught.value.issues[0].block_id == "equation"
    assert archive.read_bytes() == before
    assert not [node for node in course.store.load_archive("owner", package_id=course.package.id).nodes.values()
                if isinstance(node, RidocDocumentNode) and not node.initial]


def test_tracks_duplicate_formula_occurrences_and_retains_the_dropped_source():
    draft = build_document(title="Board", content_text="$3x-1$\n")
    draft = draft.model_copy(update={"content_text": "$3x-1$\n\nAgain $3x-1$."})
    with pytest.raises(BoardValidationError) as caught:
        review_board_change(BoardDocument(title="Board"), draft, authored=True)
    assert caught.value.draft.content_text == draft.content_text
    assert [(issue.code, issue.source_line, issue.excerpt) for issue in caught.value.issues] == [
        ("missing_formula", 3, "3x-1"),
    ]


def test_browser_detects_unreachable_inline_math():
    formula = "+".join(["100x"] * 180)
    draft = build_document(title="Board", content_text="Inline $" + formula + "$")
    report = inspect_board(draft)
    assert report["math"][0]["error"] == ""
    assert report["issues"][0]["kind"] == "clipped"
    assert report["issues"][0]["pixels"] > 100
    with pytest.raises(BoardValidationError) as caught:
        review_board_change(BoardDocument(title="Board"), draft)
    assert caught.value.issues[0].code == "clipped"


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
    with board_format_review(lambda: pytest.fail("These complete formulas need no model")):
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
        assert current_board_repairs()[0]["draft"]["content_text"] == draft.content_text
        assert "A verified introduction." in ready.content_text
        assert "A verified example." in ready.content_text
        assert "awaiting review" in ready.content_text
        course.write("commit_turn", transaction_id="partial-board", user_message="Generate",
                     assistant_message="The board is ready and one passage awaits review.", document=ready)
        return ready

    saved = review_then_save()
    reopened = course.store.load_package("owner", package_id=course.package.id).lessons[0].board_document
    assert reopened.content_text == saved.content_text
