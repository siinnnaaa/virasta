"""PDF manipulation tests (no browser required)."""

from __future__ import annotations

import re

import pytest
import pymupdf

from virasta import pdf_tools
from virasta.pdf_tools import PdfError, parse_pages
from virasta.pdf_writer import find_browser


def make_pdf(path, pages=3, label="Page"):
    doc = pymupdf.open()
    for i in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), f"{label} {i}", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


def test_parse_pages():
    assert parse_pages(None, 5) == [0, 1, 2, 3, 4]
    assert parse_pages("1-2,4", 5) == [0, 1, 3]
    assert parse_pages("2-", 4) == [1, 2, 3]
    assert parse_pages(3, 5) == [2]
    with pytest.raises(PdfError):
        parse_pages("6", 5)
    with pytest.raises(PdfError):
        parse_pages("3-1", 5)


def test_info_and_extract(tmp_path):
    src = make_pdf(tmp_path / "a.pdf")
    info = pdf_tools.info(src)
    assert info["pages"] == 3
    assert info["page_size_mm"] == pytest.approx([209.9, 297.0], abs=0.5)

    out = pdf_tools.extract_text(src, repair=False)
    assert "Page 1" in out["text"]
    assert len(out["per_page"]) == 3

    logical = pdf_tools.extract_text(src)
    assert "Page 2" in logical["text"]


def test_merge(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 2, "A")
    b = make_pdf(tmp_path / "b.pdf", 1, "B")
    result = pdf_tools.merge([a, b], tmp_path / "merged.pdf")
    assert result["pages"] == 3
    assert result["sources"] == 2
    assert pdf_tools.info(result["path"])["pages"] == 3


def test_page_selection_tools(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 4)

    kept = pdf_tools.extract_pages(src, "2-3", tmp_path / "kept.pdf")
    assert kept["pages"] == 2

    deleted = pdf_tools.delete_pages(src, "1,4", tmp_path / "del.pdf")
    assert deleted["pages"] == 2
    assert deleted["deleted"] == 2

    reordered = pdf_tools.reorder_pages(src, [4, 2, 1, 3], tmp_path / "ord.pdf")
    assert reordered["pages"] == 4
    text = pdf_tools.extract_text(tmp_path / "ord.pdf", repair=False)["text"]
    assert text.index("Page 4") < text.index("Page 2")

    rotated = pdf_tools.rotate(src, 90, tmp_path / "rot.pdf", pages=1)
    assert rotated["rotated"] == 1
    doc = pymupdf.open(str(tmp_path / "rot.pdf"))
    assert doc[0].rotation == 90
    assert doc[1].rotation == 0
    doc.close()


def test_metadata(tmp_path):
    src = make_pdf(tmp_path / "a.pdf")
    result = pdf_tools.set_metadata(src, tmp_path / "meta.pdf",
                                    title="My title", author="Someone")
    assert result["metadata"]["title"] == "My title"
    assert pdf_tools.info(tmp_path / "meta.pdf")["metadata"]["author"] == "Someone"


def test_search(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3, "Haystack")
    result = pdf_tools.search(src, "Haystack 2")
    assert result["count"] >= 1
    assert result["hits"][0]["page"] == 2


def test_stamp_text(tmp_path):
    src = make_pdf(tmp_path / "blank.pdf", 1, "background")
    result = pdf_tools.stamp_text(
        src, tmp_path / "stamped.pdf", "تأیید شد", page=1,
        y_mm=30, align="right", size_pt=14)
    assert result["pages_touched"] == 1
    out = tmp_path / "stamped.pdf"
    assert out.exists() and out.stat().st_size > 1000
    doc = pymupdf.open(str(out))
    assert doc.page_count == 1
    doc.close()


def test_add_page_numbers_requires_browser(tmp_path):
    try:
        from virasta.pdf_writer import find_browser
        browser = find_browser()          # honours VIRASTA_BROWSER (used in CI)
    except Exception:
        pytest.skip("no Chromium browser available")
    src = make_pdf(tmp_path / "a.pdf", 2, "Numbered")
    result = pdf_tools.add_page_numbers(
        src, tmp_path / "numbered.pdf", format="{page}", digits="en",
        browser=browser)
    assert result["pages"] == 2
    doc = pymupdf.open(str(tmp_path / "numbered.pdf"))
    text = "".join(p.get_text() for p in doc)
    doc.close()
    assert "1" in text and "2" in text


