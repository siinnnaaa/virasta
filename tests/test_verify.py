"""``virasta verify``: print-readiness checks, exit codes and contact sheets."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf
from PIL import Image

from virasta.cli import main
from virasta.md import markdown_to_spec
from virasta.model import DocumentSpec, ImageBlock, TextBlock, parse_spec
from virasta.verify import verify_pdf


def run(args, capsys):
    code = main(list(args))
    data = json.loads(capsys.readouterr().out)
    return code, data


def _png(size=(160, 90)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (230, 235, 240)).save(buf, format="PNG")
    return buf.getvalue()


def _md(tmp_path, body: str, name: str = "doc.md") -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def test_verify_clean_markdown_lite(tmp_path, capsys):
    src = _md(tmp_path, """---
rtl: true
---

# عنوان

متن ساده برای بررسی.

| ستون | مقدار |
|---|---|
| الف | ۱ |
""")
    code, data = run(["verify", str(src), "--engine", "lite"], capsys)
    assert code == 0, data
    assert data["ok"] is True
    assert data["pages"] >= 1
    assert data["errors"] == 0
    assert data["engine"] == "lite"


def test_verify_reports_spec_warnings_and_unresolved_reference(tmp_path, capsys):
    src = _md(tmp_path, """---
rtl: true
---

# عنوان

ارجاع به @nope و مقدار {{amount}}.

![](pic.png)
""")
    (tmp_path / "pic.png").write_bytes(_png())
    code, data = run(["verify", str(src), "--engine", "lite"], capsys)
    assert code == 2
    assert data["ok"] is False
    assert data["errors"] >= 1
    rules = {item["rule"] for item in data["items"]}
    assert "unresolved_reference" in rules
    assert "unfilled_placeholder" in rules
    assert "image_no_alt" in rules
    assert "error" in data and data["error"] == "VerificationFailed"


def test_verify_heading_skip_warning(tmp_path, capsys):
    src = _md(tmp_path, "# One\n\n### Three\n\nText here.\n")
    code, data = run(["verify", str(src), "--engine", "lite", "--strict"], capsys)
    assert code == 2
    assert any(i["rule"] == "heading_level_skip" for i in data["items"])


def test_verify_low_resolution_and_stretched_image(tmp_path):
    pdf = tmp_path / "tiny.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    rect = pymupdf.Rect(72, 72, 400, 300)  # not the 160x90 ratio
    page.insert_image(rect, stream=_png((160, 90)), keep_proportion=False)
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf)
    rules = {item["rule"] for item in report["items"]}
    assert "low_resolution_image" in rules
    assert "image_stretched" in rules


def test_verify_blank_page_and_margin_overflow(tmp_path):
    pdf = tmp_path / "bad.pdf"
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)  # blank
    page = doc.new_page(width=595, height=842)
    page.insert_text((2, 100), "OVERFLOWING TEXT", fontsize=10)
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf)
    rules = {item["rule"] for item in report["items"]}
    assert "blank_page" in rules
    assert "content_outside_margins" in rules
    blank = next(i for i in report["items"] if i["rule"] == "blank_page")
    assert blank["severity"] == "error" and blank["page"] == 1


def _type3_pdf(path):
    """A minimal PDF whose text uses a Type3 font (embedded by definition)."""
    stream = b"BT /F7 12 Tf 72 750 Td (a) Tj ET\n"
    glyph = b"500 0 0 0 500 700 d1 0 0 500 700 re f\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F7 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type3 /FontBBox [0 0 500 700] "
        b"/FontMatrix [0.001 0 0 0.001 0 0] /CharProcs << /a 6 0 R >> "
        b"/Encoding << /Type /Encoding /Differences [97 /a] >> "
        b"/FirstChar 97 /LastChar 97 /Widths [500] >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Length %d >>\nstream\n" % len(glyph) + glyph + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.write_bytes(bytes(out))


def test_verify_type3_font_is_embedded(tmp_path):
    pdf = tmp_path / "type3.pdf"
    _type3_pdf(pdf)
    with pymupdf.open(str(pdf)) as doc:
        assert any(f[2] == "Type3" for f in doc[0].get_fonts(full=True))
    report = verify_pdf(pdf)
    assert not any(i["rule"] == "font_not_embedded" for i in report["items"])


def test_verify_standard_font_warning(tmp_path):
    pdf = tmp_path / "plain.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello embedded-free world")
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf)
    font_items = [i for i in report["items"] if i["rule"] == "font_not_embedded"]
    assert font_items and font_items[0]["severity"] == "warning"


def test_verify_orphan_caption_and_caption_above_image(tmp_path):
    spec = DocumentSpec(
        blocks=[
            TextBlock(text="Body", kind="body"),
            ImageBlock(path=str(tmp_path / "pic.png"), caption="Chart",
                       number=1, label="fig-1"),
        ],
    )
    (tmp_path / "pic.png").write_bytes(_png((600, 300)))

    # Caption on a page without the image -> orphan_caption.
    pdf = tmp_path / "orphan.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_image(pymupdf.Rect(72, 72, 372, 222),
                    stream=_png((600, 300)))
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 100), "Figure 1: Chart", fontsize=11)
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf, spec=spec)
    assert any(i["rule"] == "orphan_caption" and i.get("page") == 2
               for i in report["items"])

    # Caption above the image -> caption_above_image.
    pdf2 = tmp_path / "above.pdf"
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    p.insert_text((72, 60), "Figure 1: Chart", fontsize=11)
    p.insert_image(pymupdf.Rect(72, 72, 372, 222), stream=_png((600, 300)))
    doc.save(str(pdf2))
    doc.close()
    report = verify_pdf(pdf2, spec=spec)
    assert any(i["rule"] == "caption_above_image" for i in report["items"])


def test_verify_orphan_heading(tmp_path):
    spec = DocumentSpec(
        blocks=[
            TextBlock(text="Section One", kind="heading", level=1),
            TextBlock(text="Next page body", kind="body"),
        ],
    )
    pdf = tmp_path / "heading.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((72, 100), "Section One", fontsize=14)
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((72, 100), "Next page body", fontsize=11)
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf, spec=spec)
    assert any(i["rule"] == "orphan_heading" and i.get("page") == 1
               for i in report["items"])


def test_verify_thumbnail_and_sheet(tmp_path, capsys):
    src = _md(tmp_path, "# Title\n\nSome body text here.\n\n<!-- pagebreak -->\n\nPage two text.\n")
    thumbs = tmp_path / "thumbs"
    sheet = tmp_path / "sheet.png"
    code, data = run(["verify", str(src), "--engine", "lite",
                      "--thumbnails", str(thumbs), "--sheet", str(sheet)],
                     capsys)
    assert code == 0, data
    assert data["thumbnails"]["count"] >= 2
    assert len(list(thumbs.glob("*.png"))) >= 2
    assert sheet.exists()
    with Image.open(sheet) as im:
        assert im.width > 100 and im.height > 100


def test_verify_report_file_and_strict(tmp_path, capsys):
    src = _md(tmp_path, "# One\n\n### Three\n\nText.\n")
    report_path = tmp_path / "report.json"
    code, data = run(["verify", str(src), "--engine", "lite",
                      "-o", str(report_path)], capsys)
    assert code == 0
    assert data["report"] == str(report_path)
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["issues"] >= 1 and saved["items"]
    code, data = run(["verify", str(src), "--engine", "lite",
                      "--ignore", "heading_level_skip"], capsys)
    assert code == 0 and data["issues"] == 0


def test_verify_docx_input(tmp_path, capsys):
    from virasta.docx_writer import build_docx

    src = _md(tmp_path, "# Title\n\nBody text.\n")
    spec_dict, _ = markdown_to_spec(src.read_text(encoding="utf-8"),
                                    source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    docx_path = tmp_path / "doc.docx"
    build_docx(spec, docx_path)
    code, data = run(["verify", str(docx_path), "--engine", "lite"], capsys)
    assert code == 0, data
    assert data["pages"] >= 1


def test_verify_overlapping_text(tmp_path):
    pdf = tmp_path / "overlap.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "First overlapping line", fontsize=18)
    page.insert_text((80, 124), "Second overlapping line!", fontsize=18)
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf)
    assert any(i["rule"] == "overlapping_text" for i in report["items"])


def test_verify_lite_coverage_catches_missing_text(tmp_path, capsys):
    from virasta.docx_writer import build_docx

    src = _md(tmp_path, """---
