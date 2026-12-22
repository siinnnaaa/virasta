"""Browser-free 'lite' PDF engine (PyMuPDF Story): no Chrome needed."""

from __future__ import annotations

import json

import pymupdf
import pytest
from PIL import Image

from virasta.cli import main
from virasta.convert import convert_file
from virasta.docx_writer import build_docx
from virasta.model import parse_spec
from virasta.pdf_lite import build_pdf_lite, render_lite_html
from virasta.pdf_tools import extract_text, search

A4_PT = (595.28, 841.89)


def _picture(tmp_path) -> str:
    path = tmp_path / "pic.png"
    Image.new("RGB", (80, 40), (30, 120, 200)).save(path)
    return str(path)


def _spec(tmp_path, font: str = "Vazirmatn") -> dict:
    return {
        "page": {"size": "a4", "rtl": True,
                 "margins_mm": {"top": 20, "bottom": 20, "left": 20, "right": 20}},
        "defaults": {"font": font, "latin_font": font, "size_pt": 12},
        "header": {"text": "سربرگ گزارش", "align": "center"},
        "footer": {"text": "پایان سند", "align": "center"},
        "page_numbers": {"enabled": True, "format": "صفحه {page} از {total}",
                         "position": "footer"},
        "blocks": [
            {"type": "heading", "level": 1, "text": "عنوان اصلی گزارش"},
            {"type": "paragraph",
             "text": "این یک متن آزمایشی فارسی است با کلمه English و عدد ۱۲۳."},
            {"type": "bullets", "items": ["مورد اول", "مورد دوم"]},
            {"type": "numbers", "items": ["مرحله اول", "مرحله دوم"]},
            {"type": "quote", "text": "نقل‌قول آزمایشی با خط تیره — پایان."},
            {"type": "code", "text": "def f(x):\n    return x + 1"},
            {"type": "table", "rows": [["نام", "سن"], ["علی", "۳۲"], ["Sara", "28"]]},
            {"type": "image", "path": _picture(tmp_path), "width_mm": 30,
             "caption": "شکل آزمایشی"},
            {"type": "divider"},
            {"type": "spacer", "height_pt": 14},
            {"type": "paragraph", "text": "پاراگراف پیش از شکست صفحه."},
            {"type": "page_break"},
            {"type": "paragraph", "text": "پاراگراف صفحهٔ دوم."},
        ],
    }


def _fonts(page) -> set[str]:
    return {f[3] for f in page.get_fonts(full=True)}


def test_lite_builds_document_without_a_browser(tmp_path):
    pdf = tmp_path / "out.pdf"
    spec = parse_spec(_spec(tmp_path))
    report = build_pdf_lite(spec, pdf)
    assert report["format"] == "pdf" and report["engine"] == "lite"
    assert report["pages"] == 2 and report["blocks"] == len(spec.blocks)
    assert report["warnings"] == []
    assert pdf.exists() and report["size_bytes"] == pdf.stat().st_size

    doc = pymupdf.open(str(pdf))
    try:
        assert doc.page_count == 2
        rect = doc[0].rect
        assert abs(rect.width - A4_PT[0]) < 1.5 and abs(rect.height - A4_PT[1]) < 1.5
        assert any("Vazirmatn" in name for name in _fonts(doc[0]))
        assert len(doc[0].get_images()) >= 1
        # links are optional in a document without them
        meta = doc.metadata
        assert meta["title"] == ""
        assert "lite" in meta["producer"]
    finally:
        doc.close()


def test_lite_text_is_extractable_and_searchable(tmp_path):
    pdf = tmp_path / "text.pdf"
    build_pdf_lite(parse_spec(_spec(tmp_path)), pdf)
    text = extract_text(pdf)["text"]
    for needle in ("عنوان اصلی گزارش", "سربرگ گزارش", "پایان سند",
                   "صفحه ۲ از ۲", "مورد اول", "مرحله اول",
                   "پاراگراف صفحه"):
        assert needle in text, (needle, text)
    assert search(pdf, "گزارش")["count"] >= 1
    # the forced page break really starts page 2
    page2 = extract_text(pdf, pages=[2])["text"]
    assert "پاراگراف صفحه" in page2 and "عنوان اصلی" not in page2


