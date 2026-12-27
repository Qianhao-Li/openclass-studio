"""Translate assignment-style button actions to the equivalent OpenUI state steps."""

import ast
import json
import re

_LEX = re.compile(
    r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60(?:\\.|[^\x60\\])*\x60|//[^\r\n]*|/\*[\s\S]*?\*/|[@$]?[A-Za-z_]\w*|[()[\]{},;]"""
)
_ASSIGN = re.compile(r"^\s*(\$\w+)\s*=(?!=)\s*(.+?)\s*$", re.S)
_CLOSE = {")": "(", "]": "[", "}": "{"}
_ACTION_SLOTS = {"Button", "IconButton", "Pressable"}


def literal_scene_sources(source):
    """Read only literal code arguments of imported AnswerUI Scene calls."""
    frames, scripts = [], []
    previous, end = "", 0
    for token in _LEX.finditer(source):
        t = token[0]
        if t.startswith(("//", "/*")):
            continue
        if t in {"(", "[", "{"}:
            name = (
                previous if t == "(" and not source[end : token.start()].strip() else ""
            )
            frames.append([t, name, 0, token.end()])
        elif (t in _CLOSE or t == ",") and frames:
            frame = frames[-1]
            if t in _CLOSE and frame[0] != _CLOSE[t]:
                raise ValueError("Unbalanced scene program")
            if frame[1] == "Scene" and frame[2] == 2:
                literal = source[frame[3] : token.start()].strip()
                if not literal.startswith('"'):
                    raise ValueError("An imported scene requires literal code")
                code = json.loads(literal, strict=False)
                if not isinstance(code, str):
                    raise ValueError("Invalid scene source")
                scripts.append(
                    re.sub(
                        r"</(script)", lambda m: "<\\/" + m[1], code, flags=re.I
                    ).replace("<!--", "<\\!--")
                )
            if t == ",":
                frame[2] += 1
                frame[3] = token.end()
            else:
                frames.pop()
        previous, end = t, token.end()
    return scripts


def _split(text, separator):
    opened, parts, start = [], [], 0
    for m in _LEX.finditer(text):
        t = m[0]
        if t in {"(", "[", "{"}:
            opened.append(t)
        elif t in _CLOSE:
            if not opened or opened.pop() != _CLOSE[t]:
                return []
        elif t == separator and not opened:
            parts.append(text[start : m.start()].strip())
            start = m.end()
    return [] if opened else [*parts, text[start:].strip()]


def _step_expression(source):
    # Concat in the published catalog joins two arrays. Some writers spell variadic
    # text concatenation this way. Preserve genuine array calls.
    text = re.fullmatch(r"Concat\s*\((.*)\)", source, re.S)
    if text:
        parts = _split(text[1], ",")
        if len(parts) > 2 and parts[0].startswith(('"', "'")):
            return " + ".join("(" + part + ")" for part in parts)
    return source


def _action(value):
    value = value.strip()
    if value.startswith(('"', "'")):
        try:
            value = json.loads(value) if value[0] == '"' else ast.literal_eval(value)
        except (ValueError, SyntaxError, RecursionError):
            return None
        if not isinstance(value, str):
            return None
        value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        assignments = _split(value[1:-1], ",")
    else:
        assignments = _split(value, ";")
    if not assignments:
        return None
    steps = []
    for item in assignments:
        if not item and steps:
            continue
        match = _ASSIGN.fullmatch(item)
        if not match:
            return None
        steps.append(f"@Set({match[1]}, {_step_expression(match[2])})")
    if not steps:
        return None
    return steps[0] if len(steps) == 1 else "Action([" + ", ".join(steps) + "])"


def normalize_action_slots(source):
    if "=" not in source or not any(name in source for name in _ACTION_SLOTS):
        return source
    frames, changes = [], []
    previous, end = "", 0
    for m in _LEX.finditer(source):
        t = m[0]
        if t.startswith(("//", "/*")):
            continue
        if t in {"(", "[", "{"}:
            name = previous if t == "(" and not source[end : m.start()].strip() else ""
            frames.append([t, name, 0, m.end()])
        elif t in _CLOSE or t == ",":
            if frames:
                frame = frames[-1]
                if t in _CLOSE and frame[0] != _CLOSE[t]:
                    return source
                if frame[1] in _ACTION_SLOTS and frame[2] == 1:
                    new = _action(source[frame[3] : m.start()])
                    if new:
                        changes.append((frame[3], m.start(), new))
                if t == ",":
                    frame[2] += 1
                    frame[3] = m.end()
                else:
                    frames.pop()
        previous, end = t, m.end()
    if frames or not changes:
        return source
    for start, end, replacement in reversed(changes):
        source = source[:start] + replacement + source[end:]
    return source
