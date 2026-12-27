import pytest

from openclass_core.models import BoardDocument
from openclass_core.services.latex_validation import DocumentMathError, document_formulas, validate_document_math
from openclass_core.services.rich_document import build_document, rebuild_document_from_content_json
from test_ridoc_learning_sequence import Course


def math_document(latex, *, display=False):
    node = {"type": "blockMath" if display else "inlineMath", "attrs": {"latex": latex}}
    return rebuild_document_from_content_json(BoardDocument(id="board", title="Board"), {
        "type": "doc", "content": [node if display else {"type": "paragraph", "content": [node]}],
    })


@pytest.mark.parametrize("latex", [r"\frac{\sigma}{\sqrt{m}}", r"\sqrt[3]{x}", r"\ce{H2O}"])
def test_valid_formulas_use_editor_parser(latex):
    validate_document_math(math_document(latex))


def test_generated_roman_math_with_nested_commands_survives_conversion():
    latex = r"\boxed{\mathrm{2NaHCO_3\xrightarrow{\text{加热}}Na_2CO_3+CO_2\uparrow+H_2O}}"
    document = build_document(title="Math", content_text=f"$$\n{latex}\n$$")
    assert document_formulas(document) == ((latex, True),)
    validate_document_math(document)


@pytest.mark.parametrize("latex", [r"\frac{1}{\sqrt} m", r"\(x^2\)", r"\unknowncommand{x}", r"\frac{a}{b"])
def test_invalid_syntax_is_rejected_with_formula_location(latex):
    with pytest.raises(DocumentMathError, match="Formula 1:"):
        validate_document_math(math_document(latex))


@pytest.mark.parametrize("method", ["commit_document", "commit_turn"])
def test_formula_source_survives_write_and_reopen_without_renderer(tmp_path, method, monkeypatch):
    course = Course(tmp_path)
    from openclass_core.services import latex_validation
    monkeypatch.setattr(latex_validation, "formula_errors", lambda *_: pytest.fail("Save must not invoke KaTeX"))
    doc = math_document(r"\frac{1}{\sqrt} m")
    kwargs = {"transaction_id": "editable-source", "document": doc}
    if method == "commit_turn":
        kwargs.update(user_message="update", assistant_message="Check the formula.")
    course.write(method, **kwargs)
    saved = course.store.load_package("owner", package_id=course.package.id).lessons[0].board_document
    assert saved.content_json == doc.content_json


def test_valid_formula_survives_save_and_store_reopen(tmp_path):
    course = Course(tmp_path)
    document = math_document(r"\frac{\sigma}{\sqrt{m}}")
    course.write("commit_document", transaction_id="correct", document=document)
    loaded = course.store.load_package("owner", package_id=course.package.id).lessons[0]
    assert loaded.board_document.content_json == document.content_json
    from openclass_core.services.ridoc_workspace_store import RidocWorkspaceStore
    reopened = RidocWorkspaceStore(course.store.root, tmp_path / "runtime.sqlite3")
    assert reopened.load_package("owner", package_id=course.package.id).lessons[0].board_document == loaded.board_document


def test_missing_parser_fails_closed(monkeypatch):
    monkeypatch.setattr("openclass_core.services.latex_validation._valid", {})
    monkeypatch.setattr("openclass_core.services.latex_validation.shutil.which", lambda _name: None)
    with pytest.raises(DocumentMathError, match="unavailable"):
        validate_document_math(math_document(r"\sqrt{unique}"))
