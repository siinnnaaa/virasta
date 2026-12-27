"""Justification rules: body text defaults to justify in every writer."""

from __future__ import annotations

import zipfile

import pymupdf
import pytest
from lxml import etree

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import TextBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
FA = ("این یک پاراگراف آزمایشی طولانی است که باید در چندین سطر شکسته شود "
      "تا اثر تسویه دوطرفه و کشیده شدن فاصله بین کلمات به روشنی دیده شود. ") * 4
EN = ("This is a long experimental paragraph that should wrap over several "
      "lines so that two-sided justification and stretched word spaces show. ") * 4


def _docx_root(spec, tmp_path):
    out = tmp_path / "out.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        return etree.fromstring(zf.read("word/document.xml"))


def _paragraphs(root) -> list:
    return root.xpath("//w:body/w:p", namespaces=W)


def _text(p) -> str:
    return "".join(p.xpath(".//w:t/text()", namespaces=W))


def _jc(p) -> str | None:
    node = p.find("w:pPr/w:jc", W)
    return node.get(f"{{{W['w']}}}val") if node is not None else None


def _cells(root) -> list:
    return root.xpath("//w:tbl//w:tc", namespaces=W)


def _cell_jc(cell) -> str | None:
    node = cell.find("w:p/w:pPr/w:jc", W)
    return node.get(f"{{{W['w']}}}val") if node is not None else None


def _justified_lines(page, tolerance: float = 5.0) -> list[tuple[float, float]]:
    """Cluster PDF words into text lines and return each line's (x0, x1)."""
    words = page.get_text("words")
    rows: list[list] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        cy = (w[1] + w[3]) / 2
        if rows and abs(cy - rows[-1][0]) <= tolerance:
            rows[-1][1].append(w)
        else:
            rows.append([cy, [w]])
    return [(min(w[0] for w in ws), max(w[2] for w in ws)) for _, ws in rows]


def test_default_body_justify_in_html_and_docx(tmp_path):
    spec = parse_spec({
        "page": {"rtl": True, "size": "A4"},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn"},
        "blocks": [
            {"type": "heading", "level": 1, "text": "بخش آزمایشی"},
            {"type": "paragraph", "text": FA},
            {"type": "bullets", "items": ["مورد اول", "مورد دوم"]},
            {"type": "code", "text": "x = 1\ny = 2"},
            {"type": "table", "rows": [["سرستون", "دوم"],
                                       ["مقدار", "توضیح"]]},
            {"type": "paragraph", "text": "پاراگراف وسط‌چین", "align": "center"},
        ],
    })
    html = render_html(spec)
    # Body paragraphs justify; the last line is kept on the start edge.
    assert "text-align:justify" in html
    assert "text-align-last:start" in html
    body_start = html.index("<p dir=\"rtl\"")
    body = html[body_start:html.index("</p>", body_start)]
    assert "<p dir=\"rtl\"" in body and "text-align:justify" in body
    # Headings, lists, code and table cells stay start-aligned.
    heading = html[html.index("<h1"):html.index("</h1>")]
    assert "text-align:right" in heading and "text-align:justify" not in heading
    pre = html[html.index("<pre"):html.index("</pre>")]
    assert "text-align:justify" not in pre
    assert html.count("text-align:justify") == 1  # only the body paragraph
    # Explicit alignment still wins for a single paragraph.
    centered = next(b for b in spec.blocks
                    if isinstance(b, TextBlock) and b.align == "center")
    assert centered.text == "پاراگراف وسط‌چین"
    assert "text-align:center" in html

    root = _docx_root(spec, tmp_path)
    paras = {_text(p): p for p in _paragraphs(root)}
    body_para = next(p for p in paras.values() if _text(p).startswith("این یک"))
    assert _jc(body_para) == "both"
    heading_para = next(p for p in paras.values() if "بخش آزمایشی" in _text(p))
    assert _jc(heading_para) != "both"
    bullet_para = next(p for p in paras.values() if "مورد اول" in _text(p))
    assert _jc(bullet_para) != "both"
    code_para = next(p for p in paras.values() if _text(p).startswith("x = 1"))
    assert _jc(code_para) != "both"
    centered_para = next(p for p in paras.values() if "پاراگراف وسط" in _text(p))
    assert _jc(centered_para) == "center"
    cells = _cells(root)
    assert _cell_jc(cells[0]) == "center" and _cell_jc(cells[1]) == "center"
    assert all(_cell_jc(c) != "both" for c in cells[2:])


