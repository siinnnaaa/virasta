# virasta — guide for AI agents

`virasta` creates and edits **Word (.docx)** and **PDF** files with correct
Persian/RTL, mixed Persian–English text and embedded fonts. Use it instead of
writing python-docx, PyMuPDF, openpyxl-style or ReportLab code.

## rules

- Every command prints **one JSON line** and exits `0` (ok), `2` (bad input) or
  `1` (bug). On exit 2 read `message`, fix the input, retry once.
- Results go to **files** (`-o`); stdout is a short summary. Read commands print
  content only when called *without* `-o`.
- Never guess a document's contents: run `docx outline` / `pdf info` /
  `pdf extract` first and copy text from there (matches are exact).
- Page ranges are `"1-3,5,8-"` (1-based). Units are mm. Colours are hex (`1a2b3c`).
- PDFs are printed by Chrome or Edge when one is present (`virasta doctor` →
  `browser_ok`). Without a browser, `build` falls back to the built-in
  browser-free `lite` engine: the result carries `engine: "lite"` and a warning
  (basic layout; text in the PDF may extract less cleanly). `--engine lite`
  asks for it directly, `--engine native` insists on Chrome/Edge (without one
  the PDF is listed under `skipped`).
- `warnings` in a result = the file was produced, but something was substituted
  (fallback font, scaled stamp text, unfilled placeholder). Tell the user.
- Start cheap: `virasta guide --brief` prints a ~35-line cheat sheet;
  `virasta guide <topic>` prints one section (`md`, `docx`, `pdf`, `convert`,
  `verify`, `new`, `lint`, `mcp`, `spec`). After building or editing a file
  run `virasta verify FILE` to catch print-readiness problems.
- In a browser chat with a Python sandbox (no skill file): `virasta prompt`
  prints the copy-paste bootstrap (install, `virasta guide`, build with
  `--engine lite`, return the files); `virasta prompt --lang fa --task lab-report`
  is Persian with task-specific requirements (`lab-report`, `article`,
  `letter`, `cv`).
- Install the skill for your agent with `virasta skill --install` (or
  `--format claude,codex,cursor,gemini,opencode,agents`); it writes `SKILL.md`
  plus generated `references/*.md`. Tool-calling clients can run `virasta mcp`.
- Inline JSON in an argument loses its quotes under Windows PowerShell. Pass
  JSON through stdin (`--ops -`, `--data -`) or a file, or use
  `key=value,key=value` for `--data` / `--fill`.
- stdin (`-`) is read as UTF-8. In Windows PowerShell 5.1 first run
  `$OutputEncoding = [Text.Encoding]::UTF8`; otherwise Persian turns into `???`
  and the command exits 2.

## md

`virasta build doc.md -o doc.docx -o doc.pdf [--engine auto|native|lite] [--data data.json] [--save-spec spec.json]`
Input: a `.md` file, a `.json` spec, or `-` for stdin. `--data` (file or inline
JSON) fills `{{name}}` placeholders; a JSON **array** builds one document per
record (then `-o` paths must contain a placeholder to tell them apart).
PDF engine: `auto` = Chrome/Edge if found, else `lite`; `native` = Chrome/Edge;
`lite` = browser-free MuPDF layout (simpler: no exact Chrome pagination).

Directory build: `virasta build DIR -o OUT_DIR [--format docx|pdf] [--engine …]`
builds every `.md` file under `DIR` recursively (hidden paths skipped),
preserving the relative folder layout; default writes both docx and pdf. Add
`--watch [--interval 2]` to rebuild on change (one JSON line per cycle).
Directory mode rejects `--data`, `--save-spec` and `--keep-html`.

Front matter (optional, first lines of the file; every key has a default):

