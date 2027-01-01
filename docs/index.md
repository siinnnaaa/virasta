# Virasta · ویراستا

**Persian/RTL Word (.docx) and PDF toolkit for AI agents — Markdown in,
DOCX + PDF out.**  MIT licensed, free, portable across Windows / Linux / macOS.

<div dir="rtl">

**ویراستا** (از ریشهٔ *ویراستن*) ابزاری برای ساخت، ویراستاری و تبدیل فایل‌های
Word و PDF فارسی است که از همان ابتدا برای ایجنت‌های هوش مصنوعی طراحی شده:
هر دستور یک خط JSON فشرده می‌دهد، نتیجه در فایل نوشته می‌شود، و خطاها دقیقاً
می‌گویند چه چیزی را تغییر دهید.

</div>

![Virasta banner](banner.svg)

## Start here

- [Quickstart](quickstart.md) — install and build your first DOCX/PDF
- [Gallery](gallery.md) — rendered lab report and the two PDF engines
- [Launch post (draft)](LAUNCH.md) — ready-to-edit announcement text
- [Full README on GitHub](https://github.com/siinnnaaa/virasta/blob/main/README.md)
- [Agent manual (`virasta guide`)](https://github.com/siinnnaaa/virasta/blob/main/virasta/AGENT_GUIDE.md)
  · [JSON spec reference](https://github.com/siinnnaaa/virasta/blob/main/virasta/SPEC_REFERENCE.md)
  · [LLM map (`llms.txt`)](https://github.com/siinnnaaa/virasta/blob/main/llms.txt)
- [Examples](https://github.com/siinnnaaa/virasta/tree/main/examples)

## Highlights

| Area | Commands / features |
|---|---|
| Build | `virasta build report.md -o report.docx -o report.pdf`; directories: `virasta build docs/ -o out/ [--watch]`; 13 templates: `virasta new --list`, `virasta new ml-paper -o my-paper`, `virasta new ml-paper-fa -o paper-fa`, `virasta new thesis -o my-thesis`, `virasta new proforma -o my-proforma` |
| Layout | body paragraphs justified by default (`align: auto`) in RTL and LTR; headings, titles, lists and code start-aligned; table cells (header and body) centred by default; per-block `align` override; cover abstract/keywords justified; numeric exponents use `<sup>` (`10<sup>6</sup>`, not `10^6` or math) and every number beside Latin letters or units (`C8`, `SRC7`, `SRC10`, `Is=1e-15`, `0.3V`, `10MHz`, `100pF`, `6G`, `5G`, `10km`) keeps ASCII digits in Persian text/tables and Word output; `x^2`, `GF(2^5)`, `Z_7` and `37^(-1)` auto-convert to real superscripts/subscripts; arithmetic (`17 mod 5 = 2`, `37×(-46) + 131 = 85`) is isolated LTR inside RTL prose; generated heading/caption numbers keep one digit style at every level (`۳`, `۳-۱` in RTL); in mixed RTL text Latin segments use `latin_size_ratio` of the Persian size (default 0.9; 16 pt → 14.5 pt; `1` disables) |
| Academic writing | numbered captions, `@fig1` cross references, TOC, footnotes, `$$…$$` equations, BibTeX `[@key]`, `style: ieee\|persian-journal\|journal\|thesis`; two-column journal layout (`columns: 2`) in Chrome and DOCX, native Word OMML equations (`equations: omml|image`), structured authors/ORCID/abstract/statements (including limitations, broader impact, reproducibility and code availability), numbered algorithm blocks (`algorithm` JSON), modern `ml-paper` and Persian `ml-paper-fa` templates, chapter numbering (`۲-۱`), glossary and abbreviations, callout boxes, data charts |
| Business & industrial | computed `invoice`/`proforma` blocks (discount, tax, shipping, amount in words), templates for memo, proposal, meeting minutes and SOP |
| PDF automation | `virasta pdf edit in.pdf -o out.pdf --ops ops.json` chains redact, highlight, stamp, watermark, numbers, rotate, crop, metadata, forms and encryption atomically |
| References & verify | CSL subset styles (`csl: style.csl`, samples `examples/ieee.csl`, `apa.csl`); BibTeX checks in `virasta verify` (missing fields, malformed DOIs, duplicate keys, uncited entries); optional online DOI resolution with `--check-doi` |
| Theses | `front_matter_roman: true` or `sections:` with `<!-- section: name -->` markers for Roman/arabic page numbering and restart, and `{{index:term}}` markers for an automatic topic index |
| Accessibility | tagged PDFs by default (`tagged: true`): Chrome emits headings, tables, figures with `Alt` and `Lang`; lite adds basic page-level tags; `verify` warns `pdf_not_tagged` |
| Verification | `virasta verify report.md` — blank pages, margins, overlapping text, fonts, images, captions, alt text, references, missing text (also for lite); `--sheet` contact sheet |
| Copy-editing | `virasta lint report.md --fix -o clean.md` (ZWNJ, Arabic letters, digits, `3x5`→`3×5`, …), `virasta stats report.md` |
| In-place Word editing | `virasta docx outline` → `virasta docx edit` (atomic JSON patch); review: `docx comments`, `docx accept`/`reject`, `docx compare`; back to Markdown: `virasta read in.docx -o out.md` (images extracted to `<out>_assets/`) |
| PDF tools | `info`, `extract`, `search`, `render`, `redact`, `highlight`, `stamp`, `watermark`, `merge`, `split`, `toc`, `encrypt`, `forms`, `fill --flatten` |
| Agents | `guide --brief`, standard `skill`, `prompt`, `mcp`, `llms.txt` |
| Fonts | Bundled Vazirmatn default for Persian on every platform, ten bundled Persian families (Vazirmatn, Sahel, Samim, Amiri, Lateef, Scheherazade New, Lalezar, Rakkas, Jomhuria, Gulzar; SIL OFL 1.1; B Nazanin by name when installed), Times New Roman Latin default, embedded in DOCX/PDF |
