"""Two-column journal layout (Chrome CSS columns, DOCX sections, lite fallback)."""

from __future__ import annotations

import re
import zipfile

import pymupdf
import pytest

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import SpecError, parse_spec
from virasta.pdf_lite import build_pdf_lite

LONG_DOC = """---
title: Journal Paper
rtl: false
columns: 2
column_gap_mm: 6
---

# Introduction

{paras}

## Methods

| a | b | c | d |
|---|---|---|---|
| 1 | 2 | 3 | 4 |

{tail}

# Conclusion

Final paragraph in the second column flow.
"""


def _long_markdown(paragraphs: int = 12) -> str:
    paras = "\n\n".join(
        (f"Paragraph {i} with enough words to fill the narrow column and flow "
         "to the next line smoothly across several lines of text. ") * 3
        for i in range(paragraphs))
    tail = "\n\n".join(
        (f"After the wide table paragraph {i} continues the two-column flow "
         "with several more words and lines. ") * 2
        for i in range(4))
    return LONG_DOC.replace("{paras}", paras).replace("{tail}", tail)


def test_columns_parse_front_matter_and_style():
    spec_dict, _ = markdown_to_spec(_long_markdown(1))
    spec = parse_spec(spec_dict)
    assert spec.page.columns == 2
    assert spec.page.column_gap_mm == 6

    styled = parse_spec({"style": "journal", "blocks": [
        {"type": "paragraph", "text": "x"}]})
    assert styled.page.columns == 2
    assert styled.page.column_gap_mm == 6
    assert styled.page.width_mm == pytest.approx(210)
    assert styled.page.rtl is True

    with pytest.raises(SpecError, match="columns"):
        parse_spec({"page": {"columns": 9}, "blocks": [
            {"type": "paragraph", "text": "x"}]})
    with pytest.raises(SpecError, match="columns"):
        markdown_to_spec("---\ncolumns: many\n---\n# x\n")


def test_html_wraps_columns_and_spans_wide_blocks(tmp_path):
    spec_dict, _ = markdown_to_spec(_long_markdown(2))
    spec = parse_spec(spec_dict)
    html = render_html(spec)
    assert ".cols { column-count:2; column-gap:6mm; }" in html
    assert '<div class="cols">' in html
    # The title stays full width before the column flow.
    title_pos = html.index("Journal Paper")
    cols_pos = html.index('<div class="cols">')
    assert title_pos < cols_pos
    # The 4-column table breaks out of the columns.
    table_pos = html.index("<table", cols_pos)
    between = html[cols_pos:table_pos]
    assert between.count("</div>") >= 1
    assert html.count('<div class="cols">') >= 2  # reopened after the table
    # Without columns there is no wrapper or column CSS.
    plain_dict, _ = markdown_to_spec("# Title\n\nText.\n")
    plain = render_html(parse_spec(plain_dict))
    assert "column-count" not in plain and 'class="cols"' not in plain


def test_docx_sections_switch_columns(tmp_path):
    spec_dict, _ = markdown_to_spec(_long_markdown(2))
    spec = parse_spec(spec_dict)
    out = tmp_path / "cols.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    cols = re.findall(r"<w:cols\b[^>]*/>", xml)
    assert any('w:num="2"' in c and 'w:space="340"' in c for c in cols)
    assert any('w:num="1"' in c for c in cols)
    # spans: title (1) -> body (2) -> wide table (1) -> body (2)
    assert len(cols) == 4
    assert "<w:sectPr" in xml  # top-level section properties


def test_lite_warns_and_falls_back_to_one_column(tmp_path):
    spec_dict, _ = markdown_to_spec(_long_markdown(1))
    spec = parse_spec(spec_dict)
    report = build_pdf_lite(spec, tmp_path / "lite.pdf")
    assert any("single column" in w for w in report["warnings"])
    doc = pymupdf.open(str(tmp_path / "lite.pdf"))
    try:
        assert doc.page_count >= 1
        # Single column: nearly every line starts at the same left edge.
        words = doc[0].get_text("words")
        assert words
        starts = sorted({round(w[0]) for w in words})
        assert starts[0] < doc[0].rect.width / 3
    finally:
        doc.close()


def test_columns_cover_stays_single_column(tmp_path):
    md = """---
title: Cover Title
rtl: false
columns: 2
cover: true
---

# Introduction

Body text after the cover.
"""
    spec_dict, _ = markdown_to_spec(md)
    spec = parse_spec(spec_dict)
    html = render_html(spec)
    # Everything before the first page break (the cover) is outside .cols.
    break_pos = html.index('class="pb"')
    cols_pos = html.index('<div class="cols">')
    assert cols_pos > break_pos
    out = tmp_path / "cover.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    cols = re.findall(r"<w:cols\b[^>]*/>", xml)
    # cover section (1 col), body section (2 cols)
    assert len(cols) == 2
    assert 'w:num="1"' in cols[0] and 'w:num="2"' in cols[1]


@pytest.fixture()
def _browser():
    from virasta.pdf_writer import BrowserNotFound, find_browser
    try:
        return find_browser()
    except BrowserNotFound:
        pytest.skip("no Chromium-based browser available")


@pytest.mark.slow
def test_chrome_renders_two_columns(tmp_path, _browser):
    from virasta.pdf_writer import build_pdf

    spec_dict, _ = markdown_to_spec(_long_markdown(12))
    spec = parse_spec(spec_dict)
    out = tmp_path / "cols.pdf"
    build_pdf(spec, out, browser=_browser)
    doc = pymupdf.open(str(out))
    try:
        page = doc[0]
        mid = page.rect.width / 2
        words = page.get_text("words")
        left = [w for w in words if w[0] < mid - 10]
        right = [w for w in words if w[0] >= mid + 5]
        assert len(left) > 20 and len(right) > 20
        # Lines stay inside their own column (no line spans the gutter).
        assert max(w[2] for w in left) < min(w[0] for w in right)
    finally:
        doc.close()
