"""DOCX writer / reader round-trip tests."""

from __future__ import annotations

import re
import zipfile

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

from virasta.docx_reader import read_docx
from virasta.docx_writer import build_docx
from virasta.model import load_spec, parse_spec


def _make_spec(image_path):
    return {
        "page": {"size": "a4", "rtl": True},
        "defaults": {
            "font": "Vazirmatn",
            "latin_font": "Vazirmatn",
            "size_pt": 12,
            "line_spacing": 1.4,
        },
        "header": {"text": "سرصفحه"},
        "footer": {"text": "پاصفحه"},
        "page_numbers": {
            "enabled": True,
            "format": "صفحه {page} از {total}",
            "digits": "fa",
        },
        "meta": {"title": "عنوان تست", "author": "Tester"},
        "blocks": [
            {"type": "title", "text": "عنوان سند"},
            {"type": "heading", "level": 2, "text": "بخش اول"},
            {
                "type": "paragraph",
                "align": "justify",
                "runs": [
                    {"text": "سلام "},
                    {"text": "دنیا", "bold": True},
                    {"text": " "},
                    {"text": "hello", "italic": True},
                ],
            },
            {"type": "bullets", "items": ["یک", "Two"]},
            {
                "type": "table",
                "widths_pct": [30, 70],
                "rows": [["نام", "مقدار"], ["الف", "۱"], ["B", "2"]],
            },
            {"type": "image", "path": str(image_path), "width_mm": 40},
        ],
    }


@pytest.fixture()
def built_docx(tmp_path, examples_dir):
    image = examples_dir / "assets" / "sample.png"
    spec = parse_spec(_make_spec(image), source_dir=str(image.parent))
    out = tmp_path / "report.docx"
    report = build_docx(spec, out)
    return out, report


def test_build_report(built_docx):
    out, report = built_docx
    assert out.exists() and out.stat().st_size > 10_000
    assert report["format"] == "docx"
    assert report["blocks"] == 7
    assert report["fonts_embedded"] >= 1
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    assert any(n.startswith("word/fonts/") and n.endswith(".odttf")
               for n in names)


def test_styles_are_consistent(built_docx):
    out, _ = built_docx
    doc = Document(str(out))

    # Title must not keep the stock template's blue rule.
    title = doc.styles["Title"]
    pPr = title.element.find(qn("w:pPr"))
    assert pPr is None or pPr.find(qn("w:pBdr")) is None

    # Heading runs must inherit the style size, not be pinned to body size.
    heading = next(p for p in doc.paragraphs
                   if p.style.name == "Heading 2")
    assert heading.runs[0].font.size is None

    body = next(p for p in doc.paragraphs if p.text.startswith("سلام"))
    assert body.runs[0].font.size == Pt(12)


def test_roundtrip_spec(built_docx):
    out, _ = built_docx
    spec = read_docx(out)

    assert spec["page"]["rtl"] is True
    assert spec["header"]["text"] == "سرصفحه"
    assert spec["footer"]["text"] == "پاصفحه"
    pn = spec["page_numbers"]
    assert pn["enabled"] is True
    assert pn["format"] == "صفحه {page} از {total}"
    assert pn["digits"] == "fa"
    # The page-number paragraph must not leak into the footer text.
    assert "{page}" not in spec["footer"]["text"]

    types = [b["type"] for b in spec["blocks"]]
    assert types.count("title") == 1
    assert types.count("heading") == 1
    assert types.count("table") == 1
    assert types.count("image") == 1

    title = next(b for b in spec["blocks"] if b["type"] == "title")
    assert "عنوان سند" in "".join(r["text"] for r in title["runs"])

    heading = next(b for b in spec["blocks"] if b["type"] == "heading")
    assert heading["level"] == 2
    assert heading["direction"] == "rtl"

    table = next(b for b in spec["blocks"] if b["type"] == "table")
    assert table["header"] is True
    assert table["direction"] == "rtl"
    assert [round(w) for w in table["widths_pct"]] == [30, 70]
    assert table["rows"][0] == ["نام", "مقدار"]

    paragraphs = [b for b in spec["blocks"] if b["type"] == "paragraph"]
    para = next(p for p in paragraphs if not p.get("list"))
    text = "".join(r["text"] for r in para["runs"])
    assert "سلام" in text and "دنیا" in text and "hello" in text
    bold = [r for r in para["runs"] if r.get("bold")]
    assert bold and bold[0]["text"] == "دنیا"

    lists = [b for b in paragraphs if b.get("list")]
    assert len(lists) == 2
    assert lists[0]["list"]["kind"] == "bullet"

    image = next(b for b in spec["blocks"] if b["type"] == "image")
    assert image["data"]
    assert image["width_mm"] == pytest.approx(40, abs=0.5)


