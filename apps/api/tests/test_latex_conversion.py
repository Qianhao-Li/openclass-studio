import pytest
from docx.oxml.ns import qn

from openclass_core.services.latex_to_omml import latex_to_math_children
from openclass_core.services.rich_document.core import _normalize_latex


@pytest.mark.parametrize(("source", "expected"), [
    (r"\sigma/\sqrt m", r"\frac{\sigma}{\sqrt m}"),
    (r"1/\sqrt{m}", r"\frac{1}{\sqrt{m}}"),
    (r"(a+b)/\sqrt[3]{m}", r"\frac{a+b}{\sqrt[3]{m}}"),
    (r"a/\frac{b}{c}", r"\frac{a}{\frac{b}{c}}"),
    (r"a/\sqrt{\frac{b}{c}}", r"\frac{a}{\sqrt{\frac{b}{c}}}"),
    (r"a/\sqrt m^2", r"\frac{a}{\sqrt m^2}"),
    (r"a/\mathrm{SE}", r"\frac{a}{\mathrm{SE}}"),
    (r"\frac{\sigma}{\sqrt{m}}", r"\frac{\sigma}{\sqrt{m}}"),
    (r"\begin{aligned} a&=b\\c&=d\end{aligned}", r"\begin{aligned} a&=b\\c&=d\end{aligned}"),
])
def test_fraction_conversion_preserves_complete_tex_arguments(source, expected):
    result = _normalize_latex(source)
    assert result == expected
    assert _normalize_latex(result) == result


def test_roman_math_keeps_word_equation_structure():
    latex = (
        r"\begin{aligned}"
        r"\boxed{\mathrm{2NaHCO_3}}&\xrightarrow{\text{加热}}\mathrm{Na_2CO_3+CO_2\uparrow+H_2O}\\"
        r"\mathrm{Ag^++Cl^-}&\rightarrow\mathrm{AgCl\downarrow}"
        r"\end{aligned}"
    )
    array, = latex_to_math_children(latex)
    assert array.tag == qn("m:eqArr")
    assert len(array.findall(qn("m:e"))) == 2
    assert list(array.iter(qn("m:borderBox")))
    assert list(array.iter(qn("m:limUpp")))
    assert "".join(node.text or "" for node in array.iter(qn("m:t"))) == "2NaHCO3&⟶加热Na2CO3+CO2↑+H2OAg++Cl-&→AgCl↓"
