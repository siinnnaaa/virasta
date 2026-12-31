"""Word bidi: no run-level w:rtl inside w:bidi paragraphs."""

from __future__ import annotations

import zipfile

from lxml import etree

from virasta.docx_reader import read_docx
from virasta.docx_writer import build_docx
from virasta.model import parse_spec

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def qn(tag):
    return f"{{{W}}}{tag}"


def test_rtl_paragraph_mixed_inline_code_omits_run_rtl(tmp_path):
    spec = parse_spec({
        "page": {"rtl": True},
        "blocks": [{
            "type": "paragraph",
            "runs": [
                {"text": "یعنی حدود "},
                {"text": "0.13٪", "code": True},
                {"text": " تضعیف (حدود "},
                {"text": "0.11dB", "code": True},
                {"text": ")؛ کاملاً ناچیز. در هارمونیک دوم "},
                {"text": "20MHz", "code": True},
                {"text": " است."},
            ],
        }],
    })
    out = tmp_path / "mixed.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    paragraphs = list(root.iter(qn("p")))
    para = next(p for p in paragraphs
                if any("تضعیف" in (t.text or "") for t in p.iter(qn("t"))))
    pPr = para.find(qn("pPr"))
    assert pPr is not None and pPr.find(qn("bidi")) is not None
    runs = list(para.iter(qn("r")))
    assert runs
    # Word reorders runs around inline code when runs also carry w:rtl;
    # paragraph-level bidi plus LRE/PDF isolation is enough.
    assert all(r.find(qn("rPr")) is not None
               and r.find(qn("rPr")).find(qn("rtl")) is None for r in runs)
    text = "".join(t.text or "" for t in para.iter(qn("t")))
    assert "\u202a0.11dB\u202c" in text
    assert "\u202a20MHz\u202c" in text


def test_ltr_paragraph_has_no_bidi_paragraph_mark(tmp_path):
    spec = parse_spec({
        "page": {"rtl": False},
        "blocks": [{
            "type": "paragraph", "direction": "ltr",
            "runs": [{"text": "English and "}, {"text": "سلام"}],
        }],
    })
    out = tmp_path / "ltr.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    para = next(p for p in root.iter(qn("p"))
                if any("English" in (t.text or "") for t in p.iter(qn("t"))))
    pPr = para.find(qn("pPr"))
    assert pPr is None or pPr.find(qn("bidi")) is None


def test_read_docx_infers_complex_script_font_without_run_rtl(tmp_path):
    spec = parse_spec({
        "page": {"rtl": True},
        "defaults": {"font": "Vazirmatn", "latin_font": "Times New Roman"},
        "blocks": [{"type": "paragraph",
                    "runs": [{"text": "این یک متن فارسی نسبتاً بلند است "},
                             {"text": "کوتاه", "font": "Amiri"},
                             {"text": " و ادامهٔ متن."}]}],
    })
    out = tmp_path / "font.docx"
    build_docx(spec, out, embed=False)
    back = read_docx(out)
    assert any(r.get("font") == "Amiri"
               for r in back["blocks"][0]["runs"]), back["blocks"][0]["runs"]