# ---------------------------------------------------------------------------
# Crop, protect, outline, redact
# ---------------------------------------------------------------------------


def test_crop(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2)
    result = pdf_tools.crop(src, tmp_path / "crop.pdf",
                            margins_mm={"top": 10, "right": 20,
                                        "bottom": 30, "left": 40})
    assert result["cropped"] == 2
    doc = pymupdf.open(str(tmp_path / "crop.pdf"))
    box_mm = [round(v / pdf_tools.MM_TO_PT, 1) for v in doc[0].cropbox]
    doc.close()
    assert box_mm == pytest.approx([40.0, 10.0, 189.9, 267.0], abs=0.2)

    pdf_tools.crop(src, tmp_path / "crop2.pdf", pages=1, box_mm=[10, 10, 100, 100])
    doc = pymupdf.open(str(tmp_path / "crop2.pdf"))
    assert doc[0].cropbox.width == pytest.approx(90 * pdf_tools.MM_TO_PT, abs=1)
    assert doc[1].cropbox.width == pytest.approx(595, abs=1)  # untouched
    doc.close()

    with pytest.raises(PdfError):
        pdf_tools.crop(src, tmp_path / "x.pdf", margins_mm=500)
    with pytest.raises(PdfError):
        pdf_tools.crop(src, tmp_path / "x.pdf", box_mm=[1, 2, 3])


def test_encrypt_and_decrypt(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2, "Private")
    result = pdf_tools.encrypt(src, tmp_path / "enc.pdf", user_password="user",
                               owner_password="owner",
                               permissions="print,copy", algorithm="aes256")
    assert result["encrypted"] is True
    assert result["permissions"] == (pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_COPY)
    # ``info`` must describe a locked file instead of failing on its pages.
    locked = pdf_tools.info(result["path"])
    assert locked["encrypted"] is True and locked["locked"] is True
    assert locked["pages"] == 2 and locked["page_size_mm"] is None

    doc = pymupdf.open(result["path"])
    assert doc.is_encrypted
    assert doc.authenticate("user")
    assert doc.permissions & pymupdf.PDF_PERM_PRINT
    assert doc.permissions & pymupdf.PDF_PERM_COPY
    assert not doc.permissions & pymupdf.PDF_PERM_MODIFY
    doc.close()

    plain = pdf_tools.decrypt(result["path"], tmp_path / "dec.pdf", password="user")
    assert plain["encrypted"] is False
    assert "Private 1" in pdf_tools.extract_text(plain["path"], repair=False)["text"]

    with pytest.raises(PdfError):
        pdf_tools.decrypt(result["path"], tmp_path / "no.pdf", password="wrong")
    with pytest.raises(PdfError):
        pdf_tools.encrypt(src, tmp_path / "x.pdf", algorithm="des")
    with pytest.raises(PdfError):
        pdf_tools.encrypt(src, tmp_path / "x.pdf", permissions="fly")


def test_decrypt_unencrypted_file_is_a_copy(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1)
    result = pdf_tools.decrypt(src, tmp_path / "dec.pdf")
    assert result["encrypted"] is False
    assert pdf_tools.info(result["path"])["pages"] == 1


def test_toc(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3)
    assert pdf_tools.get_toc(src)["toc"] == []

    entries = [[1, "Chapter One", 1], [2, "Sub", 2], [1, "Chapter Two", 3]]
    result = pdf_tools.set_toc(src, tmp_path / "toc.pdf", entries)
    assert result["count"] == 3
    assert pdf_tools.get_toc(result["path"])["toc"] == entries

    with pytest.raises(PdfError):
        pdf_tools.set_toc(src, tmp_path / "x.pdf", [[0, "bad level", 1]])
    with pytest.raises(PdfError):
        pdf_tools.set_toc(src, tmp_path / "x.pdf", [[1, "bad entry"]])
    with pytest.raises(PdfError):
        pdf_tools.set_toc(src, tmp_path / "x.pdf", {"not": "a list"})


