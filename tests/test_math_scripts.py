"""Caret/underscore auto-scripts and arithmetic LTR isolation."""

from __future__ import annotations

import zipfile

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import parse_spec
from virasta.text import (auto_script_unicode, autoscript_segments,
                          isolate_rtl_ltr_tokens, isolate_rtl_ltr_tokens_lrm,
                          strip_bidi_controls)


def test_autoscript_segments_cover_caret_subscript_and_braces():
    assert autoscript_segments("x^2 + 1") == [
        ("x", "normal"), ("2", "superscript"), (" + 1", "normal")]
    assert autoscript_segments("GF(2^5)") == [
        ("GF(2", "normal"), ("5", "superscript"), (")", "normal")]
    assert autoscript_segments("Z_7 و s_{i-2}") == [
        ("Z", "normal"), ("7", "subscript"), (" و s", "normal"),
        ("i-2", "subscript")]
    assert autoscript_segments("x^n") == [
        ("x", "normal"), ("n", "superscript")]
    assert autoscript_segments("37^(-1)") == [
        ("37", "normal"), ("-1", "superscript")]
    # Ordinary identifiers, URLs and placeholders are not scripts.
    assert autoscript_segments("user_id file_name_1") == [
        ("user_id file_name_1", "normal")]
    assert autoscript_segments("https://example.com/a_1") == [
        ("https://example.com/a_1", "normal")]
    assert autoscript_segments("{{file_name}}") == [
        ("{{file_name}}", "normal")]


def test_auto_script_unicode_for_table_cells():
    assert auto_script_unicode("x^2 + Z_7") == "x² + Z₇"
    assert auto_script_unicode("GF(2^5)") == "GF(2⁵)"
    assert auto_script_unicode("s_{i-2}") == "sᵢ₋₂"
    assert auto_script_unicode("37^(-1)") == "37⁻¹"
    assert auto_script_unicode("Z_7^*") == "Z₇⁎"
    assert auto_script_unicode("plain text") == "plain text"


def test_markdown_caret_and_subscript_become_real_runs():
    raw, warnings = markdown_to_spec(
        "---\nrtl: true\n---\n\n"
        "داریم x^2 + y_1 = 5 و GF(2^5) و `x^2` در کد.\n\n"
        "| عبارت | مقدار |\n|---|---|\n| x^2 | Z_7 |\n")
    assert not warnings
    spec = parse_spec(raw)
    para = spec.blocks[0]
    # The base and script stay in one run so a whole formula can be isolated
    # as one LTR span; the writers turn the Unicode script chars into real
    # superscript/subscript runs.
    plain = "".join(r.text for r in para.runs)
    assert "x²" in plain and "y₁" in plain and "GF(2⁵)" in plain
    # Caret inside code spans stays literal.
    assert any(r.code and r.text == "x^2" for r in para.runs)
    table = spec.blocks[1]
    assert table.rows[1] == ["x²", "Z₇"]

    html = render_html(spec)
    assert "vertical-align:super" in html
    assert "vertical-align:sub" in html
    out = spec
    from pathlib import Path
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "scripts.docx"
        build_docx(out, path, embed=False)
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
        assert "superscript" in xml and "subscript" in xml


def test_isolate_math_expression_as_one_ltr_span():
    lre, pdf = "\u202a", "\u202c"
    text = isolate_rtl_ltr_tokens(
        "در پیمانهٔ ۳۷ داریم ۳۷×(-46) + 131 = 85 و 17 mod 5 = 2 است.")
    assert f"{lre}37×(-46) + 131 = 85{pdf}" in text
    assert f"{lre}17 mod 5 = 2{pdf}" in text
    iso_inv = isolate_rtl_ltr_tokens("پس 37⁻¹ ≡ 46 (mod 131) است.")
    assert f"{lre}37⁻¹ ≡ 46 (mod 131){pdf}" in iso_inv
    # Hyphenated Latin words and identifiers keep their exact text.
    plain = "Word-PDF و user_id"
    assert strip_bidi_controls(isolate_rtl_ltr_tokens(plain)) == plain
    # Existing number+unit and range isolation still works.
    assert f"{lre}10–50m{pdf}" in isolate_rtl_ltr_tokens("بازهٔ ۱۰–۵۰ m")


def test_lrm_isolation_for_docx_and_mixed_parentheticals():
    lrm = "\u200e"
    text = isolate_rtl_ltr_tokens_lrm(
        "خروجی −313mV با THD≈0.6٪ و (قطع حدود 362kHz) و FCS (CRC-32)")
    assert f"{lrm}−313mV{lrm}" in text
    assert f"{lrm}THD≈0.6٪{lrm}" in text
    # A parenthetical containing Persian words is not wrapped as one LTR
    # block; only its technical token is isolated.
    assert "(قطع حدود " in text and f"{lrm}362kHz{lrm})" in text
    assert f"{lrm}FCS (CRC-32){lrm}" in text
    assert "\u202a" not in text and "\u202c" not in text


def test_crypto_practice_sample_builds_clean_with_lite(tmp_path):
    from pathlib import Path
    from virasta.verify import verify_source

    root = Path(__file__).resolve().parent.parent
    src = root / "examples" / "crypto_practice_fa.md"
    report = verify_source(src, dest_pdf=tmp_path / "crypto.pdf", engine="lite")
    assert report["errors"] == 0, report["items"]
    # Without the optional matplotlib extra the display equation falls back
    # to text with the documented warning; nothing else may be reported.
    unexpected = [i for i in report["items"]
                  if i["rule"] != "equation_fallback"]
    assert not unexpected, report["items"]