def test_landscape(tmp_path):
    spec = parse_spec({
        "page": {"size": "a4", "orientation": "landscape"},
        "blocks": [{"type": "paragraph", "text": "wide"}],
    })
    out = tmp_path / "landscape.docx"
    build_docx(spec, out, embed=False)
    doc = Document(str(out))
    section = doc.sections[0]
    assert section.page_width > section.page_height


def test_rebuild_from_roundtrip(built_docx, tmp_path):
    """A read spec must itself be a valid spec for a second build."""
    out, _ = built_docx
    spec = parse_spec(read_docx(out))
    second = tmp_path / "second.docx"
    build_docx(spec, second, embed=False)
    assert second.exists()


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

_VAZIR = {"font": "Vazirmatn", "latin_font": "Vazirmatn"}


def _markers(docx_path) -> list[str]:
    """Literal list markers ("1. ", "iv. ") in document order."""
    with zipfile.ZipFile(docx_path) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    return re.findall(r"<w:t[^>]*>([^<]*\. )</w:t>", xml)


def _num_ids(docx_path) -> list:
    doc = Document(str(docx_path))
    out = []
    for p in doc.paragraphs:
        numPr = p._p.pPr.numPr if p._p.pPr is not None else None
        out.append(numPr.numId.val if numPr is not None else None)
    return out


def test_each_list_block_numbers_from_its_own_start(tmp_path):
    spec = parse_spec({"defaults": _VAZIR, "blocks": [
        {"type": "numbers", "items": ["one", "two"]},
        {"type": "numbers", "items": ["eins", "zwei"]},
        {"type": "numbers", "items": ["i", "ii", "iii"], "format": "lowerRoman"},
        {"type": "numbers", "items": ["A", "B"], "format": "upperLetter", "start": 3},
    ]})
    out = tmp_path / "lists.docx"
    build_docx(spec, out, embed=False)
    assert _markers(out) == ["1. ", "2. ", "1. ", "2. ",
                             "i. ", "ii. ", "iii. ", "C. ", "D. "]


def test_list_roundtrip_keeps_format_and_start(tmp_path):
    spec = parse_spec({"page": {"rtl": True}, "defaults": _VAZIR, "blocks": [
        {"type": "numbers", "items": ["i", "ii"], "format": "upperRoman", "start": 5},
        {"type": "numbers", "items": ["a", "b"], "format": "lowerLetter"},
        {"type": "numbers", "items": ["یک", "دو"]},
        {"type": "paragraph", "text": "A. N. Whitehead wrote books."},
        {"type": "bullets", "items": ["h", "i", "j"], "level": 1},
    ]})
    out = tmp_path / "lists.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    lists = [b["list"] for b in back["blocks"] if b.get("list")]
    assert lists[0] == {"kind": "number", "level": 0, "format": "upperRoman",
                        "first": True, "start": 5}
    assert lists[1] == {"kind": "number", "level": 0, "format": "upperRoman"}
    assert lists[2] == {"kind": "number", "level": 0, "format": "lowerLetter",
                        "first": True}
    assert lists[4] == {"kind": "number", "level": 0, "first": True}
    assert lists[5] == {"kind": "number", "level": 0}
    assert all(l == {"kind": "bullet", "level": 1} for l in lists[7:])
    # "A. N. Whitehead" is prose, not a list item.
    assert not back["blocks"][6].get("list")

    # Rebuilding from what was read produces the same document again.
    again = tmp_path / "lists2.docx"
    build_docx(parse_spec(back), again, embed=False)
    assert _markers(again) == _markers(out)
    assert read_docx(again) == back


def test_native_list_numbering(tmp_path):
    spec = parse_spec({
        "defaults": {**_VAZIR, "list_numbering": "native"},
        "blocks": [
            {"type": "paragraph", "text": "intro"},
            {"type": "numbers", "items": ["one", "two"], "start": 3},
            {"type": "paragraph", "text": "after"},
            {"type": "numbers", "items": ["x"], "format": "upperRoman"},
        ],
    })
    out = tmp_path / "native.docx"
    build_docx(spec, out, embed=False)
    ids = _num_ids(out)
    assert ids[0] is None and ids[3] is None
    assert ids[1] == ids[2] > 0            # one list, two items
    assert ids[4] > 0 and ids[4] != ids[1]  # a second, independent list
    with zipfile.ZipFile(out) as zf:
        numbering = zf.read("word/numbering.xml").decode("utf-8")
    assert '<w:startOverride w:val="3"/>' in numbering
    assert '<w:numFmt w:val="upperRoman"/>' in numbering
    assert '<w:numFmt w:val="decimal"/>' in numbering

    back = read_docx(out)
    lists = [b["list"] for b in back["blocks"] if b.get("list")]
    assert lists == [
        {"kind": "number", "level": 0, "first": True, "start": 3},
        {"kind": "number", "level": 0},
        {"kind": "number", "level": 0, "first": True, "format": "upperRoman"},
    ]
    # Read-back items keep counting instead of restarting at every item.
    literal = tmp_path / "literal.docx"
    build_docx(parse_spec(back), literal, embed=False)
    assert _markers(literal) == ["3. ", "4. ", "I. "]


