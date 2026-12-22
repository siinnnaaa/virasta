"""Captions, cross references, TOC, equations and bibliography resolution."""

from __future__ import annotations

import zipfile

import pymupdf
import pytest
from PIL import Image

from virasta import refs
from virasta.cli import main
from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import (
    EquationBlock,
    ImageBlock,
    TableBlock,
    TextBlock,
    TocBlock,
    parse_spec,
)
from virasta.pdf_lite import build_pdf_lite
from virasta.pdf_writer import BrowserNotFound, build_pdf, find_browser
from virasta.refs import parse_bibtex


def _picture(tmp_path) -> str:
    path = tmp_path / "pic.png"
    Image.new("RGB", (80, 40), (30, 120, 200)).save(path)
    return str(path)


def _spec(tmp_path, text: str, **options):
    source = tmp_path / "doc.md"
    spec_dict, warnings = markdown_to_spec(text, source_dir=tmp_path)
    spec_dict.update(options)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    return spec, warnings


def test_captions_numbers_labels_and_refs(tmp_path):
    image = _picture(tmp_path)
    md = f"""---
rtl: true
---

# عنوان

مطابق @fig-1 و @tbl-1 و @nope.

![شبکهٔ آزمایش](pic.png){{width=40mm #fig-1}}

| نام | مقدار |
|---|---|
| الف | ۱ |
: نتایج اندازه‌گیری {{#tbl-1}}

![بدون شماره](pic.png){{width=30mm numbered=false}}
"""
    spec, _ = _spec(tmp_path, md)
    images = [b for b in spec.blocks if isinstance(b, ImageBlock)]
    tables = [b for b in spec.blocks if isinstance(b, TableBlock)]
    assert images[0].number == 1 and images[0].label == "fig-1"
    assert images[1].number is None and images[1].numbered is False
    assert tables[0].number == 1 and tables[0].label == "tbl-1"
    assert tables[0].caption == "نتایج اندازه‌گیری"
    paragraph = next(b for b in spec.blocks if isinstance(b, TextBlock)
                     and b.text.startswith("مطابق"))
    texts = [r.text for r in paragraph.runs]
    assert "شکل ۱" in texts and "جدول ۱" in texts
    assert any("unknown reference '@nope'" in w for w in spec.warnings)
    assert any("@nope" in t for t in texts)


def test_duplicate_labels_are_renamed_with_a_warning(tmp_path):
    _picture(tmp_path)
    md = """---
rtl: true
---
![اول](pic.png){width=30mm #f}
![دوم](pic.png){width=30mm #f}
متن @f-2.
"""
    spec, _ = _spec(tmp_path, md)
    images = [b for b in spec.blocks if isinstance(b, ImageBlock)]
    assert [b.label for b in images] == ["f", "f-2"]
    assert any("duplicate label 'f'" in w for w in spec.warnings)
    assert any(r.text == "شکل ۲" for r in spec.blocks[-1].runs)


def test_toc_heading_numbers_lists_and_custom_labels(tmp_path):
    _picture(tmp_path)
    md = """---
title: گزارش
rtl: true
toc: true
heading_numbers: true
list_of_figures: true
list_of_tables: true
figure_label: "نمودار {n}"
---

# مقدمه

## روش

![نمودار آزمایش](pic.png){width=30mm}

| a | b |
|---|---|
| 1 | 2 |
: جدول داده

# نتیجه‌گیری

متن @fig-1.
"""
    spec, _ = _spec(tmp_path, md)
    headings = [b for b in spec.blocks
                if isinstance(b, TextBlock) and b.kind == "heading"]
    assert headings[0].text == "۱ مقدمه" and headings[0].runs[0].bold is False
    assert headings[1].text == "۱-۱ روش"
    assert headings[2].text == "۲ نتیجه‌گیری"
    assert headings[0].label == "sec-1"

    tocs = [b for b in spec.blocks if isinstance(b, TocBlock)]
    assert [t.kind for t in tocs] == ["toc", "figures", "tables"]
    assert [e.title for e in tocs[0].entries] == [
        "۱ مقدمه", "۱-۱ روش", "۲ نتیجه‌گیری"]
    assert tocs[0].entries[1].level == 2
    assert tocs[1].entries[0].title == "نمودار ۱: نمودار آزمایش"
    assert tocs[2].entries[0].title == "جدول ۱: جدول داده"
    # The TOC blocks come right after the title, before the first heading.
    assert isinstance(spec.blocks[0], TextBlock) and spec.blocks[0].kind == "title"
    assert isinstance(spec.blocks[1], TocBlock)
    caption_owner = next(b for b in spec.blocks if isinstance(b, ImageBlock))
    assert caption_owner.number == 1
    last = spec.blocks[-1]
    assert any(r.text == "نمودار ۱" for r in last.runs)


