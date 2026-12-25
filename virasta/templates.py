"""Starter projects for ``virasta new``.

Each template is a small folder: a Markdown source, optional ``refs.bib`` and a
generated ``assets/sample.png`` chart so the first build already has a figure,
a table, citations and proper RTL front matter.  Templates are data, not code;
the files are never overwritten unless ``--force`` is given.
"""

from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageDraw

_HEADER = """---
rtl: true
font: Vazirmatn
font_size: 12
line_spacing: 1.5
"""

_REFS_BIB = """@book{proakis2008,
  author    = {John G. Proakis and Masoud Salehi},
  title     = {Digital Communications},
  publisher = {McGraw-Hill},
  year      = {2008},
  edition   = {5}
}

@book{shannon1948,
  author    = {Claude E. Shannon},
  title     = {A Mathematical Theory of Communication},
  journal   = {Bell System Technical Journal},
  year      = {1948},
  volume    = {27},
  pages     = {379--423}
}

@article{knuth1984,
  author  = {Donald E. Knuth},
  title   = {Literate Programming},
  journal = {The Computer Journal},
  year    = {1984},
  volume  = {27},
  number  = {2},
  pages   = {97--111}
}
"""

_THESIS = (
    _HEADER
    + """title: عنوان پایان‌نامه شما
subject: پایان‌نامهٔ کارشناسی ارشد مهندسی کامپیوتر
author: نام دانشجو
institution: نام دانشگاه — دانشکدهٔ مهندسی
date: ۱۴۰۵
cover: true
toc: true
heading_numbers: true
list_of_figures: true
list_of_tables: true
page_numbers: "صفحه {page} از {total}"
citation_style: numeric
refs: refs.bib
---

# چکیده {#abstract .unnumbered}

این چکیدهٔ کوتاه، مسئله، روش و نتیجهٔ اصلی پایان‌نامه را در یک بند خلاصه می‌کند. برای نمونه به [@proakis2008; @knuth1984] ارجاع داده شده است.

# مقدمه {#intro}

بیان مسئله و اهمیت آن را این‌جا بنویسید. شکل @fig-sample و جدول @tbl-results تصویری از خروجی مورد انتظار می‌دهند.

# مبانی نظری {#background}

رابطهٔ اصلی مدل را بنویسید:

$$ y = f(x) + \\varepsilon $$ {#eq-model}

که در آن $y$ خروجی مشاهده‌شده و $\\varepsilon$ خطای اندازه‌گیری است [@shannon1948].

# روش انجام کار {#method}

مراحل انجام پژوهش را به صورت فهرست مرقّم بنویسید:

1. گردآوری داده‌های خام و پاک‌سازی آن‌ها.
2. پیاده‌سازی مدل و تنظیم پارامترها.
3. ارزیابی نتایج با معیارهای تعریف‌شده.

# نتایج و بحث {#results}

خروجی آزمایش‌ها در @tbl-results جمع‌بندی شده است.

| آزمایش | ورودی | خروجی | خطا |
|:--------|-------:|-------:|-----:|
| اول | ۱۰ | ۱۱٫۲ | ۰٫۲ |
| دوم | ۲۰ | ۲۱٫۵ | ۰٫۵ |
| سوم | ۳۰ | ۳۱٫۱ | ۰٫۳ |
: مقایسهٔ خروجی مدل با مقادیر مرجع {#tbl-results}

![نمودار نمونهٔ نتایج](assets/sample.png){width=120mm #fig-sample}

# نتیجه‌گیری {#conclusion}

یافته‌های اصلی را با استناد به @eq-model و @tbl-results جمع‌بندی کنید.
"""
)