# ---------------------------------------------------------------------------
# Headers, footers and first-page rules
# ---------------------------------------------------------------------------


def test_show_on_first_page_roundtrip(tmp_path):
    spec = parse_spec({
        "defaults": _VAZIR,
        "header": {"text": "HEADER", "show_on_first_page": False},
        "footer": {"text": "FOOTER"},
        "page_numbers": {"enabled": True, "format": "{page}", "digits": "en",
                         "show_on_first_page": False},
        "blocks": [{"type": "paragraph", "text": "body"}],
    })
    out = tmp_path / "first.docx"
    build_docx(spec, out, embed=False)
    doc = Document(str(out))
    section = doc.sections[0]
    assert section.different_first_page_header_footer is True
    assert "HEADER" not in "\n".join(p.text for p in section.first_page_header.paragraphs)
    assert "FOOTER" in "\n".join(p.text for p in section.first_page_footer.paragraphs)

    back = read_docx(out)
    assert back["header"]["show_on_first_page"] is False
    # The footer text does show on the first page, but the number does not.
    assert "show_on_first_page" not in back["footer"]
    assert back["page_numbers"]["show_on_first_page"] is False
    assert back["page_numbers"]["size_pt"] == 9.0
    assert back["page_numbers"]["align"] == "center"


def test_everything_hidden_on_first_page(tmp_path):
    spec = parse_spec({
        "defaults": _VAZIR,
        "header": {"text": "H", "show_on_first_page": False},
        "footer": {"text": "F", "show_on_first_page": False},
        "page_numbers": {"enabled": True, "format": "{page}", "digits": "en",
                         "show_on_first_page": False},
        "blocks": [{"type": "paragraph", "text": "body"}],
    })
    out = tmp_path / "first.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    assert back["header"]["show_on_first_page"] is False
    assert back["footer"]["show_on_first_page"] is False
    assert back["page_numbers"]["show_on_first_page"] is False


def test_multiline_header_roundtrip(tmp_path):
    spec = parse_spec({
        "defaults": _VAZIR,
        "header": {"lines": [
            {"text": "خط اول", "align": "right"},
            {"text": "Second line", "align": "left", "size_pt": 7,
             "color": "#ff0000", "bold": True},
            "plain third line",
        ]},
        "footer": {"text": "line 1\nline 2", "align": "center", "size_pt": 8},
        "blocks": [{"type": "paragraph", "text": "body"}],
    })
    out = tmp_path / "lines.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    header = back["header"]
    assert [ln["text"] for ln in header["lines"]] == \
        ["خط اول", "Second line", "plain third line"]
    assert header["lines"][0]["align"] == "right"
    assert header["lines"][1]["align"] == "left"
    assert header["lines"][1]["size_pt"] == 7.0
    assert header["lines"][1]["color"] == "#FF0000"
    assert header["lines"][1]["runs"] == [{"text": "Second line", "bold": True}]
    footer = back["footer"]
    assert footer["text"] == "line 1\nline 2"
    assert footer["align"] == "center" and footer["size_pt"] == 8.0

    # A uniform multi-line header collapses back to plain text with newlines.
    spec2 = parse_spec({
        "defaults": _VAZIR,
        "header": {"text": "one\ntwo"},
        "blocks": [{"type": "paragraph", "text": "body"}],
    })
    out2 = tmp_path / "plain.docx"
    build_docx(spec2, out2, embed=False)
    assert read_docx(out2)["header"]["text"] == "one\ntwo"


# ---------------------------------------------------------------------------
# Paragraph fidelity
# ---------------------------------------------------------------------------


def test_paragraph_format_roundtrip(tmp_path):
    spec = parse_spec({
        "defaults": {**_VAZIR, "line_spacing": 1.5},
        "blocks": [
            {"type": "paragraph", "text": "indented", "indent_left_mm": 10,
             "indent_first_mm": 5, "space_before_pt": 6, "space_after_pt": 8,
             "line_spacing": 2.0, "keep_with_next": True},
            {"type": "paragraph", "text": "boxed", "background": "#FFFF00",
             "border": True, "page_break_before": True},
            {"type": "paragraph", "text": "plain"},
        ],
    })
    out = tmp_path / "fmt.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    indented, boxed, plain = back["blocks"]
    assert indented["indent_left_mm"] == pytest.approx(10, abs=0.1)
    assert indented["indent_first_mm"] == pytest.approx(5, abs=0.1)
    assert indented["space_before_pt"] == 6.0
    assert indented["space_after_pt"] == 8.0
    assert indented["line_spacing"] == 2.0
    assert indented["keep_with_next"] is True
    assert boxed["background"] == "#FFFF00"
    assert boxed["border"] is True
    assert boxed["page_break_before"] is True
    # The common line spacing becomes the document default instead of being
    # repeated on every paragraph.
    assert back["defaults"]["line_spacing"] == 1.5
    assert "line_spacing" not in plain and "line_spacing" not in boxed
    # Defaults are not repeated on every run either.
    assert plain["runs"] == [{"text": "plain"}]