def test_ltr_default_and_explicit_overrides(tmp_path):
    raw = {
        "page": {"rtl": False},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn"},
        "blocks": [
            {"type": "heading", "level": 1, "text": "Introduction"},
            {"type": "paragraph", "text": EN},
            {"type": "paragraph", "text": "Left aligned line", "align": "left"},
        ],
    }
    spec = parse_spec(raw)
    html = render_html(spec)
    assert "text-align:justify" in html and "text-align-last:start" in html
    heading = html[html.index("<h1"):html.index("</h1>")]
    assert "text-align:left" in heading and "text-align:justify" not in heading
    root = _docx_root(spec, tmp_path)
    paras = _paragraphs(root)
    body = next(p for p in paras if _text(p).startswith("This is"))
    assert _jc(body) == "both"
    assert _jc(next(p for p in paras if _text(p) == "Introduction")) != "both"
    left = next(p for p in paras if _text(p) == "Left aligned line")
    assert _jc(left) != "both"

    # defaults.align overrides the automatic choice when set explicitly.
    forced = parse_spec({**raw, "defaults": {
        **raw["defaults"], "align": "center"}})
    forced_html = render_html(forced)
    assert "text-align:justify" not in forced_html
    forced_dir = tmp_path / "forced"
    forced_dir.mkdir()
    forced_root = _docx_root(forced, forced_dir)
    body = next(p for p in _paragraphs(forced_root) if _text(p).startswith("This is"))
    assert _jc(body) == "center"


def test_cover_abstract_and_keywords_are_justified(tmp_path):
    md = """---
rtl: true
font: Vazirmatn
cover: true
title: عنوان مقاله
abstract: "این یک چکیدهٔ آزمایشی طولانی است که برای بررسی تسویهٔ دوطرفه در صفحهٔ جلد نوشته شده است و باید در چند سطر شکسته شود."
keywords: "واژهٔ اول، واژهٔ دوم، واژهٔ سوم"
---

# مقدمه

متن کوتاه.
"""
    raw, _ = markdown_to_spec(md)
    spec = parse_spec(raw)
    blocks = [b for b in spec.blocks if isinstance(b, TextBlock)]
    title = next(b for b in blocks if b.kind == "title")
    abstract = next(b for b in blocks if (b.text or "").startswith("این یک چکیده"))
    keywords = next(b for b in blocks if (b.text or "").startswith("واژگان"))
    assert title.align == "center"
    assert abstract.align == "justify"
    assert keywords.align == "justify"
    html = render_html(spec)
    assert html.count("text-align:justify") >= 3  # cover abstract/keywords + body
    root = _docx_root(spec, tmp_path)
    paras = {_text(p): p for p in _paragraphs(root)}
    assert _jc(next(p for p in paras.values()
                    if _text(p).startswith("این یک چکیده"))) == "both"
    assert _jc(next(p for p in paras.values()
                    if _text(p).startswith("واژگان"))) == "both"


@pytest.mark.parametrize("rtl,text", [(True, FA), (False, EN)])
def test_lite_renders_justified_lines(tmp_path, rtl, text):
    spec = parse_spec({
        "page": {"size": "A4", "rtl": rtl,
                 "margins_mm": {"top": 20, "bottom": 20,
                                "left": 20, "right": 20}},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn",
                     "size_pt": 12},
        "blocks": [{"type": "paragraph", "text": text}],
    })
    out = tmp_path / "justify.pdf"
    build_pdf_lite(spec, out)
    doc = pymupdf.open(str(out))
    try:
        page = doc[0]
        lines = _justified_lines(page)
        assert len(lines) >= 4
        margin = 20 * 72 / 25.4
        right = page.rect.width - margin
        for x0, x1 in lines[:-1]:
            assert abs(x0 - margin) < 1.5
            assert abs(x1 - right) < 1.5
        last_x0, last_x1 = lines[-1]
        if rtl:
            assert last_x1 >= right - 1.5      # last line sits on start (right)
            assert last_x0 > margin + 10       # and is not stretched
        else:
            assert last_x0 <= margin + 1.5
            assert last_x1 < right - 10
    finally:
        doc.close()


@pytest.fixture()
def _browser():
    from virasta.pdf_writer import BrowserNotFound, find_browser
    try:
        return find_browser()
    except BrowserNotFound:
        pytest.skip("no Chromium-based browser available")


@pytest.mark.slow
def test_chrome_justifies_body_lines(tmp_path, _browser):
    from virasta.pdf_writer import build_pdf

    spec = parse_spec({
        "page": {"size": "A4", "rtl": True,
                 "margins_mm": {"top": 20, "bottom": 20,
                                "left": 20, "right": 20}},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn",
                     "size_pt": 12},
        "blocks": [{"type": "paragraph", "text": FA}],
    })
    out = tmp_path / "chrome_justify.pdf"
    build_pdf(spec, out, browser=_browser)
    doc = pymupdf.open(str(out))
    try:
        page = doc[0]
        lines = _justified_lines(page)
        margin = 20 * 72 / 25.4
        right = page.rect.width - margin
        assert len(lines) >= 4
        for x0, x1 in lines[:-1]:
            assert abs(x0 - margin) < 1.5
            assert abs(x1 - right) < 1.5
        last_x0, last_x1 = lines[-1]
        assert last_x1 >= right - 1.5
        assert last_x0 > margin + 10
    finally:
        doc.close()
