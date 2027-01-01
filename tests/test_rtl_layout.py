"""Persian table and mixed-script layout standards across DOCX and PDF."""

from __future__ import annotations

import zipfile
from lxml import etree

from virasta.docx_writer import build_docx
from virasta.html_render import _Direction, _table_html
from virasta.md import markdown_to_spec
from virasta.model import TextBlock, parse_spec
from virasta.pdf_lite import _table_html as _lite_table_html

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _spec(md: str, **options):
    raw, _ = markdown_to_spec(md)
    raw.update(options)
    return parse_spec(raw)


def _document_xml(spec, tmp_path, name="out.docx"):
    out = tmp_path / name
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        return etree.fromstring(zf.read("word/document.xml"))


def _table_cells(root):
    table = root.xpath("//w:tbl", namespaces=W)[0]
    return table.xpath("./w:tr/w:tc", namespaces=W)


def _cell_align(cell):
    jc = cell.find("w:p/w:pPr/w:jc", W)
    return jc.get(f"{{{W['w']}}}val") if jc is not None else None


def test_table_caption_below_header_centered_and_auto_widths(tmp_path):
    spec = _spec("""---
rtl: true
---

| معیار | تعریف | واحد متداول |
|:------|:------|:------------|
| پهنای باند (Bandwidth) | بیشترین نرخ انتقال نظری روی رسانه | bps، Mbps |
| تأخیر (Latency) | زمان لازم برای رسیدن بسته از مبدأ به مقصد | ms |
: جدول معیارهای شبکه {#tbl-metrics}
""")
    root = _document_xml(spec, tmp_path)
    body_children = [el.tag.split("}")[-1] for el in root.find("w:body", W)]
    assert body_children.index("tbl") < body_children.index("p")
    assert "جدول ۱: جدول معیارهای شبکه" in "".join(
        root.xpath("//w:t/text()", namespaces=W))
    cells = _table_cells(root)
    assert [_cell_align(c) for c in cells[:3]] == ["center"] * 3
    # Table body cells (numbers and letters) are centred by default too.
    assert all(_cell_align(c) == "center" for c in cells[3:6])
    assert all(c.find("w:p/w:pPr/w:bidi", W) is not None for c in cells)
    widths = [int(g.get(f"{{{W['w']}}}w"))
              for g in root.xpath("//w:tbl/w:tblGrid/w:gridCol", namespaces=W)]
    assert len(set(widths)) > 1
    assert sum(widths) > 0


def test_table_caption_above_override(tmp_path):
    spec = _spec("---\nrtl: true\ntable_caption: above\n---\n\n| الف | ب |\n|---|---|\n| ۱ | ۲ |\n: عنوان جدول\n")
    root = _document_xml(spec, tmp_path)
    tags = [el.tag.split("}")[-1] for el in root.find("w:body", W)]
    assert tags.index("p") < tags.index("tbl")


def test_mixed_paragraphs_and_latin_heading_stay_rtl(tmp_path):
    spec = _spec("""---
rtl: true
---

# IPv6

HTTP پروتکل انتقال صفحات وب است و متدهای متداول عبارت‌اند از GET، POST و HEAD.

- **DHCP:** تخصیص خودکار آدرس IP را بر عهده دارد.
""")
    root = _document_xml(spec, tmp_path)
    paras = root.xpath("//w:body/w:p", namespaces=W)
    from virasta.text import strip_bidi_controls
    by_text = {strip_bidi_controls("".join(p.xpath(".//w:t/text()", namespaces=W))): p
               for p in paras}
    mixed = next(p for t, p in by_text.items() if t.startswith("HTTP"))
    assert mixed.find("w:pPr/w:bidi", W) is not None
    # One logical run per formatted span: Word applies bidi to the whole
    # paragraph instead of reordering punctuation runs on their own.
    assert len(mixed.findall("w:r", W)) == 1
    heading = next(p for t, p in by_text.items() if "IPv6" in t)
    assert heading.find("w:pPr/w:bidi", W) is not None
    bullet = next(p for t, p in by_text.items() if "DHCP" in t)
    assert bullet.find("w:pPr/w:bidi", W) is not None
    assert any(b.direction == "rtl" for b in spec.blocks
               if isinstance(b, TextBlock) and b.list_kind)