def test_redact(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2, "Secret")
    result = pdf_tools.redact(src, tmp_path / "red.pdf", text="Secret 2")
    assert result["redacted"] == 1
    text = pdf_tools.extract_text(tmp_path / "red.pdf", repair=False)["text"]
    assert "Secret 2" not in text and "Secret 1" in text

    result = pdf_tools.redact(src, tmp_path / "red2.pdf", rect_mm=[0, 0, 300, 40],
                              pages=1)
    assert result["redacted"] == 1
    text = pdf_tools.extract_text(tmp_path / "red2.pdf", repair=False)["text"]
    assert "Secret 1" not in text and "Secret 2" in text

    with pytest.raises(PdfError):
        pdf_tools.redact(src, tmp_path / "x.pdf")
    assert pdf_tools.redact(src, tmp_path / "none.pdf", text="absent")["redacted"] == 0


# ---------------------------------------------------------------------------
# Watermarks (need the browser engine)
# ---------------------------------------------------------------------------


def _browser():
    try:
        return find_browser()
    except Exception:
        return None


def _watermark_alphas(doc) -> list[float]:
    """Constant alphas of the ``WMGS`` graphics state this package writes.

    Only that state counts: Chrome's own output already contains an
    ``ExtGState`` with ``/ca 1``, so searching for ``/ca`` anywhere would
    report an alpha on an opaque watermark as well.
    """
    alphas = []
    for xref in range(1, doc.xref_length()):
        kind, value = doc.xref_get_key(xref, "Resources/ExtGState/WMGS")
        if kind == "xref":
            kind, value = doc.xref_get_key(int(value.split()[0]), "ca")
        elif kind == "dict":
            match = re.search(r"/ca\s+([\d.]+)", value)
            kind, value = ("float", match.group(1)) if match else ("null", "")
        if kind in ("float", "int"):
            alphas.append(float(value))
    return alphas


def _has_alpha(doc, opacity: float) -> bool:
    return any(abs(value - opacity) < 1e-6 for value in _watermark_alphas(doc))


@pytest.mark.slow
@pytest.mark.skipif(_browser() is None, reason="no Chromium browser available")
def test_watermark_text(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3)
    result = pdf_tools.watermark(src, tmp_path / "wm.pdf", text="محرمانه",
                                 browser=_browser())
    assert result == {"path": str(tmp_path / "wm.pdf"), "pages_touched": 3,
                      "kind": "text", "position": "diagonal", "opacity": 0.15}
    doc = pymupdf.open(result["path"])
    for page in doc:
        text = page.get_text()
        assert "محرمانه" in text            # shaped, selectable watermark
        assert "Page" in text               # original content intact
    assert _has_alpha(doc, 0.15)
    doc.close()

    # Opaque watermark, only on the last page.
    result = pdf_tools.watermark(src, tmp_path / "wm2.pdf", text="DRAFT",
                                 position="center", opacity=1, pages=3,
                                 browser=_browser())
    assert result["pages_touched"] == 1
    doc = pymupdf.open(result["path"])
    assert "DRAFT" in doc[2].get_text() and "DRAFT" not in doc[0].get_text()
    assert _watermark_alphas(doc) == []       # opaque: no alpha state at all
    doc.close()


@pytest.mark.slow
@pytest.mark.skipif(_browser() is None, reason="no Chromium browser available")
def test_watermark_image_on_rotated_page(tmp_path, examples_dir):
    src = make_pdf(tmp_path / "a.pdf", 1)
    doc = pymupdf.open(str(src))
    doc[0].set_rotation(90)
    doc.save(str(tmp_path / "rot.pdf"))
    doc.close()

    image = examples_dir / "assets" / "sample.png"
    result = pdf_tools.watermark(tmp_path / "rot.pdf", tmp_path / "wm.pdf",
                                 image=image, opacity=0.3, width_mm=60,
                                 browser=_browser())
    assert result["kind"] == "image"
    doc = pymupdf.open(result["path"])
    page = doc[0]
    assert page.rotation == 90
    assert page.get_images(), "the watermark image is missing"
    assert _has_alpha(doc, 0.3)
    # The watermark is laid out for the visual (rotated) page size.
    words = page.get_text("words")
    assert words, "page text lost"
    doc.close()


def test_watermark_argument_checks(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1)
    out = tmp_path / "wm.pdf"
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out)                          # nothing to place
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out, text="x", image=b"x")     # both
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out, text="x", position="corner")
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out, text="x", opacity=0)
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out, text="x", opacity=1.5)
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out, text="x", color="red")
    with pytest.raises(PdfError):
        pdf_tools.watermark(src, out, image=tmp_path / "missing.png")


