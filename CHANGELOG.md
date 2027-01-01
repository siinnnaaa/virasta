# Changelog

All notable changes to Virasta are documented here.

## 1.2.4 — 2027-01-01

* **ASCII digits beside English letters/units in Word too:** every number
  attached to Latin letters or technical units (`C8`, `C7`, `C10`, `SRC10`,
  `Is=1e-15`, `0.3V`, `10MHz`, `100pF`, `220Ω`, `6G`, `10km`, `1Tbps`) now
  stays in ASCII digits in DOCX/Word, tables and body text.  Word's contextual
  numeral mode was turning ASCII digits into Persian glyphs whenever the font
  had Persian digit glyphs; DOCX now embeds a metric-identical font alias
  without those glyphs for digit-bearing runs, so appearance and line breaks
  are preserved while pure Persian numbers keep Vazirmatn.
* **Normalization and lint standard:** `normalize_persian` converts mixed
  Latin/unit tokens (`C۸`→`C8`, `SRC۱۰`→`SRC10`, `Is=۱e−۱۵`→`Is=1e−15`,
  `۰٫۳V`→`0.3V`, `۲۲۰Ω`→`220Ω`) even when `digits` is `null`, and leaves
  standalone Persian numbers untouched.  New lint rule `latin_attached_digits`
  reports/fixes these tokens (even inside inline code).
* **Docs:** standard rule clarified in the guide, brief, spec reference,
  README, docs index, skill and `llms.txt`; tests added for normalization,
  lint and DOCX digit-safe aliases/roundtrip.

## 1.2.3 — 2027-01-01

* **Correct DOCX/Word mixed-text fix (replaces the 1.2.2 approach):**
  DOCX text is stored as plain logical text with **LRM (U+200E) marks**
  around technical tokens instead of LRE/PDF embeddings, and runs in RTL text
  carry `w:rtl` again.  In Word, paragraph-level `w:bidi` + run `w:rtl` +
  LRM keeps mixed Persian/English sentences, inline-code/bold/italic runs,
  numbers, signs (`−313mV`), units (`20MHz`, `220pF`), ranges (`۴۶–۱۵۰۰`),
  IDs (`R12=1nF`), parentheses and sentence punctuation in the right order.
  (1.2.2 removed run-level `w:rtl`, which made Word lay whole paragraphs out
  left-to-right; with LRE/PDF embeddings Word also reordered formatted runs.)
* **Isolation fixes:** parentheticals that contain Persian words, such as
  «(قطع حدود 362kHz)», are no longer wrapped as one LTR block — only the
  technical token inside is marked; signed quantities (`−313mV`), formulas
  like `THD≈0.6٪` and `RL||CL` are isolated as single tokens.  HTML/Chrome
  and lite keep using LRE/PDF isolation (which renders them correctly there).

## 1.2.2 — 2027-01-01

* **DOCX / Word bidi fix for mixed Persian–English lines with inline code:**
  runs inside RTL (`w:bidi`) paragraphs no longer carry run-level `w:rtl`.
  Word reordered runs around inline-code/formatting boundaries when both were
  present, scrambling mixed sentences and moving `.`/`:` to the wrong side;
  paragraph-level bidi plus the existing LRE/PDF token isolation now keeps
  Word output in order (verified with Word-converted PDFs of the ADS lab
  report).  Runs in LTR paragraphs keep `w:rtl` for embedded Persian text, and
  `read_docx` infers the complex-script font from the text when `w:rtl` is
  absent so roundtrips still preserve fonts.

## 1.2.1 — 2027-01-01

* **Test fix:** the cryptography sample test allows the documented
  `equation_fallback` warning when the optional matplotlib extra is not
  installed (CI), matching the other template/sample tests.

## 1.2.0 — 2027-01-01

* **Vazirmatn is the default font everywhere:** the bundled Vazirmatn is now
  the default Persian family on Windows, Linux, macOS and CI (no dependency on
  whether B Nazanin is installed); B Nazanin stays selectable by name.
* **Automatic math scripts:** caret/underscore notation in prose and table
  cells now renders as real superscripts/subscripts — `x^2` → x²,
  `GF(2^5)` → GF(2⁵), `Z_7` → Z₇, `s_{i-2}` → sᵢ₋₂, `37^(-1)` → 37⁻¹,
  `Z_7^*` → Z₇⁎ — in DOCX, Chrome PDF and lite PDF (code, links, LaTeX and
  URLs are untouched).  The base and script stay in one logical run so a
  whole formula is isolated as one LTR span.
