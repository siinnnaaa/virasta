"""Footnotes, cover pages, native Word TOC fields and other RTL languages."""

from __future__ import annotations

import zipfile

import pymupdf
import pytest

from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import PageBreakBlock, SpecError, TextBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite
from virasta.pdf_tools import extract_text


def _parse(text: str, **options):
    spec_dict, _ = markdown_to_spec(text)
    spec_dict.update(options)
    return parse_spec(spec_dict)


def test_footnotes_number_in_appearance_order_and_render(tmp_path):
    md = """---
rtl: true
---

# عنوان

جمله First[^a] و دوم[^b] و ناشناخته[^missing].

[^a]: توضیح نخست
[^b]: توضیح دوم
"""
    spec = _parse(md)
    body = next(b for b in spec.blocks if isinstance(b, TextBlock)
                and b.text.startswith("جمله"))
    assert [r.text for r in body.runs if r.superscript] == ["۱", "۲"]
    assert any("footnote [^missing]" in w for w in spec.warnings)
    footnote_paras = [b.text for b in spec.blocks if isinstance(b, TextBlock)
                      and b.text.startswith(("۱ ", "۲ "))]
    assert footnote_paras == ["۱ توضیح نخست", "۲ توضیح دوم"]

    docx_out = tmp_path / "fn.docx"
    build_docx(spec, docx_out, embed=False)
    with zipfile.ZipFile(docx_out) as zf:
        assert "توضیح نخست" in zf.read("word/document.xml").decode("utf-8")
    out = tmp_path / "fn.pdf"
    build_pdf_lite(spec, out)
    text = " ".join(extract_text(out)["text"].split())
    assert "پانویس" in text


def test_cover_page_and_page_break(tmp_path):
    md = """---
title: پایان‌نامهٔ نمونه
author: سینا
subject: مخابرات دیجیتال
institution: دانشگاه نمونه
date: "۱۴۰۴"
cover: true
toc: true
---

# مقدمه

متن آغازین.
"""
    spec = _parse(md)
    assert spec.blocks[0].kind == "title" and spec.blocks[0].text == "پایان‌نامهٔ نمونه"
    assert [b.text for b in spec.blocks[:5]][1:] == [
        "مخابرات دیجیتال", "دانشگاه نمونه", "سینا", "۱۴۰۴"]
    assert isinstance(spec.blocks[5], PageBreakBlock)
    assert getattr(spec.blocks[6], "kind", "") == "toc"
    # The front title is not duplicated after the cover.
    titles = [b.text for b in spec.blocks if isinstance(b, TextBlock)
              and b.kind == "title"]
    assert titles == ["پایان‌نامهٔ نمونه"]
    build_docx(spec, tmp_path / "cover.docx", embed=False)
    report = build_pdf_lite(spec, tmp_path / "cover.pdf")
    assert report["pages"] >= 2


def test_native_word_toc_field(tmp_path):
    md = """---
title: مقاله
rtl: true
toc: true
word_toc: true
---

# اول

## دوم
"""
    spec = _parse(md)
    out = tmp_path / "toc_field.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        document = zf.read("word/document.xml").decode("utf-8")
        settings = zf.read("word/settings.xml").decode("utf-8")
    assert "w:fldSimple" in document
    assert 'TOC \\o &quot;1-3&quot; \\h \\z \\u' in document
    assert 'w:dirty="true"' in document
    assert document.index("<w:fldSimple") < document.index(">اول<")
    assert 'w:updateFields' in settings


def test_arabic_kurdish_and_urdu_rtl_documents(tmp_path):
    for name, heading, body in (
        ("ar", "المقدمة", "هذا نص تجريبي باللغة العربية مع كلمة English."),
        ("ku", "پێشەکی", "ئەمە دەقی تاقیکردنەوەیە بە زمانی کوردی."),
        ("ur", "تعارف", "یہ اردو میں ایک آزمائشی متن ہے۔"),
    ):
        spec, _ = markdown_to_spec(
            f"---\nlang: {name}\nrtl: true\n---\n\n# {heading}\n\n{body}\n")
        out = tmp_path / f"{name}.pdf"
        report = build_pdf_lite(parse_spec(spec), out)
        assert report["pages"] >= 1
        doc = pymupdf.open(str(out))
        assert doc[0].get_text().strip()
        doc.close()


def test_json_spec_supports_new_keys(tmp_path):
    from PIL import Image
    Image.new("RGB", (20, 20), "white").save(tmp_path / "i.png")
    raw = {
        "page": {"rtl": True},
        "cover": True,
        "word_toc": True,
        "toc": True,
        "meta": {"title": "گزارش", "date": "۱۴۰۴"},
        "footnotes": {"n": "توضیح پانویس"},
        "blocks": [
            {"type": "heading", "level": 1, "text": "بخش"},
            {"type": "paragraph", "runs": [
                {"text": "متن "}, {"footnote": "n"}]},
        ],
    }
    spec = parse_spec(raw, source_dir=tmp_path)
    assert spec.cover and spec.word_toc and spec.footnotes == {"n": "توضیح پانویس"}
    assert spec.blocks[5].runs[1].superscript is True
    with pytest.raises(SpecError, match="unknown style"):
        parse_spec({"style": "nope", "blocks": ["x"]})
