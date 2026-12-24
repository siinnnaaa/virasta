"""End-to-end PDF rendering tests (require a Chromium browser)."""

from __future__ import annotations

import pytest

from virasta.pdf_writer import BrowserNotFound, build_pdf, find_browser
from virasta.model import load_spec


def _browser():
    try:
        return find_browser()
    except BrowserNotFound:
        return None


BROWSER = _browser()
pytestmark = [
    pytest.mark.skipif(BROWSER is None,
                       reason="no Chromium-based browser available"),
    pytest.mark.slow,
]


def test_build_fa_report(tmp_path, examples_dir):
    spec = load_spec(examples_dir / "fa_report.json")
    out = tmp_path / "report.pdf"
    report = build_pdf(spec, out, browser=BROWSER)
    assert out.exists()
    assert report["pages"] >= 2
    assert report["chrome_composited"] is True

    import pymupdf
    from virasta.pdf_tools import extract_text

    text = extract_text(out)["text"]
    doc = pymupdf.open(str(out))
    pages = doc.page_count
    doc.close()

    # Logical-order extraction must survive the Persian shaping.  Line breaks
    # depend on the fonts installed on the machine, so compare across
    # whitespace.
    flat = " ".join(text.split())
    assert "گزارش" in flat
    assert "English words" in flat
    assert "جدول اطلاعات" in flat          # lam-alef reconstruction
    assert "این سند به" in flat            # footer
    assert "صفحه ۱ از" in flat             # page number
    assert pages == report["pages"]


def test_lam_alef_words_extract_and_search_cleanly(tmp_path):
    """«لا» is one glyph — or two overlapping ones with a legacy font such as
    B Nazanin — and the logical text must still read سلام، خلاصه، اطلاعات."""
    from virasta.model import parse_spec
    from virasta.pdf_tools import extract_text, search

    spec = parse_spec({"page": {"rtl": True}, "blocks": [
        {"type": "paragraph", "text": "سلام! خلاصه گزارش: اطلاعات کامل، اعلام شد."},
        {"type": "quote", "text": "اجرای این گزارش لازم است؛ بلا فصل نیست."},
    ]})
    out = tmp_path / "lalef.pdf"
    build_pdf(spec, out, browser=BROWSER)
    text = extract_text(out)["text"]
    for word in ("سلام", "خلاصه", "اطلاعات", "اعلام", "لازم", "بلا"):
        assert word in text, (word, text)
        assert search(out, word)["count"] == 1, word
    assert "الزام" not in text and "السلام" not in text


@pytest.mark.xfail(reason="MuPDF drops an alef drawn right before a lam-alef "
                          "ligature in a Chrome PDF set in B Nazanin "
                          "(الان is reported as لان); see HANDOFF.md, T8")
def test_alef_right_before_a_lam_alef_ligature(tmp_path):
    from virasta.model import parse_spec
    from virasta.pdf_tools import extract_text

    spec = parse_spec({"page": {"rtl": True}, "blocks": [
        {"type": "paragraph", "text": "الا الان حالا مال"}]})
    out = tmp_path / "alef.pdf"
    build_pdf(spec, out, browser=BROWSER)
    text = extract_text(out)["text"]
    assert "الا الان" in text, text


def test_build_en_letter(tmp_path, examples_dir):
    spec = load_spec(examples_dir / "en_letter.json")
    out = tmp_path / "letter.pdf"
    report = build_pdf(spec, out, browser=BROWSER, keep_html=tmp_path / "letter.html")
    assert out.exists()
    assert (tmp_path / "letter.html").exists()
    assert report["pages"] >= 1

    import pymupdf
    doc = pymupdf.open(str(out))
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "Sample Letter" in text
    assert "Page 1 of" in text


def test_header_and_footer_do_not_overlap(tmp_path):
    spec_data = {
        "page": {"size": "a4"},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn",
                     "direction": "rtl"},
        "header": {"text": "HEADER"},
        "footer": {"text": "FOOTER"},
        "page_numbers": {"enabled": True, "format": "{page}",
                         "digits": "en", "position": "footer"},
        "blocks": [{"type": "paragraph", "text": "body"}],
    }
    from virasta.model import parse_spec
    spec = parse_spec(spec_data)
    out = tmp_path / "hf.pdf"
    build_pdf(spec, out, browser=BROWSER)

    import pymupdf
    doc = pymupdf.open(str(out))
    words = doc[0].get_text("words")  # x0,y0,x1,y1,word,...
    doc.close()
    footer = [w for w in words if w[4] == "FOOTER"]
    number = [w for w in words if w[4] == "1"]
    assert footer and number
    # They may be stacked, but their vertical bands must not intersect.
    assert footer[0][3] <= number[0][1] or number[0][3] <= footer[0][1]


def test_convert_docx_to_pdf_native(tmp_path, examples_dir):
    from virasta.convert import convert_file
    from virasta.docx_writer import build_docx

    spec = load_spec(examples_dir / "fa_report.json")
    docx = tmp_path / "report.docx"
    build_docx(spec, docx)

    out = tmp_path / "report.pdf"
    result = convert_file(docx, out, engine="native", browser=BROWSER)
    assert result["engine"] == "native"
    assert out.exists() and out.stat().st_size > 1000