* **Arithmetic stays left-to-right in RTL prose:** `17 mod 5 = 2`,
  `37×(-46) + 131 = 85`, `37⁻¹ ≡ 46 (mod 131)`, `x^2 + y_1 = 5` and adjacent
  parenthesised products are wrapped as one LTR span, so operands no longer
  flip order; `mod`/`div` are no longer glued to numbers as units.
* **Lint rule `missing_multiplication`:** `3x5` is reported and fixed to
  `3×5` (algebra like `2x+3` and `user_id` stay untouched).
* **New example:** `examples/crypto_practice_fa.md` (Persian cryptography
  practice sheet) builds with Chrome and lite and verifies with 0 issues
  (only the documented `equation_fallback` warning without matplotlib).
* **Verify:** `overlapping_text` ignores superscript/subscript pairs and
  invisible bidi-control spans (no false positives on math formulas).

## 1.1.3 — 2026-12-31

* **lite PDF algorithm page-boundary fix:** algorithm lines are emitted as
  sibling paragraphs instead of divs nested in a bordered wrapper box.  When
  the wrapper ended exactly at the bottom of a page (for example with an
  equation text fallback above it when matplotlib is not installed), MuPDF
  Story dropped all following sections; the renderer now keeps the rest of the
  document.

## 1.1.2 — 2026-12-31

* **`verify` lite false positives fixed:** invisible document metadata (author,
  subject, description, ...) is no longer counted as page text in
  `text_missing_in_pdf`, and lite caption matching accepts visual-order
  (reversed) caption lines returned for bundled Vazirmatn.  This eliminates
  spurious `text_missing_in_pdf` / `caption_missing` warnings on machines
  without B Nazanin (CI, Linux) and on the `ml-paper-fa` template.

## 1.1.1 — 2026-12-31

* **PyMuPDF compatibility pin:** require `PyMuPDF>=1.24.0,<2`.  PyMuPDF 2.x
  changed its text-layer extraction and pulls extra runtime dependencies, which
  broke lite-engine caption/coverage checks; 1.28.x remains the supported line.
* **Test fix:** the display-equation aspect-ratio test skips when the optional
  `matplotlib` (`virasta[math]`) is not installed instead of failing CI.

## 1.1.0 — 2026-12-31

* **Markdown export (DOCX/spec -> Markdown):** `virasta read in.docx -o out.md`
  (or `virasta read spec.json -o out.md`, `--format md`) converts a Word file,
  a JSON spec or a Markdown file back to the compact Markdown source: front
  matter, headings, inline formatting, lists, tables, captions/labels, images
  (embedded DOCX images are extracted next to the `.md` into
  `<name>_assets/`), callouts, equations, and fenced `chart` / `algorithm` /
  `invoice` blocks.  Generated caption paragraphs read from DOCX are folded
  back into their image/table; formatting Markdown cannot express (per-run
  colour or font, merged cells, rich headers) is reported in `warnings`.  New
  MCP tool `read_docx`.
* **Layout checks in `verify`:** new `overlapping_text` warning for lines drawn
  on top of each other (Chrome/native PDFs; baseline-aware so shaped RTL
  sub-spans are not false positives).  `text_missing_in_pdf` coverage now also
  runs for the lite engine using glyph-tolerant word matching, so silently
  dropped content is caught there too.
* **Algorithm blocks:** fenced `algorithm` JSON (`caption`/`title`, `lines` or
  `text`, `label`, `numbered`) renders as a numbered `Algorithm N` box with the
  caption above and monospace pseudo-code below in Chrome, lite and DOCX;
  cross-references (`@alg1` / `@label`) are resolved and `verify` checks the
  caption in PDFs.
* **Modern ML paper structure:** new English LTR `ml-paper` template and Persian
  RTL `ml-paper-fa` twin (abstract, contributions, related work, method,
  algorithm, experiments, ablations, discussion/limitations, conclusion) and
  new paper statement keys `limitations`, `broader_impact`, `reproducibility`
  and `code_availability` (localized labels, front matter and JSON spec
  support).  Based on a structural analysis of 100 landmark AI papers.
  `algorithm` blocks render safely in lite PDFs even when they span pages.
