"""Native Word equations (OMML) from the supported LaTeX subset."""

from __future__ import annotations

import zipfile

import pytest

from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import (
    DocumentSpec,
    EquationBlock,
    PageSpec,
    Run,
    SpecError,
    TextBlock,
    parse_spec,
)
from virasta.omml import OmmlError, latex_to_omml, _Parser


def test_latex_to_omml_structures():
    frac = latex_to_omml(r"\frac{a}{b}")
    assert frac and "<m:f>" in frac and "<m:num>" in frac and "<m:den>" in frac
    assert 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"' in frac

    script = latex_to_omml(r"x_i^2 + \alpha")
    assert "<m:sSubSup>" in script and "<m:sub>" in script and "<m:sup>" in script
    assert "α" in script

    root = latex_to_omml(r"\sqrt{x} + \sqrt[3]{y}")
    assert root.count("<m:rad>") == 2 and "<m:degHide" in root and "<m:deg>" in root

    delim = latex_to_omml(r"\left( \frac{a}{b} \right)")
    assert "<m:d>" in delim and "<m:begChr" in delim and "<m:endChr" in delim

    matrix_src = r"\begin{pmatrix} a & b \\ c & d \end{pmatrix}"
    matrix = latex_to_omml(matrix_src)
    assert matrix and "<m:m>" in matrix and matrix.count("<m:mr>") == 2
    assert matrix.count("<m:e>") == 4

    funcs = latex_to_omml(r"\sin x \leq \infty \cdot y")
    assert "≤" in funcs and "∞" in funcs and "⋅" in funcs
    assert "sin" in funcs


def test_latex_outside_subset_returns_none():
    assert latex_to_omml(r"\unknowncommand{x}") is None
    assert latex_to_omml(r"\begin{align} a &= b \end{align}") is None
    assert latex_to_omml(r"\frac{a}") is None
    assert latex_to_omml("") is None
    assert latex_to_omml(r"\left( x") is None
    with pytest.raises(OmmlError):
        _Parser(r"\frac{a}").parse()


def test_equations_option_parsing():
    spec = parse_spec({"equations": "image", "blocks": [
        {"type": "paragraph", "text": "x"}]})
    assert spec.equations == "image"
    default = parse_spec({"blocks": [{"type": "paragraph", "text": "x"}]})
    assert default.equations == "omml"
    with pytest.raises(SpecError, match="equations"):
        parse_spec({"equations": "mathml", "blocks": [
            {"type": "paragraph", "text": "x"}]})
    raw, _ = markdown_to_spec("---\nequations: image\n---\n# T\n\nBody.\n")
    assert raw["equations"] == "image"


def test_docx_uses_omml_for_display_and_inline_math(tmp_path):
    spec = DocumentSpec(
        page=PageSpec(rtl=False),
        blocks=[
            EquationBlock(latex=r"\frac{a}{b} + x^2", numbered=True,
                          number=1, label="eq-1"),
            TextBlock(kind="paragraph", text="Euler: ",
                      runs=[Run(text="Euler: "),
                            Run(text="", omml_tex=r"e^{i\pi}")]),
        ],
    )
    out = tmp_path / "omml.docx"
    report = build_docx(spec, out, embed=False)
    assert "warnings" not in report
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
    assert xml.count("<m:oMath") == 2
    assert "<m:f>" in xml and "<m:sSup>" in xml
    assert xml.count("<m:oMath") == 2 and "(1)" in xml
    assert media == []


def test_unsupported_equation_warns_and_falls_back(tmp_path):
    spec = DocumentSpec(
        page=PageSpec(rtl=False),
        blocks=[EquationBlock(latex=r"\unknowncmd{x}", numbered=True, number=1)],
    )
    out = tmp_path / "fallback.docx"
    report = build_docx(spec, out, embed=False)
    assert any("OMML" in w for w in report.get("warnings", []))
    assert out.exists()