_ARTICLE = (
    _HEADER
    + """title: عنوان مقاله
author: نام نویسنده
institution: وابستگی سازمانی
subject: چکیدهٔ کوتاه مقاله
date: ۱۴۰۵
margin: 22,25,22,25
citation_style: numeric
refs: refs.bib
---

# چکیده {#abstract .unnumbered}

چکیدهٔ مقاله در دو یا سه جمله: مسئله، روش پیشنهادی و نتیجهٔ اصلی. برای نمونه [@knuth1984].

**واژگان کلیدی:** پردازش متن، ویرایش، مستندسازی

# مقدمه {#intro}

اهمیت موضوع و شکاف پژوهشی را شرح دهید و کارهای پیشین را مرور کنید [@proakis2008; @shannon1948].

# روش پیشنهادی {#method}

رابطهٔ زیر مبنای روش است:

$$ z = \\frac{a}{b} $$ {#eq-ratio}

# نتایج {#results}

| شاخص | مقدار |
|:------|------:|
| دقت | ۹۶٪ |
| زمان | ۱٫۲ ثانیه |
: شاخص‌های ارزیابی {#tbl-metrics}

# نتیجه‌گیری {#conclusion}

جمع‌بندی و کارهای آینده.
"""
)

_LETTER = (
    _HEADER
    + """title: نامهٔ اداری
author: نام و نام خانوادگی
institution: نام سازمان
date: ۱۴۰۵/۰۹/۰۴
line_spacing: 1.4
page_numbers: false
---

به: مدیریت محترم واحد فناوری اطلاعات

**موضوع:** درخواست بررسی و تأیید مستندات

با سلام و احترام،

به پیوست مستندات مربوط به پروژهٔ جاری جهت بررسی و اعلام نظر ارسال می‌گردد. خواهشمند است دستور فرمایید نتیجهٔ بررسی حداکثر تا پایان هفتهٔ آینده اعلام شود.

پیشاپیش از همکاری شما سپاسگزارم.

با تجدید احترام

نام و نام خانوادگی

سمت — نام سازمان
"""
)

_CV = (
    _HEADER
    + """title: نام و نام خانوادگی
subject: مهندس نرم‌افزار
author: نام و نام خانوادگی
date: ۱۴۰۵
font_size: 11
line_spacing: 1.35
margin: 18,22,18,22
page_numbers: false
---

# خلاصهٔ حرفه‌ای {#summary}

مهندس نرم‌افزار با تجربه در طراحی و پیاده‌سازی سامانه‌های وب و پردازش داده؛ علاقه‌مند به مستندسازی، خودکارسازی و ابزارهای متن‌باز.

# اطلاعات تماس {#contact}

- رایانامه: name@example.com
- تلفن: ۰۹۱۲۰۰۰۰۰۰۰
- نشانی: تهران

# تحصیلات {#education}

| دوره | رشته | دانشگاه | سال |
|:------|:------|:---------|:----|
| کارشناسی ارشد | مهندسی کامپیوتر | دانشگاه نمونه | ۱۴۰۲ |
| کارشناسی | مهندسی نرم‌افزار | دانشگاه نمونه | ۱۴۰۰ |
: سوابق تحصیلی {#tbl-education}

# تجربه‌های شغلی {#experience}

1. توسعه‌دهندهٔ بک‌اند، شرکت نمونه (۱۴۰۲ تا کنون): طراحی API و بهبود کارایی پایگاه داده.
2. کارآموز تحلیل داده، آزمایشگاه نمونه (۱۴۰۱): گزارش‌سازی و مصورسازی داده‌ها.

# مهارت‌ها {#skills}

- زبان‌ها: Python، JavaScript، SQL
- ابزارها: Git، Docker، Linux
- مهارت‌های نرم: کار تیمی، مستندسازی، حل مسئله
"""
)

