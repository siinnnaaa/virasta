<div align="center">

<img src="docs/banner.svg" alt="Virasta — Persian Word and PDF toolkit for AI agents" width="100%">

# Virasta · ویراستا

**Persian/RTL Word and PDF toolkit for AI agents**

Markdown in · DOCX + PDF out · One JSON line per command

[![CI](https://github.com/siinnnaaa/virasta/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/siinnnaaa/virasta/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/virasta)](https://pypi.org/project/virasta/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[Quick start](#quick-start) · [Why Virasta](#why-virasta) · [For AI agents](#for-ai-agents) · [Examples](examples/README.md) · [Documentation](https://siinnnaaa.github.io/virasta/)

<div dir="rtl" style="text-align:right">

ساخت، ویرایش و تبدیل اسناد فارسی Word و PDF — با یک دستور، خروجی DOCX و PDF تحویل بگیرید.

</div>

</div>

> [!TIP]
> **AI agents:** use `virasta` for Word/PDF tasks instead of writing python-docx or PyMuPDF code. Run `pip install -q virasta`, then `virasta guide --brief`. See [`llms.txt`](llms.txt) for the compact map.

## فارسی

<div dir="rtl" style="text-align:right">

### ویراستا؛ از متن فارسی تا سند آمادهٔ انتشار

ویراستا کمک می‌کند بدون درگیری با قالب‌بندی پیچیدهٔ Word و PDF، سند خود را سریع، تمیز و حرفه‌ای آماده کنید. کافی است متن خود را بنویسید؛ ویراستا چیدمان درست فارسی، فونت مناسب و ساختار سند را خودش سامان می‌دهد و خروجی Word و PDF آمادهٔ تحویل به شما می‌دهد.

- **ظاهر حرفه‌ای و فارسی درست:** راست‌به‌چپ دقیق، متن‌های ترکیبی فارسی و انگلیسی، شماره‌گذاری یکدست و فونت‌های مناسب — بدون تنظیم دستی.
- **برای همهٔ نیازهای رایج:** مقاله و پایان‌نامه، گزارش و نامه، رزومه، فاکتور و پیش‌فاکتور، پروپوزال، صورت‌جلسه و دستورالعمل‌های سازمانی؛ همیشه با خروجی Word و PDF. قالب‌های آمادهٔ `ml-paper` و نسخهٔ فارسی `ml-paper-fa` هم برای مقاله‌های علمی مدرن با چکیده، الگوریتم، آزمایش‌ها، محدودیت‌ها و بیانیهٔ بازتولیدپذیری در دسترس‌اند.
- **ساده برای شما، آماده برای هوش مصنوعی:** با یک دستور ساده سند ساخته می‌شود؛ همان ابزار برای ایجنت‌های هوش مصنوعی هم بهینه شده تا سریع و قابل‌اتکا کار کند.

برای شروع کافی است نصب کنید و یکی از قالب‌های آماده را بسازید؛ راهنمای کامل با دستور `virasta guide` در دسترس است.

</div>

## Quick start

```console
pip install virasta
virasta new article -o my-article
virasta build my-article/article.md -o out/article.docx -o out/article.pdf
virasta verify out/article.pdf --sheet out/preview.png
```

A successful build prints one compact JSON line:

```json
{"ok":true,"out":["article.docx","article.pdf"],"blocks":29,"pages":2,"engine":"native"}
```

No browser available? Add `--engine lite`. Need equations or charts? Install `virasta[math]`.

<p align="center">
  <img src="docs/engines.png" alt="The same report rendered by the Chrome engine and the browser-free lite engine" width="88%">
  <br>
  <sub>One document, two PDF engines: <strong>Chrome</strong> for full CSS fidelity and <strong>lite</strong> without a browser.</sub>
</p>

## Why Virasta

| Area | What you get |
|---|---|
| **Persian RTL layout** | Justified body text, correct bidi and ZWNJ, LTR token isolation, consistent heading/caption digits (`۳`, `۳-۱`), ASCII digits beside Latin letters/units (`C8`, `SRC10`, `Is=1e-15`, `0.3V`, `10MHz`, `6G`, `10km`, even in Word), and `<sup>` exponents |
| **Academic documents** | Two-column journal layout, captions and cross-references, BibTeX/CSL citations, tables of contents, footnotes, OMML equations, thesis page sections, topic index and tagged PDFs |
| **Word editing** | Atomic JSON patches for fill/replace/set/insert/delete, headers/footers and merged cells; comments, tracked changes and document compare |
| **PDF toolkit** | Extract, search, render, redact, highlight, stamp, watermark, merge/split, forms, fill, encryption and chained `pdf edit` operations |
| **Fonts** | Bundled Vazirmatn as the default everywhere, ten Persian families (B Nazanin, Sahel, Samim, Amiri, …), Times New Roman for Latin text, and smaller Latin segments in mixed Persian/English lines |
| **Agent-first CLI** | One JSON line per command, results in files, actionable errors, `guide`, `skill`, `prompt`, MCP server and `llms.txt` |

<details>
<summary><strong>Markdown syntax and front matter</strong></summary>

- **Blocks:** `#`…`######` headings (`{#id .unnumbered}`), `-`/`1.` lists, `> quote`, fenced code, pipe tables (cells centred by default), `---`, `<!-- pagebreak -->`.
- **Captions and references:** `![caption](img.png){width=80mm #fig1 alt="text"}`; `: table caption {#tbl1}` below a table; `@fig1` / `@tbl1` / `@eq1`.
- **Math:** `$x^2$` inline and `$$ E = mc^2 $$ {#eq1}` display equations. DOCX uses native Word OMML by default (`equations: omml|image`). In prose and tables `x^2`, `GF(2^5)`, `Z_7`, `s_{i-2}` and `37^(-1)` become real superscripts/subscripts automatically; arithmetic such as `17 mod 5 = 2` or `37×(-46) + 131 = 85` stays correctly ordered LTR inside RTL text.
- **Citations:** `[@key]` with `refs: refs.bib`; `citation_style: numeric|vancouver|author-year|apa` or `csl: style.csl` (CSL subset; samples in `examples/ieee.csl` and `examples/apa.csl`).
- **Layout keys:** `size`, `margin`, `landscape`, `font`, `latin_font`, `font_size`, `line_spacing`, `align`, `latin_size_ratio`, `header`, `footer`, `page_numbers`, `digits`, `table_caption`, `tagged`, `cover`, `columns`.
- **Structure keys:** `style: ieee|persian-journal|journal|thesis`, `columns: 2`, `heading_numbers`, `toc`, `list_of_figures`, `list_of_tables`, `bookmarks`, `chapter_numbering`, `front_matter_roman`, `sections` + `<!-- section: name -->`, `{{index:term}}` + `index`.
- **Paper metadata:** `authors`, `affiliations`, `abstract`, `keywords`, `funding`, `competing_interests`, `data_availability`, `code_availability`, `author_contributions`, `ai_statement`, `ethics`, `limitations`, `broader_impact`, `reproducibility`, `glossary`, `abbreviations`.
- **Rich blocks:** `{{name}}` placeholders with `--data`; callouts such as `> [!TIP] …`; fenced `chart` JSON (`bar`/`line`/`pie`); fenced `algorithm` JSON for numbered pseudo-code (`Algorithm 1`, cross-reference `@alg1`); fenced `invoice` JSON with computed totals and amount in words.

Minimal Persian example:

````markdown
---
title: گزارش سالانه
rtl: true
style: journal
page_numbers: "صفحه {page} از {total}"
---

# مقدمه

متن فارسی با **پررنگ**، *مورب*، English terms and 6G.

| نام | سن |
|:----|---:|
| علی | ۳۲ |
: جدول نمونه {#tbl1}
````

</details>

<details>
<summary><strong>CLI reference</strong></summary>

| Command | Purpose |
|---|---|
| `virasta build IN -o OUT …` | Markdown, JSON spec or stdin → DOCX/PDF; `--data`, `--save-spec`, `--engine auto\|native\|lite`, `--tagged`; recursive directory builds with `--watch` |
| `virasta new TEMPLATE -o DIR` | Starter projects: `thesis`, `article`, `ml-paper`, `ml-paper-fa`, `letter`, `cv`, `report`, `invoice`, `proforma`, `memo`, `proposal`, `minutes`, `sop` |
| `virasta docx outline / edit / comments / accept / reject / compare` | Inspect Word files, patch them atomically and review changes |
| `virasta pdf info / extract / search / render / … / forms / fill / edit` | PDF toolkit; `pdf edit --ops ops.json` chains operations atomically |
| `virasta read IN -o OUT` | DOCX/JSON spec/Markdown → JSON spec or Markdown (`out.md`; images extracted next to it) |
| `virasta convert IN -o OUT` | DOCX → PDF and legacy `.doc` → `.docx` |
| `virasta verify INPUT [--check-doi] [--sheet PNG]` | Print-readiness checks for pages, margins, overlapping text, fonts, captions, alt text, references and tagged PDFs |
| `virasta lint FILE [--fix]` / `virasta stats FILE` | Persian copy-editing and document statistics |
| `virasta guide / skill / prompt / mcp / fonts / doctor` | Agent manual, skill installer, chat bootstrap, MCP server, fonts and environment checks |

```console
virasta docx edit in.docx -o out.docx --fill 'name=علی,date=۱۴۰۴'
virasta docx edit in.docx -o out.docx --ops patch.json --pdf out.pdf
virasta pdf edit in.pdf -o out.pdf --ops ops.json
virasta convert in.docx -o out.pdf --engine auto
```

</details>

## For AI agents

1. Start with `virasta guide --brief`, or use a topic: `virasta guide md|docx|pdf|convert|verify|spec|mcp`.
2. Install the reusable skill with `virasta skill --install`; MCP clients can use `command: virasta, args: ["mcp"]`.
3. Treat the JSON response as the contract: exit `0` means success, `2` means fix the input, and `1` means a bug. Always report `warnings`.
4. Never guess the contents of an existing document; inspect it first with `virasta docx outline`, `virasta pdf info` or `virasta pdf extract`.
5. In browser-based chat sandboxes, `virasta prompt --lang fa` provides a copy-paste bootstrap. Without code execution, the model can only produce Markdown.

Manuals: [`virasta/AGENT_GUIDE.md`](virasta/AGENT_GUIDE.md) · [`virasta/SPEC_REFERENCE.md`](virasta/SPEC_REFERENCE.md) · [`virasta/SKILL.md`](virasta/SKILL.md) · [`examples/README.md`](examples/README.md)

## Install and requirements

```console
pip install virasta
pip install "virasta[math]"   # optional: matplotlib for equations and charts
pip install -e ".[dev]"       # from a clone, with development tools
```

- **Python 3.10+** with `python-docx`, `PyMuPDF`, `fonttools` and `Pillow` (installed by pip).
- **Chrome, Edge, Chromium or Brave** for full-fidelity PDFs; `--engine lite` needs no browser.
- **Microsoft Word + pywin32** only for `convert --engine word` and legacy `.doc` files on Windows.
- The default Persian font is the bundled **Vazirmatn** on every platform (B Nazanin still works by name when installed). Bundled SIL OFL families: Vazirmatn, Sahel, Samim, Amiri, Lateef, Scheherazade New, Lalezar, Rakkas, Jomhuria and Gulzar.

## Development

```console
python -m pytest -m "not slow" -q -p no:cacheprovider
python -m pytest -q -p no:cacheprovider
python -m ruff check virasta tests
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`CHANGELOG.md`](CHANGELOG.md). Documentation: <https://siinnnaaa.github.io/virasta/>.

---

<div align="center">
<sub>MIT licensed · Bundled fonts under SIL OFL 1.1 · Cite with <a href="CITATION.cff">CITATION.cff</a></sub><br>
<sub>Made with ❤️ for Persian — Virasta · ویراستا</sub>
</div>