```
---
title: گزارش سالانه          # also a centred title block, unless the doc starts with it
author: Sina                  subject, keywords, lang: fa-IR
rtl: true                     # default: detected from the text
table_caption: below          # below | above (default: below, Persian standard)
size: A4                      # A3 A4 A5 B5 Letter Legal, or "210x297"
landscape: true
margin: 20                    # or "20,25,20,25" = top,right,bottom,left
font: Vazirmatn              latin_font, font_size: 12, color, line_spacing, align, latin_size_ratio: 0.9
header: متن سربرگ             # footer too; containing {page}/{total} = page numbers
page_numbers: "صفحه {page} از {total}"    # or true
digits: fa                    # fa|en for page numbers; quotes: true; lists: native
toc: true                     # or toc: 2 (levels) / toc: "فهرست مطالب"
heading_numbers: true         # 1, 1-1, 1-1-1 on headings (levels 1-3)
bookmarks: true               # PDF outline (auto when toc is on)
list_of_figures: true         # list_of_tables too; a string sets the title
figure_label: "شکل {n}"       # table_label, equation_label, references_title
style: journal               # preset: ieee, persian-journal, journal (2 columns), thesis
columns: 2                    # body columns 1-4; column_gap_mm: 8 (Chrome/DOCX; lite warns + 1 col)
citation_style: numeric       # numeric, vancouver [1] or author-year, apa (Name, 2020)
csl: ieee.csl                 # CSL subset file (overrides citation_style); examples/ieee.csl, apa.csl
refs: refs.bib               # BibTeX file (relative); or JSON spec "references"
chapter_numbering: true       # figures/tables/equations numbered per chapter: ۲-۱
equations: omml              # DOCX equations: native Word OMML (default) or image
tagged: true                  # accessible PDF structure tags (default; lite also tags pages)
front_matter_roman: true      # Roman front matter, Arabic body from first numbered chapter
sections: [{"name": "front", "numbering": "roman"}, {"name": "body", "numbering": "arabic", "restart": 1}]
index: true                   # topic index at the end (auto-enabled by {{index:term}} markers)
```
Paper metadata (any JSON value may span several lines after its `key:`):
```
abstract: "چکیدهٔ مقاله …"    # shown on the cover page when cover: true
keywords: پردازش متن، ویرایش  # comma/، separated, or a JSON array
authors: [{"name": "…", "affiliation": "…", "email": "…", "orcid": "…", "corresponding": true}]
affiliations: ["دانشگاه …"]
funding: "…"                  # statements: competing_interests, data_availability,
author_contributions: "…"     # acknowledgements, ai_statement, ethics, license,
                              # limitations, broader_impact, reproducibility, code_availability
glossary: [{"term": "…", "definition": "…"}]   # auto واژه‌نامه table at the end
abbreviations: [{"short": "RTL", "long": "right-to-left"}]
```
Statements are collected under an unnumbered «بیانیه‌ها» heading before the
references.  `glossary`/`abbreviations` become tables with localized headings.

The default Persian font is the bundled **Vazirmatn** on every platform, so
Windows, Linux, macOS and CI produce the same output.  Bundled free families
that need no installation (all SIL OFL): `Vazirmatn`, `Sahel`, `Samim` (regular
+ bold), `Amiri`, `Lateef`, `Scheherazade New` (book/Naskh, regular + bold),
and `Lalezar`, `Rakkas`, `Jomhuria`, `Gulzar` (display/calligraphy, regular).
Any installed font (`B Nazanin`, `B Yekan`, `IRANSans`, `B Zar`, …) also works
by name in `font:`; `virasta fonts` lists the common, bundled and installed
sets.  `latin_font` defaults to **Times New Roman** for all Latin text
(numbers, English words and equations) unless overridden.

Equations in DOCX: `equations: omml` (default) writes native Word math
(Office Math Markup) for the supported LaTeX subset — `\frac`, `\sqrt`,
scripts `^`/`_`, `\left...\right` delimiters, `pmatrix`, Greek letters, common
symbols/operators/functions, `\text` and spacing commands (see
`virasta/omml.py`).  Anything outside the subset falls back to the rendered
image (or plain text) and is reported in `warnings`; `equations: image`
forces the picture path.  HTML/Chrome and lite still use the rendered
equation image.

CSL subset: `csl:` (or spec `"csl"`, inline XML allowed) loads a CSL 1.0
style and overrides `citation_style`.  Supported: `<citation>`/`<bibliography>`
with `<layout prefix suffix delimiter>` (and `et-al-min`/`et-al-use-first`),
`<group>`, `<text>`/`<number>` (`variable`: citation-number, locator, title,
container-title, volume, issue, page, publisher, publisher-place, edition,
genre, DOI, URL, year/issued; `prefix`, `suffix`, `quotes`, `text-case`),
`<names>`/`<name>` (`form` long/short, `initialize-with`,
`name-as-sort-order`, `sort-separator`, `delimiter`, `and` text/symbol,
`delimiter-precedes-last`, `et-al-min`, `et-al-use-first`), `<date>`
(`issued`, `<date-part name="year"/>`) and `<sort><key variable=… sort=…/>`
(author, issued, title, citation-number).  Macros, `choose`/`if`, locale
terms and month/day dates are outside the subset and fail with the element
path (exit 2); working samples are `examples/ieee.csl` and `examples/apa.csl`.