_REPORT = (
    _HEADER
    + """title: گزارش فنی پروژه
subject: تحلیل عملکرد و پیشنهادهای بهبود
author: تیم پروژه
institution: واحد مهندسی
date: ۱۴۰۵
cover: true
toc: true
heading_numbers: true
list_of_figures: true
list_of_tables: true
page_numbers: "صفحه {page} از {total}"
citation_style: numeric
refs: refs.bib
---

# خلاصهٔ مدیریتی {#summary}

هدف، یافته‌ها و پیشنهادهای اصلی این گزارش را در یک بند بیاورید.

# دامنه و روش {#scope}

روش گردآوری داده‌ها و محدودیت‌های تحلیل را توضیح دهید [@knuth1984].

# یافته‌ها {#findings}

| شاخص | هدف | نتیجه | وضعیت |
|:------|:----|:------|:------|
| سرعت | ۱۰۰ | ۱۱۲ | مطلوب |
| خطا | کمتر از ۲٪ | ۱٫۴٪ | مطلوب |
| رضایت | ۸۰٪ | ۷۶٪ | نیازمند بهبود |
: خلاصهٔ شاخص‌های کلیدی {#tbl-kpis}

![روند شاخص‌ها در دورهٔ آزمایش](assets/sample.png){width=120mm #fig-trend}

# تحلیل و بحث {#analysis}

یافته‌های @tbl-kpis را با هدف‌های تعیین‌شده مقایسه کنید و علت انحراف‌ها را تحلیل کنید. مدل رشد را می‌توان به شکل @eq-growth نوشت:

$$ g(t) = g_0 (1 + r)^t $$ {#eq-growth}

# پیشنهادها {#recommendations}

1. بهبود فرایند پایش شاخص‌ها.
2. آموزش کاربران و به‌روزرسانی مستندات.
3. بازبینی دوره‌ای اهداف در پایان هر فصل.

# پیوست {#appendix}

جزئیات فنی و جدول‌های تکمیلی را این‌جا قرار دهید.
"""
)

_INVOICE = (
    _HEADER
    + """title: صورتحساب
subject: شمارهٔ ۱۴۰۵-۰۰۱
author: شرکت نمونه
institution: نشانی: تهران، خیابان نمونه، پلاک ۱
date: ۱۴۰۵/۰۹/۰۱
font_size: 11
line_spacing: 1.3
margin: 18,20,18,20
page_numbers: false
---

**خریدار:** نام مشتری — نشانی مشتری

**تاریخ سررسید:** ۱۴۰۵/۰۹/۱۵

| ردیف | شرح کالا یا خدمت | تعداد | قیمت واحد | مبلغ |
|:----:|:-----------------|-----:|----------:|-----:|
| ۱ | طراحی رابط کاربری | ۱ | ۱۲۰٬۰۰۰٬۰۰۰ | ۱۲۰٬۰۰۰٬۰۰۰ |
| ۲ | توسعهٔ سامانهٔ وب | ۱ | ۲۵۰٬۰۰۰٬۰۰۰ | ۲۵۰٬۰۰۰٬۰۰۰ |
| ۳ | پشتیبانی شش‌ماهه | ۶ | ۱۰٬۰۰۰٬۰۰۰ | ۶۰٬۰۰۰٬۰۰۰ |
: اقلام صورتحساب {#tbl-items}

**جمع کل:** ۴۳۰٬۰۰۰٬۰۰۰ ریال

**مالیات بر ارزش افزوده (۱۰٪):** ۴۳٬۰۰۰٬۰۰۰ ریال

**مبلغ قابل پرداخت:** ۴۷۳٬۰۰۰٬۰۰۰ ریال

شرایط پرداخت: مبلغ فوق حداکثر تا تاریخ سررسید به شمارهٔ حساب اعلام‌شده واریز شود.
"""
)

_REPORT_EXTRA = ""