def test_lite_ltr_document_and_custom_page_size(tmp_path):
    spec = parse_spec({
        "page": {"size": "a5", "orientation": "landscape"},
        "defaults": {"font": "Vazirmatn", "size_pt": 11},
        "blocks": [
            {"type": "paragraph", "text": "English paragraph (with brackets) end."},
            {"type": "code", "text": "def f(x):\n    return x + 1"},
            {"type": "table", "rows": [["Name", "Age"], ["Ali", "32"]]},
        ],
    })
    pdf = tmp_path / "ltr.pdf"
    build_pdf_lite(spec, pdf)
    doc = pymupdf.open(str(pdf))
    try:
        rect = doc[0].rect
        assert rect.width > rect.height          # A5 landscape
        assert abs(rect.width - 210 * 72 / 25.4) < 1.5
    finally:
        doc.close()
    text = extract_text(pdf)["text"]
    assert "English paragraph (with brackets) end." in text
    assert "def f(x):" in text and "return x + 1" in text
    assert "Name" in text and "Ali" in text


@pytest.mark.parametrize("family", ["Sahel", "Samim"])
def test_lite_uses_bundled_family_without_installation(tmp_path, family):
    pdf = tmp_path / f"{family}.pdf"
    spec = parse_spec({
        "page": {"rtl": True},
        "defaults": {"font": family, "latin_font": family, "size_pt": 12},
        "blocks": [
            {"type": "heading", "level": 1, "text": "عنوان با فونت همراه"},
            {"type": "paragraph", "text": "پژوهش، چاپ، گزارش و کاغذ ۱۲۳."},
        ],
    })
    report = build_pdf_lite(spec, pdf)
    assert report["warnings"] == []
    doc = pymupdf.open(str(pdf))
    try:
        assert any(family.lower() in name.lower() for name in _fonts(doc[0]))
    finally:
        doc.close()


def test_lite_warns_about_an_unknown_font(tmp_path):
    pdf = tmp_path / "unknown.pdf"
    spec = parse_spec({
        "page": {"rtl": True},
        "defaults": {"font": "No Such Family 123", "size_pt": 12},
        "blocks": [{"type": "paragraph", "text": "سلام دنیا"}],
    })
    report = build_pdf_lite(spec, pdf)
    assert pdf.exists()
    assert any("No Such Family 123" in w and "not installed" in w
               for w in report["warnings"])


def test_lite_rtl_table_puts_first_column_on_the_right(tmp_path):
    """The table is drawn left-to-right by MuPDF; the engine reverses the
    cells so the first logical column (نام) is the right-hand column."""
    spec = parse_spec({
        "page": {"rtl": True},
        "defaults": {"font": "Vazirmatn", "size_pt": 11},
        "blocks": [{"type": "table",
                    "rows": [["نام", "سن"], ["علی", "۳۲"]],
                    "widths_pct": [50, 50]}],
    })
    pdf = tmp_path / "table.pdf"
    build_pdf_lite(spec, pdf)
    html, _fonts = render_lite_html(spec)
    # the table itself is drawn left-to-right, so the cells are reversed in
    # the markup: the second logical column comes first in the HTML...
    assert html.index(">سن</span>") < html.index(">نام</span>")
    # ...and the first logical column ends up on the right of the page
    name_hit = search(pdf, "نام")["hits"][0]["bbox_mm"]
    age_hit = search(pdf, "سن")["hits"][0]["bbox_mm"]
    assert name_hit[0] > age_hit[0]


def test_lite_keep_html_writes_the_intermediate_markup(tmp_path):
    spec = parse_spec(_spec(tmp_path))
    html_path = tmp_path / "lite.html"
    build_pdf_lite(spec, tmp_path / "x.pdf", keep_html=html_path)
    markup = html_path.read_text(encoding="utf-8")
    assert "<html dir=\"rtl\">" in markup
    assert "@font-face" in markup and "Vazirmatn-Regular.ttf" not in markup  # archived copy
    assert 'data:font' not in markup


def test_cli_build_engine_lite(tmp_path, capsys):
    md = tmp_path / "simple.md"
    md.write_text("---\ntitle: نمونه\n---\n\n# عنوان\n\nمتن ساده با **پررنگ**.\n",
                  encoding="utf-8")
    out = tmp_path / "simple.pdf"
    code = main(["build", str(md), "-o", str(out), "--engine", "lite"])
    captured = capsys.readouterr().out
    data = json.loads(captured)
    assert code == 0 and data["ok"] is True
    assert data["engine"] == "lite" and data["pages"] == 1
    assert "warnings" not in data
    assert out.exists()


def test_convert_docx_to_pdf_with_lite_engine(tmp_path):
    spec = parse_spec(_spec(tmp_path))
    docx = tmp_path / "doc.docx"
    build_docx(spec, docx)
    pdf = tmp_path / "doc.pdf"
    result = convert_file(docx, pdf, engine="lite")
    assert result["engine"] == "lite" and result["format"] == "pdf"
    assert result["pages"] >= 1 and pdf.exists()
