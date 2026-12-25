# Launch post (draft)

> Copy, edit and publish when version 1.0.0 is officially introduced.
> Remove the PyPI line until the package is published on PyPI.

## فارسی

**ویراستا (Virasta) — جعبه‌ابزار ویراستاری و ساخت فایل‌های Word و PDF فارسی برای ایجنت‌های هوش مصنوعی** 🎉

از امروز نسخهٔ ۱.۰.۰ ویراستا به‌صورت متن‌باز و با مجوز MIT منتشر شد:
https://github.com/siinnnaaa/virasta

اگر تا حالا مجبور بودید هر بار برای یک گزارش‌کار یا نامهٔ فارسی دوباره کد
`python-docx` بنویسید، ویراستا دقیقاً برای شما ساخته شده:

- 📝 مارک‌داون بنویس، Word + PDF بگیر — با راست‌به‌چپ درست، نیم‌فاصله، اعداد فارسی و ده خانوادهٔ فونت جاسازی‌شده (وزیرمتن، ساحل، صمیم، امیری، لطیف، شهرزاد نو، لاله‌زار، رقاص، جمهوری، گلزار) و Times New Roman برای متن انگلیسی
- 🧭 امکانات گزارش‌کار و مقاله: شماره‌گذاری خودکار شکل و جدول، کپشن زیر عکس، ارجاع `@fig1`، فهرست مطالب، پانویس، فرمول ریاضی و مراجع BibTeX
- ✍️ `virasta lint` برای ویراستاری فارسی (نیم‌فاصله، حروف عربی، فاصلهٔ علائم و کلمات تکراری) و `virasta verify` برای بررسی آماده‌بودن چاپ (صفحهٔ خالی، حاشیه، فونت، تصویر، کپشن و متن جاافتاده)
- 🧩 قالب‌های آمادهٔ `virasta new` (پایان‌نامه، مقاله، نامه، رزومه، گزارش، فاکتور)، ساخت پوشه‌ای با `--watch`، ویرایش و مقایسهٔ Word (کامنت، تغییرات ردگیری‌شده، مقایسهٔ معنایی) و فرم‌های PDF
- 🤖 طراحی ایجنت‌محور: هر دستور یک خط JSON، `virasta guide`، Skill استاندارد، پرامپت آمادهٔ چت و سرور MCP
- 🖨️ دو موتور PDF: کروم برای نهایت دقت و `lite` برای محیط‌های بدون مرورگر

نصب و شروع:

```console
pip install "git+https://github.com/siinnnaaa/virasta"
virasta guide --brief
virasta build examples/lab_report.md -o lab.docx -o lab.pdf
```

نمونهٔ کامل گزارش‌کار در `examples/lab_report.md` و تصاویر خروجی در گالری مستندات است.
ستاره، بازخورد و Pull Requestها خیلی ارزشمندند ⭐

## English

**Virasta (ویراستا) — a Persian/RTL Word & PDF toolkit built for AI agents** 🎉

Version 1.0.0 is now public under the MIT licence:
https://github.com/siinnnaaa/virasta

Markdown in, DOCX + PDF out — with real RTL/bidi, ten bundled SIL OFL Persian
fonts (Vazirmatn, Sahel, Samim, Amiri, Lateef, Scheherazade New, Lalezar,
Rakkas, Jomhuria, Gulzar) and Times New Roman as the Latin default, in-place
Word editing with comments, tracked-change accept/reject and semantic compare,
PDF tools including interactive forms, a browser-free `lite` PDF engine, and an
academic writing layer: automatic captions and numbering, cross references,
TOC, footnotes, LaTeX equations, BibTeX citations and journal style presets.
Also `virasta lint` for Persian copy-editing, `virasta verify` for
print-readiness checks, `virasta new` starter templates, recursive `build
DIR --watch`, a compact JSON-line CLI, `virasta guide`, standard skills, chat
prompts and an MCP server.

```console
pip install "git+https://github.com/siinnnaaa/virasta"
virasta build examples/lab_report.md -o lab.docx -o lab.pdf
```

Stars, issues and PRs are welcome ⭐
