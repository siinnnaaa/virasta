"""Bundled fonts: registry, DOCX embedding and PDF rendering."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pymupdf
import pytest
from fontTools.ttLib import TTFont

from virasta import fonts as fontlib
from virasta.cli import main
from virasta.docx_writer import build_docx
from virasta.model import parse_spec

EXTRA_FAMILIES = ("Sahel", "Samim")
BOOK_AND_DISPLAY_FAMILIES = (
    "Amiri", "Lateef", "Scheherazade New",
    "Lalezar", "Rakkas", "Jomhuria", "Gulzar",
)


def _spec(font: str) -> dict:
    return {
        "page": {"size": "a4", "rtl": True},
        "defaults": {"font": font, "latin_font": font, "size_pt": 12},
        "blocks": [
            {"type": "heading", "level": 1, "text": "عنوان نمونه"},
            {"type": "paragraph", "text": "پژوهش، چاپ، گزارش، کاغذ و برنامه ۱۲۳."},
            {"type": "paragraph", "runs": [{"text": "پررنگ", "bold": True},
                                           {"text": " و متن ساده"}]},
        ],
    }


@pytest.mark.parametrize("family", EXTRA_FAMILIES)
def test_extra_families_are_bundled_with_regular_and_bold(family):
    assert family in fontlib.BUNDLED_FONTS
    files = fontlib.bundled_font_files(family)
    assert set(files) == {"regular", "bold"}
    for path in files.values():
        assert Path(path).exists()
        assert fontlib.can_embed(path)
        font = TTFont(path, lazy=True)
        cmap = font.getBestCmap()
        # پ چ ژ گ ک ی — a real Persian face, not an Arabic-only font
        for cp in fontlib._PERSIAN_PROBES:
            assert cp in cmap, (family, hex(cp))
        assert int(font["OS/2"].fsType) == 0
        font.close()


@pytest.mark.parametrize("family", EXTRA_FAMILIES)
def test_extra_families_resolve_through_aliases(family):
    assert fontlib.canonical_family(family.lower()) == family
    assert fontlib.is_bundled(family)
    assert fontlib.is_installed(family)
    assert fontlib.resolve_font_files(family) == fontlib.bundled_font_files(family)
    # "B Zar" must still resolve to the installed font, never to a bundled one
    assert fontlib.canonical_family("nazanin") == "B Nazanin"


@pytest.mark.parametrize("family", BOOK_AND_DISPLAY_FAMILIES)
def test_new_persian_families_are_valid_and_embeddable(family):
    assert family in fontlib.BUNDLED_FONTS
    assert fontlib.is_bundled(family)
    assert fontlib.is_installed(family)
    assert fontlib.canonical_family(family.lower()) == family
    files = fontlib.bundled_font_files(family)
    assert "regular" in files
    for path in files.values():
        assert Path(path).exists()
        assert fontlib.can_embed(path)
        font = TTFont(path, lazy=True)
        cmap = font.getBestCmap()
        for cp in fontlib._PERSIAN_PROBES:
            assert cp in cmap, (family, hex(cp))
        assert int(font["OS/2"].fsType) == 0
        font.close()


def test_scheherazade_alias_and_book_bold_faces():
    assert fontlib.canonical_family("scheherazade") == "Scheherazade New"
    assert fontlib.canonical_family("ScheherazadeNew") == "Scheherazade New"
    for family in ("Amiri", "Lateef", "Scheherazade New"):
        assert set(fontlib.bundled_font_files(family)) == {"regular", "bold"}


def test_b_nazanin_is_preferred_default_with_vazirmatn_fallback(monkeypatch):
    # B Nazanin is the default Persian family when installed; otherwise the
    # bundled Vazirmatn is used so a fresh install still works everywhere.
    expected = "B Nazanin" if fontlib.is_installed("B Nazanin") else "Vazirmatn"
    assert fontlib.default_family() == expected
    assert fontlib.PREFERRED_DEFAULT == "B Nazanin"
    assert fontlib.FALLBACK_DEFAULT == "Vazirmatn"
    assert fontlib.canonical_family("default") == expected
    assert fontlib.canonical_family("persian") == expected
    spec = parse_spec({"blocks": [{"type": "paragraph", "text": "متن"}]})
    assert spec.defaults.font == expected

    monkeypatch.setattr(fontlib, "installed_fonts", lambda refresh=False: {})
    assert fontlib.default_family() == "Vazirmatn"
    assert fontlib.canonical_family("default") == "Vazirmatn"
    fallback = parse_spec({"blocks": [{"type": "paragraph", "text": "متن"}]})
    assert fallback.defaults.font == "Vazirmatn"


def test_available_fonts_lists_common_families_and_defaults():
    data = fontlib.available_fonts()
    assert data["preferred"] == "B Nazanin"
    assert data["fallback"] == "Vazirmatn"
    assert data["default"] in ("B Nazanin", "Vazirmatn")
    common = {item["family"]: item for item in data["common"]}
    assert "B Nazanin" in common
    assert common["B Nazanin"]["installed"] == fontlib.is_installed("B Nazanin")
    assert common["Vazirmatn"]["bundled"] is True


def test_default_latin_font_is_times_new_roman():
    spec = parse_spec({"defaults": {"font": "Amiri", "size_pt": 12},
                       "blocks": [{"type": "paragraph", "text": "متن English"}]})
    assert spec.defaults.font == "Amiri"
    assert spec.defaults.latin_font == "Times New Roman"
    explicit = parse_spec({"defaults": {"font": "Amiri", "latin_font": "Arial"},
                           "blocks": [{"type": "paragraph", "text": "x"}]})
    assert explicit.defaults.latin_font == "Arial"


def test_new_family_licenses_are_shipped():
    folder = fontlib.FONT_DIR / "LICENSES"
    for family in BOOK_AND_DISPLAY_FAMILIES:
        fname = family.replace(" ", "") + "-OFL.txt"
        text = (folder / fname).read_text(encoding="utf-8")
        assert "SIL Open Font License" in text


def test_available_fonts_lists_every_bundled_family():
    bundled = {item["family"]: item["styles"]
               for item in fontlib.available_fonts()["bundled"]}
    assert set(bundled) >= {"Vazirmatn", *EXTRA_FAMILIES,
                            *BOOK_AND_DISPLAY_FAMILIES}
    for family in EXTRA_FAMILIES:
        assert bundled[family] == ["bold", "regular"]
    assert bundled["Amiri"] == ["bold", "regular"]


def test_fonts_command_lists_bundled_families(capsys):
    code = main(["fonts"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["ok"]
    names = {item["family"] for item in data["bundled"]}
    assert names >= {"Vazirmatn", *EXTRA_FAMILIES, *BOOK_AND_DISPLAY_FAMILIES}


def test_license_texts_are_shipped():
    folder = fontlib.FONT_DIR / "LICENSES"
    for fname in ("Sahel-OFL.txt", "Samim-OFL.txt"):
        text = (folder / fname).read_text(encoding="utf-8")
        assert "SIL Open Font License" in text


@pytest.mark.parametrize("family", EXTRA_FAMILIES)
def test_extra_family_is_embedded_in_docx(tmp_path, family):
    spec = parse_spec(_spec(family))
    out = tmp_path / f"{family}.docx"
    report = build_docx(spec, out)
    assert report["fonts_embedded"] >= 1
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
        assert any(n.startswith("word/fonts/") and n.endswith(".odttf")
                   for n in names)
        doc_xml = zf.read("word/document.xml").decode("utf-8")
    assert family in doc_xml


@pytest.fixture()
def _browser():
    from virasta.pdf_writer import BrowserNotFound, find_browser
    try:
        return find_browser()
    except BrowserNotFound:
        pytest.skip("no Chromium-based browser available")


@pytest.mark.slow
@pytest.mark.parametrize("family", EXTRA_FAMILIES)
def test_extra_family_renders_in_pdf_without_installation(tmp_path, family, _browser):
    from virasta.pdf_writer import build_pdf

    spec = parse_spec(_spec(family))
    html = tmp_path / f"{family}.html"
    out = tmp_path / f"{family}.pdf"
    build_pdf(spec, out, browser=_browser, keep_html=html)
    text = html.read_text(encoding="utf-8")
    # the face is declared inline, so Chrome uses it even where it is not installed
    assert f"font-family:'{family}'" in text
    assert "data:font/ttf;base64," in text

    doc = pymupdf.open(str(out))
    try:
        used = {f[3] for page in doc for f in page.get_fonts(full=True)}
        assert any(family.lower() in name.lower() for name in used), used
    finally:
        doc.close()
