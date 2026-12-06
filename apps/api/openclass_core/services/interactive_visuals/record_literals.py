"""Read bounded, top-level literal record arrays without executing an OpenUI program."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import json
import re


_NAME = r"(?:\$\w+|[A-Za-z_]\w*)"
_NUMBER = r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?"
_STRING = r'"(?:\\.|[^"\\])*"'
_TOKENS = re.compile(
    r'''(?P<assignment>^[ \t]*(?P<name>''' + _NAME + r''')[ \t]*=(?!=))'''
    r'''|"(?:\\[\s\S]|[^"\\])*(?:"|\Z)|'(?:\\[\s\S]|[^'\\])*(?:'|\Z)'''
    r'''|\x60(?:\\[\s\S]|[^\x60\\])*(?:\x60|\Z)|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)|[()[\]{}]''',
    re.MULTILINE,
)
_OBJECT_BODY = rf'(?:{_STRING}|[^{{}}"])*'
_OBJECT = re.compile(rf"\{{({_OBJECT_BODY})\}}")
_ARRAY = re.compile(
    rf"[ \t]*\[\s*({_OBJECT.pattern}(?:\s*,\s*{_OBJECT.pattern}){{1,99}})\s*\][ \t]*(?=\r?$)", re.MULTILINE
)
_FIELD = re.compile(rf"\s*({_STRING}|[A-Za-z_]\w*)\s*:\s*({_STRING}|{_NUMBER})\s*(,|$)")


@dataclass(frozen=True)
class LiteralArray:
    name: str
    rows: list[dict[str, tuple[str | int | float, int, int]]]


def literal_arrays(program):
    if not isinstance(program, str) or len(program) > 18000:
        return []
    declarations = []
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    for token in _TOKENS.finditer(program):
        text = token[0]
        if token["assignment"] and not stack:
            declarations.append((token["name"], token.end()))
        elif text in ("(", "[", "{"):
            stack.append(text)
        elif text in pairs:
            if not stack or stack.pop() != pairs[text]:
                return []
    if stack:
        return []
    counts = Counter(name for name, _ in declarations)
    result = []
    for name, position in declarations:
        match = _ARRAY.match(program, position)
        if counts[name] != 1 or match is None:
            continue
        rows = _literal_rows(match)
        if rows:
            result.append(LiteralArray(name, rows))
    return result


def _literal_rows(match):
    rows = []
    for obj in _OBJECT.finditer(match[1]):
        cells, cursor = {}, 0
        while cursor < len(obj[1]):
            field = _FIELD.match(obj[1], cursor)
            if not field:
                return []
            try:
                key = json.loads(field[1]) if field[1].startswith('"') else field[1]
                value = json.loads(field[2])
            except ValueError:
                return []
            if key in cells or len(cells) >= 24 or (not isinstance(value, str) and len(field[2]) > 28):
                return []
            if type(value) is float and Decimal(str(value)) != Decimal(field[2]):
                return []
            begin = match.start(1) + obj.start(1) + field.start(2)
            cells[key] = (value, begin, begin + len(field[2]))
            cursor = field.end()
        if not cells or (rows and cells.keys() != rows[0].keys()):
            return []
        rows.append(cells)
    return rows


def update_record_literals(program, target, prior, current):
    """Use the old cell IDs to find each record; edit only the two bound literals."""
    source = next((a for a in literal_arrays(program) if a.name == target.array), None)
    if source is None or len(source.rows) != len(prior[1]):
        raise ValueError("The bound record array has changed")
    if len(set(prior[1])) != len(prior[1]) or len(set(current[1])) != len(current[1]):
        raise ValueError("The record row labels must be unique")
    before = {label: (value, key) for label, value, key in zip(*prior[1:], strict=True)}
    after = {key: (label, value) for label, value, key in zip(*current[1:], strict=True)}
    if set(prior[3]) != set(after):
        raise ValueError("The record source cells have changed")
    edits = []
    for row in source.rows:
        label = row.get(target.label)
        value = row.get(target.value)
        if not label or not value or not isinstance(label[0], str) or type(value[0]) not in (int, float):
            raise ValueError("The bound record fields differ from the saved table")
        expected = before.pop(label[0], None)
        if expected is None or value[0] != expected[0]:
            raise ValueError("The record values differ from their saved source cells")
        for literal, revised in zip((label, value), after[expected[1]], strict=True):
            if literal[0] != revised:
                edits.append((literal[1], literal[2], json.dumps(revised, ensure_ascii=False, allow_nan=False)))
    for start, end, replacement in sorted(edits, reverse=True):
        program = program[:start] + replacement + program[end:]
    if len(program) > 18000:
        raise ValueError("The revised record program exceeds the supported size")
    return program