rtl: true
font: Vazirmatn
---

# عنوان آزمایش

این یک متن فارسی نسبتاً بلند برای بررسی پوشش واژه‌ها در خروجی است.
ویراستا باید همهٔ واژه‌های منبع را در متن استخراج‌شده پیدا کند.
""")
    spec_dict, _ = markdown_to_spec(src.read_text(encoding="utf-8"),
                                    source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    build_docx(spec, tmp_path / "doc.docx")
    code, data = run(["verify", str(tmp_path / "doc.docx"), "--engine", "lite"],
                     capsys)
    assert code == 0, data
    assert not any(i["rule"] == "text_missing_in_pdf" for i in data["items"])

    # A PDF that lost the source text must still be caught with the lite
    # tolerant matcher.
    pdf = tmp_path / "lost.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "unrelated English words only", fontsize=12)
    doc.save(str(pdf))
    doc.close()
    report = verify_pdf(pdf, spec=spec, engine="lite")
    assert any(i["rule"] == "text_missing_in_pdf" for i in report["items"])


def test_verify_lite_algorithm_caption_with_vazirmatn(tmp_path, capsys):
    src = _md(tmp_path, """---
rtl: true
font: Vazirmatn
---

# الگوریتم نمونه

```algorithm
{"caption": "روش آموزش رویکرد پیشنهادی", "lines": ["ورودی: x", "return x"], "label": "alg1"}
```
""")
    code, data = run(["verify", str(src), "--engine", "lite"], capsys)
    assert code == 0, data
    assert not any(i["rule"] == "caption_missing" for i in data["items"])


def test_verify_stdin(tmp_path, monkeypatch, capsys):
    import sys

    class Stdin:
        def __init__(self, text):
            self.buffer = io.BytesIO(text.encode("utf-8"))

    monkeypatch.setattr(sys, "stdin", Stdin("# Title\n\nBody text.\n"))
    code, data = run(["verify", "-", "--engine", "lite"], capsys)
    assert code == 0, data
    assert data["source"] == "<spec>"
