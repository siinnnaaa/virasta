"""Page-numbering sections: Roman front matter, Arabic body, restart."""

from __future__ import annotations

import re
import zipfile

import pymupdf
import pytest

from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import (
    DocumentSpec,
    PageSpec,
    SpecError,
    page_number_labels,
    parse_spec,
)
from virasta.pdf_lite import build_pdf_lite

SECTIONS_MD = """---
rtl: false
page_numbers: "{page}/{total}"
digits: en
header: "Header text"
sections: [{"name": "front", "numbering": "roman", "restart": 1}, {"name": "body", "numbering": "arabic", "restart": 1}]
---

<!-- section: front -->
Front page one

<!-- pagebreak -->

Front page two

<!-- pagebreak -->

<!-- section: body -->
Body page one

<!-- pagebreak -->

Body page two
"""


def test_page_number_labels_roman_and_restart():
    spec = DocumentSpec(page=PageSpec(), page_sections=[
        {"start": 0, "name": "front", "numbering": "roman", "restart": 1},
        {"start": 3, "name": "front2", "numbering": "roman", "restart": None},
        {"start": 5, "name": "body", "numbering": "arabic", "restart": 1},
    ])
    labels = page_number_labels(spec, [1, 3, 5], 6)
    assert labels == [
        ("i", "2"), ("ii", "2"),
        ("iii", "2"), ("iv", "2"),
        ("1", "2"), ("2", "2"),
    ]
    upper = DocumentSpec(page=PageSpec(), page_sections=[
        {"start": 0, "name": "front", "numbering": "upper-roman",
         "restart": 1},
    ])
    assert page_number_labels(upper, [1], 2) == [("I", "2"), ("II", "2")]


def test_marker_sections_parse_and_markers_are_removed():
    spec_dict, _ = markdown_to_spec(SECTIONS_MD)
    spec = parse_spec(spec_dict)
    assert [(s["start"], s["name"], s["numbering"], s["restart"])
            for s in spec.page_sections] == [
        (0, "front", "roman", 1), (4, "body", "arabic", 1)]
    # Markers are gone; the first body block is "Body page one".
    assert not any(type(b).__name__ == "SectionBreakBlock" for b in spec.blocks)
    assert spec.blocks[4].text == "Body page one"


def test_front_matter_roman_auto_split_and_heading_attrs():
    md = """---
rtl: true
front_matter_roman: true
heading_numbers: true
toc: true
page_numbers: "صفحه {page} از {total}"
---
# چکیده {#abstract .unnumbered}

متن چکیده.

<!-- pagebreak -->

# فصل اول {#ch1}

متن فصل اول.
"""
    spec_dict, _ = markdown_to_spec(md)
    spec = parse_spec(spec_dict)
    abstract = next(b for b in spec.blocks
                    if getattr(b, "label", None) == "abstract")
    assert abstract.text == "چکیده" and abstract.unnumbered is True
    assert abstract.number is None
    chapter = next(b for b in spec.blocks
                   if getattr(b, "label", None) == "ch1")
    assert chapter.number == "۱"
    assert [s["numbering"] for s in spec.page_sections] == ["roman", "arabic"]
    assert spec.page_sections[0]["start"] == 0
    chapter_index = spec.blocks.index(chapter)
    assert spec.page_sections[1]["start"] == chapter_index
    assert spec.page_sections[1]["restart"] == 1


def test_section_errors_are_clear(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text(
        "---\nsections: [{\"name\": \"front\", \"numbering\": \"roman\"}]\n---\n"
        "<!-- section: nope -->\n\nText.\n", encoding="utf-8")
    spec_dict, _ = markdown_to_spec(doc.read_text(encoding="utf-8"),
                                    source_dir=tmp_path)
    with pytest.raises(SpecError, match="section marker 'section: nope'"):
        parse_spec(spec_dict, source_dir=tmp_path)
    with pytest.raises(SpecError, match="needs '<!-- section: NAME -->'"):
        parse_spec({"sections": [{"name": "a"}, {"name": "b"}],
                    "blocks": [{"type": "paragraph", "text": "x"}]})
    with pytest.raises(SpecError, match="numbering"):
        parse_spec({"sections": [{"name": "a", "numbering": "greek"}],
                    "blocks": [{"type": "paragraph", "text": "x"}]})
    with pytest.raises(SpecError, match="restart"):
        parse_spec({"sections": [{"name": "a", "restart": -2}],
                    "blocks": [{"type": "paragraph", "text": "x"}]})
    # A single section with no marker covers the whole document.
    single = parse_spec({"sections": [{"name": "all", "numbering": "roman"}],
                         "blocks": [{"type": "paragraph", "text": "x"}]})
    assert single.page_sections == [{"start": 0, "name": "all",
                                     "numbering": "roman", "restart": None}]


def test_lite_roman_and_arabic_page_labels(tmp_path):
    spec_dict, _ = markdown_to_spec(SECTIONS_MD)
    spec = parse_spec(spec_dict)
    report = build_pdf_lite(spec, tmp_path / "sections.pdf")
    assert report["pages"] == 4
    doc = pymupdf.open(str(tmp_path / "sections.pdf"))
    try:
        texts = [page.get_text() for page in doc]
    finally:
        doc.close()
    assert "i/2" in texts[0] and "ii/2" in texts[1]
    assert "1/2" in texts[2] and "2/2" in texts[3]


@pytest.mark.slow
def test_chrome_roman_and_arabic_page_labels(tmp_path):
    from virasta.pdf_writer import BrowserNotFound, build_pdf, find_browser
    try:
        browser = find_browser()
    except BrowserNotFound:
        pytest.skip("no Chromium browser available")
    spec_dict, _ = markdown_to_spec(SECTIONS_MD)
    spec = parse_spec(spec_dict)
    out = tmp_path / "sections-chrome.pdf"
    build_pdf(spec, out, browser=browser)
    doc = pymupdf.open(str(out))
    try:
        texts = [page.get_text() for page in doc]
    finally:
        doc.close()
    assert "i/2" in texts[0] and "ii/2" in texts[1]
    assert "1/2" in texts[2] and "2/2" in texts[3]


def test_docx_has_section_numbering_and_linked_header(tmp_path):
    spec_dict, _ = markdown_to_spec(SECTIONS_MD)
    spec = parse_spec(spec_dict)
    out = tmp_path / "sections.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        footer_xml = "".join(
            zf.read(n).decode("utf-8") for n in zf.namelist()
            if n.startswith("word/footer") and n.endswith(".xml"))
    assert re.findall(r'<w:pgNumType\b[^>]*/>', xml) == [
        '<w:pgNumType w:fmt="lowerRoman" w:start="1"/>',
        '<w:pgNumType w:fmt="decimal" w:start="1"/>',
    ]
    assert "SECTIONPAGES" in footer_xml and "PAGE" in footer_xml
    from docx import Document
    doc = Document(str(out))
    assert len(doc.sections) == 2
    assert [p.text for p in doc.sections[1].header.paragraphs] == ["Header text"]