def test_special_blocks_roundtrip(tmp_path):
    spec = parse_spec({
        "defaults": _VAZIR,
        "blocks": [
            {"type": "quote", "text": "نقل قول"},
            {"type": "code", "text": "print('x')"},
            {"type": "spacer", "height_pt": 30},
            {"type": "divider", "color": "#FF0000", "width_pt": 2},
            {"type": "table", "borders": False, "rows": [["a", "b"]]},
        ],
    })
    out = tmp_path / "special.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    assert [b["type"] for b in back["blocks"]] == \
        ["quote", "code", "spacer", "divider", "table"]
    assert back["blocks"][2]["height_pt"] == 30.0
    assert back["blocks"][3] == {"type": "divider", "color": "#FF0000",
                                 "width_pt": 2.0}
    assert back["blocks"][4]["borders"] is False
    # Code text uses the monospace font for Latin characters.
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    code_run = re.search(r"<w:r>(?:(?!</w:r>).)*print\(\'x\'\)(?:(?!</w:r>).)*</w:r>",
                         xml, re.S).group(0)
    assert 'w:ascii="Consolas"' in code_run


def test_forced_ltr_direction_survives_roundtrip(tmp_path):
    spec = parse_spec({
        "page": {"rtl": True},
        "defaults": _VAZIR,
        "blocks": [
            {"type": "paragraph", "text": "این paragraph باید از چپ باشد",
             "direction": "ltr", "align": "left"},
            {"type": "paragraph", "text": "این پاراگراف راست‌به‌چپ است"},
        ],
    })
    out = tmp_path / "dir.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    assert back["blocks"][0]["direction"] == "ltr"
    # "left" is the start edge of an LTR paragraph, so it needs no explicit
    # alignment in the file and is read back as the default.
    assert back["blocks"][0].get("align") in (None, "left")
    assert back["blocks"][1]["direction"] == "rtl"
    # Body text defaults to justified in both writers.
    assert back["blocks"][1]["align"] == "justify"


def test_image_roundtrip_adds_no_extra_paragraph(tmp_path, examples_dir):
    image = examples_dir / "assets" / "sample.png"
    spec = parse_spec({
        "defaults": _VAZIR,
        "blocks": [{"type": "image", "path": str(image), "width_mm": 40,
                    "align": "left", "caption": "the caption"}],
    })
    out = tmp_path / "img.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    assert [b["type"] for b in back["blocks"]] == ["image", "paragraph"]
    assert back["blocks"][0]["align"] == "left"
    assert back["blocks"][0]["width_mm"] == pytest.approx(40, abs=0.5)
    # Captions are numbered automatically: bold label run, then the text.
    caption_runs = back["blocks"][1]["runs"]
    assert caption_runs[0]["text"] == "Figure 1: " and caption_runs[0]["bold"]
    assert caption_runs[1]["text"] == "the caption"


@pytest.mark.parametrize("name", ["fa_report.json", "en_letter.json"])
def test_example_roundtrip_is_stable(tmp_path, examples_dir, name):
    """build -> read -> build -> read must converge after one pass."""
    spec = load_spec(examples_dir / name)
    first = tmp_path / "a.docx"
    second = tmp_path / "b.docx"
    build_docx(spec, first, embed=False)
    once = read_docx(first)
    build_docx(parse_spec(once), second, embed=False)
    assert read_docx(second) == once


def test_run_defaults_are_folded_into_defaults(tmp_path):
    spec = parse_spec({
        "defaults": {**_VAZIR, "size_pt": 12, "color": "222222"},
        "blocks": [{"type": "paragraph", "runs": [
            {"text": "plain "},
            {"text": "big", "size_pt": 20, "color": "#b00020"},
        ]}],
    })
    out = tmp_path / "fold.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    assert back["defaults"]["font"] == "Vazirmatn"
    assert back["defaults"]["size_pt"] == 12.0
    assert back["defaults"]["color"] == "#222222"
    assert back["blocks"][0]["runs"] == [
        {"text": "plain "},
        {"text": "big", "size_pt": 20.0, "color": "#B00020"},
    ]
