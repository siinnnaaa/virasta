"""Word must display ASCII digits in Latin technical tokens.

Word's contextual numeral mode rewrites ASCII digits to Persian glyphs when
the selected font contains them.  DOCX therefore uses an embedded
metric-identical font alias with the localized digit glyphs removed for every
run that contains ASCII digits; pure Persian numbers keep the normal font.
"""

from __future__ import annotations

import zipfile

from lxml import etree

from virasta.docx_reader import read_docx
from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import parse_spec

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": W}


def _make(tmp_path, markdown, *, embed=True):
    raw, _ = markdown_to_spec(markdown)
    out = tmp_path / "digits.docx"
    build_docx(parse_spec(raw), out, embed=embed)
    return out


def _run_entries(path):
    with zipfile.ZipFile(path) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    out = []
    for run in root.iter(f"{{{W}}}r"):
        text = "".join(t.text or "" for t in run.iter(f"{{{W}}}t"))
        if not text:
            continue
        rFonts = run.find("w:rPr/w:rFonts", NS)
        fonts = {}
        if rFonts is not None:
            fonts = {k.split("}")[1]: v for k, v in rFonts.attrib.items()}
        out.append((text, fonts))
    return out


MD = """---
rtl: true
font: Vazirmatn
latin_font: Vazirmatn
digits: fa
---

نقطه کار DC با مدل `Is=1e-15` و مقدار `0.3V` است.

| المان | مقدار |
|---|---|
| `C8` | `100pF` |
| `VtSine`، `0.3V`، `10MHz` | صفحه ۱۲ |
"""


def test_digit_runs_use_digit_safe_font_alias(tmp_path):
    out = _make(tmp_path, MD)
    runs = _run_entries(out)
    alias = "Virasta Vazirmatn"

    for token in ("Is=1e-15", "0.3V", "C8", "100pF", "10MHz"):
        text, fonts = next(item for item in runs if token in item[0])
        assert fonts.get("ascii") == alias, (token, fonts)
        assert fonts.get("cs") == alias, (token, fonts)

    # Pure Persian text and Persian numerals keep the normal embedded font.
    persian_text, persian_fonts = next(
        item for item in runs if "نقطه کار" in item[0])
    assert persian_fonts.get("cs") == "Vazirmatn"
    persian_number, number_fonts = next(
        item for item in runs if "۱۲" in item[0])
    assert number_fonts.get("cs") == "Vazirmatn"

    with zipfile.ZipFile(out) as zf:
        font_table = zf.read("word/fontTable.xml").decode("utf-8")
        names = zf.namelist()
    assert alias in font_table
    assert any(name.startswith("word/fonts/") for name in names)


def test_mixed_ascii_and_persian_digits_split_around_aliases(tmp_path):
    markdown = """---
rtl: true
font: Vazirmatn
latin_font: Vazirmatn
---

۵-۲ تفاوت C8 و ۱۲ و `SRC10` است.
"""
    out = _make(tmp_path, markdown)
    runs = _run_entries(out)
    alias = "Virasta Vazirmatn"

    c8_text, c8_fonts = next(item for item in runs if "C8" in item[0])
    assert c8_fonts.get("cs") == alias
    src_text, src_fonts = next(item for item in runs if "SRC10" in item[0])
    assert src_fonts.get("cs") == alias
    # Persian digits stay in normal-font runs (they are not rewritten or put
    # into a font that lacks their glyphs).
    for text, fonts in runs:
        if any("۰" <= ch <= "۹" for ch in text):
            assert fonts.get("cs") == "Vazirmatn", (text, fonts)


def test_reader_hides_font_alias_names_on_roundtrip(tmp_path):
    out = _make(tmp_path, MD)
    back = read_docx(out)
    text = str(back)
    assert "Virasta Vazirmatn" not in text


def test_no_alias_when_font_embedding_is_off(tmp_path):
    out = _make(tmp_path, MD, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "Virasta " not in xml
