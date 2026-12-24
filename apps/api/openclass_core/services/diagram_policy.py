"""Recognize pictures made out of glyphs in newly authored teaching content."""

from __future__ import annotations

import re

FIGURE_RULE = """
Use native Open Intelligent UI (OpenUI) / Generative UI components for all charts and
diagrams. Do not draw with text, ASCII punctuation, box drawing, dots, Braille, blocks,
spaced glyphs, Unicode bars, fenced text, or TeX layout tricks. Do not imitate controls or
tell the learner to build a paper substitute. Equations, mathematical matrices and factual
data tables remain native text/math. Preserve the givens, values, labels and reasoning.
If this output channel cannot carry a live figure, state the relationships in precise words
and formulas. Never claim a figure or control is present when it is not. Refer to the
corresponding native board component only after it exists.
"""

FIGURE_ERROR = "Use native OpenUI for drawings. Keep the data and solution; remove text art and TeX drawings."
_GLYPHS = re.compile(r"[\u2500-\u259f]")
_PLACEMENT = re.compile(r"\\(?:hspace|vspace|raisebox|rule|rlap|llap|kern|put|phantom|hphantom|smash|hskip|mkern)\b")
_BARS = re.compile(r"[─━╌╍┈┉═█▇▓▒░▉▊▌▮■●•]{3,}|[▁▂▃▄▅▆▇█]{4,}")
_STROKE = re.compile(r"[-=]{3,}|[.·]{4,}|(?:[+|/\\*<>.oO●○↑→]\s{2,}){1,}[+|/\\*<>.oO●○↑→]")
_TABLE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$")


def text_figure(text: str, *, program=False) -> bool:
    if not text:
        return False
    # Evaluate whole blocks so a normal sequence of minus signs or a single arrow
    # in an equation cannot trigger the picture check.
    for block in re.split(r"\n[ \t]*\n", text):
        # Braille prose is legitimate text. Drawing it in staggered rows
        # or combining it with box-drawing glyphs gives different evidence.
        if len(re.findall(r"[\u2800-\u28ff]", block)) >= 4 and (
            _GLYPHS.search(block) or re.search(r"[●○╱╲]|[\u2800-\u28ff] {3,}", block)
        ):
            return True
        if len(_GLYPHS.findall(block)) >= 4 or _BARS.search(block):
            return True
        if len(_PLACEMENT.findall(block)) >= 3 and (
            re.search(r"\\(?:bullet|circ|vert|rule|longrightarrow|uparrow|rightarrow|overbrace|underbrace|cdots|bigcirc)\b|[●○┼]", block)
            or len(_PLACEMENT.findall(block)) >= 6
        ):
            return True
        if not program and re.search(r"\broot\s*=\s*(?:Col|Row|Card|Svg)\s*\(", block) and re.search(
            r"\b(?:Slider|Svg|Path|Chart|Button)\s*\(", block
        ):
            return True
        rows = 0
        for line in block.splitlines():
            if _TABLE.fullmatch(line) or re.fullmatch(r"\s*(?:-+|=+|_+)\s*", line):
                continue
            if (re.search(r"(?:[+|●○<][-+=]{3,}|[-=]{3,}[+|●○>])", line)
                    and not re.search(r"[\u4e00-\u9fff]{3,}", line)):
                return True
            if not re.search(r"[a-zA-Z]{4,}|[\u4e00-\u9fff]{4,}", line) and _STROKE.search(line):
                rows += 1
                if rows >= 2:
                    return True
    return False


def drawn_nodes(node):
    if node.get("type") in {"interactiveVisualBlock", "codeBlock", "richCodeBlock"}:
        if node.get("type") != "interactiveVisualBlock" and (node.get("attrs") or {}).get("language", "") in ("", "txt", "text", "plain", "ascii"):
            return text_figure("".join(n.get("text", "") for n in node.get("content", [])))
        return False
    if node.get("type") in {"inlineMath", "blockMath"}:
        return text_figure(node.get("attrs", {}).get("latex", ""))
    if node.get("type") in {"paragraph", "heading"}:
        if text_figure("".join("\n" if c.get("type") == "hardBreak" else c.get("text", "")
                                for c in node.get("content", []))):
            return True
    return any(drawn_nodes(c) for c in node.get("content", []))
