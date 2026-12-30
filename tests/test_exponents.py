"""Numeric exponents and Latin-number tokens in Persian documents."""

from __future__ import annotations

import zipfile

from lxml import etree

from virasta.docx_reader import read_docx
from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import TableBlock, parse_spec
from virasta.pdf_lite import render_lite_html

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _spec(md: str):
    raw, warnings = markdown_to_spec(md)
    assert not warnings
    return parse_spec(raw)


def test_table_cells_fold_sup_sub_markup(tmp_path):
    spec = _spec("""---
rtl: true
---

| شاخص | مقدار | مولکول |
|:---|:---|:---|
| تراکم | 10<sup>6</sup> دستگاه بر km² | H<sub>2</sub>O |
: جدول توان
""")
    table = next(b for b in spec.blocks if isinstance(b, TableBlock))
    assert table.rows[1] == ["تراکم", "10⁶ دستگاه بر km²", "H₂O"]

    html = render_html(spec)
    assert "vertical-align:super" in html and "vertical-align:sub" in html
    assert "10^6" not in html and "^" not in html
    assert "vertical-align:super" in render_lite_html(spec)[0]

    out = tmp_path / "exp.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    verts = [v.get(f"{{{W['w']}}}val")
             for v in root.xpath("//w:tbl//w:vertAlign", namespaces=W)]
    assert "superscript" in verts and "subscript" in verts
    assert "^" not in "".join(root.xpath("//w:tbl//w:t/text()", namespaces=W))
    # Reading the table back restores the canonical plain-text form.
    back = read_docx(out)
    table = next(b for b in back["blocks"] if b["type"] == "table")
    assert table["rows"][1] == ["تراکم", "10⁶ دستگاه بر km²", "H₂O"]


def test_cover_abstract_sup_markup_renders_as_superscript(tmp_path):
    spec = _spec("""---
rtl: false
cover: true
abstract: "Density reaches 10<sup>7</sup> devices per square kilometer."
---

Body.
""")
    html = render_html(spec)
    assert "10<sup>7</sup>" not in html  # markup is parsed, not shown literally
    assert "vertical-align:super" in html
    out = tmp_path / "cover.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    vals = [v.get(f"{{{W['w']}}}val")
            for v in root.xpath("//w:body/w:p//w:vertAlign", namespaces=W)]
    assert "superscript" in vals


def test_paragraph_superscript_renders_and_roundtrips(tmp_path):
    spec = _spec("""---
rtl: true
---

چگالی 10<sup>6</sup> دستگاه و 6G است.
""")
    html = render_html(spec)
    assert "vertical-align:super" in html and "6G" in html
    out = tmp_path / "para.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    vals = [v.get(f"{{{W['w']}}}val")
            for v in root.xpath("//w:body/w:p//w:vertAlign", namespaces=W)]
    assert "superscript" in vals
    text = "".join(root.xpath("//w:body/w:p//w:t/text()", namespaces=W))
    assert "6G" in text and "10" in text
    back = read_docx(out)
    runs = back["blocks"][0]["runs"]
    assert any(r.get("superscript") and r.get("text") == "6" for r in runs)
    assert "6G" in "".join(r.get("text", "") for r in runs)
