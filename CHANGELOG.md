# Changelog

All notable changes to Virasta are documented here.

## 1.0.0 — 2026-12-23

First official public release of **Virasta** (ویراستا), published as MIT at
<https://github.com/siinnnaaa/virasta>.  The project was called `wordpdf`
during development; the package, CLI and skill are all `virasta`.

### Core document engine

* **Markdown → DOCX + PDF** (`virasta build doc.md -o doc.docx -o doc.pdf`)
  with flat front matter, auto RTL detection, headings, inline formatting,
  nested lists, pipe tables with widths, quotes, code fences, rules, page
  breaks, images, `{{placeholder}}` templates with `--data` (including JSON
  array batches) and `--save-spec`.
* **Explicit OOXML Word writer** with right-to-left paragraphs, mixed
  Persian/English runs, native or literal list numbering, table geometry,
  headers/footers/page numbers and embedded fonts (`ODTTF`).
* **Two PDF engines:** Chrome/Edge print (`--engine native`, with a clean
  ToUnicode text layer and header/footer compositing) and a browser-free
  PyMuPDF `Story` engine (`--engine lite`; `auto` falls back to `lite` with a
  warning when no browser is found).
* **Bundled free fonts:** Vazirmatn (default), Sahel and Samim (regular +
  bold, SIL OFL 1.1 with licence texts); inline `@font-face` for Chrome,
  `ODTTF` embedding for Word, glyph fallback in `lite`, and installed system
  fonts such as B Nazanin also supported.
* **In-place DOCX editing:** `virasta docx outline` (numbered blocks) and
  `virasta docx edit` with atomic JSON patches (fill, replace, set, insert,
  append, delete, header, footer, meta, page) and optional PDF rendering.
* **PDF tools:** logical-order Persian search and extract, redact, highlight,
  render, multi-line stamp, watermark, page numbers, merge, split, pages,
  delete, reorder, rotate, crop, metadata, outline/TOC and encryption.
* **`virasta convert`** for DOCX → PDF (`auto|word|native|lite`) and legacy
  `.doc` via Word; `virasta read` to inspect a DOCX as a JSON spec.

### Academic writing layer

* **Automatic captions and numbering** for figures (`![text](img.png){#fig1}`
  → «شکل ۱: text» / «Figure 1: text»; `numbered=false` turns it off), tables
  (`: caption {#tbl1}` below the table, caption below the table by default;
  `table_caption: above` restores the classic layout) and
  equations; configurable templates (`figure_label`, `table_label`,
  `equation_label`).
* **LTR technical tokens in RTL documents** (`۱۰۰ m` → `100m`, `۱ Gbps` →
  `1Gbps`, `۴۶–۱۵۰۰` → `46–1500`, `۲۵۵.۲۵۵.۲۵۵.۲۵۲` → `255.255.255.252`,
  `/30`, `FCS (CRC-32)`): joined and isolated with Unicode LRE…PDF so Word,
  Chrome PDF and lite PDF never reverse quantities or addresses, while bare
  Persian numbers, placeholders and LTR documents stay intact.  Table header
  cells are centred regardless of column alignment hints.
* **Unified image layout** (`virasta/images.py`) for DOCX, Chrome PDF and lite
  PDF: constant aspect ratio (requested width × height is a contain box),
  native DPI/EXIF auto sizing without upscaling, automatic clamp to printable
  width/height, logical `start`/`end` alignment in RTL (also available as
  `{align=…}` in Markdown), and image+caption kept together on one page.
* **Cross references** (`@fig1`, `@tbl1`, `@eq1`), duplicate-label renaming
  and warnings for unknown labels.
* **Heading numbering**, table of contents, list of figures, list of tables,
  PDF outline bookmarks (`bookmarks: true`, `toc: true`,
  `list_of_figures`, `list_of_tables`), with page numbers resolved for Chrome
  PDF (two print passes), the lite engine and DOCX (`PAGEREF` fields +
  `w:updateFields`; `word_toc: true` emits a native Word `TOC` field).
* **Equations:** `$$ … $$` display equations with `(1)` numbers and `$…$`
  inline math, typeset with matplotlib mathtext (optional extra
  `pip install "virasta[math]"`; otherwise written as text with a warning).
* **Citations and bibliography:** `refs: refs.bib` (built-in BibTeX parser)
  or a JSON `references` object, `[@key]` / `[@a; @b]` / `[@key, p. 12]`,
  styles `numeric`, `vancouver`, `author-year` and `apa`, with a generated
  bibliography and warnings for missing keys.
* **Style presets** (`style: ieee`, `persian-journal`, `thesis`) and
  **cover pages** (`cover: true` with `date`, `institution`).
* **Footnotes:** `[^key]` and `[^key]: text`, numbered in order of appearance
  with a generated footnotes section.
* **Other RTL languages:** Arabic, Kurdish and Urdu examples in the test
  suite.

### Persian copy-editing

* `virasta lint FILE` with 12 conservative rules (Arabic letters/digits,
  mixed digits, missing ZWNJ, punctuation and quotation spacing, repeated
  words, ellipsis, trailing whitespace; code fences, inline code, URLs,
  HTML tags and front matter protected); `--fix -o OUT` / `--in-place`,
  `--select`, `--ignore`, `--strict`.
* `virasta stats FILE` for word, heading, figure, table, equation, citation
  and cross-reference counts.

### AI-first interface and packaging

* One compact JSON line per command (exit `0` ok, `2` bad input with an
  actionable `message`, `1` bug); results go to files (`-o`); `warnings`
  always reported.  No verbose output or interactive prompts.
* `virasta guide` / `guide --brief` / `guide <topic>`, `virasta skill`
  (standard `SKILL.md` + generated `references/*.md`, `--format
  opencode,claude,agents,codex,cursor,gemini`), `virasta prompt`
  (`--lang fa`, `--task lab-report|article|letter|cv`), `llms.txt`,
  `virasta mcp` (MCP stdio server with 9 tools) and `virasta doctor` /
  `fonts`.
* MIT `LICENSE` (Copyright © 2026 the Virasta authors), `pyproject.toml`
  metadata, `py.typed`, `CITATION.cff`, community files (`CONTRIBUTING.md`,
  `SECURITY.md`, `CODE_OF_CONDUCT.md`, issue/PR templates), Dependabot,
  pre-commit config, ruff linting and CI on Windows/Ubuntu (Python
  3.10–3.14) with a full Chrome suite on Ubuntu.
* Examples: `examples/fa_report.md`, `fa_report.json`, `en_letter.json`,
  `lab_report.md` + `refs.bib`, `article_ieee.md`.
* Documentation site (`mkdocs.yml`, `docs/index.md`, `docs/quickstart.md`,
  `docs/gallery.md` with rendered output images, `docs/LAUNCH.md` draft
  bilingual announcement) and `.github/workflows/docs.yml` to deploy to
  GitHub Pages; `tests/test_docs.py` checks nav targets, gallery images and
  README relative links.
