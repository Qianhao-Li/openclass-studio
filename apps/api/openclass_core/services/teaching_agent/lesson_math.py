"""Local presentation repair of already delimited, generated lesson math."""
from __future__ import annotations

import re

from markdown_it import MarkdownIt

from openclass_core.services.board_formula_review import DELIMITED
from openclass_core.services.latex_fragments import CODE_SPAN
from openclass_core.services.rich_document.core import _is_likely_delimited_math

_PRIME = re.compile(r"([a-zA-Z])'(\([+\-−]?[a-zA-Z0-9.]+\))")
_POINT = re.compile(r"\(\s*[+\-−]?[a-zA-Z0-9.]+\s*,\s*[a-zA-Z]\([+\-−]?[a-zA-Z0-9.]+\)\s*\)")
_LABEL = re.compile(r"(\\q?quad\s*)([①-⑳])(?=\s*(?:\\\\|\\end\{))")


def _repair(value):
    stripped = value.strip()
    if _is_likely_delimited_math(stripped, explicit=True):
        return value
    if _PRIME.fullmatch(stripped):
        candidate = _PRIME.sub(r"\1^{\\prime}\2", value)
    elif _POINT.fullmatch(stripped):
        candidate = value.replace(stripped, r"\left" + stripped[:-1] + r"\right)")
    elif stripped.startswith(r"\begin{") and r"\end{" in stripped:
        candidate = _LABEL.sub(r"\1\\text{\2}", value)
    else:
        return value
    return candidate if _is_likely_delimited_math(candidate, explicit=True) else value


def normalize_generated_math(markdown):
    if not any(mark in markdown for mark in ("$", r"\(", r"\[")):
        return markdown
    # Keep literal examples, including multiline code, out of the expression scan.
    lines = markdown.splitlines(keepends=True)
    if '~~~' in markdown or '`' in markdown or re.search(r"(?m)^(?:    |\t)", markdown):
        for token in MarkdownIt("commonmark").parse(markdown):
            if token.type in {"fence", "code_block"} and token.map:
                for i in range(*token.map):
                    lines[i] = "\0" * len(lines[i])
    masked = CODE_SPAN.sub(lambda m: "\0" * len(m[0]), "".join(lines))
    chunks, start = [], 0
    for match in DELIMITED.finditer(masked):
        if "\0" in match[0]:
            continue
        a, b = match.span(match.lastgroup)
        replacement = _repair(markdown[a:b])
        if replacement != markdown[a:b]:
            chunks.extend((markdown[start:a], replacement))
            start = b
    return "".join([*chunks, markdown[start:]])


def repair_excerpt(draft, excerpt):
    """A browser collapses whitespace. Only return an exact, unique in-scope slice."""
    if not excerpt or excerpt in draft:
        return excerpt or ""
    tokens = excerpt.split()
    if not tokens:
        return ""
    matches = re.finditer(r"\s+".join(map(re.escape, tokens)), draft)
    first = next(matches, None)
    if first is None or next(matches, None) is not None:
        return ""
    return first[0]
