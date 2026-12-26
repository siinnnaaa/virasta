"""Chapter-scoped numbering and automatic glossary / abbreviations."""

from __future__ import annotations

import importlib.util
import zipfile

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
from virasta.verify import verify_source
from PIL import Image


def _picture(tmp_path):
    Image.new("RGB", (240, 140), "white").save(tmp_path / "pic.png")


MD = """---
rtl: true
chapter_numbering: true
toc: true
list_of_figures: true
list_of_tables: true
heading_numbers: true
glossary: [
  {"term": "متن راست‌به‌چپ", "definition": "متنی که از راست به چپ خوانده می‌شود."},
  ["نیم‌فاصله", "فاصلهٔ کوتاه بین دو بخش کلمه."]
]
abbreviations: [
  {"short": "RTL", "long": "Right-to-left"},
  ["PDF", "Portable Document Format"]
]
---

# مقدمه

متن اول با شکل @fig-1-1 و جدول @tbl-1-1.

![نمودار اول](pic.png){width=40mm #fig-1-1}

| ستون | مقدار |
|---|---|
| الف | ۱ |
: جدول اول {#tbl-1-1}

# روش

![نمودار دوم](pic.png){width=40mm}

| ستون | مقدار |
|---|---|
| ب | ۲ |
: جدول دوم {#tbl-2-1}

$$ y = x $$ {#eq-2-1}

متن دوم با @fig-2-1 و @tbl-2-1 و @eq-2-1.
"""


def test_chapter_numbering_resets_counters_per_chapter(tmp_path):
    _picture(tmp_path)
    raw, warnings = markdown_to_spec(MD, source_dir=tmp_path)
    spec = parse_spec(raw, source_dir=tmp_path)
    assert not warnings
    figures = [b for b in spec.blocks if isinstance(b, ImageBlock)]
    tables = [b for b in spec.blocks if isinstance(b, TableBlock) and b.caption]
    equations = [b for b in spec.blocks if isinstance(b, EquationBlock)]
    assert [b.number for b in figures] == ["1-1", "2-1"]
    assert [b.number for b in tables] == ["1-1", "2-1"]
    # Without matplotlib an equation falls back to plain text (with a warning).
    if importlib.util.find_spec("matplotlib"):
        assert [b.number for b in equations] == ["2-1"]
        assert [b.label for b in equations] == ["eq-2-1"]
    else:
        assert equations == []
    assert [b.label for b in figures] == ["fig-1-1", "fig-2-1"]
    assert [b.label for b in tables] == ["tbl-1-1", "tbl-2-1"]

    refs_blocks = [b for b in spec.blocks if isinstance(b, TextBlock)
                   and b.text and ("متن اول" in b.text or "متن دوم" in b.text)]
    first = "".join(r.text for r in refs_blocks[0].runs)
    second = "".join(r.text for r in refs_blocks[1].runs)
    assert "شکل ۱-۱" in first and "جدول ۱-۱" in first
    assert "شکل ۲-۱" in second and "جدول ۲-۱" in second
    assert "معادله ۲-۱" in second

    tocs = [b for b in spec.blocks if isinstance(b, TocBlock)]
    figs = next(t for t in tocs if t.kind == "figures")
    assert [e.title for e in figs.entries] == [
        "شکل ۱-۱: نمودار اول", "شکل ۲-۱: نمودار دوم"]

    out = tmp_path / "ch.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "شکل ۱-۱" in xml and "شکل ۲-۱" in xml and "جدول ۲-۱" in xml
    assert build_pdf_lite(spec, tmp_path / "ch.pdf")["pages"] >= 2


def test_glossary_and_abbreviations_are_generated(tmp_path):
    _picture(tmp_path)
    raw, _ = markdown_to_spec(MD, source_dir=tmp_path)
    spec = parse_spec(raw, source_dir=tmp_path)
    headings = [b.text for b in spec.blocks if isinstance(b, TextBlock)
                and b.kind == "heading"]
    assert "واژه‌نامه" in headings and "فهرست اختصارات" in headings
    gloss = next(b for b in spec.blocks if isinstance(b, TableBlock)
                 and b.rows[0][0] in ("واژه", "اختصار"))
    assert gloss.rows[0] == ["واژه", "تعریف"]
    abbreviations = next(b for b in spec.blocks if isinstance(b, TableBlock)
                         and b.rows[0][0] == "اختصار")
    assert abbreviations.rows[0] == ["اختصار", "معنی"]
    assert ["RTL", "Right-to-left"] in abbreviations.rows
    assert ["PDF", "Portable Document Format"] in abbreviations.rows


def test_chapter_numbering_off_keeps_global_numbers(tmp_path):
    _picture(tmp_path)
    spec = parse_spec({
        "page": {"rtl": True},
        "blocks": [
            {"type": "heading", "level": 1, "text": "اول"},
            {"type": "image", "path": "pic.png", "caption": "یک"},
            {"type": "heading", "level": 1, "text": "دوم"},
            {"type": "image", "path": "pic.png", "caption": "دو"},
        ],
    }, source_dir=tmp_path)
    figures = [b for b in spec.blocks if isinstance(b, ImageBlock)]
    assert [b.number for b in figures] == [1, 2]
    assert [b.label for b in figures] == ["fig-1", "fig-2"]


def test_glossary_verify_clean(tmp_path):
    _picture(tmp_path)
    path = tmp_path / "doc.md"
    path.write_text(MD, encoding="utf-8")
    report = verify_source(path, dest_pdf=tmp_path / "out.pdf", engine="lite")
    assert report["errors"] == 0, report["items"]
