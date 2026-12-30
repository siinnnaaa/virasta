"""Mixed Persian/English lines: Latin segments render slightly smaller."""

from __future__ import annotations

import zipfile

from lxml import etree

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import parse_spec
from virasta.pdf_lite import render_lite_html

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

MD = """---
rtl: true
font: Vazirmatn
latin_font: Vazirmatn
font_size: 16
---

این متن فارسی با English word در یک خط است.

This is pure English in an RTL document.

| شاخص | مقدار |
|---|---|
| طیف تراهرتز و MIMO عظیم | 5G |
"""


def _spec(md: str = MD):
    raw, warnings = markdown_to_spec(md)
    assert not warnings
    return parse_spec(raw)


def _docx_root(spec, tmp_path):
    out = tmp_path / "mixed.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        return etree.fromstring(zf.read("word/document.xml"))


def _text(el) -> str:
    return "".join(el.xpath(".//w:t/text()", namespaces=W))


def _vals(el, tag: str) -> list[str]:
    return [x.get(f"{{{W['w']}}}val")
            for x in el.xpath(f".//w:{tag}", namespaces=W)]


def test_mixed_rtl_shrinks_latin_in_html_lite_and_docx(tmp_path):
    spec = _spec()
    # 16 pt Persian -> 0.9 * 16 = 14.4, rounded to Word's half-point grid 14.5.
    html = render_html(spec)
    assert html.count("font-size:14.5pt") == 2  # mixed paragraph + mixed cell
    lite_html = render_lite_html(spec)[0]
    assert lite_html.count("font-size:14.5pt") == 2

    root = _docx_root(spec, tmp_path)
    paras = root.xpath("//w:body/w:p", namespaces=W)
    mixed = next(p for p in paras if _text(p).startswith("این متن"))
    pure = next(p for p in paras if _text(p).startswith("This is"))
    assert _vals(mixed, "sz") == ["29"] and _vals(mixed, "szCs") == ["32"]
    assert _vals(pure, "sz") == ["32"] and _vals(pure, "szCs") == ["32"]
    cells = root.xpath("//w:tbl//w:tc", namespaces=W)
    mixed_cell = next(c for c in cells if "MIMO" in _text(c))
    pure_cell = next(c for c in cells if "5G" in _text(c))
    assert _vals(mixed_cell, "sz") == ["29"] and _vals(mixed_cell, "szCs") == ["32"]
    assert _vals(pure_cell, "sz") == ["32"] and _vals(pure_cell, "szCs") == ["32"]


def test_ratio_one_disables_and_front_matter_configures(tmp_path):
    off_md = MD.replace("font_size: 16", "font_size: 16\nlatin_size_ratio: 1")
    spec = _spec(off_md)
    assert spec.defaults.latin_size_ratio == 1
    html = render_html(spec)
    assert "font-size:14.5pt" not in html
    root = _docx_root(spec, tmp_path)
    mixed = next(p for p in root.xpath("//w:body/w:p", namespaces=W)
                 if _text(p).startswith("این متن"))
    assert _vals(mixed, "sz") == ["32"] and _vals(mixed, "szCs") == ["32"]

    custom = _spec(MD.replace("font_size: 16",
                              "font_size: 16\nlatin_size_ratio: 0.875"))
    assert custom.defaults.latin_size_ratio == 0.875
    # 16 * 0.875 = 14 pt exactly.
    assert "font-size:14pt" in render_html(custom)


def test_ltr_document_keeps_uniform_size(tmp_path):
    spec = _spec("""---
rtl: false
font: Vazirmatn
latin_font: Vazirmatn
font_size: 16
---

English text with a Persian word مثل این and more English.
""")
    html = render_html(spec)
    assert "font-size:14.5pt" not in html
    root = _docx_root(spec, tmp_path)
    para = root.xpath("//w:body/w:p", namespaces=W)[0]
    assert _vals(para, "sz") == ["32"] and _vals(para, "szCs") == ["32"]