* **Table cells centred by default:** numbers and letters in all table body and
  header cells are centred in DOCX, Chrome and lite unless explicit per-column
  alignment hints override; Persian sample documents updated.
* **Consistent localized numbering:** generated heading and chapter-caption
  numbers keep Persian digits at every level in RTL documents (`۳`, `۳-۱`,
  `جدول ۳-۱`) instead of being converted to ASCII by LTR-token isolation;
  LTR documents keep ASCII numbers.
* **Mixed Persian/English typography:** in RTL mixed-script lines, Latin
  segments now render at `latin_size_ratio` of the Persian size (default
  `0.9`: 16 pt Persian → 14.5 pt Latin; `1` disables), in DOCX via separate
  `w:sz`/`w:szCs`, and in Chrome/lite HTML spans; pure English blocks and LTR
  documents stay uniform.  Cover metadata abstracts now parse `<sup>`/`<sub>`.
* **Numeric exponents and Latin-number tokens:** Markdown table cells accept
  `<sup>`/`<sub>` (`10<sup>6</sup>`, `H<sub>2</sub>O`) and render them as real
  superscripts/subscripts in DOCX, Chrome PDF and lite PDF instead of plain
  `10^6` text or formula images; numbers attached to Latin letters or units
  (`6G`, `5G-Advanced`, `10km`, `1Tbps`) always keep ASCII digits in Persian
  text and tables.

## 1.0.0 — 2026-12-23

First official public release of **Virasta** (ویراستا), published as MIT at
<https://github.com/siinnnaaa/virasta>.  The project was called `wordpdf`
during development; the package, CLI and skill are all `virasta`.

### Core document engine

* **Justified body text by default:** all three writers (DOCX, Chrome PDF and
  lite PDF) resolve `align: auto` on body paragraphs to `justify` in both RTL
  and LTR documents (last line on the start edge); headings, titles, list
  items, code blocks and table body cells stay start-aligned, table header
  cells are centred, and cover-page abstracts/keywords are justified.  Set
  `align` on a block or `defaults.align` to override; `read-docx` keeps
  untagged LTR paragraphs explicitly left-aligned so roundtrips preserve their
  alignment.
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
* **Persian fonts:** **B Nazanin** is the default Persian family when it is
  installed (the common Persian document font on Windows); otherwise the
  bundled Vazirmatn is used automatically.  Ten SIL OFL 1.1 Persian families
  are bundled with licence texts — Vazirmatn (fallback, 4 weights), Sahel,
  Samim, Amiri, Lateef, Scheherazade New (book/Naskh, regular + bold) and
  Lalezar, Rakkas, Jomhuria, Gulzar (display, regular); inline `@font-face`
  for Chrome (only the families a document uses, keeping HTML small), `ODTTF`
  embedding for Word, glyph fallback in `lite`, and other installed system
  fonts (B Yekan, IRANSans, B Zar, …) also supported.  **Latin text defaults
  to Times New Roman** (`latin_font`), for numbers, English words, equations
  and Word's Latin font slot.
* **In-place DOCX editing:** `virasta docx outline` (numbered blocks) and
  `virasta docx edit` with atomic JSON patches (fill, replace, set, insert,
  append, delete, header, footer, meta, page, comment) and optional PDF
  rendering; `insert`/`append` accept `font`, `latin_font`, `size_pt` and
  `lists`.
* **Word review workflows:** `virasta docx comments` (list comments with
  anchors), `virasta docx accept` / `reject` (resolve insertions, deletions,
  moves, paragraph-mark and property changes across body, headers, footers,
  footnotes and endnotes; optional PDF) and `virasta docx compare BEFORE
  AFTER` (semantic diff: added, removed, changed/moved blocks, retitled
  headings, changed table cells).
* **PDF tools:** logical-order Persian search and extract, redact, highlight,
  render, multi-line stamp, watermark, page numbers, merge, split, pages,
  delete, reorder, rotate, crop, metadata, outline/TOC, encryption and
  interactive forms (`pdf forms`, `pdf fill [--flatten]` for text, checkbox,
  radio and choice fields; button/signature fields rejected; `-o` may equal
  the input).
