"""Industrial/business documents: invoice calculations and words."""

from __future__ import annotations

import zipfile

import pytest

from virasta.business import (
    amount_in_words,
    compute_invoice,
    format_money,
    invoice_blocks,
    number_to_english_words,
    number_to_persian_words,
)
from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import TableBlock, TextBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite
from virasta.verify import verify_source


def test_number_to_words_fa_and_en():
    assert number_to_persian_words(0) == "صفر"
    assert number_to_persian_words(125000) == "صد و بیست و پنج هزار"
    assert number_to_persian_words(1404) == "یک هزار و چهارصد و چهار"
    assert amount_in_words(430000000, currency="ریال") == "چهارصد و سی میلیون ریال"
    assert "و پنجاه صدم" in amount_in_words(1000.5, currency="تومان")
    assert number_to_english_words(125000) == "one hundred and twenty-five thousand"
    assert amount_in_words(42, currency="USD", lang="en") == "forty-two USD"
    assert format_money(125000) == "۱۲۵٬۰۰۰"
    assert format_money(12.5, lang="en") == "12.5"


def test_compute_invoice_line_discounts_tax_and_shipping():
    calc = compute_invoice([
        {"description": "طراحی", "qty": 1, "unit_price": 1000, "discount": "10%"},
        {"description": "پشتیبانی", "qty": 3, "unit_price": 200, "tax_rate": 0},
    ], discount="5%", tax_rate=10, shipping=50)
    assert calc["subtotal"] == 1600
    assert calc["line_discount"] == 100
    assert calc["net_subtotal"] == 1500
    # First line: 900 * 10% = 90; second line is exempt.
    assert calc["tax_total"] == 90
    # Net 1500 - doc discount 75 + tax 90 + shipping 50
    assert calc["discount"] == 75
    assert calc["total"] == 1565
    assert calc["rows"][0]["total"] == 990
    assert calc["rows"][1]["total"] == 600


def test_invoice_block_generates_tables_and_words(tmp_path):
    data = {
        "type": "invoice",
        "kind": "proforma",
        "title": "پیش‌فاکتور تجهیزات",
        "number": "PI-1405-001",
        "date": "۱۴۰۵/۰۱/۰۱",
        "validity": "۳۰ روز",
        "seller": {"name": "شرکت نمونه", "address": "تهران", "economic_code": "۱۲۳"},
        "buyer": {"name": "کارخانه آزمون", "address": "اصفهان"},
        "incoterms": "FOB بندرعباس",
        "payment_terms": "۵۰٪ پیش‌پرداخت، مابقی قبل از ارسال",
        "tax_rate": 10,
        "items": [
            {"description": "دستگاه CNC", "code": "8458", "qty": 2, "unit": "دستگاه",
             "unit_price": 5000000},
            {"description": "نصب و راه‌اندازی", "qty": 1, "unit": "سرویس",
             "unit_price": 1000000, "tax_rate": 0},
        ],
        "exclusions": ["حمل بین‌المللی", "مجوزهای واردات"],
        "notes": ["قیمت‌ها بر اساس نرخ ارز روز صدور است."],
    }
    spec = parse_spec({
        "page": {"rtl": True},
        "blocks": [data],
    })
    tables = [b for b in spec.blocks if isinstance(b, TableBlock)]
    assert len(tables) >= 3
    assert any(t.rows[0][0] == "ردیف" and len(t.rows[0]) == 9 for t in tables)
    totals = next(t for t in tables if t.rows[0][0] == "جمع جزء")
    assert any("۱۲٬۰۰۰٬۰۰۰" in row[1] for row in totals.rows if len(row) == 2
               and "ریال" in row[1])
    text = " ".join(b.text for b in spec.blocks if isinstance(b, TextBlock))
    assert "مبلغ به حروف" in text and "میلیون" in text
    assert "پیش‌فاکتور" in text

    out = tmp_path / "proforma.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "PI-1405-001" in xml and "دستگاه CNC" in xml and "FOB بندرعباس" in xml
    assert build_pdf_lite(spec, tmp_path / "proforma.pdf")["pages"] >= 1


INVOICE_MD = """---
rtl: true
title: صورتحساب
---

```invoice
{
  "kind": "invoice",
  "number": "INV-1405-002",
  "date": "۱۴۰۵/۰۱/۰۲",
  "seller": {"name": "شرکت نمونه", "address": "تهران"},
  "buyer": {"name": "خریدار نمونه"},
  "tax_rate": 10,
  "items": [
    {"description": "خدمت مشاوره", "qty": 4, "unit": "ساعت", "unit_price": 2500000}
  ]
}
```
"""


def test_fenced_invoice_block_in_markdown(tmp_path):
    path = tmp_path / "invoice.md"
    path.write_text(INVOICE_MD, encoding="utf-8")
    raw, warnings = markdown_to_spec(INVOICE_MD, source_dir=tmp_path)
    assert not warnings
    spec = parse_spec(raw, source_dir=tmp_path)
    cells = " ".join(c for b in spec.blocks if isinstance(b, TableBlock)
                     for row in b.rows for c in row)
    assert "INV-1405-002" in cells
    assert "۱۰٬۰۰۰٬۰۰۰" in cells   # 4 * 2,500,000
    assert "۱۱٬۰۰۰٬۰۰۰" in cells   # total with 10% tax
    report = verify_source(path, dest_pdf=tmp_path / "invoice.pdf", engine="lite")
    assert report["errors"] == 0, report["items"]


def test_invoice_validation_errors():
    with pytest.raises(ValueError, match="kind"):
        invoice_blocks({"kind": "nope", "items": []})
    with pytest.raises(ValueError, match="items"):
        compute_invoice([])
    with pytest.raises(ValueError, match="description"):
        compute_invoice([{"qty": 1, "unit_price": 10}])
    with pytest.raises(ValueError, match="JSON"):
        markdown_to_spec("```invoice\n{not json}\n```\n")