def test_numeric_citations_and_bibliography(tmp_path):
    spec, _ = _spec(tmp_path, """---
rtl: true
citation_style: numeric
---
متن با استناد [@knuth1984] و [@knuth1997; @other].
""", references={
        "knuth1984": {"type": "article", "author": "Donald E. Knuth",
                      "title": "Literate Programming",
                      "journal": "The Computer Journal", "volume": "27",
                      "pages": "97--111", "year": "1984"},
        "knuth1997": {"type": "book", "author": "Knuth, Donald E.",
                      "title": "The Art of Computer Programming",
                      "publisher": "Addison-Wesley", "year": "1997"},
        "other": {"type": "misc", "author": "Sara Smith and Ali Rezaei",
                  "title": "A note", "year": "2020"},
    })
    paragraph = next(b for b in spec.blocks if isinstance(b, TextBlock)
                     and b.text.startswith("متن با استناد"))
    texts = [r.text for r in paragraph.runs]
    assert "[۱]" in texts
    assert "[۲, ۳]" in texts
    refs_blocks = [b for b in spec.blocks if isinstance(b, TextBlock)][-4:]
    assert refs_blocks[0].kind == "heading" and refs_blocks[0].text == "مراجع"
    entries = [b.text for b in refs_blocks[1:]]
    assert entries[0].startswith("[۱] D. E. Knuth, \"Literate Programming\", "
                                 "The Computer Journal, vol. 27, pp. 97–111, 1984.")
    assert '"Literate Programming,"' not in entries[0]
    assert entries[1].startswith("[۲] D. E. Knuth, The Art of Computer Programming")
    assert "Addison-Wesley, 1997." in entries[1]
    assert entries[2].startswith("[۳] S. Smith and A. Rezaei")
    assert "S. Smith and A. Rezaei" in entries[2]


def test_author_year_citations_sort_the_bibliography(tmp_path):
    spec, _ = _spec(tmp_path, """---
rtl: false
citation_style: author-year
---
See [@b] and [@a].
""", references={
        "b": {"type": "article", "author": "Zadeh, Reza", "title": "Second",
              "year": "2020"},
        "a": {"type": "article", "author": "Ahmadi, Sara", "title": "First",
              "year": "2019"},
    })
    paragraph = next(b for b in spec.blocks if isinstance(b, TextBlock)
                     and b.text.startswith("See"))
    rendered = [r.text for r in paragraph.runs]
    assert "(Zadeh, 2020)" in rendered
    assert "(Ahmadi, 2019)" in rendered
    entries = [b.text for b in spec.blocks if isinstance(b, TextBlock)][-2:]
    assert entries[0].startswith("S. Ahmadi, \"First\"")
    assert entries[1].startswith("R. Zadeh, \"Second\"")


def test_missing_citation_key_warns_and_adds_no_bibliography(tmp_path):
    spec, _ = _spec(tmp_path, "متن [@missing].")
    paragraph = spec.blocks[0]
    assert any(r.text == "[@missing]" for r in paragraph.runs)
    assert any("has no references" in w for w in spec.warnings)
    spec2, _ = _spec(tmp_path, "متن [@missing].", references={
        "a": {"author": "A", "title": "T", "year": "2020"}})
    assert any("citation key 'missing'" in w for w in spec2.warnings)


def test_bibtex_parser_handles_nested_braces_and_comments():
    text = """
@comment{ignored}
@article{key1,
  author = {Knuth, Donald E. and {Others}},
  title = {A {Nested} Title},
  journal = "The Journal",
  year = 1984,
}
@book{key2, title={Book}, publisher={Pub}, year={2000}}
"""
    entries = parse_bibtex(text)
    assert set(entries) == {"key1", "key2"}
    assert entries["key1"]["author"] == "Knuth, Donald E. and Others"
    assert entries["key1"]["title"] == "A Nested Title"
    assert entries["key1"]["type"] == "article"
    assert entries["key2"]["publisher"] == "Pub"


def test_equation_and_inline_math_resolve(tmp_path):
    pytest.importorskip("matplotlib")
    spec, _ = _spec(tmp_path, r"""---
rtl: true
---
متن با @eq-1 و مقدار $x^2$ درون‌خطی.

$$ E = mc^2 $$ {#eq-1}
""")
    equation = next(b for b in spec.blocks if isinstance(b, EquationBlock))
    assert equation.number == 1 and equation.label == "eq-1"
    assert equation.path and equation.path.endswith(".png")
    from pathlib import Path
    assert Path(equation.path).exists()
    paragraph = next(b for b in spec.blocks if isinstance(b, TextBlock)
                     and b.text.startswith("متن با"))
    assert any(r.text == "معادله ۱" for r in paragraph.runs)
    images = [r for r in paragraph.runs if r.image]
    assert len(images) == 1 and Path(images[0].image).exists()

    out = tmp_path / "eq.pdf"
    report = build_pdf_lite(spec, out)
    assert report["pages"] >= 1
    doc = pymupdf.open(str(out))
    text = " ".join(doc[0].get_text().split())
    has_images = bool(doc[0].get_images())
    doc.close()
    assert "(۱)" in text and has_images


