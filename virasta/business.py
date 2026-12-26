"""Business and industrial documents: invoices, proforma invoices and totals.

The module turns an ``invoice`` block (JSON or the fenced ``invoice`` code
block in Markdown) into ordinary text/table blocks, so DOCX, Chrome PDF and
the lite engine all render the same calculation.  Amounts use ``Decimal``
rounding (half-up) and can be written out in Persian or English words.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from .text import to_persian_digits

# ---------------------------------------------------------------------------
# Number to words
# ---------------------------------------------------------------------------

_FA_ONES = ["", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه"]
_FA_TEENS = ["ده", "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده",
             "هفده", "هجده", "نوزده"]
_FA_TENS = ["", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود"]
_FA_HUNDREDS = ["", "صد", "دویست", "سیصد", "چهارصد", "پانصد", "ششصد",
                "هفتصد", "هشتصد", "نهصد"]
_FA_SCALES = ["", "هزار", "میلیون", "میلیارد", "تریلیون"]

_EN_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight",
            "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
            "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
            "eighty", "ninety"]
_EN_SCALES = ["", "thousand", "million", "billion", "trillion"]


def _fa_hundreds(n: int) -> str:
    parts: list[str] = []
    if n >= 100:
        parts.append(_FA_HUNDREDS[n // 100])
        n %= 100
    if n >= 20:
        parts.append(_FA_TENS[n // 10])
        if n % 10:
            parts.append(_FA_ONES[n % 10])
    elif n >= 10:
        parts.append(_FA_TEENS[n - 10])
    elif n:
        parts.append(_FA_ONES[n])
    return " و ".join(parts)


def number_to_persian_words(value: int | float) -> str:
    """Persian words for a non-negative integer (``۱۲۵۰۰۰`` -> «یکصد و بیست و پنج هزار»)."""
    n = int(value)
    if n == 0:
        return "صفر"
    if n < 0:
        return "منفی " + number_to_persian_words(-n)
    groups: list[int] = []
    while n:
        groups.append(n % 1000)
        n //= 1000
    if len(groups) > len(_FA_SCALES):
        raise ValueError("number is too large to write in Persian words")
    chunks: list[str] = []
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        text = _fa_hundreds(group)
        if index:
            text += " " + _FA_SCALES[index]
        chunks.append(text)
    return " و ".join(chunks)


def _en_hundreds(n: int) -> str:
    parts: list[str] = []
    if n >= 100:
        parts.append(_EN_ONES[n // 100] + " hundred")
        n %= 100
    if n >= 20:
        word = _EN_TENS[n // 10]
        if n % 10:
            word += "-" + _EN_ONES[n % 10]
        parts.append(word)
    elif n:
        parts.append(_EN_ONES[n])
    return " and ".join(parts)


def number_to_english_words(value: int | float) -> str:
    n = int(value)
    if n == 0:
        return "zero"
    if n < 0:
        return "minus " + number_to_english_words(-n)
    groups: list[int] = []
    while n:
        groups.append(n % 1000)
        n //= 1000
    if len(groups) > len(_EN_SCALES):
        raise ValueError("number is too large to write in words")
    chunks: list[str] = []
    for index in range(len(groups) - 1, -1, -1):
        group = groups[index]
        if not group:
            continue
        text = _en_hundreds(group)
        if index:
            text += " " + _EN_SCALES[index]
        chunks.append(text)
    return ", ".join(chunks)


def amount_in_words(amount: int | float | Decimal | str, *,
                    currency: str = "ریال", lang: str = "fa") -> str:
    """Write a money amount in words.

    Fractional amounts (two decimals) are appended as «و ۵۰ صدم» in Persian
    and ``and 50/100`` in English.
    """
    try:
        value = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except Exception:
        raise ValueError(f"not an amount: {amount!r}") from None
    negative = value < 0
    value = abs(value)
    whole = int(value)
    fraction = int((value - whole) * 100)
    if lang.lower().startswith("fa"):
        words = number_to_persian_words(whole)
        text = f"{words} {currency}".strip()
        if fraction:
            text += f" و {number_to_persian_words(fraction)} صدم"
        return ("منفی " if negative else "") + text
    words = number_to_english_words(whole)
    text = f"{words} {currency}".strip()
    if fraction:
        text += f" and {fraction}/100"
    return ("minus " if negative else "") + text


# ---------------------------------------------------------------------------
# Formatting and invoice calculations
# ---------------------------------------------------------------------------


def format_money(value: int | float | Decimal, *, lang: str = "fa",
                 decimals: int = 2) -> str:
    """Grouped number with no trailing zero decimals (``۱۲۵٬۰۰۰``)."""
    value = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = value < 0
    value = abs(value)
    if decimals <= 0 or value == int(value):
        text = f"{int(value):,}"
    else:
        text = f"{value:,.{decimals}f}".rstrip("0").rstrip(".")
    if lang.lower().startswith("fa"):
        text = text.replace(",", "٬")
        text = to_persian_digits(text)
    else:
        text = text.replace("٬", ",")
    return ("−" if negative else "") + text


def parse_percent(value: Any) -> Decimal:
    """``"10%"`` or ``10`` -> Decimal(10); ``None`` -> 0."""
    if value is None or value == "":
        return Decimal(0)
    if isinstance(value, str):
        raw = value.strip().replace("٪", "%").replace("٬", "").replace(",", "")
        if raw.endswith("%"):
            raw = raw[:-1].strip()
        return Decimal(raw or "0")
    return Decimal(str(value))


def _money(value: Any) -> Decimal:
    if isinstance(value, str):
        cleaned = value.strip().replace("٬", "").replace(",", "").replace(" ", "")
        cleaned = cleaned.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        return Decimal(cleaned or "0")
    return Decimal(str(value))


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_invoice(items: list[dict], *, discount: Any = 0,
                    tax_rate: Any = 0, shipping: Any = 0,
                    precision: int = 2) -> dict:
    """Calculate invoice lines, discounts, tax and totals.

    * ``items`` entries use ``description``/``name``, ``qty``/``quantity``,
      ``unit``, ``unit_price``/``price``, optional ``discount`` (amount or
      ``"5%"``), optional ``tax_rate`` (overrides the document rate) and
      optional ``code``.
    * Document ``discount`` is an amount or ``"N%"`` of the net subtotal.
    """
    if not isinstance(items, list) or not items:
        raise ValueError("invoice items must be a non-empty array")
    default_tax = parse_percent(tax_rate)
    rows: list[dict] = []
    subtotal = Decimal(0)
    line_discount_total = Decimal(0)
    net_total = Decimal(0)
    tax_total = Decimal(0)
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"invoice item {i} must be an object")
        description = str(item.get("description", item.get("name", ""))).strip()
        if not description:
            raise ValueError(f"invoice item {i} needs a description")
        qty = _money(item.get("qty", item.get("quantity", 1)))
        unit_price = _money(item.get("unit_price", item.get("price", 0)))
        if qty < 0 or unit_price < 0:
            raise ValueError(f"invoice item {i}: quantity and unit price must be >= 0")
        amount = _q(qty * unit_price)
        disc_raw = item.get("discount", 0)
        if isinstance(disc_raw, str) and disc_raw.strip().endswith(("%", "٪")):
            line_discount = _q(amount * parse_percent(disc_raw) / 100)
        else:
            line_discount = _q(_money(disc_raw))
        if line_discount > amount:
            line_discount = amount
        net = _q(amount - line_discount)
        rate_raw = item.get("tax_rate", item.get("tax"))
        rate = parse_percent(rate_raw) if rate_raw not in (None, "") else default_tax
        tax = _q(net * rate / 100)
        subtotal += amount
        line_discount_total += line_discount
        net_total += net
        tax_total += tax
        rows.append({
            "line": i,
            "description": description,
            "code": str(item.get("code", item.get("hs_code", ""))).strip(),
            "qty": qty,
            "unit": str(item.get("unit", "")).strip(),
            "unit_price": unit_price,
            "amount": amount,
            "discount": line_discount,
            "net": net,
            "tax_rate": rate,
            "tax": tax,
            "total": _q(net + tax),
        })
    net_subtotal = _q(subtotal - line_discount_total)
    if isinstance(discount, str) and discount.strip().endswith(("%", "٪")):
        doc_discount = _q(net_subtotal * parse_percent(discount) / 100)
    else:
        doc_discount = _q(_money(discount or 0))
    if doc_discount < 0:
        doc_discount = Decimal(0)
    if doc_discount > net_subtotal + tax_total:
        doc_discount = _q(net_subtotal + tax_total)
    shipping_value = _q(_money(shipping or 0))
    total = _q(net_subtotal + tax_total + shipping_value - doc_discount)
    if total < 0:
        total = Decimal(0)
    return {
        "rows": rows,
        "subtotal": _q(subtotal),
        "line_discount": _q(line_discount_total),
        "net_subtotal": net_subtotal,
        "discount": _q(doc_discount),
        "tax_total": _q(tax_total),
        "shipping": shipping_value,
        "total": total,
        "precision": precision,
    }


# ---------------------------------------------------------------------------
# Invoice/proforma block -> standard spec blocks
# ---------------------------------------------------------------------------

_FA = {
    "invoice": "فاکتور فروش",
    "proforma": "پیش‌فاکتور",
    "seller": "فروشنده",
    "buyer": "خریدار",
    "number": "شماره",
    "date": "تاریخ صدور",
    "due_date": "تاریخ سررسید",
    "order_no": "شماره سفارش",
    "contract_no": "شماره قرارداد",
    "project": "نام پروژه",
    "incoterms": "شرایط تحویل (Incoterms)",
    "delivery": "زمان و محل تحویل",
    "payment_terms": "شرایط پرداخت",
    "validity": "اعتبار تا",
    "currency": "واحد پول",
    "col_no": "ردیف",
    "col_desc": "شرح کالا یا خدمات",
    "col_code": "کد / HS",
    "col_qty": "تعداد",
    "col_unit": "واحد",
    "col_price": "قیمت واحد",
    "col_discount": "تخفیف",
    "col_tax": "مالیات",
    "col_amount": "مبلغ",
    "subtotal": "جمع جزء",
    "discount": "تخفیف",
    "tax": "مالیات",
    "shipping": "هزینهٔ حمل و بسته‌بندی",
    "total": "جمع کل قابل پرداخت",
    "in_words": "مبلغ به حروف",
    "notes": "توضیحات و شرایط",
    "exclusions": "موارد خارج از پیش‌فاکتور",
    "sign_seller": "مهر و امضای فروشنده",
    "sign_buyer": "امضای خریدار",
    "not_tax": "این سند پیش‌فاکتور است و فاکتور مالیاتی محسوب نمی‌شود.",
}

_EN = {
    "invoice": "INVOICE",
    "proforma": "PROFORMA INVOICE",
    "seller": "Seller",
    "buyer": "Buyer",
    "number": "No.",
    "date": "Date",
    "due_date": "Due date",
    "order_no": "Purchase order",
    "contract_no": "Contract",
    "project": "Project",
    "incoterms": "Incoterms",
    "delivery": "Delivery",
    "payment_terms": "Payment terms",
    "validity": "Valid until",
    "currency": "Currency",
    "col_no": "No.",
    "col_desc": "Description",
    "col_code": "Code / HS",
    "col_qty": "Qty",
    "col_unit": "Unit",
    "col_price": "Unit price",
    "col_discount": "Discount",
    "col_tax": "Tax",
    "col_amount": "Amount",
    "subtotal": "Subtotal",
    "discount": "Discount",
    "tax": "Tax",
    "shipping": "Shipping & packing",
    "total": "Total payable",
    "in_words": "Amount in words",
    "notes": "Notes and terms",
    "exclusions": "Excluded from this proforma",
    "sign_seller": "Seller signature & stamp",
    "sign_buyer": "Buyer acceptance",
    "not_tax": "This is a proforma invoice, not a tax invoice.",
}

_PARTY_FIELDS = (
    ("name", "", ""),
    ("address", "", ""),
    ("phone", "تلفن", "Phone"),
    ("email", "رایانامه", "Email"),
    ("national_id", "شناسه ملی", "National ID"),
    ("economic_code", "کد اقتصادی", "Tax ID"),
    ("registration", "شماره ثبت", "Registration"),
)


def _party_text(party: Any, lang: str) -> str:
    if party is None:
        return ""
    if isinstance(party, str):
        return party
    if not isinstance(party, dict):
        raise ValueError("invoice seller/buyer must be a string or an object")
    labels = _FA if lang == "fa" else _EN
    parts: list[str] = []
    for key, fa, en in _PARTY_FIELDS:
        value = party.get(key)
        if not value:
            continue
        if key in ("name", "address"):
            parts.append(str(value))
        else:
            label = fa if lang == "fa" else en
            parts.append(f"{label or labels.get(key, key)}: {value}")
    for key in ("tax_id", "vat", "national_id", "economic_code"):
        if party.get(key) and not any(str(party[key]) in p for p in parts):
            parts.append(f"{labels.get('economic_code' if lang == 'fa' else 'tax_id', key)}: {party[key]}")
    return "، ".join(parts) if lang == "fa" else ", ".join(parts)


def invoice_blocks(raw: dict, path: str = "invoice") -> list[dict]:
    """Convert an ``invoice`` block (JSON) into standard spec blocks."""
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: invoice block must be an object")
    kind = str(raw.get("kind", "invoice")).lower()
    if kind not in ("invoice", "proforma"):
        raise ValueError(f"{path}.kind: expected 'invoice' or 'proforma', got {kind!r}")
    lang = str(raw.get("lang", "fa")).lower()
    if lang not in ("fa", "en"):
        raise ValueError(f"{path}.lang: expected 'fa' or 'en'")
    t = _FA if lang == "fa" else _EN
    try:
        calc = compute_invoice(
            raw.get("items"), discount=raw.get("discount", 0),
            tax_rate=raw.get("tax_rate", 0), shipping=raw.get("shipping", 0))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from None
    currency = str(raw.get("currency", "ریال" if lang == "fa" else "USD")).strip()

    def money(value: Any) -> str:
        return f"{format_money(value, lang=lang)} {currency}".strip()

    blocks: list[dict] = []
    title = raw.get("title") or t[kind]
    blocks.append({"type": "heading", "level": 1, "text": str(title).strip(),
                   "unnumbered": True})
    if raw.get("subject"):
        blocks.append({"type": "paragraph", "text": str(raw["subject"]).strip(),
                       "align": "center"})

    # -- parties and header fields -----------------------------------------
    meta_rows: list[list[str]] = []
    seller = _party_text(raw.get("seller"), lang)
    buyer = _party_text(raw.get("buyer"), lang)
    if seller:
        meta_rows.append([t["seller"], seller])
    if buyer:
        meta_rows.append([t["buyer"], buyer])
    for key in ("number", "invoice_number", "date", "due_date", "order_no",
                "contract_no", "project", "incoterms", "delivery",
                "payment_terms", "validity", "currency"):
        if raw.get(key) in (None, ""):
            continue
        label_key = {"invoice_number": "number"}.get(key, key)
        value = currency if key == "currency" else str(raw[key])
        meta_rows.append([t[label_key], value])
    if meta_rows:
        blocks.append({
            "type": "table", "rows": meta_rows, "header": False,
            "borders": False, "widths_pct": [22, 78],
            "col_aligns": ["center", "right" if lang == "fa" else "left"],
            "size_pt": None, "numbered": False,
        })

    # -- items table --------------------------------------------------------
    has_code = any(row.get("code") for row in calc["rows"])
    if has_code:
        headers = [t["col_no"], t["col_desc"], t["col_code"], t["col_qty"],
                   t["col_unit"], t["col_price"], t["col_discount"],
                   t["col_tax"], t["col_amount"]]
        widths = [5, 27, 9, 7, 7, 14, 9, 10, 12]
        aligns = ["center", "right" if lang == "fa" else "left", "center",
                  "center", "center", "right", "right", "right", "right"]
    else:
        headers = [t["col_no"], t["col_desc"], t["col_qty"], t["col_unit"],
                   t["col_price"], t["col_discount"], t["col_tax"],
                   t["col_amount"]]
        widths = [6, 34, 8, 8, 15, 9, 9, 11]
        aligns = ["center", "right" if lang == "fa" else "left", "center",
                  "center", "right", "right", "right", "right"]
    item_rows = [headers]
    for row in calc["rows"]:
        cells = [format_money(row["line"], lang=lang), row["description"]]
        if has_code:
            cells.append(row["code"])
        cells += [
            format_money(row["qty"], lang=lang),
            row["unit"],
            money(row["unit_price"]),
            money(row["discount"]),
            f"{format_money(row['tax_rate'], lang=lang)}٪" if lang == "fa"
            else f"{format_money(row['tax_rate'], lang='en')}%",
            money(row["amount"]),
        ]
        item_rows.append(cells)
    blocks.append({
        "type": "table", "rows": item_rows, "header": True,
        "widths_pct": widths, "col_aligns": aligns, "numbered": False,
    })

    # -- totals -------------------------------------------------------------
    totals_rows = [[t["subtotal"], money(calc["subtotal"])]]
    if calc["line_discount"]:
        totals_rows.append([t["discount"] + (" (ردیف‌ها)" if lang == "fa" else " (lines)"),
                            money(calc["line_discount"])])
    if calc["discount"]:
        totals_rows.append([t["discount"], money(calc["discount"])])
    if calc["tax_total"] or parse_percent(raw.get("tax_rate", 0)):
        rate = parse_percent(raw.get("tax_rate", 0))
        rate_text = (f" ({format_money(rate, lang=lang)}٪)" if lang == "fa"
                     else f" ({format_money(rate, lang='en')}%)")
        totals_rows.append([t["tax"] + rate_text, money(calc["tax_total"])])
    if calc["shipping"]:
        totals_rows.append([t["shipping"], money(calc["shipping"])])
    totals_rows.append([t["total"], money(calc["total"])])
    blocks.append({
        "type": "table", "rows": totals_rows, "header": False,
        "borders": False, "widths_pct": [58, 42],
        "col_aligns": ["right" if lang == "fa" else "left", "right"],
        "numbered": False,
    })

    words = amount_in_words(calc["total"], currency=currency, lang=lang)
    blocks.append({
        "type": "paragraph",
        "runs": [{"text": t["in_words"] + ": ", "bold": True},
                 {"text": words}],
    })

    notes = raw.get("notes")
    if isinstance(notes, str):
        notes = [notes]
    if notes:
        blocks.append({"type": "paragraph", "runs": [{"text": t["notes"], "bold": True}]})
        blocks.append({"type": "bullets", "items": [str(n) for n in notes]})
    exclusions = raw.get("exclusions")
    if isinstance(exclusions, str):
        exclusions = [exclusions]
    if exclusions:
        blocks.append({"type": "paragraph",
                       "runs": [{"text": t["exclusions"], "bold": True}]})
        blocks.append({"type": "bullets", "items": [str(n) for n in exclusions]})

    if raw.get("show_signatures", True):
        blocks.append({
            "type": "table",
            "rows": [[t["sign_seller"], t["sign_buyer"]],
                     ["", ""]],
            "header": False, "borders": False, "widths_pct": [50, 50],
            "col_aligns": ["center", "center"], "numbered": False,
        })
    return blocks
