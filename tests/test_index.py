"""Automatic topic index from ``{{index:term}}`` markers."""

from __future__ import annotations

import re
import zipfile

import pymupdf
import pytest

from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import IndexBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite

INDEX_MD = """---
rtl: false
digits: en
page_numbers: "{page}"
---

# Intro

The {{index:alpha}} term and {{index:beta}} term appear here.

<!-- pagebreak -->

# Second

More about {{index:alpha}} on page two, and {{index:gamma}}.
"""


def _spec(md: str = INDEX_MD):
    raw, _ = markdown_to_spec(md)
    return parse_spec(raw)


def test_index_markers_become_terms_and_entries():
    spec = _spec()
    assert spec.index is True
    body_text = " ".join(b.text for b in spec.blocks
                         if getattr(b, "kind", "") == "paragraph")
    assert "{{index:" not in body_text
    assert "The alpha term and beta term appear here." in body_text
    blocks = [b for b in spec.blocks if isinstance(b, IndexBlock)]
    assert len(blocks) == 1
    block = blocks[0]
    assert block.title == "Index"
    assert [(e.term, e.anchors) for e in block.entries] == [
        ("alpha", ["idx-1", "idx-2"]),
        ("beta", ["idx-1"]),
        ("gamma", ["idx-2"]),
    ]
    # The block attributes used for markers are set on the occurrence blocks.
    marked = [getattr(b, "index_anchor", None) for b in spec.blocks]
    assert "idx-1" in marked and "idx-2" in marked


def test_index_in_persian_and_with_formatting():
    md = """---
rtl: true
---
# مقدمه

متن دربارهٔ **{{index:شبکه}}** و {{index:الگوریتم}} است.
"""
    spec = _spec(md)
    block = next(b for b in spec.blocks if isinstance(b, IndexBlock))
    assert block.title == "نمایه"
    assert {e.term for e in block.entries} == {"شبکه", "الگوریتم"}
    bold_run = next(r for b in spec.blocks for r in getattr(b, "runs", [])
                    if r.index == "شبکه")
    assert bold_run.bold and bold_run.text == "شبکه"


def test_lite_fills_index_page_numbers(tmp_path):
    spec = _spec()
    build_pdf_lite(spec, tmp_path / "index.pdf")
    block = next(b for b in spec.blocks if isinstance(b, IndexBlock))
    assert {e.term: e.pages for e in block.entries} == {
        "alpha": [1, 2], "beta": [1], "gamma": [2]}
    doc = pymupdf.open(str(tmp_path / "index.pdf"))
    try:
        last = doc[-1].get_text()
    finally:
        doc.close()
    assert "Index" in last
    assert "alpha" in last and "beta" in last and "gamma" in last


def test_docx_index_uses_pageref_bookmarks(tmp_path):
    spec = _spec()
    out = tmp_path / "index.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        settings = zf.read("word/settings.xml").decode("utf-8")
    bookmarks = re.findall(r'w:bookmarkStart[^>]*w:name="([^"]+)"', xml)
    assert "_v_idx_1" in bookmarks and "_v_idx_2" in bookmarks
    assert xml.count("PAGEREF _v_idx_1") == 2
    assert xml.count("PAGEREF _v_idx_2") == 2
    assert "updateFields" in settings
    assert "Index" in xml and "alpha" in xml


@pytest.mark.slow
def test_chrome_fills_index_page_numbers(tmp_path):
    from virasta.pdf_writer import BrowserNotFound, build_pdf, find_browser
    try:
        browser = find_browser()
    except BrowserNotFound:
        pytest.skip("no Chromium browser available")
    spec = _spec()
    out = tmp_path / "index-chrome.pdf"
    build_pdf(spec, out, browser=browser)
    block = next(b for b in spec.blocks if isinstance(b, IndexBlock))
    assert {e.term: e.pages for e in block.entries} == {
        "alpha": [1, 2], "beta": [1], "gamma": [2]}
    doc = pymupdf.open(str(out))
    try:
        last = doc[-1].get_text()
    finally:
        doc.close()
    assert "Index" in last and "alpha" in last
