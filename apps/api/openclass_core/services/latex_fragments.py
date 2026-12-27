from __future__ import annotations
import re
from collections.abc import Callable
from openclass_core.services.latex_syntax import raw_latex_bounds

LatexFragment = tuple[int, int, str]
DELIMITED = re.compile(
    r"(?<!\\)(?<!\$)\$\$(?P<display>[\s\S]+?)\$\$(?!\$)"
    r"|(?<!\\)\\\[(?P<bracket>[\s\S]+?)\\\]"
    r"|(?<!\\)\\\((?P<paren>[^\n]+?)\\\)"
    r"|(?<![\\$])\$(?!\$)(?P<inline>[^$\n]+?)(?<!\\)\$(?![\d$])"
)
CODE_SPAN = re.compile(r"(?<!\x60)(\x60+)(?!\x60)([\s\S]*?)(?<!\x60)\1(?!\x60)")
_RAW_LATEX_COMMAND_RE = re.compile('\\\\(?:begin|end|frac|dfrac|tfrac|sqrt|lim|sum|prod|int|sin|cos|tan|ln|log|exp|to|left|right|leftarrow|rightarrow|leftrightarrow|Leftarrow|Rightarrow|Leftrightarrow|Longleftarrow|Longrightarrow|Longleftrightarrow|infty|cdot|times|div|leq?|geq?|approx|neq?|pm|sim|in|notin|mid|subseteq?|supseteq?|cup|cap|mathbb|mathcal|mathfrak|mathbf|boldsymbol|mathrm|operatorname|text|ce|pu|dots|cdots|ldots|vdots|partial|nabla|forall|exists|alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|iota|kappa|lambda|mu|xi|pi|rho|varrho|sigma|tau|upsilon|phi|varphi|chi|psi|omega|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Phi|Psi|Omega)(?![A-Za-z])')
_ESCAPED_SET_RE = re.compile('\\\\\\{(?P<body>[^{}\\n]{1,120})\\\\\\}')
_ESCAPED_SET_SIGNAL_RE = re.compile('[_^0-9,=<>≤≥≈≠+\\-−*/]|\\\\[A-Za-z]+|[α-ωΑ-Ω]')
_ORPHAN_MATH_DOLLAR_RE = re.compile('(?:(?<=^)|(?<=[\\s.,，。；;:：、]))\\$(?=$|[\\s.,，。；;:：、])')

def strip_orphan_math_dollars(value: str, *, has_math_signal: Callable[[str], bool]) -> str:
    if value.count('$') % 2 == 0 or not has_math_signal(value):
        return value
    return _ORPHAN_MATH_DOLLAR_RE.sub('', value)

def _raw_latex_candidate_matches(value: str) -> list[re.Match[str]]:
    candidates = list(_RAW_LATEX_COMMAND_RE.finditer(value))
    for match in _ESCAPED_SET_RE.finditer(value):
        body = match.group('body').strip()
        if _ESCAPED_SET_SIGNAL_RE.search(body) or re.fullmatch('[A-Za-z]', body):
            candidates.append(match)
    return sorted(candidates, key=lambda item: (item.start(), -item.end()))

def find_raw_latex_fragments(value: str, *, is_likely_math: Callable[[str], bool], normalize_latex: Callable[[str], str]) -> list[LatexFragment]:
    fragments: list[LatexFragment] = []
    for match in _raw_latex_candidate_matches(value):
        bounds = raw_latex_bounds(value, match.start(), len(match[0]))
        if bounds is None:
            continue
        start, end = bounds
        raw = value[start:end]
        if not is_likely_math(raw):
            continue
        fragments.append((start, end, normalize_latex(raw)))
    if not fragments:
        return []
    merged: list[LatexFragment] = []
    for start, end, _latex in sorted(fragments, key=lambda item: (item[0], -item[1])):
        if not merged or start > merged[-1][1]:
            merged.append((start, end, normalize_latex(value[start:end])))
            continue
        previous_start, previous_end, _previous_latex = merged[-1]
        next_start = min(previous_start, start)
        next_end = max(previous_end, end)
        raw = value[next_start:next_end].strip()
        if is_likely_math(raw):
            merged[-1] = (next_start, next_end, normalize_latex(raw))
        elif end - start > previous_end - previous_start:
            merged[-1] = (start, end, normalize_latex(value[start:end]))
    return merged