* **CSL subset:** front matter `csl: style.csl` (relative to the source) or
  spec `"csl"` (file path or inline XML) overrides `citation_style` with a
  declarative CSL 1.0 subset: `citation`/`bibliography` layouts, `group`,
  `text`/`number` variables, `names`/`name` (form, initials, sort order,
  et-al, and/delimiter), `date` year parts and `sort`/`key`.  Macros,
  `choose`/`if`, locale terms and month/day dates fail with the element path
  (exit 2).  Samples: `examples/ieee.csl`, `examples/apa.csl`.
* **DOCX editing polish:** `header`, `footer` and `page` ops apply to every
  section of a multi-section document; merged table cells (`gridSpan` /
  `vMerge`) are read into logical grid rows with `merges` metadata, written
  back by the DOCX writer, rendered with colspan/rowspan in HTML/lite, and
  `set cell: [row, col]` addresses the logical grid (covered cells update the
  owning cell); documents containing text boxes or content controls are
  refused with an actionable error instead of being edited unsafely
  (`docx outline` still reads them).
* **Tagged / accessible PDFs:** new `virasta/tagging.py` detects tags and
  adds basic page-level structure to lite PDFs (`Document` + one `P` per page,
  `StructParents`, ParentTree, `MarkInfo /Marked true`, `Lang`,
  `DisplayDocTitle`), enabled by default (`tagged: true`, `tagged: false` to
  disable lite tags, `build --tagged` to force).  Chrome/Chromium already
  emits a semantic structure tree (headings, paragraphs, tables with `TH`/`TD`
  and header scope, figures with `Alt`/`Caption`, links, `Lang`); `lang:` in
  front matter sets the HTML/catalog language; build reports include
  `tagged`; `verify` adds `pdf_not_tagged` warning when MarkInfo/Marked or
  StructTreeRoot is missing.  (Not a certified PDF/UA-1 claim.)
* **Native Word equations (OMML):** new `virasta/omml.py` converts a
  documented LaTeX subset (`\frac`, `\sqrt`, scripts, `\left...\right`,
  `pmatrix`, Greek, common symbols/functions, `\text`, spacing) to Office Math
  Markup; DOCX writes editable `m:oMath` for display and inline equations by
  default (`equations: omml`), falls back to the rendered image with a
  warning outside the subset, and `equations: image` forces pictures.  Chrome
  and lite keep using rendered equation images.
* **Thesis page sections:** `sections: [{name, numbering, restart}]` with
  `<!-- section: NAME -->` markers (Markdown) or `{type: section, name}`
  blocks, and the `front_matter_roman: true` shortcut that splits at the
  first non-unnumbered level-1 heading; `numbering` is `arabic`, `roman` or
  `upper-roman`, `restart` is a page number / true / continue.  DOCX writes
  `w:pgNumType` + `SECTIONPAGES`, Chrome and lite draw the matching section
  labels and totals, every section starts on a new page, and `{total}` is the
  page count of the current section.  Heading attributes may include
  `{#id .unnumbered}`.
* **Topic index:** `{{index:term}}` markers (or run field `index`) print the
  term and collect it; an unnumbered «نمایه»/Index heading and table are
  generated at the end with sorted terms and page numbers (DOCX uses PAGEREF
  fields and bookmarks; Chrome/lite fill pages from rendered anchors).
* **Two-column journal layout:** `columns: 2` (1–4) with `column_gap_mm` in
  front matter/spec, or the `style: journal` preset (A4, 2 columns, 6 mm gap,
  10 pt); Chrome prints CSS multi-columns, DOCX writes real `w:cols` sections
  with continuous breaks around span-all blocks (title, cover, code blocks,
  tables with 4+ columns and wide figures/equations); the `lite` engine keeps
  one column and reports a warning.
* **Reference checks in `virasta verify`:** warnings for `invalid_doi`
  (DOI must be `10.NNNN/suffix`, optional `doi:`/`https://doi.org/` prefix),
  `bibtex_missing_field` (required fields per entry type, e.g. `journal` for
  `@article`), `duplicate_citation_key` (same key twice in the `.bib`), and
  `uncited_reference` (bibliography entry never cited with `[@key]`); opt-in
  `--check-doi` resolves each DOI online with a `HEAD doi.org` request and
  reports `doi_unresolved` (off by default for offline determinism).