def test_watermark_html_sheet():
    from virasta.html_render import render_watermark_html
    html = render_watermark_html(210, 297, text="پیش‌نویس", position="tile")
    assert "@page{size:210mm 297mm;margin:0;}" in html
    assert html.count("پیش‌نویس") > 10            # repeated across the page
    assert "background:transparent" in html
    html = render_watermark_html(210, 297, image=b"\x89PNG", angle=-30)
    assert "data:image/png;base64," in html and "rotate(-30deg)" in html
    with pytest.raises(ValueError):
        render_watermark_html(210, 297)
    with pytest.raises(ValueError):
        render_watermark_html(210, 297, text="x", position="edge")


# ---------------------------------------------------------------------------
# Search, redact, highlight, render, multi-line stamp (the helpers an agent uses)
# ---------------------------------------------------------------------------

from pathlib import Path  # noqa: E402

from virasta.text import fold_for_match  # noqa: E402


def _page_text(path):
    doc = pymupdf.open(str(path))
    text = "".join(page.get_text() for page in doc)
    doc.close()
    return text


def test_search_position_limit_and_context(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 3, "Needle")       # "Needle 1", "Needle 2", "Needle 3"
    result = pdf_tools.search(src, "needle")               # case does not matter
    assert result["count"] == 3 and "truncated" not in result
    assert [hit["page"] for hit in result["hits"]] == [1, 2, 3]
    hit = result["hits"][0]
    assert set(hit) == {"page", "bbox_mm", "text"} and hit["text"] == "Needle"
    x0, y0, x1, y1 = hit["bbox_mm"]                        # millimetres from the top-left
    assert 25 <= x0 < x1 <= 45 and 19 <= y0 < y1 <= 28

    exact = pdf_tools.search(src, "needle", limit=3)       # nothing was cut
    assert exact["count"] == 3 and "truncated" not in exact
    cut = pdf_tools.search(src, "needle", limit=2)
    assert cut["count"] == 2 and cut["truncated"] is True
    assert pdf_tools.search(src, "needle", pages="3")["hits"][0]["page"] == 3
    with pytest.raises(PdfError):
        pdf_tools.search(src, "needle", limit=0)

    whole = pdf_tools.search(src, "Needle 2", context=10)["hits"][0]
    assert whole["context"] == "[Needle 2]"
    part = pdf_tools.search(src, "eed", context=10)["hits"][0]
    assert part["context"] == "N[eed]le 1" and part["text"] == "eed"
    assert pdf_tools.search(src, "absent") == {
        "path": str(src), "count": 0, "hits": []}


def test_search_finds_persian_that_mupdf_itself_misses(tmp_path):
    src = make_pdf(tmp_path / "blank.pdf", 1, "background")
    out = tmp_path / "stamped.pdf"
    pdf_tools.stamp_text(src, out, "جدول اطلاعات و سال ۱۴۰۰\nنیم‌فاصله", page=1, y_mm=30)
    doc = pymupdf.open(str(out))
    assert doc[0].search_for("جدول اطلاعات") == []         # MuPDF's own search: nothing
    doc.close()
    for needle in ("جدول اطلاعات", "سال 1400", "نیم فاصله", "اطلاعات و"):
        assert pdf_tools.search(out, needle)["count"] == 1, needle
    assert pdf_tools.search(out, "ناموجود")["count"] == 0
    hit = pdf_tools.search(out, "جدول اطلاعات")["hits"][0]
    assert hit["page"] == 1 and len(hit["bbox_mm"]) == 4
    assert fold_for_match(hit["text"]) == "جدول اطلاعات"


def test_redact_fill(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 1, "Invoice 99")

    pdf_tools.redact(src, tmp_path / "none.pdf", text="99", fill="none")
    doc = pymupdf.open(str(tmp_path / "none.pdf"))
    assert "99" not in doc[0].get_text() and doc[0].get_drawings() == []   # no box painted
    doc.close()

    pdf_tools.redact(src, tmp_path / "red.pdf", text="99", fill="b00020")
    doc = pymupdf.open(str(tmp_path / "red.pdf"))
    boxes = [d for d in doc[0].get_drawings() if d.get("fill")]
    assert len(boxes) == 1
    assert tuple(boxes[0]["fill"]) == pytest.approx((176 / 255, 0, 32 / 255))
    doc.close()

    # only the matched glyphs go; their neighbours stay ("Invoice" → "In")
    pdf_tools.redact(src, tmp_path / "voice.pdf", text="voice")
    text = _page_text(tmp_path / "voice.pdf")
    assert "In" in text and "99" in text and "voice" not in text


