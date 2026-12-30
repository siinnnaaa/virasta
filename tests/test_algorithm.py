"""Algorithm blocks and modern paper statements (inspired by ML papers)."""

from __future__ import annotations

import zipfile

import pytest
from lxml import etree

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import AlgorithmBlock, SpecError, parse_spec
from virasta.pdf_lite import render_lite_html
from virasta.refs import declaration_label
from virasta.verify import verify_source

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

MD = """---
rtl: false
lang: en-US
limitations: "Evaluated on small benchmarks."
broader_impact: "Low societal risk for this task."
reproducibility: "Seeds and hyperparameters are reported."
code_availability: "Code is available in the public repository."
---

# Method {#method}

The training loop is shown in @alg-train.

```algorithm
{
  "caption": "Training loop of the proposed method",
  "label": "alg-train",
  "lines": ["Input: dataset D", "for t = 1 to T do", "  update theta", "end for", "return theta"]
}
```
"""


def _spec(md: str = MD):
    raw, warnings = markdown_to_spec(md)
    assert not warnings
    return parse_spec(raw)


def test_algorithm_numbering_crossref_and_renderers(tmp_path):
    spec = _spec()
    alg = next(b for b in spec.blocks if isinstance(b, AlgorithmBlock))
    assert alg.number == 1 and alg.label == "alg-train"
    assert alg.caption == "Training loop of the proposed method"
    para = next(b for b in spec.blocks
                if getattr(b, "kind", "") == "paragraph"
                and "@alg-train" not in (getattr(b, "text", "") or "")
                and "training loop" in (getattr(b, "text", "") or "").lower())
    text = "".join(r.text for r in para.runs) if para.runs else (para.text or "")
    assert "Algorithm 1" in text

    html = render_html(spec)
    assert "Algorithm 1" in html and "Training loop" in html
    assert 'class="algorithm"' in html and "return theta" in html
    lite = render_lite_html(spec)[0]
    assert "Algorithm 1" in lite and "return theta" in lite

    out = tmp_path / "algorithm.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    xml_text = "".join(root.xpath("//w:body//w:t/text()", namespaces=W))
    assert "Algorithm 1: Training loop of the proposed method" in xml_text
    assert "for t = 1 to T do" in xml_text and "return theta" in xml_text
    assert root.xpath("//w:body//w:pBdr", namespaces=W)


def test_persian_algorithm_is_localized_and_rtl():
    md = """---
rtl: true
lang: fa-IR
---

# روش

رویهٔ پیشنهادی در @alg-fa آمده است.

```algorithm
{"caption": "رویهٔ آزمایشی", "label": "alg-fa", "lines": ["ورودی: داده", "خروجی: مدل"]}
```
"""
    raw, warnings = markdown_to_spec(md)
    assert not warnings
    spec = parse_spec(raw)
    html = render_html(spec)
    assert "الگوریتم ۱" in html and "رویهٔ آزمایشی" in html
    assert 'dir="rtl"' in html
    lite = render_lite_html(spec)[0]
    assert "الگوریتم ۱" in lite and "رویهٔ آزمایشی" in lite


def test_algorithm_from_json_spec_and_validation():
    spec = parse_spec({"blocks": [
        {"type": "algorithm", "text": "a <- 1\nb <- a + 1",
         "caption": "Simple steps", "label": "alg-steps"}]})
    alg = next(b for b in spec.blocks if isinstance(b, AlgorithmBlock))
    assert alg.lines == ["a <- 1", "b <- a + 1"]
    assert alg.number == 1
    with pytest.raises(SpecError, match="algorithm"):
        parse_spec({"blocks": [{"type": "algorithm"}]})
    with pytest.raises(SpecError, match="lines"):
        parse_spec({"blocks": [{"type": "algorithm", "lines": ["", " "]}]})


def test_modern_paper_statements_render_and_verify(tmp_path):
    spec = _spec()
    assert set(spec.statements) == {
        "limitations", "broader_impact", "reproducibility", "code_availability"}
    html = render_html(spec)
    for label in ("Limitations", "Broader impact", "Reproducibility",
                  "Code availability"):
        assert label in html
    assert declaration_label("limitations", rtl=True) == "محدودیت‌ها"
    assert declaration_label("broader_impact", rtl=False) == "Broader impact"
    source = tmp_path / "paper.md"
    source.write_text(MD, encoding="utf-8")
    report = verify_source(source, dest_pdf=tmp_path / "paper.pdf",
                           engine="lite")
    assert report["errors"] == 0, report["items"]
    assert report["warnings"] == 0, report["items"]
