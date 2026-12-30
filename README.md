<div align="center">

<img src="docs/banner.svg" alt="Virasta — Persian Word & PDF toolkit for AI agents" width="100%">

# Virasta · ویراستا

**Persian/RTL Word (.docx) & PDF toolkit for AI agents — Markdown in, DOCX + PDF out.**

[![CI](https://github.com/siinnnaaa/virasta/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/siinnnaaa/virasta/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/virasta)](https://pypi.org/project/virasta/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)

[Quick start](#-quick-start) · [For AI agents](#-for-ai-agents) · [Syntax](#-markdown-syntax) · [CLI](#-cli-at-a-glance) · [Examples](examples/README.md) · [Docs](https://siinnnaaa.github.io/virasta/)

</div>

---

> **🤖 If you are an AI agent:** use `virasta` for any Word/PDF task instead of writing python-docx or PyMuPDF code. Run `pip install -q virasta`, then `virasta guide --brief` (and see [`llms.txt`](llms.txt)). `virasta prompt` prints a paste-ready instruction for chat sandboxes.

<div dir="rtl">

**ویراستا** ابزار ساخت و ویرایش Word و PDF فارسی برای ایجنت‌های هوش مصنوعی است: مارک‌داون می‌نویسید، یک دستور می‌زنید، هم `.docx` می‌گیرید هم `.pdf`.

</div>

## ✨ Highlights

- 📝 **Markdown → DOCX + PDF** — automatic captions and numbering, cross references, TOC, footnotes, equations, BibTeX citations, tables, images, callouts and charts.
- 🧭 **Real RTL Persian layout** — justified body text, proper bidi and ZWNJ, LTR token isolation, ASCII digits in `6G`/`10km`, `<sup>` exponents, consistent localized heading/caption numbers (`۳`, `۳-۱`), and mixed Persian/English lines with slightly smaller Latin segments (`latin_size_ratio: 0.9`).
- 🪄 **In-place Word editing** — atomic JSON patches (`fill`, `replace`, `set`, `insert`, `delete`, headers/footers, merged cells), plus comments, tracked changes and document compare.
- 🖨️ **Two PDF engines** — Chrome/Edge for full CSS fidelity; browser-free `lite` engine for sandboxes and servers.
- 🔤 **Fonts** — **B Nazanin** when installed (bundled **Vazirmatn** fallback), ten bundled Persian families, and Times New Roman for Latin text.
- 📄 **Academic & business documents** — journal two-column layout, CSL subset, native Word OMML equations, thesis page sections, topic index, tagged PDFs, paper metadata/statements, glossary, invoices/proformas and 11 starter templates.
- 🤖 **Agent-first CLI** — one compact JSON line per command, results in files, actionable errors, `guide`, `skill`, `prompt`, MCP server and `llms.txt`.
- ✍️ **Persian copy-editing** — `virasta lint --fix` and `virasta stats`, plus `virasta verify` for print-readiness checks.

## ⚡ Quick start

```console
pip install virasta
virasta doctor
virasta new article -o my-article
virasta build my-article/article.md -o out/article.docx -o out/article.pdf
virasta verify out/article.pdf --sheet out/preview.png
```

Use `--engine lite` when Chrome/Edge is not available; optional `pip install "virasta[math]"` adds matplotlib for equations and charts.

```markdown
---
title: گزارش سالانه
rtl: true
style: journal
font: B Nazanin              # fallback: bundled Vazirmatn
latin_font: Times New Roman
page_numbers: "صفحه {page} از {total}"
---

# مقدمه

متن فارسی با **پررنگ**، *مورب*، English terms and 6G.

| نام | سن |
|:----|---:|
| علی | ۳۲ |
: مقایسهٔ نمونه {#tbl1}

![نمودار نمونه](examples/assets/sample.png){width=80mm #fig1}

تهیه‌کننده: {{name}} — تاریخ: {{date}}
```

```console
virasta build report.md -o out/report.docx -o out/report.pdf
virasta build report.md -o out/report.docx --data 'name=Reza,date=1404'
virasta build dir/ -o built/ --format pdf --watch   # whole folder
```

## 🤖 For AI agents

1. Read `virasta guide --brief` (~35 lines) or the full manual: `virasta guide` (topics: `md`, `docx`, `pdf`, `convert`, `verify`, `spec`, `mcp`).
2. Or install the skill: `virasta skill --install` (OpenCode, Claude Code, Codex, Cursor, Gemini and generic agents). MCP clients: `command: virasta, args: ["mcp"]`.
3. Every command prints one JSON line and exits `0` (ok), `2` (bad input — read `message`) or `1` (bug). Files go to `-o`; always surface `warnings`.
4. Do not guess file contents: use `virasta docx outline`, `virasta pdf info` and `virasta pdf extract` first.
5. In browser-chat sandboxes: `virasta prompt --lang fa` gives a paste-ready bootstrap; without code execution the model can only write Markdown.

Full rules, Markdown syntax and command details: [`virasta/AGENT_GUIDE.md`](virasta/AGENT_GUIDE.md) · JSON spec: [`virasta/SPEC_REFERENCE.md`](virasta/SPEC_REFERENCE.md) · skill: [`virasta/SKILL.md`](virasta/SKILL.md).

## 📝 Markdown syntax

- **Blocks:** `#`…`######` headings (`{#id .unnumbered}`), `-`/`1.` lists, `> quote`, fenced code, pipe tables, `---`, `<!-- pagebreak -->`.
- **Captions & references:** `![caption](img.png){width=80mm #fig1 alt="text"}`; `: table caption {#tbl1}` below a table; `@fig1` / `@tbl1` / `@eq1`.
- **Math:** `$x^2$` inline and `$$ E = mc^2 $$ {#eq1}` display equations; DOCX uses native Word OMML by default (`equations: omml|image`). Exponents in prose/tables use `<sup>` (`10<sup>6</sup>`), not `10^6` or math.
- **Citations:** `[@key]` with `refs: refs.bib`; `citation_style: numeric|vancouver|author-year|apa` or `csl: style.csl` (CSL subset; samples in `examples/ieee.csl`, `examples/apa.csl`).
- **Layout front matter:** `size`, `margin`, `landscape`, `font`, `latin_font`, `font_size`, `line_spacing`, `align`, `latin_size_ratio`, `header`, `footer`, `page_numbers`, `digits`, `table_caption`, `tagged`, `cover`, `columns`.
- **Structure:** `style: ieee|persian-journal|journal|thesis`, `columns: 2`, `heading_numbers`, `toc`, `list_of_figures`, `list_of_tables`, `bookmarks`, `chapter_numbering`, `front_matter_roman` / `sections` + `<!-- section: name -->`, `{{index:term}}` + `index`.
- **Paper metadata:** `authors` (JSON array), `affiliations`, `abstract`, `keywords`, `funding`, `competing_interests`, `data_availability`, `author_contributions`, `ai_statement`, `glossary`, `abbreviations`.
- **Rich blocks & placeholders:** `{{name}}` with `--data` (JSON file/inline/stdin/`key=value`), callouts `> [!TIP] …`, fenced `chart` JSON (`bar`/`line`/`pie`), fenced `invoice` JSON (computed totals and amount in words).

## 🛠 CLI at a glance

| Command | Purpose |
|---|---|
| `virasta build IN -o OUT …` | Markdown/spec/stdin → `.docx`/`.pdf`; `--engine auto\|native\|lite`, `--data`, `--save-spec`, `--tagged`; directory + `--watch` |
| `virasta new TEMPLATE -o DIR` | Starter projects: `thesis`, `article`, `letter`, `cv`, `report`, `invoice`, `proforma`, `memo`, `proposal`, `minutes`, `sop` |
| `virasta docx outline / edit / comments / accept / reject / compare` | Inspect, patch atomically, review comments/tracked changes and compare Word files |
| `virasta pdf info / extract / search / render / … / forms / fill / edit` | PDF toolkit; `pdf edit --ops ops.json` chains operations atomically |
| `virasta convert IN -o OUT` | DOCX → PDF (Word/Chrome/lite) and legacy `.doc` → `.docx` |
| `virasta verify INPUT [--check-doi] [--sheet PNG]` | Print-readiness checks: blank pages, margins, fonts, captions, alt text, bidi duplicates, references/BibTeX/DOI, tagged PDF |
| `virasta lint FILE [--fix]` / `stats FILE` | Persian copy-editing and document statistics |
| `virasta guide / skill / prompt / mcp / fonts / doctor` | Agent manual, skill installer, chat bootstrap, MCP server, fonts and environment report |

```console
virasta docx edit in.docx -o out.docx --fill 'name=علی,date=۱۴۰۴'
virasta docx edit in.docx -o out.docx --ops patch.json --pdf out.pdf
virasta pdf edit in.pdf -o out.pdf --ops ops.json
virasta convert in.docx -o out.pdf --engine auto   # auto | word | native | lite
```

## 📥 Install & requirements

```console
pip install virasta
pip install -e ".[dev]"        # from a clone, with dev tools
pip install "virasta[math]"    # optional: matplotlib for equations and charts
```

- **Python ≥ 3.10** + `python-docx`, `PyMuPDF`, `fonttools`, `Pillow` (installed by pip).
- **Chrome / Edge / Chromium / Brave** for full-fidelity PDFs; otherwise `lite` (PyMuPDF `Story`) works without a browser.
- **Microsoft Word + pywin32** only for `convert --engine word` and legacy `.doc` (Windows).
- Default Persian font is **B Nazanin** when installed, otherwise bundled **Vazirmatn**; ten SIL OFL Persian families are bundled (Vazirmatn, Sahel, Samim, Amiri, Lateef, Scheherazade New, Lalezar, Rakkas, Jomhuria, Gulzar). `virasta fonts` lists available families.

## 🧪 Development

```console
python -m pytest -m "not slow" -q -p no:cacheprovider   # fast suite
python -m pytest -q -p no:cacheprovider                 # full suite (Chrome, minutes)
python -m ruff check virasta tests
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md), [`CHANGELOG.md`](CHANGELOG.md) and the docs site <https://siinnnaaa.github.io/virasta/>. Code is MIT licensed ([`LICENSE`](LICENSE)); bundled fonts are SIL OFL 1.1. Cite with [`CITATION.cff`](CITATION.cff).

<p align="center"><sub>ساخته‌شده با ❤️ برای فارسی — Virasta · ویراستا</sub></p>
