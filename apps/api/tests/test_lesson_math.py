"""Generated exercise notation, full original delivery and bounded repair."""
from types import SimpleNamespace as NS

import pytest

from openclass_core.services.latex_validation import document_formulas, validate_document_math
from openclass_core.services.rich_document import build_document
from openclass_core.services.teaching_agent.lesson_math import normalize_generated_math, repair_excerpt
from openclass_core.services.teaching_agent.lesson_pages import _page


SYSTEM = r"""$$
\begin{cases}
t+3=9,\qquad①\\
u-2=5.\qquad②
\end{cases}
$$"""


def test_preserves_groups_primes_and_numbered_systems():
    source = r"At $(-2,g(-2))$ use $g'(t)$ and $h'(0)$." + "\n\n" + SYSTEM
    repaired = normalize_generated_math(source)
    assert normalize_generated_math(repaired) == repaired
    assert r"\text{①}" in repaired and r"\text{②}" in repaired
    board = build_document(title="Derivatives", content_text=repaired)
    validate_document_math(board)
    assert len(document_formulas(board)) == 4
    assert "t+3=9" in repaired and "u-2=5" in repaired


def test_literal_examples_and_unmarked_text_unchanged():
    literal = chr(96)
    example = "~~~text\n" + SYSTEM + "\n~~~\n\n" + literal + "$f'(x)$" + literal
    for source in [example, r"g'(1) (2,g(2)) ①", r"$2x+5=1$ costs 3 dollars", r"$\text{①}$"]:
        assert normalize_generated_math(source) == source


def test_rendered_excerpt_must_still_be_local():
    snippet = " ".join(SYSTEM[2:-2].split())
    assert repair_excerpt(SYSTEM, snippet) == SYSTEM[2:-2].strip()
    assert not repair_excerpt(SYSTEM+SYSTEM, snippet)
    assert not repair_excerpt(SYSTEM, "a different formula from another step")


@pytest.mark.parametrize("restriction", [
    {"source_chapter_id":"part"},
    {"source_range":{"kind":"pdf_pages","start":1,"end":1}},
    {"source_range":{"kind":"pdf_pages","start":2,"end":2,"metadata":{"native_text_region":[0,0,1,.5]}}},
    {"source_repository_node_id":"resource"},
    {"page_start":4,"page_end":7},
])
def test_a_partial_reference_never_widens_to_the_page(restriction):
    item = NS(source_ingestion_id="a", metadata=dict(input_kind="text",page_coordinate_system="physical_pdf_pages",
        page_start=2,page_end=2,source_version="v",source_content_hash="hash",source_range=dict(kind="pdf_pages",start=2,end=2),
        provenance=dict(input_method="basic_source_text"),source_read_receipt=dict(role="original_source_delivery",
            source_id="a",source_version="v",content_hash="hash",authorization="explicit",grant_id="ok")))
    ref = dict(source_ingestion_id="a", source_content_hash="hash")
    assert _page(item, {("a","hash"):ref}) == 2
    assert _page(item, {("a","hash"):{**ref,**restriction}}) is None
    item.metadata["source_read_receipt"]["authorization"] = "automatic"
    assert _page(item, {("a","hash"):ref}) is None

def test_resume_old_plain_latex_without_regenerating_the_lesson():
    from openclass_core.services.teaching_agent.arrange import Exchange, Script, stages
    doc = build_document(title="Systems",content_text="")
    archive = {}
    turn = NS(request=NS(turn_id="system", allow_multi_node_edit=False), work_keys=set(),
              save=archive.__setitem__,load=archive.__getitem__,check=lambda:None,
              job=NS(data={"skill":False,"board":True}))
    script = Script(steps=[Exchange(kind="lecture",answer="Subtract.",board_goal="Solve")])
    old = "## Two equations\n\n" + SYSTEM
    result = stages(turn,script,None,doc,{},positions=[3],
                    repair={"draft":old, "issues":[{"code":"visible_latex","excerpt":""}]})
    assert result == {0: normalize_generated_math(old)}
    assert len(document_formulas(build_document(title="", content_text=result[0])))==1