Page sections: a marker line `<!-- section: NAME -->` starts a new page and
uses the properties of `sections: [{name, numbering, restart}]` (`numbering`:
`arabic`, `roman`, `upper-roman`; `restart`: page number, `true` = 1, or
`false` = continue).  The first part before any marker uses `front` (or the
first unused definition); `front_matter_roman: true` is the shortcut that
splits automatically at the first level-1 heading not marked unnumbered, with
Roman front matter and Arabic body from 1.  `{#id .unnumbered}` on a heading
keeps it out of heading numbering and the auto split.  Page numbers use the
section format and `{total}` is the page count of the current section.
Chrome, DOCX (`w:pgNumType` + `SECTIONPAGES`) and lite all support it.

Topic index: wrap terms as `{{index:term}}` in text (the term is printed
normally and collected); the index is generated at the end (after references
and glossary) as an unnumbered heading (`labels.index`, default «نمایه»/Index)
with terms sorted and their page numbers; `index: true` is optional because
markers enable it.  DOCX uses PAGEREF fields and bookmarks (Word fills the
pages; fields refresh on open).

Accessible / tagged PDFs are on by default (`tagged: true`; `build --tagged`
forces it).  The Chrome engine emits a full semantic structure tree (headings,
paragraphs, tables with headers, figures with caption and `Alt`, links,
`Lang` from `lang:` and `DisplayDocTitle`).  The lite engine cannot keep rich
roles from MuPDF Story, so it adds basic page-level tags (Document with one
`P` per page, `StructParents`, ParentTree, `MarkInfo /Marked true`, `Lang`,
`DisplayDocTitle`); `tagged: false` turns lite tagging off.  `verify` warns
`pdf_not_tagged` on PDFs without MarkInfo/Marked + StructTreeRoot.

Two-column layout: `columns: 2` (or `style: journal`) lays paragraphs,
headings, lists, callouts and small tables in two columns in Chrome/Edge and
DOCX; the title, cover, code blocks, tables with 4+ columns and wide figures
span the full width.  The `lite` engine does not support columns: it stays
single-column and reports a warning (use Chrome/Edge for submission PDFs).

