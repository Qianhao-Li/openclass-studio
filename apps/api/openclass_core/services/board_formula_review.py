"""Locate and retype authored LaTeX without changing the original formula."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Any

from markdown_it import MarkdownIt

from openclass_core.models import BoardDocument
from openclass_core.services.latex_fragments import CODE_SPAN
from openclass_core.services.latex_validation import document_formulas
from openclass_core.services.rich_document import rebuild_document_from_content_json
from openclass_core.services.rich_document.core import _is_likely_delimited_math, _normalize_latex, _raw_latex_fragments

Node = dict[str, Any]
Path = tuple[int, ...]
MATH_TYPES = {"inlineMath", "blockMath"}
CODE_TYPES = {"codeBlock", "richCodeBlock"}
DELIMITED = re.compile(
    r"(?<!\\)(?<!\$)\$\$(?P<display>[\s\S]+?)\$\$(?!\$)"
    r"|(?<!\\)\\\[(?P<bracket>[\s\S]+?)\\\]"
    r"|(?<!\\)\\\((?P<paren>[^\n]+?)\\\)"
    r"|(?<![\\$])\$(?!\$)(?P<inline>[^$\n]+?)(?<!\\)\$(?!\$)"
)
CONTROL_WORD = re.compile(r"(?<!\\)\\[A-Za-z]{2,}")
MATH_PUNCTUATION = re.compile(r"(?<!\\)(?:\\[][()]|\$\$|[_^]\{[^{}\n]+})")
OPENING_DOLLAR = re.compile(r"(?<![\\$\w])\$(?![\s$\d])(?=[A-Za-z\\({])")
CLOSING_DOLLAR = re.compile(r"(?<=[\w)}\]])\$(?![\w$])")
FILE_PATH = re.compile(r"(?:[A-Za-z]:\\|\\\\[A-Za-z]+\\)[^\s]+")



def keep_literal(node: Node) -> bool:
    return node.get("type") in CODE_TYPES or any(
        isinstance(mark, dict) and mark.get("type") == "code" for mark in node.get("marks", [])
    )


def walk(node: Node, path: Path = ()) -> Iterator[tuple[Path, Node]]:
    if keep_literal(node):
        return
    yield path, node
    for index, child in enumerate(node.get("content") or ()):
        if isinstance(child, dict):
            yield from walk(child, (*path, index))


def node_at(tree: Node, path: Path) -> Node:
    for index in path:
        tree = tree["content"][index]
    return tree


def likely_visible_latex(text: str) -> bool:
    visible = FILE_PATH.sub("", text)
    return bool(
        CONTROL_WORD.search(visible) or MATH_PUNCTUATION.search(visible)
        or OPENING_DOLLAR.search(visible) or CLOSING_DOLLAR.search(visible)
    )


def _formula_match(match: re.Match[str]) -> str:
    return next(group.strip() for group in match.groups() if group is not None)


def authored_formulas(markdown: str, *, projected_tables: bool = False) -> list[tuple[int, str]]:
    """Record explicit formula occurrences before conversion, outside literal examples."""
    lines = markdown.splitlines(keepends=True)
    for token in MarkdownIt("commonmark").enable("table").parse(markdown):
        if token.type in {"fence", "code_block"} and token.map:
            for index in range(*token.map):
                lines[index] = "\n"
        elif projected_tables and token.type == "table_open" and token.map:
            # The board's table projection escapes every backslash and pipe once.
            for index in range(*token.map):
                lines[index] = re.sub(r"\\([\\|])", r"\1", lines[index])
    prose = CODE_SPAN.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), "".join(lines))
    line_ends = [match.start() for match in re.finditer("\n", prose)]
    captured = []
    for match in DELIMITED.finditer(prose):
        latex = _formula_match(match)
        if latex and _is_likely_delimited_math(latex, explicit=True):
            captured.append((bisect_right(line_ends, match.start()) + 1, latex))
    unwrapped = DELIMITED.sub(lambda match: re.sub(r"[^\n]", " ", match[0]), prose)
    for number, line in enumerate(unwrapped.splitlines(), 1):
        value = line.strip()
        if likely_visible_latex(value):
            formula = _raw_latex_fragments(value)
            if len(formula) == 1 and formula[0][:2] == (0, len(value)):
                captured.append((number, value))
    return sorted(captured, key=lambda item: item[0])


def missing_authored_formulas(
    source: list[tuple[int, str]], document: BoardDocument,
) -> list[tuple[int, str]]:
    present = Counter(_normalize_latex(latex) for latex, _ in document_formulas(document))
    missing = []
    for line, latex in source:
        signature = _normalize_latex(latex)
        if present[signature]:
            present[signature] -= 1
        else:
            missing.append((line, latex))
    return missing


@dataclass(frozen=True)
class FormulaSpan:
    start: int
    end: int
    latex: str
    display: bool = False


@dataclass(frozen=True)
class TextCandidate:
    path: Path
    text: str


def raw_candidates(document: BoardDocument) -> list[TextCandidate]:
    return [
        TextCandidate(path, text)
        for path, node in walk(document.content_json)
        if node.get("type") == "text" and (text := node.get("text")) and likely_visible_latex(text)
    ]


def certain_spans(text: str, *, standalone: bool) -> tuple[FormulaSpan, ...]:
    spans = tuple(
        FormulaSpan(match.start(), match.end(), latex, bool(match["display"] or match["bracket"]))
        for match in DELIMITED.finditer(text)
        if (latex := _formula_match(match)) and _is_likely_delimited_math(latex, explicit=True)
    )
    if spans:
        return spans
    # A single unmatched opening dollar immediately followed by a complete
    # TeX expression has exact local bounds. Never guess the missing text.
    if text.count("$") == 1 and "\\" in text:
        pos = text.index("$")
        if not pos or text[pos-1].isspace():
            for start, end, latex in _raw_latex_fragments(text):
                if start == pos + 1 and latex == text[start:end] and CONTROL_WORD.search(latex):
                    return (FormulaSpan(pos, end, latex, False),)
    if not standalone:
        return ()
    stripped = text.strip()
    start = len(text) - len(text.lstrip())
    fragments = _raw_latex_fragments(stripped)
    if len(fragments) == 1 and fragments[0][:2] == (0, len(stripped)):
        return (FormulaSpan(start, start + len(stripped), stripped, True),)
    return ()


def is_standalone(document: BoardDocument, item: TextCandidate) -> bool:
    if len(item.path) == 1:
        return node_at(document.content_json, item.path).get("type") == "blockMath"
    if len(item.path) != 2:
        return False
    block = node_at(document.content_json, item.path[:-1])
    leaf = node_at(document.content_json, item.path)
    return block.get("type") == "paragraph" and len(block["content"]) == 1 and not leaf.get("marks")


def apply_spans(document: BoardDocument, replacements: dict[Path, tuple[FormulaSpan, ...]]) -> BoardDocument:
    if not replacements:
        return document
    tree = deepcopy(document.content_json)
    expected = Counter(document_formulas(document))
    # Replacing later siblings first keeps paths into the original tree stable.
    for path, spans in sorted(replacements.items(), reverse=True):
        parent, index = node_at(tree, path[:-1]), path[-1]
        node = parent["content"][index]
        node_kind = node.get("type")
        math = node_kind in MATH_TYPES
        text = node["attrs"]["latex"] if math else node["text"]
        if math:
            expected[(text, node_kind == "blockMath")] -= 1
        span = spans[0]
        display = (len(spans) == 1 and span.display
                   and is_standalone(document, TextCandidate(path, text))
                   and not (text[:span.start] + text[span.end:]).strip())
        if display:
            tree["content"][path[0]] = {"type": "blockMath",
                "attrs": {**((node if math else parent).get("attrs") or {}), "latex": span.latex}}
            expected[(span.latex, True)] += 1
            continue
        nodes = []
        text_attributes = {"type": "text", **({"marks": node["marks"]} if node.get("marks") else {})}
        cursor = 0
        for span in spans:
            if span.start > cursor:
                nodes.append({**text_attributes, "text": text[cursor:span.start]})
            nodes.append({"type": "inlineMath", "attrs": {"latex": span.latex},
                          **({"marks": node["marks"]} if node.get("marks") else {})})
            expected[(span.latex, False)] += 1
            cursor = span.end
        if cursor < len(text):
            nodes.append({**text_attributes, "text": text[cursor:]})
        if node_kind == "blockMath":
            block_attrs = {key: value for key, value in node.get("attrs", {}).items() if key != "latex"}
            tree["content"][path[0]] = {"type": "paragraph", "attrs": block_attrs, "content": nodes}
        else:
            parent["content"][index:index + 1] = nodes
    repaired = rebuild_document_from_content_json(document, tree)
    if Counter(document_formulas(repaired)) != expected:
        raise ValueError("The repaired board does not contain the original formula sources.")
    return repaired
