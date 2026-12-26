"""Accept a changed board draft before it can become a history action."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import Any

from openclass_core.models import BoardDocument
from openclass_core.services.board_browser_review import BoardBrowserUnavailable, inspect_board
from openclass_core.services.board_formula_review import (
    FormulaSpan, apply_spans, authored_formulas, certain_spans, is_standalone,
    likely_visible_latex, missing_authored_formulas, raw_candidates,
)
from openclass_core.services.latex_validation import DocumentMathError, document_formulas, validate_document_math
from openclass_core.services.rich_document import document_changed, document_to_markdown
from openclass_core.services.ridoc_v3 import RidocV3Error


@dataclass(frozen=True)
class BoardReviewIssue:
    code: str
    detail: str
    excerpt: str = ""
    block: int | None = None
    block_id: str | None = None
    source_line: int | None = None


class BoardValidationError(RidocV3Error):
    def __init__(self, draft: BoardDocument, issues: list[BoardReviewIssue]) -> None:
        self.draft = draft
        self.issues = issues
        first = issues[0]
        location = (f"Block {first.block + 1}. " if first.block is not None else
                    f"Draft line {first.source_line}. " if first.source_line else "")
        super().__init__(location + first.detail)

    def detail(self) -> dict:
        return {"code": "board_validation_failed", "message": str(self),
                "draft": self.draft.model_dump(mode="json"), "issues": [asdict(issue) for issue in self.issues]}


def _literal_math(block, problems, note):
    """Preserve the source of a failed formula, including its valid neighbours."""
    from copy import deepcopy
    from openclass_core.services.board_formula_review import walk

    invalid = {p.excerpt for p in problems if p.code == "formula_render" and p.excerpt}
    raw = any(p.code == "visible_latex" for p in problems)
    if not (invalid or raw):
        return None
    result = deepcopy(block)
    changed = False
    for _, node in list(walk(result)):
        kind = node.get("type")
        attrs = node.get("attrs") or {}
        if kind in ("inlineMath", "blockMath") and (attrs.get("latex") or "")[:320] in invalid:
            literal = {"type": "text", "marks": [{"type": "code"}], "text": attrs["latex"]}
            node.clear()
            if kind == "blockMath":
                node.update(type="paragraph", attrs={k:v for k,v in attrs.items() if k!="latex"}, content=[literal])
            else:
                node.update(literal)
        elif raw and kind == "text" and likely_visible_latex(node["text"]) and not node.get("marks"):
            node["marks"] = [{"type":"code"}]
        else:
            continue
        changed = True
    if not changed:
        return None
    if result["type"] in ("paragraph", "heading"):
        result["content"].append({"type": "text", "text": " (" + note + ")"})
    return result


def _recover_generated_blocks(before, draft, issues):
    from openclass_core.services.board_generation_feedback import current_board_repairs
    from openclass_core.services.interface_locale import current_interface_locale
    from openclass_core.services.rich_document import is_document_empty, rebuild_document_from_content_json

    recovery = current_board_repairs()
    if recovery is None or not _source.get():
        return None
    local_codes = {"text_figure", "formula_render", "visible_latex", "clipped", "covered", "overlap"}
    changed = _unchanged_blocks(before, draft)
    targets = {issue.block for issue in issues
               if issue.code in local_codes and issue.block is not None and issue.block not in changed}
    if not targets or any(issue.block not in targets and issue.code != "missing_projection" for issue in issues):
        return None
    roots = _roots(draft)
    prior = {_block_id(block): block for block in _roots(before) if _block_id(block)}
    note = {"zh-CN": "此处内容待核对。", "fr": "Passage à vérifier."}.get(
        current_interface_locale(), "This passage is awaiting review.")
    nodes = list(roots)
    for index in targets:
        local = [i for i in issues if i.block == index]
        literal = _literal_math(roots[index], local, note)
        if literal is not None:
            nodes[index] = literal
            continue
        if len(targets) == len(roots):
            return None
        identity = _block_id(roots[index])
        # Older unlabelled blocks may also have an unambiguous predecessor.
        original = prior.get(identity)
        if (not identity and len(roots) == len(_roots(before)) and len(changed) == len(roots) - 1
                and all(i == pos for i, pos in changed.items())):
            original = _roots(before)[index]
        nodes[index] = original or {"type": "paragraph",
            **({"attrs": {"blockId": identity}} if identity else {}),
            "content": [{"type": "text", "text": note}]}
    candidate = rebuild_document_from_content_json(draft, {**draft.content_json, "content": nodes})
    if is_document_empty(candidate) or not document_changed(before, candidate):
        return None
    try:
        result = review_board_change(before, candidate, authored=True, recover_local=False)
    except BoardValidationError:
        return None
    recovery.append(BoardValidationError(draft, issues).detail())
    return result


_source = ContextVar("board_format_source", default=False)


@contextmanager
def board_format_review(*, authored: bool = False) -> Iterator[None]:
    token = _source.set(authored)
    try:
        yield
    finally:
        _source.reset(token)


def _roots(document: BoardDocument) -> list[dict]:
    return document.content_json.get("content") or []


def _block_id(block: dict) -> str | None:
    return (block.get("attrs") or {}).get("blockId") or None


def _unchanged_blocks(before: BoardDocument, after: BoardDocument) -> dict[int, int]:
    original = _roots(before)
    ids = {_block_id(block): i for i, block in enumerate(original) if _block_id(block)}
    same = {}
    for index, block in enumerate(_roots(after)):
        prior = ids.get(_block_id(block), index)
        if prior < len(original) and original[prior] == block:
            same[index] = prior
    return same


def _issue(document: BoardDocument, block: int, code: str, detail: str, excerpt: str = "") -> BoardReviewIssue:
    roots = _roots(document)
    identity = _block_id(roots[block]) if 0 <= block < len(roots) else None
    return BoardReviewIssue(code, detail, excerpt[:320], block, identity)


def _inspect(document: BoardDocument) -> dict:
    try:
        return inspect_board(document)
    except BoardBrowserUnavailable as exc:
        raise BoardValidationError(document, [BoardReviewIssue("browser_unavailable", str(exc))]) from exc


def _validated_repairs(
    document: BoardDocument, proposed: dict[tuple[int, ...], tuple[FormulaSpan, ...]],
) -> BoardDocument:
    if not proposed:
        return document
    # Each proposed formula must compile with exactly the source that will be stored.
    # Validate pairs in a batch and retry only individual candidates if necessary.
    result = apply_spans(document, proposed)
    try:
        validate_document_math(result)
    except DocumentMathError:
        accepted = {}
        for path, spans in proposed.items():
            synthetic = document.model_copy(update={"content_json": {"type": "doc", "content": [
                {"type": "blockMath", "attrs": {"latex": span.latex}} for span in spans
            ]}})
            try:
                validate_document_math(synthetic)
            except DocumentMathError:
                continue
            accepted[path] = spans
        return apply_spans(document, accepted)
    return result


def _render_issues(document: BoardDocument, before: BoardDocument, report: dict, same: dict[int, int]) -> list[BoardReviewIssue]:
    issues = []
    formula_rows = report["math"]
    for index, row in enumerate(formula_rows):
        if row["error"]:
            issues.append(_issue(document, row["block"], "formula_render",
                                 f"Formula {index + 1}: {row['error']}", row["latex"]))
    expected = Counter(document_formulas(document))
    measured = Counter((row["latex"], row["display"]) for row in formula_rows)
    if measured != expected:
        issues.append(BoardReviewIssue("missing_projection", "A formula is missing from the rendered board."))
    for row in report["blocks"]:
        if row["block"] not in same:
            for text in row["text"]:
                if likely_visible_latex(text):
                    issues.append(_issue(document, row["block"], "visible_latex",
                                         "LaTeX is still displayed as plain text.", text))
                    break
    prior = {}
    if before.page_settings == document.page_settings and any(row["block"] in same for row in report["issues"]):
        prior = {(row["block"], row["kind"]): row.get("pixels", 0) for row in _inspect(before)["issues"]}
    for row in report["issues"]:
        index = row["block"]
        pixels = row.get("pixels", 0)
        if prior.get((same.get(index), row["kind"]), -1) >= pixels:
            continue
        detail = (f"The browser measured {pixels} px of clipped content." if row["kind"] == "clipped"
                  else "Another board block covers this content in the browser.")
        issues.append(_issue(document, index, row["kind"], detail))
    return issues


def _only_plain_text(before, document, same):
    """Unformatted paragraph edits do not alter the layout model or any formula."""
    from openclass_core.services.diagram_policy import text_figure

    old, new = _roots(before), _roots(document)
    if before.page_settings != document.page_settings or len(old) != len(new) or len(same) == len(new):
        return False
    for index, (left, right) in enumerate(zip(old, new)):
        if same.get(index) == index:
            continue
        if left.get("type") != "paragraph" or right.get("type") != "paragraph":
            return False
        attrs = right.get("attrs") or {}
        if left.get("attrs") != right.get("attrs") or any(v for k, v in attrs.items() if k != "blockId"):
            return False
        for block in (left, right):
            pieces = block.get("content") or []
            if len(pieces) != 1 or pieces[0].get("type") != "text" or pieces[0].get("marks"):
                return False
            value = pieces[0].get("text", "")
            if "$" in value or "\\" in value or likely_visible_latex(value) or text_figure(value):
                return False
    # A partially converted source still needs the dropped-formula check.
    return document.content_text == document_to_markdown(document)


def review_board_change(before: BoardDocument, document: BoardDocument, *, authored: bool = False,
                        recover_local: bool = False) -> BoardDocument:
    if not document_changed(before, document):
        return document
    original = document
    same = _unchanged_blocks(before, document)
    if _only_plain_text(before, document, same):
        return document
    expected_source = authored_formulas(
        document.content_text,
        projected_tables=document.content_text == document_to_markdown(document),
    ) if authored or _source.get() else []
    items = [item for item in raw_candidates(document) if item.path[0] not in same]
    certain = {
        item.path: spans for item in items
        if (spans := certain_spans(item.text, standalone=is_standalone(document, item)))
    }
    document = _validated_repairs(document, certain)
    report = _inspect(document)
    issues = _render_issues(document, before, report, same)
    if authored or _source.get():
        from openclass_core.services.diagram_policy import FIGURE_ERROR, drawn_nodes

        for index, node in enumerate(_roots(document)):
            if index not in same and drawn_nodes(node):
                issues.append(_issue(document, index, "text_figure", FIGURE_ERROR))
    for line, formula in missing_authored_formulas(expected_source, document):
        issues.append(BoardReviewIssue("missing_formula", "A formula in the source draft did not become a formula node.",
                                       formula[:320], source_line=line))
    if issues:
        if recover_local:
            recovered = _recover_generated_blocks(before, document, issues)
            if recovered is not None:
                return recovered
        # Keep the draft that still contains the source when conversion lost it.
        if any(issue.code == "missing_formula" for issue in issues):
            document = document.model_copy(update={"content_text": original.content_text})
        raise BoardValidationError(document, issues)
    return document