Body syntax: `#`…`######` headings (optional `{#sec-id}` label, `{#sec-id .unnumbered}`) · paragraphs ·
`**bold**` `*italic*` `_italic_` `~~strike~~` `` `code` `` `[text](url)`
`<u>underline</u>` `<sup>1</sup>` `<sub>2</sub>` `<br>` · hard line break =
two trailing spaces · `-` `*` `+` bullets · `1.` / `1)` numbers (Persian
digits work; nest with 2+ spaces) · `> quote` · ```` ``` ```` code fences ·
pipe tables with a `|---|` row (`:---:` per column sets alignment; column
widths are computed from content, or from differing dash counts) ·
`---` rule · `<!-- pagebreak -->` ·
`![caption](img.png){width=80mm #fig1 alt="optional screen-reader text"}` on
its own line (`width` / `height` in mm/cm/px/pt, `align=left|right|center|start|end`,
`alt="…"`, `#fig1`, `numbered=false`; the caption is numbered automatically:
«شکل ۱: caption»; the caption is used as alt text when `alt` is omitted) ·
a line `: caption {#tbl1}` directly below a table = its caption below the
table (`table_caption: above` moves it above) · `@fig1`, `@tbl1`, `@eq1` = cross references («شکل ۱») ·
`$$ E = mc^2 $$ {#eq1}` = numbered display equation and `$x^2$` inline math
(LaTeX via matplotlib: `pip install "virasta[math]"`; without it they are
written as text with a warning) · `[@key]` or `[@a; @b]` = citation from
`refs:` (the references section is generated at the end) · `> [!TIP] optional
title` on a quote block = callout box (variants: `NOTE`, `TIP`, `IMPORTANT`,
`WARNING`, `CAUTION`, `EXAMPLE`, `DEFINITION`, `THEOREM`, `KEY`, `OBJECTIVE`,
`EXERCISE`, `SUMMARY`).

Fenced ```` ```invoice ```` and ```` ```chart ```` blocks hold JSON:
* `invoice`/`proforma`: `kind`, `number`, `date`, `due_date`, `order_no`,
  `contract_no`, `seller`, `buyer` (string or `{name, address, phone, email,
  national_id, economic_code, registration}`), `items` (`[{description, qty,
  unit, unit_price, discount, tax_rate, code}]`), `discount` (amount or `"5%"`),
  `tax_rate`, `shipping`, `currency`, `incoterms`, `delivery`, `payment_terms`,
  `validity`, `notes`, `exclusions`, `show_signatures`; the tables, totals and
  «مبلغ به حروف» are computed automatically.
* `chart`: `chart` (`bar`/`line`/`pie`), `labels`, `series`
  (`[{name, values}]` or `values`), `title`, `caption`, `x_label`, `y_label`,
  `width_mm`; rendered with matplotlib (`pip install "virasta[math]"`);
  without it the data is shown as a table with a warning.
* `algorithm`: JSON with `caption` (or `title`), `lines` (array) or `text`,
  optional `label` and `numbered`; printed as a numbered **Algorithm** box
  (caption above, monospace pseudo-code below) and cross-referenced with
  `@alg1` / `@label`.

One resolver (`virasta.refs`) numbers figures/tables/equations, replaces
cross references and citations, numbers headings and builds the TOC, lists and
bibliography before any writer runs, so DOCX, Chrome PDF and lite PDF always
agree.  Warnings cover duplicate labels, unknown `@label`s, citations with no
`refs:`, missing citation keys, and equations without matplotlib.

Layout standard (all three writers): body paragraphs are **justified** by
default in both RTL and LTR documents (`align: auto` → `justify`; the last
line stays on the start edge).  Headings, titles, list items, code blocks and
table body and header cells are **centred** by default (numbers and letters;
explicit per-column hints such as `:---:`/`---:` still override), and table
captions sit below the table; cover-page abstract
and keywords are justified too.  Set `align: left|right|center` on a block (or
`defaults.align`) to override.  An RTL document keeps RTL paragraph direction
for every block, including mixed Persian/English sentences and Latin-only
headings such as «۶-۳ IPv6», so mixed text stays readable; set
`direction: ltr` on a single block to override.  DOCX text is stored as plain
logical text with LRM marks around technical tokens (no LRE/PDF embeddings)
and run-level `w:rtl` in RTL text, so Word keeps mixed Persian/English
sentences, inline code/bold/italic runs, numbers and sentence punctuation in
order; HTML/Chrome and lite keep LRE/PDF isolation.  Column widths are
computed from content so Latin terms in parentheses do not break awkwardly.  In a
mixed Persian/English line (RTL document), Latin segments render at
`latin_size_ratio` of the Persian size — default `0.9` (16 pt Persian → 14.5 pt
Latin, 10 pt → 9 pt; `latin_size_ratio: 1` disables), applied to paragraphs,
tables, captions/covers, headers/footers; pure English blocks/lines keep their
normal size.  Numbers attached to Latin letters or units keep **ASCII digits**
even in Persian prose, tables and Word output (`C8`, `C7`, `C10`, `SRC10`,
`Is=1e-15`, `0.3V`, `10MHz`, `100pF`, `220Ω`, `6G`, `5G-Advanced`, `4G`,
`10km`, `1Tbps`; never `C۸`, `SRC۱۰`, `Is=۱e−۱۵`, `۰٫۳V` or `۱۰MHz`).  In
DOCX/Word digit-bearing Latin tokens use an embedded metric-identical font
alias without Persian digit glyphs, so Word's contextual numeral mode cannot
turn them into Persian digits while pure Persian numbers keep Vazirmatn.  A number followed by a Latin unit is joined as one LTR token
(«۱۰۰ m» → `100m`, «۱ Gbps» → `1Gbps`, «۱۰–۵۰ m» → `10–50m`), since Word and
Chrome otherwise reverse the number and unit in an RTL line.  Numeric exponents
in running text and table cells use `<sup>` (`10<sup>6</sup>` → 10⁶), never
`10^6`, and are not turned into a formula; true equations still use `$$…$$` /
`$…$`.  Table cells accept `<sup>`/`<sub>` markup.  Generated numbering is
consistent at every level: when heading 1 numbers use Persian digits in an RTL
document (`۳`), sub-headings (`۳-۱`), chapter-scoped captions (`جدول ۳-۱`) and
TOC entries keep Persian digits too — they are never rewritten to Latin
`3-1`.  Numeric ranges,
IP/CIDR/MAC addresses, parenthetical codes and Latin references (`۴۶–۱۵۰۰`,
`۲۵۵.۲۵۵.۲۵۵.۲۵۲`, `/30`, `FCS (CRC-32)`, `RFC ۷۹۱`) are likewise isolated as
LTR tokens with ASCII digits so they never flip under bidi.  In prose and
tables, caret/underscore scripts convert to real superscripts/subscripts
automatically: `x^2` → x², `GF(2^5)` → GF(2⁵), `Z_7` → Z₇, `s_{i-2}` → sᵢ₋₂,
`37^(-1)` → 37⁻¹ (code, links, LaTeX and URLs are left alone).  Whole
arithmetic expressions such as `17 mod 5 = 2`, `37×(-46) + 131 = 85`,
`x^2 + y_1 = 5`, `≡ 46 (mod 131)` and adjacent parentheticals are isolated as
one LTR span so operands keep their left-to-right order inside RTL prose.
Bare Persian numbers, `{{placeholders}}`, plain Latin words and LTR documents
are untouched.
Images share one geometry resolver (`virasta.images`) in DOCX, Chrome PDF and
lite PDF: aspect ratio is always preserved (`width`+`height` is a contain box,
never a stretch), automatic sizing honours DPI/EXIF without upscaling small
rasters, oversized images are clamped to the printable width and height, and
each image stays together with its centred caption below it; `align=start/end`
is logical in RTL documents.

## new

```
virasta new --list                                  list templates and their files
virasta new TEMPLATE -o DIR [--force]               create a starter project
```

Templates: `thesis`, `article`, `ml-paper`, `ml-paper-fa`, `letter`, `cv`,
`report`, `invoice`, `proforma`, `memo`, `proposal`, `minutes`, `sop` — ready
projects with `refs.bib` where needed, a sample `assets/sample.png` chart and
computed invoice/proforma tables (13 templates); `ml-paper` is an English LTR
ML paper and `ml-paper-fa` its Persian RTL twin, both with contributions,
algorithm, experiments, ablations, limitations, broader impact, reproducibility
and code/data statements. Every template verifies clean. Existing files are
never overwritten without `--force`. The result carries `files` and a ready
`next` build command.

## docx

Edit a Word file **in place**; everything you do not name stays untouched.

1. `virasta docx outline in.docx [--chars 100]` → numbered blocks; each has `text`
   (cut to `--chars` characters, line breaks as `\n`, `""` for a table or image;
   `--chars 0` = full text plus table `data`). `vars` lists `{{placeholders}}`.
2. `virasta docx edit in.docx -o out.docx --ops patch.json [--pdf out.pdf]`
   `--ops` takes a file, inline JSON or `-`. A patch is a JSON array of ops,
   applied in order; the file is written only if every op succeeds.
   Shortcuts: `--fill data.json`, `--find "old" --with "new"`.

Ops (each has one action key; block numbers refer to the **original** file):

```
{"fill": {"name": "علی", "date": "۱۴۰۴/۰۹/۱۶"}}        replace {{placeholders}}
{"replace": {"find": "الف", "with": "ب"}}               exact text; +"regex": true, "scope": "body"
{"set": {"block": 3, "text": "متن **جدید**"}}           keeps the paragraph's formatting
{"set": {"block": 2, "style": "heading", "level": 2}}   paragraph|heading|title|quote|code
{"set": {"block": 4, "align": "center", "direction": "rtl", "bold": true, "italic": false,
         "underline": true, "color": "b00020", "size_pt": 12, "font": "B Nazanin"}}
{"set": {"block": 5, "cell": [row, col], "text": "…"}}  table cell (0-based logical grid; merged cells resolve to their owner)
{"insert": {"after": 2, "md": "## عنوان\n- مورد"}}      Markdown; "after": "start" = top
{"append": {"md": "…"}}                                 at the end
{"comment": {"block": 2, "text": "بررسی شود", "author": "Editor",
             "find": "optional substring"}}             anchor to block or substring
{"comment": {"remove": 1}}                              delete comment id 1
{"delete": 7}   {"delete": [2, 3]}   {"delete": {"from": 2, "to": 5}}
{"header": {"text": "…"}}   {"footer": {"text": "صفحه {page} از {total}", "align": "center"}}
{"meta": {"title": "…", "author": "…"}}
{"page": {"size": "A4", "landscape": true, "margin": 20, "rtl": true}}
```

Add `"if_missing": "ignore"` to a `fill`/`replace` op when unfilled placeholders
or a non-matching text must not be an error. `insert`/`append` also accept
`"font"`, `"latin_font"`, `"size_pt"` and `"lists"` (`native`/`literal`).
`header` / `footer` / `page` ops apply to every section of a multi-section
document (the result count is the number of sections). Tables with merged
cells (`gridSpan`/`vMerge`) are read into logical rows plus `merges` metadata
(the spec `table` block accepts `merges: [{row, col, rowspan, colspan}]`), and
`cell: [row, col]` addresses the logical grid; a covered cell updates the cell
that owns the merge. Documents containing text boxes or content controls are
rejected with a clear error instead of being edited unsafely (`docx outline`
can still read them).

Review commands:

```
virasta docx comments in.docx [-o comments.json]           list comments + anchored text
virasta docx accept in.docx -o out.docx [--pdf out.pdf]    keep tracked changes
virasta docx reject in.docx -o out.docx [--pdf out.pdf]    undo tracked changes
virasta docx compare before.docx after.docx [-o diff.json] [--chars 80|--full]
```

`accept`/`reject` resolve insertions, deletions, moves, paragraph-mark and
property changes (body, headers, footers, notes). `compare` is a semantic
diff: added, removed, changed/moved blocks, retitled headings and changed
table cells, with block numbers tied to the files.

## pdf

```
virasta pdf info in.pdf                              pages, size, metadata, fonts
virasta pdf extract in.pdf [--pages 1-3] [-o out.txt]   logical-order text; table rows are tab-separated
virasta pdf render in.pdf -o pages/ [--pages 1] [--dpi 100 | --zoom 2]   PNG per page, to look at
virasta pdf search in.pdf --text "…" [--pages] [--limit 50] [--context 30]   hits with bbox_mm
virasta pdf redact in.pdf -o out.pdf --text "…" [--fill ffffff|none]   or --rect-mm x0,y0,x1,y1
virasta pdf highlight in.pdf -o out.pdf --text "…" [--color FFF176 --opacity 1]
virasta pdf stamp in.pdf -o out.pdf --text "…" [--page 1-3] [--x-mm 20 --y-mm 270 --width-mm 60]
                               [--size-pt 12 --color 000000 --align right|left|center --opacity 1]
                               box height is automatic; a literal "\n" in --text starts a new line
virasta pdf watermark in.pdf -o out.pdf --text "…" [--image logo.png]
                               [--position diagonal|center|tile --angle -45 --opacity 0.15]
virasta pdf numbers in.pdf -o out.pdf [--format "{page} / {total}"] [--digits fa|en] [--position footer|header]
virasta pdf merge a.pdf b.pdf -o out.pdf
virasta pdf split in.pdf -o dir/ [--every 1]          one file per page (or chunk)
virasta pdf pages in.pdf --pages 1-3 -o out.pdf       keep pages
virasta pdf delete in.pdf --pages 2 -o out.pdf        remove pages
virasta pdf reorder in.pdf --order 3,1,2 -o out.pdf
virasta pdf rotate in.pdf --angle 90 [--pages] -o out.pdf
virasta pdf crop in.pdf -o out.pdf [--margins-mm 10 | --box-mm x0,y0,x1,y1]
virasta pdf metadata in.pdf -o out.pdf --title "…" [--author --subject --keywords --creator]
virasta pdf toc in.pdf                                read the outline
virasta pdf toc in.pdf --set toc.json -o out.pdf      [[level, title, page], …]
virasta pdf encrypt in.pdf -o out.pdf --user-password pw [--owner-password pw --permissions print,copy]
virasta pdf decrypt in.pdf -o out.pdf --password pw
virasta pdf forms in.pdf [-o fields.json]                list interactive form fields
virasta pdf fill in.pdf -o out.pdf --data data.json [--flatten]
                                                         fill text/checkbox/radio/choice fields
virasta pdf edit in.pdf -o out.pdf --ops ops.json [--browser PATH]
                                                         chain several ops atomically (see below)
```

`pdf edit --ops` takes a JSON array of `{"op": name, ...params}` objects
(file, inline or `-` for stdin).  Ops run in order on a temporary copy and
the output is written only if every op succeeds; page ranges refer to the
document as it is at that step.  Valid ops and their parameters match the
commands above: `redact` (`text`/`rect_mm`, `pages`, `fill`), `highlight`
(`text`, `pages`, `color`, `opacity`), `stamp` (`text`, `page`, `x_mm`,
`y_mm`, `width_mm`, `height_mm`, `font`, `size_pt`, `color`, `align`,
`direction`, `opacity`), `watermark` (`text` or `image`, `pages`,
`position`, `angle`, `size_pt`, `color`, `opacity`, `width_mm`, `height_mm`,
`font`), `numbers` (`format`, `digits`, `position`, `align`, `size_pt`,
`color`, `font`, `show_on_first_page`), `rotate` (`angle`, `pages`), `crop`
(`pages`, `margins_mm`, `box_mm`), `delete`/`pages` (`pages`), `reorder`
(`order`), `metadata` (`title`, `author`, `subject`, `keywords`, `creator`),
`toc` (`toc`), `fill` (`data`, `flatten`), `decrypt` (`password`) and
`encrypt` (`user_password`, `owner_password`, `permissions`, `algorithm`;
must be the last op).  `info`, `extract`, `search`, `render`, `forms`,
`merge` and `split` cannot be chained.  Unknown params are errors that name
the valid ones.  Example:

```json
[
  {"op": "redact", "text": "Sara Smith", "fill": "none"},
  {"op": "stamp", "text": "APPROVED", "page": 1, "y_mm": 20},
  {"op": "numbers", "format": "{page} / {total}", "digits": "en"}
]
```

`pdf fill --data` takes a JSON object (file, stdin or inline) or
`key=value,key=value`; checkbox values accept true/false/on/off/yes/no,
choices must be one of the field's options, and `--flatten` bakes the values
into the page so the form is no longer editable. Button and signature fields
are rejected with a message.

Limits: PDF text is stored visually; `extract`/`search` rebuild Persian lines
well, but scanned PDFs contain no text (OCR is not included). PDF → DOCX is not
offered because it cannot be lossless: `pdf extract`, then build from Markdown.
Known quirk: in PDFs made with Chrome and the font B Nazanin, an `ا` written
directly before `لا` (`الان`, `الا`) is reported without it (`لان`).

## convert

```
virasta convert in.docx -o out.pdf [--engine auto|word|native|lite]   auto = Word if installed
virasta convert in.doc -o out.docx                                legacy .doc (needs Word)
virasta read in.docx -o spec.json                                 full JSON spec (edit → build)
virasta read in.docx -o out.md [--format md]                      Markdown export (also .json/.md input)
virasta fonts [--persian-only]
```

`virasta read` is the inverse of `build`: writing a `.md` output (or
`--format md`) converts a `.docx`, a JSON spec or Markdown back to Markdown
source — front matter, headings, inline formatting, lists, tables with
captions/labels, images, callouts, equations and fenced `chart`/`algorithm`/
`invoice` blocks.  Embedded DOCX images are written to `<out-stem>_assets/`
next to the `.md` and referenced relatively; generated caption paragraphs are
folded into their image/table.  Anything Markdown cannot express (per-run
colour/font, merged cells, rich headers, resolved inline references) is listed
in `warnings` and the output is best-effort, not a byte-identical roundtrip.

`--engine lite` renders DOCX → PDF with PyMuPDF alone (no Word, no browser):
basic layout, good enough for plain documents. PDFs from the `lite` engine
shape Persian correctly but `pdf extract` / `pdf search` may read a few shaped
letters wrong (`این` → `ا…ن`); use Chrome/Edge when text must be searchable.

## verify

```
virasta verify INPUT [-o report.json] [--engine auto|native|lite]
    [--ignore rule1,rule2] [--strict] [--max 100] [--check-doi]
    [--thumbnails DIR] [--sheet sheet.png] [--dpi 60]
```

`INPUT` is `.md`, `.json`, `.docx`, `.pdf` or `-` (Markdown/JSON). Sources are
rendered to a temporary PDF (using `--engine`), then both the spec and the PDF
are checked. Rules (`errors` fail with exit 2; `warnings` fail only with
`--strict`; exit 0 when clean, `error: VerificationFailed` on failure):

- spec: `unresolved_reference`, `unresolved_citation`, `equation_fallback`,
  `unfilled_placeholder`, `image_no_alt`, `heading_level_skip`,
  `empty_document`, `spec_warning`;
- references: `invalid_doi` (not `10.NNNN/suffix`), `bibtex_missing_field`
  (required field for the entry type), `duplicate_citation_key` (same key
  twice in the `.bib`), `uncited_reference` (in the bibliography but never
  cited with `[@key]`), and `doi_unresolved` only with `--check-doi`
  (HEAD request to `doi.org`, off by default so offline runs are
  deterministic);
- PDF: `blank_page`, `nearly_blank_page`, `content_outside_margins`,
  `overlapping_text` (two text lines drawn on top of each other; native/Chrome
  PDFs), `font_not_embedded`, `low_resolution_image`, `image_stretched`,
  `orphan_caption`, `caption_above_image`, `caption_missing`,
  `orphan_heading`, `text_missing_in_pdf` (also checked for lite with
  glyph-tolerant matching), `pdf_not_tagged`.

Each item carries `severity`, `rule`, `page` and a concrete `message`.
`--thumbnails DIR` writes page PNGs, `--sheet FILE` writes one contact sheet of
all pages (look at it with your image tool), and `-o` writes the full report.
Use `--ignore` to silence a rule you deliberately accept.

For quick manual checks: `pdf info` (page count), `pdf render` + look at the
image, `docx outline` (did the edit land?), and `pdf search` (is the text
there?). Report the output paths, warnings and verify result to the user.

## lint

`virasta lint FILE [--fix -o OUT | --in-place] [--select ...] [--ignore ...] [--strict]`
copy-edits Persian Markdown / `.txt` prose: Arabic letters (`ي`→`ی`, `ك`→`ک`),
Arabic/mixed digits, missing ZWNJ (`می‌کند`, «خطاهای»), punctuation spacing,
quotation marks, repeated words, `...`→`…` and trailing whitespace.  Code
fences, URLs, HTML tags and front matter are untouched; `latin_attached_digits`
does fix Persian digits inside Latin tokens even in inline code (`C۸`→`C8`).
Every issue carries `line`, `col`, `rule`, `message`, `original` and `fix`;
`--fix` writes the corrected text to `-o OUT` (or overwrites with
`--in-place`).  `--strict` exits `2` when issues remain.  Rules:
`arabic_letters`, `arabic_digits`, `mixed_digits`, `latin_attached_digits`
(`C۸`→`C8`, `SRC۱۰`→`SRC10`, `۰٫۳V`→`0.3V`, `Is=۱e−۱۵`→`Is=1e−15`),
`missing_multiplication` (`3x5` → `3×5`), `missing_zwnj_prefix`,
`missing_zwnj_suffix`, `space_before_punct`, `missing_space_after_punct`,
`quote_spacing`, `double_space`, `repeated_word`, `ellipsis`, `trailing_space`.
`virasta stats FILE` reports words, Persian/Latin words, headings, figures,
tables, equations, citations and `@label` cross references.

## mcp

`virasta mcp` runs a newline-delimited JSON-RPC 2.0 (MCP stdio) server for
tool-calling agents.  Register it as `command: "virasta", args: ["mcp"]`.
Tools: `guide`, `build` (pass Markdown or a JSON spec in `content` and output
paths in `out`), `verify`, `new_project`, `read_docx` (JSON spec or Markdown),
`docx_outline`, `docx_edit`,
`docx_comments`, `docx_accept`, `docx_reject`, `docx_compare`, `pdf_info`,
`pdf_extract`, `pdf_search`, `pdf_forms`, `pdf_fill`, `doctor`, `fonts`.
Every tool delegates to the CLI, so the result is the same JSON and `warnings`
as on the command line.  `initialize`, `tools/list`, `tools/call` and `ping`
are supported; errors come back as `isError: true` with a message saying what
to fix.

## spec

Markdown covers ordinary documents. For anything else (coloured runs, column
widths, image data, native lists, multi-line headers) build from a JSON spec:
run `virasta guide spec`.