* **Chained PDF edits:** `virasta pdf edit IN -o OUT --ops ops.json` applies a
  JSON array of `{op, ...}` operations (redact, highlight, stamp, watermark,
  numbers, rotate, crop, delete, reorder, pages, metadata, toc, fill,
  decrypt, and encrypt as the last op) on a temporary copy and writes the
  output only when every op succeeds; page ranges follow the current document
  at each step, unknown parameters are errors naming the valid ones.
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

### Academic and business documents

* **Structured paper metadata:** `authors` (name, affiliations, e-mail, ORCID,
  corresponding), `affiliations`, `abstract` and `keywords` render a title
  page with the cover; `funding`, `competing_interests`, `data_availability`,
  `author_contributions`, `acknowledgements`, `ai_statement`, `ethics` and
  `license` become a «بیانیه‌ها» section before the references.  Front matter
  values may be multi-line JSON.
* **Chapter-scoped numbering:** `chapter_numbering: true` numbers figures,
  tables and equations per chapter (`۲-۱`, labels `fig-2-1`) and resets the
  counters at every level-1 heading.
* **Glossary and abbreviations:** `glossary` (`term`/`definition`) and
  `abbreviations` (`short`/`long`) generate localized tables at the end.
* **Educational callout boxes:** `> [!NOTE|TIP|IMPORTANT|WARNING|CAUTION|
  EXAMPLE|DEFINITION|THEOREM|KEY|OBJECTIVE|EXERCISE|SUMMARY] optional title`
  in Markdown (or `callout` blocks in JSON) render as coloured boxes in DOCX,
  Chrome PDF and the lite PDF engine.
* **Data charts:** fenced `chart` blocks (JSON `labels`, `series`/`values`,
  `bar`/`line`/`pie`, optional title/axis labels) become numbered figures via
  matplotlib (`virasta[math]`); without matplotlib the data falls back to a
  table with a warning.
* **Computed invoices and proforma invoices:** a fenced `invoice` JSON block
  (seller/buyer details, items, line/document discounts, tax rates, shipping,
  currency, Incoterms, validity, payment/delivery terms, notes, exclusions,
  signatures) generates party/terms tables, item and totals tables and the
  amount in Persian or English words (`virasta.business`).
* **New starter templates:** `proforma`, `memo`, `proposal`, `minutes` and
  `sop` (11 total); `invoice` and `article` upgraded to computed tables and
  structured paper metadata.

### Verification, templates and accessibility

* **`virasta verify INPUT`** checks `.md`/`.json`/`.docx`/`.pdf` print
  readiness with spec-level and PDF-level rules: blank/nearly blank pages,
  content outside margins, unembedded fonts, low-resolution or stretched
  images, orphan captions/headings, caption above image, missing alt text,
  skipped heading levels, unresolved references/citations, equation fallback,
  unfilled placeholders, empty documents and source text missing from the
  PDF.  Compact JSON report with `issues`, `by_rule` and `items`;
  `--thumbnails DIR`, `--sheet PNG`, `--ignore`, `--strict`, `--max`;
  exit `2` (`VerificationFailed`) on errors.
* **Image accessibility:** Markdown `![caption](img.png){alt="…"}` writes the
  DOCX image description (`docPr descr`) and the HTML/PDF `alt` attribute
  (the caption is used when `alt` is omitted); `verify` warns when neither
  exists.
* **Starter project templates:** `virasta new --list` and `virasta new
  TEMPLATE -o DIR [--force]` create ready Persian RTL projects (`thesis`,
  `article`, `letter`, `cv`, `report`, `invoice`) with `refs.bib` where
  needed and a sample chart image; every template verifies clean.
* **Directory builds and watching:** `virasta build DIR -o OUT_DIR
  [--format docx|pdf]` builds every `.md` recursively (hidden paths skipped)
  preserving the relative folder layout, default DOCX+PDF; `--watch
  [--interval N]` rebuilds on change and prints one JSON line per cycle.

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
  `virasta mcp` (MCP stdio server with 17 tools, including `verify`,
  `new_project`, docx review/compare and PDF form tools) and `virasta doctor`
  / `fonts`.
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