def test_equation_falls_back_to_text_without_matplotlib(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise ImportError("no matplotlib")

    monkeypatch.setattr(refs, "render_latex_png", boom)
    spec, _ = _spec(tmp_path, "متن $x^2$.\n\n$$ E = mc^2 $$")
    assert any("install matplotlib" in w for w in spec.warnings)
    assert not any(isinstance(b, EquationBlock) for b in spec.blocks)
    fallback = [b for b in spec.blocks if isinstance(b, TextBlock)
                and b.text == "E = mc^2"]
    assert len(fallback) == 1 and fallback[0].align == "center"
    paragraph = spec.blocks[0]
    assert any(r.text == "$x^2$" for r in paragraph.runs)
    report = build_pdf_lite(spec, tmp_path / "fallback.pdf")
    assert report["pages"] >= 1


def test_docx_toc_bookmarks_captions_and_fields(tmp_path):
    _picture(tmp_path)
    md = """---
title: گزارش
rtl: true
toc: true
heading_numbers: true
list_of_figures: true
---
# مقدمه {#intro}

![کپشن](pic.png){width=30mm #fig-1}

| a | b |
|---|---|
| 1 | 2 |
: کپشن جدول {#tbl-1}

متن @fig-1 و @tbl-1.
"""
    spec, _ = _spec(tmp_path, md)
    out = tmp_path / "refs.docx"
    report = build_docx(spec, out, embed=False)
    assert report["format"] == "docx"
    with zipfile.ZipFile(out) as zf:
        document = zf.read("word/document.xml").decode("utf-8")
        settings = zf.read("word/settings.xml").decode("utf-8")
    assert 'w:name="_v_intro"' in document
    assert 'w:name="_v_fig_1"' in document
    assert 'w:name="_v_tbl_1"' in document
    assert 'w:anchor="_v_intro"' in document
    assert "PAGEREF _v_intro" in document
    assert "PAGEREF _v_fig_1" in document
    assert 'w:updateFields' in settings
    assert "۱ مقدمه" in document
    assert "شکل ۱" in document and "جدول ۱" in document


def test_lite_toc_page_numbers_figures_and_outline(tmp_path):
    _picture(tmp_path)
    md = """---
rtl: true
toc: true
list_of_figures: true
bookmarks: true
---
# بخش اول

متن اول.

<!-- pagebreak -->

# بخش دوم

![تصویر](pic.png){width=30mm}

متن @fig-1.
"""
    spec, _ = _spec(tmp_path, md)
    out = tmp_path / "toc.pdf"
    report = build_pdf_lite(spec, out)
    assert report["pages"] >= 2
    toc = next(b for b in spec.blocks if isinstance(b, TocBlock) and b.kind == "toc")
    pages = {e.anchor: e.page for e in toc.entries}
    doc = pymupdf.open(str(out))
    outline = doc.get_toc()
    assert outline, "the PDF has no bookmarks"
    titles = [row[1] for row in outline]
    assert "بخش دوم" in titles
    second = next(row for row in outline if row[1] == "بخش دوم")
    assert second[2] == pages["sec-2"] == 2
    links = [l for p in doc for l in p.get_links() if l.get("kind") in (1, 4)]
    assert links, "TOC entries are not clickable"
    doc.close()
    from virasta.pdf_tools import extract_text
    flat = " ".join(extract_text(out)["text"].split()).replace("\u200c", "")
    assert "شکل ۱:" in flat
    assert "فهرست شکل" in flat
    assert "شکل ۱" in flat


def test_cli_build_reports_reference_warnings(tmp_path, capsys, examples_dir):
    (tmp_path / "doc.md").write_text(
        "# عنوان\n\nمتن @missing و [@nokey].\n", encoding="utf-8")
    out = tmp_path / "doc.docx"
    code = main(["build", str(tmp_path / "doc.md"), "-o", str(out)])
    captured = capsys.readouterr().out
    assert code == 0 and out.exists()
    assert "unknown reference" in captured and "has no references" in captured


def _browser():
    try:
        return find_browser()
    except BrowserNotFound:
        return None


BROWSER = _browser()


@pytest.mark.slow
@pytest.mark.skipif(BROWSER is None, reason="no Chromium-based browser available")
def test_chrome_toc_page_numbers_links_and_outline(tmp_path):
    _picture(tmp_path)
    md = """---
rtl: true
toc: true
bookmarks: true
---

# بخش اول

متن اول.

<!-- pagebreak -->

# بخش دوم

![تصویر](pic.png){width=30mm}

متن @fig-1.
"""
    spec, _ = _spec(tmp_path, md)
    out = tmp_path / "toc_chrome.pdf"
    report = build_pdf(spec, out, browser=BROWSER)
    assert report["pages"] >= 2
    toc = next(b for b in spec.blocks if isinstance(b, TocBlock) and b.kind == "toc")
    pages = {e.anchor: e.page for e in toc.entries}
    doc = pymupdf.open(str(out))
    outline = doc.get_toc()
    assert {row[1]: row[2] for row in outline}.get("بخش دوم") == pages["sec-2"]
    assert pages["sec-2"] == 2
    named = {l.get("nameddest") for p in doc for l in p.get_links()}
    assert "sec-2" in named
    flat = " ".join(" ".join(p.get_text().split()) for p in doc)
    doc.close()
    assert "فهرست مطالب" in flat
    assert "شکل" in flat and "تصویر" in flat