def test_html_and_lite_table_standards():
    spec = _spec("""---
rtl: true
---

| معیار | تعریف |
|:------|:------|
| پهنای باند (Bandwidth) | بیشترین نرخ انتقال نظری |
: جدول معیارها
""")
    table = next(b for b in spec.blocks if hasattr(b, "rows"))
    ctx = _Direction(spec)
    html = _table_html(table, ctx, spec.defaults.font)
    lite = _lite_table_html(table, ctx, spec.defaults.font)
    for markup in (html, lite):
        assert markup.index("</table>") < markup.index("جدول ۱")
        assert '<th dir="rtl"' in markup and "text-align:center" in markup
        assert '<td dir="rtl"' in markup and "text-align:center" in markup
        assert markup.count('<col style="width:') == 2
    mixed_html = _table_html(table, ctx, spec.defaults.font)
    assert 'dir="rtl"' in mixed_html


def test_number_and_latin_unit_joined_in_rtl_documents(tmp_path):
    spec = _spec("""---
rtl: true
---

پهنای باند ۱ Gbps و فاصله ۱۰۰ m است.

| رسانه | پهنای باند | فاصله |
|---|---|---|
| Cat6 | ۱۰–۱۰۰ Gbps | ۱۰۰ m |
: جدول رسانه‌ها

پانویس[^u]

[^u]: حد شانون ۹٫۶ Gbps است.
""")
    para = next(b for b in spec.blocks if isinstance(b, TextBlock)
                and b.text.startswith("پهنای"))
    assert "1Gbps" in para.text and "100m" in para.text
    table = next(b for b in spec.blocks if hasattr(b, "rows"))
    assert table.rows[1][1] == "10–100Gbps"
    assert table.rows[1][2] == "100m"
    assert any("9.6Gbps" in t for t in spec.footnotes.values())
    root = _document_xml(spec, tmp_path)
    xml = "".join(root.xpath("//w:t/text()", namespaces=W))
    assert "1Gbps" in xml and "100m" in xml and "10–100Gbps" in xml

    # An LTR document keeps SI spacing instead.
    en = parse_spec({"blocks": [{"type": "paragraph", "text": "100 m at 1 Gbps"}]})
    assert en.blocks[0].text == "100 m at 1 Gbps"


def test_header_centered_despite_column_align_and_ltr_tokens_isolated(tmp_path):
    spec = _spec("""---
rtl: true
---

| فیلد | اندازه (بایت) | توضیح |
|:---|:---:|---:|
| Data | ۴۶–۱۵۰۰ | ساختار فریم |
| Subnet | ۲۵۵.۲۵۵.۲۵۵.۲۵۲ | ماسک /30 |
: جدول تست
""")
    root = _document_xml(spec, tmp_path)
    cells = _table_cells(root)
    assert [_cell_align(c) for c in cells[:3]] == ["center"] * 3
    xml = "".join(root.xpath("//w:t/text()", namespaces=W))
    # DOCX uses LRM marks around technical tokens (Word reorders runs and
    # punctuation when LRE/PDF embeddings are present across formatted runs).
    assert "\u200e46–1500\u200e" in xml
    assert "\u200e255.255.255.252\u200e" in xml
    assert "\u200e/30\u200e" in xml
    assert "\u202a" not in xml and "\u202c" not in xml
    # Spec text stays clean (controls are writer-only).
    assert "۴۶–۱۵۰۰" in spec.blocks[0].rows[1][1]


def test_column_align_override_in_markdown():
    spec = _spec("---\nrtl: true\n---\n\n| الف | ب |\n|:---:|---:|\n| ۱ | ۲ |\n: جدول\n")

    table = next(b for b in spec.blocks if hasattr(b, "rows"))
    assert table.col_aligns == ["center", "right"]
