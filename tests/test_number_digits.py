"""Generated heading/caption numbers keep one localized digit style."""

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
style: journal
chapter_numbering: true
---

# بخش اول

## زیر بخش اول

متن.

| الف | ب |
|---|---|
| ۱ | ۲ |
: جدول نمونه {#tbl1}
"""


def _spec():
    raw, warnings = markdown_to_spec(MD)
    assert not warnings
    return parse_spec(raw)


def test_persian_heading_numbers_stay_persian_at_every_level(tmp_path):
    spec = _spec()
    heads = [b for b in spec.blocks if getattr(b, "kind", "") == "heading"]
    assert heads[0].runs[0].text == "۱ "
    assert heads[1].runs[0].text == "۱-۱ "
    assert heads[1].runs[0].preserve_digits is True

    html = render_html(spec)
    assert "۱-۱" in html
    assert "1-1" not in html
    assert "۱-۱" in render_lite_html(spec)[0]

    out = tmp_path / "numbers.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    xml_text = "".join(root.xpath("//w:body//w:t/text()", namespaces=W))
    assert "۱-۱ زیر بخش اول" in xml_text
    assert "1-1" not in xml_text
    # Chapter-scoped caption labels keep Persian digits too.
    assert "جدول ۱-۱" in xml_text
    assert "1-1" not in xml_text


def test_ltr_headings_keep_ascii_numbers(tmp_path):
    raw, _ = markdown_to_spec(
        "---\nrtl: false\nstyle: journal\n---\n\n# Section\n\n## Subsection\n")
    spec = parse_spec(raw)
    heads = [b for b in spec.blocks if getattr(b, "kind", "") == "heading"]
    assert heads[0].runs[0].text == "1 "
    assert heads[1].runs[0].text == "1-1 "
    html = render_html(spec)
    assert "1-1" in html and "۱-۱" not in html
