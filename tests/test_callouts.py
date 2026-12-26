"""Educational callout boxes (GitHub-style alerts) across all writers."""

from __future__ import annotations

import zipfile

from docx import Document
from lxml import etree

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import TextBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite

MD = """---
rtl: true
---

# فصل اول

> [!OBJECTIVE]
> پس از این فصل می‌توانید الگوریتم را تحلیل کنید.

> [!THEOREM] قضیهٔ اصلی
> برای هر $x$، تابع $f$ پیوسته است.

> [!TIP]
> از میان‌بر سریع استفاده کنید.

> [!WARNING]
> این عمل داده‌ها را پاک می‌کند.

> [!EXAMPLE]
> یک مثال حل‌شده با عدد `42`.

> [!KEY]
> سه نکتهٔ کلیدی فصل.

> [!EXERCISE]
> تمرین ۱: مقدار $x$ را بیابید.
"""


def _spec():
    raw, warnings = markdown_to_spec(MD)
    return parse_spec(raw), warnings


def test_markdown_callout_variants_and_titles():
    spec, warnings = _spec()
    assert not warnings
    callouts = [b for b in spec.blocks if isinstance(b, TextBlock)
                and b.kind == "callout"]
    assert [c.variant for c in callouts] == [
        "objective", "theorem", "tip", "warning", "example", "key", "exercise"]
    assert "الگوریتم" in callouts[0].text
    assert callouts[1].title == "قضیهٔ اصلی"
    assert callouts[2].title is None
    assert "پاک می‌کند" in callouts[3].text
    # A normal blockquote is still a quote.
    raw, _ = markdown_to_spec("> نقل قول ساده\n")
    simple = parse_spec(raw).blocks[0]
    assert isinstance(simple, TextBlock) and simple.kind == "quote"


def test_callouts_render_in_docx_html_and_pdf(tmp_path):
    spec, _ = _spec()
    out = tmp_path / "callouts.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert 'w:fill="EAF6FF"' in xml      # objective background
    assert 'w:fill="FFF4E5"' in xml      # warning background
    assert 'w:color="0B74B8"' in xml     # objective border
    assert "هدف یادگیری" in xml and "قضیهٔ اصلی" in xml
    assert "تمرین ۱" in xml

    doc = Document(str(out))
    assert len(doc.paragraphs) >= 7

    html = render_html(spec)
    assert "background-color:#EAF6FF" in html
    assert "border-inline-start:3pt solid #0B74B8" in html
    assert "هدف یادگیری" in html and "هشدار" in html

    report = build_pdf_lite(spec, tmp_path / "callouts.pdf")
    assert report["pages"] >= 1
    # The DOCX XML is valid and callouts keep their runs.
    etree.fromstring(xml.encode("utf-8"))


def test_json_callout_block():
    spec = parse_spec({
        "blocks": [{"type": "callout", "variant": "definition", "title": "تعریف",
                    "text": "متن تعریف"}],
    })
    block = spec.blocks[0]
    assert isinstance(block, TextBlock) and block.kind == "callout"
    assert block.variant == "definition" and block.title == "تعریف"
