"""Append to the current document without disturbing existing blocks and references."""
import pytest


def test_repeated_citation_labels_preserve_each_distinct_source_and_old_document():
    from copy import deepcopy
    from openclass_core.services.rich_document import build_document
    from openclass_core.services.teaching_agent.classroom_board import apply, Write
    from types import SimpleNamespace
    from openclass_core.services.board_citations import validate_board_citation_pairs

    base = build_document(title="Reference",content_text="Old.[^1]\n\n[^1]: Old, p. 3")
    original = deepcopy(base.content_json)
    saved = base
    for i in [1,2]:
        work = SimpleNamespace(document=saved, written=[], batch_blocks=None, request=SimpleNamespace(message="Append"))
        part = Write(markdown=f"Part {i}.[^1]\n\n[^1]: Journal, p. {i}")
        assert apply(work, "write", part) is None
        saved = work.document
        assert validate_board_citation_pairs(saved.content_text) is None
        assert all(saved.content_html.count('id="openclass-ref-'+str(k)+'"')==1 for k in range(1,i+2))
        for k in range(1,i+1):
            assert f"Part {k}.[^{k+1}]" in saved.content_text
            assert f"[^{k+1}]: Journal, p. {k}" in saved.content_text
    assert base.content_json == original
    # New body paragraphs precede the existing endnotes. Both old nodes survive intact.
    blocks = saved.content_json["content"]
    assert [b["type"] for b in blocks] == ["paragraph"] * 3 + ["citationReference"] * 3
    assert [blocks[0], blocks[3]] == original["content"]
    assert saved.content_text.index("Part 1.") < saved.content_text.index("Part 2.") < saved.content_text.index("[^1]:")


@pytest.mark.parametrize("graphic", [
    'root = Col([drawing, Slider($x,1,2,1)])\ndrawing = Svg([])',

    "最远位置\n.───────.\n O ●───────● A",
    "A  +-------+  B\n   |       |\n   +-------+",
    "⣠⠴● C\n     ⣠⠴⠚⠋  ╲\n D ●    A",
    "▼\n0━━1━━2━━3━━4",
    "x         *\n      *   |\n   *      |\n+------------> t",
    "年份 2023 ████\n年份 2024 ██████",
    "~~~text\nO    |    B\n └───●───┘\n~~~",
    r"$$\begin{array}{c}\hspace{1em}\bullet\hspace{2em}\rule{1em}{0.3pt}\hspace{2em}\circ\end{array}$$",
])
def test_figure_must_be_a_component_at_the_write_boundary(graphic):
    from openclass_core.services.teaching_agent.classroom_board import validate_text
    assert "OpenUI" in validate_text(graphic)


@pytest.mark.parametrize("plain", [
    "1. ____\n2. ____", "⠠⠓⠑⠇⠇⠕ ⠸⠺", "A --- B\n\nC --- D", "if (a === b) return true;",
    "x = 1.23\ny = 2.34",
    "| Name | Value |\n|------|-------|\n| A | 71 |", "（1）____， （2）____",
    r"$\begin{pmatrix}1&-1\\-1&1\end{pmatrix}$", r"$x\to y,\quad x\geq 0$",
    "1. -3, -2, -1\n2. +1, +2, +3", "x ∈ (1,5]，设 M = A ∪ B。",
    "The program prints a line.\n```python\nprint('-------')\n```",
    "n=1 时有一个解，n=2 时有两个解。", "A → B → C", "### 例题 3\n\n---\n\n$y=3x+1$"
])
def test_no_false_alarm_on_real_formulas_and_tables(plain):
    from openclass_core.services.teaching_agent.classroom_board import validate_text
    assert validate_text(plain) is None