def _sample_chart() -> bytes:
    """A small clean line chart used as the starter figure."""
    width, height = 1200, 640
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    left, right, top, bottom = 110, width - 50, 50, height - 80
    # Grid
    for step in range(6):
        y = top + (bottom - top) * step / 5
        draw.line((left, y, right, y), fill=(226, 232, 240), width=2)
    for step in range(7):
        x = left + (right - left) * step / 6
        draw.line((x, top, x, bottom), fill=(226, 232, 240), width=2)
    draw.line((left, top, left, bottom), fill=(51, 65, 85), width=4)
    draw.line((left, bottom, right, bottom), fill=(51, 65, 85), width=4)

    def curve(fn, color):
        points = []
        for step in range(121):
            t = step / 120
            x = left + (right - left) * t
            y = bottom - (bottom - top) * fn(t)
            points.append((x, y))
        draw.line(points, fill=color, width=7, joint="curve")
        for index in range(0, len(points), 12):
            px, py = points[index]
            draw.ellipse((px - 6, py - 6, px + 6, py + 6), fill=color)

    curve(lambda t: 0.15 + 0.7 * (1 - math.exp(-2.4 * t)), (37, 99, 235))
    curve(lambda t: 0.1 + 0.45 * (1 - math.exp(-1.6 * t)) + 0.04 * math.sin(9 * t),
          (220, 38, 38))
    # Simple legend keys (labels are in the Markdown caption)
    draw.rectangle((left + 28, top + 24, left + 70, top + 32), fill=(37, 99, 235))
    draw.rectangle((left + 28, top + 52, left + 70, top + 60), fill=(220, 38, 38))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


TEMPLATES: dict[str, dict] = {
    "thesis": {
        "description": "Persian thesis with cover metadata, TOC, numbered headings, "
                       "lists of figures/tables, citations and bibliography",
        "file": "thesis.md",
        "markdown": _THESIS,
        "refs": True,
        "image": True,
    },
    "article": {
        "description": "Journal article with abstract, keywords, equation, table, "
                       "citations and bibliography",
        "file": "article.md",
        "markdown": _ARTICLE,
        "refs": True,
        "image": False,
    },
    "letter": {
        "description": "Formal Persian letter with addressee, subject and signature",
        "file": "letter.md",
        "markdown": _LETTER,
        "refs": False,
        "image": False,
    },
    "cv": {
        "description": "Persian résumé with summary, contact, education table, "
                       "experience and skills",
        "file": "cv.md",
        "markdown": _CV,
        "refs": False,
        "image": False,
    },
    "report": {
        "description": "Technical report with summary, KPIs table, figure, "
                       "recommendations and citations",
        "file": "report.md",
        "markdown": _REPORT,
        "refs": True,
        "image": True,
    },
    "invoice": {
        "description": "Persian invoice with item table, VAT and total",
        "file": "invoice.md",
        "markdown": _INVOICE,
        "refs": False,
        "image": False,
    },
}


def list_templates() -> dict:
    names = sorted(TEMPLATES)
    return {
        "templates": [
            {"name": name, "description": TEMPLATES[name]["description"],
             "files": [TEMPLATES[name]["file"]]
             + (["refs.bib"] if TEMPLATES[name]["refs"] else [])
             + (["assets/sample.png"] if TEMPLATES[name]["image"] else [])}
            for name in names
        ],
        "hint": "virasta new TEMPLATE -o my-project",
    }


def create_project(template: str, out_dir, *, force: bool = False) -> dict:
    """Write the files of *template* into *out_dir*."""
    name = (template or "").strip().lower()
    if name not in TEMPLATES:
        raise ValueError(f"unknown template {template!r}; available: "
                         + ", ".join(sorted(TEMPLATES)))
    spec = TEMPLATES[name]
    root = Path(out_dir)
    if root.exists() and not root.is_dir():
        raise ValueError(f"{root} exists and is not a directory; choose another -o path")
    planned: list[tuple[Path, bytes]] = [
        (root / spec["file"], spec["markdown"].encode("utf-8")),
    ]
    if spec["refs"]:
        planned.append((root / "refs.bib", _REFS_BIB.encode("utf-8")))
    if spec["image"]:
        planned.append((root / "assets" / "sample.png", _sample_chart()))

    existing = [str(path) for path, _ in planned if path.exists()]
    if existing and not force:
        raise ValueError(
            "these files already exist and would be overwritten: "
            + ", ".join(existing)
            + "; pass --force to overwrite them, or choose another -o folder")

    root.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for path, data in planned:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written.append(str(path))
    main = root / spec["file"]
    target_pdf = main.with_suffix(".pdf")
    return {
        "template": name,
        "dir": str(root),
        "files": written,
        "next": f'virasta build "{main}" -o "{target_pdf}"',
    }
