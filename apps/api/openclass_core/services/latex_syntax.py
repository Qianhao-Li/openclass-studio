"""Balanced boundaries for TeX embedded in ordinary document text."""
from __future__ import annotations

import re

_TEXT_COMMAND = re.compile(r"\\(?:text(?:bf|it|sf|tt|rm|normal)?|operatorname)\*?\s*\{")
_ARROW_LABELS = re.compile(
    r"\\x(?:left|right|leftright|Left|Right|Leftright)arrow[ \t]*"
    r"(?:\[(?P<below>[^\[\]{}\\\n]*)\][ \t]*)?\{(?P<above>[^{}\\\n]*)\}"
)
_NON_ASCII_LABEL_LETTER = re.compile(r"[\u00c0-\u024f\u3400-\u9fff]")
_LOCALIZED_ROMAN_TEXT = re.compile(r"[\u00c0-\u024f\u3400-\u9fff（）。，、；：]+")
_ROMAN_COMMAND = re.compile(r"\\mathrm\s*\{")
_FORMULA_CHAR = re.compile(r"[A-Za-z0-9α-ωΑ-Ω\\_{}\[\]^()!+\-−*/=#<>≤≥≈≠±|&';→←∞·\s.,]")
_TOKENS = re.compile(r"\\[A-Za-z]+|[{}]|[A-Za-z]+")
_FUNCTIONS = {"lim", "sin", "cos", "tan", "ln", "log", "sqrt", "exp"}


def _argument_spans(value: str, commands: re.Pattern[str]) -> list[tuple[int, int]]:
    spans = []
    for match in commands.finditer(value):
        if spans and match.start() < spans[-1][1]:
            continue
        depth, end = 1, match.end()
        while end < len(value) and depth:
            if value[end] == "\\":
                end += 2
                continue
            if value[end] == "{":
                depth += 1
            if value[end] == "}":
                depth -= 1
            end += 1
        if depth == 0:
            spans.append((match.start(), end))
    return spans


def without_latex_roman_arguments(value: str) -> str:
    # Roman math can contain nested commands. Skip it only for prose detection.
    for start, end in reversed(_argument_spans(value, _ROMAN_COMMAND)):
        value = value[:start] + " " + value[end:]
    return value


def _literal_spans(value: str, *, for_scan: bool = False) -> list[tuple[int, int]]:
    text = _argument_spans(value, _TEXT_COMMAND)
    spans = [(value.index("{", start) + 1, end - 1) for start, end in text] if for_scan else text.copy()
    for match in _ARROW_LABELS.finditer(value):
        if any(start <= match.start() < end for start, end in text):
            continue
        for group in ("below", "above"):
            label = match[group]
            if label and _NON_ASCII_LABEL_LETTER.search(label):
                spans.append(match.span(group))
    # The upright group can mix symbols, operators and local-language annotations.
    # Mask only its literal characters so bounds and retained TeX stay exact.
    reserved = tuple(spans)
    for start, end in _argument_spans(value, _ROMAN_COMMAND):
        for label in _LOCALIZED_ROMAN_TEXT.finditer(value, start, end):
            if not any(left <= label.start() < right for left, right in reserved):
                spans.append(label.span())
    return sorted(spans)


def latex_syntax_mask(value: str, *, for_scan: bool = False) -> str:
    masked = value
    for start, end in _literal_spans(value, for_scan=for_scan):
        masked = masked[:start] + " " * (end - start) + masked[end:]
    # Mask the control symbol at its original offsets. A bare % still ends raw math;
    # consume pairs of backslashes first so a TeX line break cannot escape it.
    if "%" not in masked:
        return masked
    return re.sub(r"\\\\|\\%", lambda m: "!!" if m[0] == r"\%" else m[0], masked)


def protect_latex_text(value: str):
    originals = []
    text = value
    for start, end in reversed(_literal_spans(value)):
        key = "\\text{\ue300" + str(len(originals)) + "\ue301}"
        originals.append(value[start:end])
        text = text[:start] + key + text[end:]
    def restore(latex):
        return re.sub(r"\\text\{\ue300(\d+)\ue301\}", lambda m: originals[int(m.group(1))], latex)
    return text, restore


def balanced_latex_braces(value: str) -> bool:
    depth = index = 0
    while index < len(value):
        char = value[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        if char == "}":
            depth -= 1
            if depth < 0:
                return False
        index += 1
    return depth == 0


def raw_latex_bounds(value: str, index: int, length: int) -> tuple[int, int] | None:
    masked = latex_syntax_mask(value, for_scan=True)
    if not masked[index:index + length].strip():
        return None
    start, end = index, index + length
    while start > 0 and _FORMULA_CHAR.fullmatch(masked[start - 1]):
        start -= 1
    while end < len(value) and _FORMULA_CHAR.fullmatch(masked[end]):
        end += 1
    if re.search(r"[A-Za-z]:\\|\\\\[A-Za-z]+\\", value[max(0, start - 2):end]):
        return None
    depth, prefix = 0, start
    for match in _TOKENS.finditer(masked[start:end]):
        word, at = match.group(), start + match.start()
        if word == "{":
            depth += 1
            continue
        if word == "}":
            depth -= 1
            continue
        if depth or word.startswith("\\") or len(word) == 1 or word.isupper() or word in _FUNCTIONS:
            continue
        if at > 0 and masked[at - 1].isdigit():
            continue
        if at < index:
            prefix = at + len(word)
        else:
            end = at
            break
    start = prefix
    while start < end and value[start].isspace():
        start += 1
    while end > start and value[end - 1] in " \t\r\n.,，。；;:：":
        end -= 1
    if start >= end or not balanced_latex_braces(value[start:end]):
        return None
    return start, end
