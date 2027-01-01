"""Word bidi: DOCX text stays logical, with paragraph bidi and run-level w:rtl."""

from __future__ import annotations

import zipfile

from lxml import etree

from virasta.docx_reader import read_docx
from virasta.docx_writer import build_docx
from virasta.model import parse_spec

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def qn(tag):
    return f"{{{W}}}{tag}"


def test_rtl_paragraph_mixed_inline_code_uses_logical_text(tmp_path):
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
    # No manual LRE/PDF controls: Word's own bidi algorithm reorders logical
    # text correctly across run/formatting boundaries, while embedded controls
    # made it scramble mixed sentences and punctuation.
    for t in para.iter(qn("t")):
        assert "\u202a" not in (t.text or "")
        assert "\u202c" not in (t.text or "")

    def run_rtl(r):
        rPr = r.find(qn("rPr"))
        return rPr is not None and rPr.find(qn("rtl")) is not None

    def run_text(r):
        return "".join(t.text or "" for t in r.iter(qn("t")))

    persian_run = next(r for r in runs if "تضعیف" in run_text(r))
    latin_run = next(r for r in runs if "20MHz" in run_text(r))
    assert run_rtl(persian_run) is True
    assert run_rtl(latin_run) is False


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


def test_read_docx_infers_complex_script_font_when_run_rtl_is_absent(tmp_path):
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
    # Simulate a 1.2.2 file that omitted run-level w:rtl.
    with zipfile.ZipFile(out) as zin:
        items = {i.filename: zin.read(i.filename) for i in zin.infolist()}
    root = etree.fromstring(items["word/document.xml"])
    for rPr in root.iter(qn("rPr")):
        for el in rPr.findall(qn("rtl")):
            rPr.remove(el)
    items["word/document.xml"] = etree.tostring(
        root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in items.items():
            zout.writestr(name, data)
    back = read_docx(out)
    assert any(r.get("font") == "Amiri"
               for r in back["blocks"][0]["runs"]), back["blocks"][0]["runs"]