def test_highlight(tmp_path):
    src = make_pdf(tmp_path / "a.pdf", 2, "Todo item")
    result = pdf_tools.highlight(src, tmp_path / "hl.pdf", text="todo", pages=2)
    assert result == {"path": str(tmp_path / "hl.pdf"), "count": 1, "pages": 1}
    doc = pymupdf.open(str(tmp_path / "hl.pdf"))
    first, second = doc[0], doc[1]                         # keep the pages alive
    assert list(first.annots() or []) == []
    annots = list(second.annots())
    assert [a.type[1] for a in annots] == ["Highlight"]
    assert len(annots[0].vertices) == 4                      # one quad
    assert tuple(annots[0].colors["stroke"]) == pytest.approx((1.0, 241 / 255, 118 / 255))
    assert "Todo item 2" in second.get_text()                # the text itself is intact
    doc.close()

    with pytest.raises(PdfError, match="nothing matched"):
        pdf_tools.highlight(src, tmp_path / "x.pdf", text="absent")
    assert not (tmp_path / "x.pdf").exists()
    for bad in ({"color": "none"}, {"opacity": 0}, {"opacity": 1.5}):
        with pytest.raises(PdfError):
            pdf_tools.highlight(src, tmp_path / "x.pdf", text="todo", **bad)


def test_render(tmp_path):
    src = make_pdf(tmp_path / "big.pdf", 12, "P")
    folder = tmp_path / "pages"
    result = pdf_tools.render(src, folder, pages="1,12", dpi=72)
    assert result["count"] == 2 and result["px"] == [595, 842]
    assert [Path(f).name for f in result["files"]] == ["big_p01.png", "big_p12.png"]
    assert all(Path(f).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for f in result["files"])
    assert Path(result["path"]) == folder

    one = pdf_tools.render(src, tmp_path / "one.jpg", pages=3, dpi=36, quality=70)
    assert one["files"] == [str(tmp_path / "one.jpg")] and one["count"] == 1
    assert Path(one["files"][0]).read_bytes()[:3] == b"\xff\xd8\xff"
    assert one["px"][0] * 2 == pytest.approx(595, abs=2)

    zoomed = pdf_tools.render(src, tmp_path / "zoom", pages=1, zoom=2)
    assert zoomed["px"] == pytest.approx([1190, 1684], abs=2)
    assert zoomed["files"] == [str(tmp_path / "zoom" / "big_p01.png")]

    with pytest.raises(PdfError, match="single file"):
        pdf_tools.render(src, tmp_path / "many.png")
    with pytest.raises(PdfError, match="format must be"):
        pdf_tools.render(src, tmp_path / "z", fmt="gif")


def test_stamp_text_lines_and_height(tmp_path):
    src = make_pdf(tmp_path / "blank.pdf", 2, "background")
    one = pdf_tools.stamp_text(src, tmp_path / "one.pdf", "خط اول", page=1, y_mm=30, size_pt=12)
    three = pdf_tools.stamp_text(src, tmp_path / "three.pdf", "خط اول\nخط دوم\nخط سوم",
                                 page=1, y_mm=30, size_pt=12)
    assert 5 < one["height_mm"] < 12                         # one line hugs the text
    assert three["height_mm"] > 2 * one["height_mm"]         # and grows with every line
    assert set(three) == {"path", "pages_touched", "font", "height_mm"}
    assert three["pages_touched"] == 1

    both = pdf_tools.stamp_text(src, tmp_path / "both.pdf", "مهر", page="1-2", y_mm=30)
    assert both["pages_touched"] == 2

    # a fixed box that is too small: the text is scaled down and that is reported
    squeezed = pdf_tools.stamp_text(src, tmp_path / "s.pdf", "متن بلند " * 12, page=1,
                                    y_mm=30, width_mm=40, height_mm=8, size_pt=12)
    assert squeezed["height_mm"] == 8
    assert len(squeezed["warnings"]) == 1 and "scaled" in squeezed["warnings"][0]