def test_convert_docx_to_pdf_word(tmp_path, examples_dir):
    from virasta.convert import convert_file, word_available
    from virasta.docx_writer import build_docx

    if not word_available():
        pytest.skip("Microsoft Word is not available")
    spec = load_spec(examples_dir / "fa_report.json")
    docx = tmp_path / "report.docx"
    build_docx(spec, docx, embed=False)

    out = tmp_path / "report.word.pdf"
    result = convert_file(docx, out, engine="word")
    assert result["engine"] == "word"
    assert out.exists() and out.stat().st_size > 1000


# ---------------------------------------------------------------------------
# Lists, chrome and first-page rules in the PDF output
# ---------------------------------------------------------------------------


def _lines(pdf) -> list[str]:
    from virasta.pdf_tools import extract_text
    return [ln for ln in extract_text(pdf)["text"].splitlines() if ln.strip()]


def test_readback_numbered_list_keeps_counting(tmp_path):
    """A numbered list read back from a DOCX is one list, not "1." on every line."""
    from virasta.docx_reader import read_docx
    from virasta.docx_writer import build_docx
    from virasta.model import parse_spec

    spec = parse_spec({
        "page": {"size": "a4", "rtl": True},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn"},
        "blocks": [{"type": "numbers", "items": ["یک", "دو", "سه"]}],
    })
    docx = tmp_path / "list.docx"
    build_docx(spec, docx, embed=False)
    out = tmp_path / "list.pdf"
    build_pdf(parse_spec(read_docx(docx)), out, browser=BROWSER)
    assert _lines(out) == ["۱. یک", "۲. دو", "۳. سه"]


def test_list_markers_follow_digit_normalization(tmp_path):
    """DOCX and PDF apply the same digit policy to literal list numbers."""
    import zipfile
    from virasta.model import parse_spec

    spec = parse_spec({
        "page": {"size": "a4", "rtl": True},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn"},
        "normalize": {"digits": "en"},
        "blocks": [
            {"type": "numbers", "items": ["یک", "دو"]},
            {"type": "numbers", "items": ["x", "y", "z"], "format": "lowerLetter",
             "direction": "ltr"},
        ],
    })
    docx = tmp_path / "digits.docx"
    from virasta.docx_writer import build_docx
    build_docx(spec, docx, embed=False)
    with zipfile.ZipFile(docx) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    out = tmp_path / "digits.pdf"
    build_pdf(spec, out, browser=BROWSER)
    lines = _lines(out)
    assert lines[:2] == ["1. یک", "2. دو"]
    assert lines[2:5] == ["a. x", "b. y", "c. z"]
    for marker in ("1. ", "2. ", "a. ", "b. ", "c. "):
        assert f">{marker}</w:t>" in xml.replace(" xml:space=\"preserve\"", "")


def test_footer_text_sits_above_the_page_number(tmp_path):
    """Same flow as Word: footer paragraph first, page number last (lowest)."""
    from virasta.model import parse_spec
    spec = parse_spec({
        "page": {"size": "a4"},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn",
                     "direction": "rtl"},
        "footer": {"text": "FOOTERTEXT"},
        "page_numbers": {"enabled": True, "format": "{page}", "digits": "en"},
        "blocks": [{"type": "paragraph", "text": "body"}],
    })
    out = tmp_path / "hf.pdf"
    build_pdf(spec, out, browser=BROWSER)

    import pymupdf
    doc = pymupdf.open(str(out))
    words = doc[0].get_text("words")
    doc.close()
    footer = [w for w in words if w[4] == "FOOTERTEXT"][0]
    number = [w for w in words if w[4] == "1"][0]
    assert footer[3] < number[1]          # footer ends above where the number starts
    assert number[3] <= 842               # and the number is inside the page


def test_first_page_rules_in_pdf(tmp_path):
    from virasta.model import parse_spec
    spec = parse_spec({
        "page": {"size": "a4"},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn"},
        "header": {"text": "HEADERTOP", "show_on_first_page": False},
        "footer": {"text": "FOOTERBOTTOM"},
        "page_numbers": {"enabled": True, "format": "{page} / {total}", "digits": "en",
                         "show_on_first_page": False},
        "blocks": [{"type": "paragraph", "text": "first"},
                   {"type": "page_break"},
                   {"type": "paragraph", "text": "second"}],
    })
    out = tmp_path / "first.pdf"
    build_pdf(spec, out, browser=BROWSER)
    import pymupdf
    doc = pymupdf.open(str(out))
    page1, page2 = doc[0].get_text(), doc[1].get_text()
    doc.close()
    assert "HEADERTOP" not in page1 and "1 / 2" not in page1
    assert "FOOTERBOTTOM" in page1 and "first" in page1
    assert "HEADERTOP" in page2 and "FOOTERBOTTOM" in page2 and "2 / 2" in page2


def test_multiline_header_in_pdf(tmp_path):
    from virasta.model import parse_spec
    spec = parse_spec({
        "page": {"size": "a4"},
        "defaults": {"font": "Vazirmatn", "latin_font": "Vazirmatn"},
        "header": {"lines": ["TOP LINE ONE", {"text": "top line two", "align": "left",
                                              "size_pt": 7, "color": "#ff0000"}]},
        "blocks": [{"type": "paragraph", "text": "body"}],
    })
    out = tmp_path / "lines.pdf"
    build_pdf(spec, out, browser=BROWSER)
    import pymupdf
    doc = pymupdf.open(str(out))
    words = doc[0].get_text("words")
    doc.close()
    one = [w for w in words if w[4] == "TOP"][0]
    two = [w for w in words if w[4] == "top"][0]
    assert one[1] < two[1]                 # stacked, first line on top
    assert two[0] < one[0]                 # second line is left-aligned
