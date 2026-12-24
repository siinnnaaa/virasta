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
  `verify`, `spec`).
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
font: Vazirmatn               latin_font, font_size: 12, color, line_spacing, align
header: متن سربرگ             # footer too; containing {page}/{total} = page numbers
page_numbers: "صفحه {page} از {total}"    # or true
digits: fa                    # fa|en for page numbers; quotes: true; lists: native
toc: true                     # or toc: 2 (levels) / toc: "فهرست مطالب"
heading_numbers: true         # 1, 1-1, 1-1-1 on headings (levels 1-3)
bookmarks: true               # PDF outline (auto when toc is on)
list_of_figures: true         # list_of_tables too; a string sets the title
figure_label: "شکل {n}"       # table_label, equation_label, references_title
style: ieee                  # preset: ieee, persian-journal, thesis (explicit keys win)
citation_style: numeric       # numeric, vancouver [1] or author-year, apa (Name, 2020)
refs: refs.bib               # BibTeX file (relative); or JSON spec "references"
---
```

Bundled free families that need no installation: `Vazirmatn` (fallback),
`Sahel`, `Samim` (regular + bold).  Any installed Windows font (`B Nazanin`,
`B Yekan`, …) also works in `font:`; `virasta fonts` lists both sets.

Body syntax: `#`…`######` headings (optional `{#sec-id}` label) · paragraphs ·
`**bold**` `*italic*` `_italic_` `~~strike~~` `` `code` `` `[text](url)`
`<u>underline</u>` `<sup>1</sup>` `<sub>2</sub>` `<br>` · hard line break =
two trailing spaces · `-` `*` `+` bullets · `1.` / `1)` numbers (Persian
digits work; nest with 2+ spaces) · `> quote` · ```` ``` ```` code fences ·
pipe tables with a `|---|` row (`:---:` per column sets alignment; column
widths are computed from content, or from differing dash counts) ·
`---` rule · `<!-- pagebreak -->` ·
`![caption](img.png){width=80mm #fig1}` on its own line (`width` / `height` in
mm/cm/px/pt, `align=left|right|center|start|end`, `#fig1`, `numbered=false`;
the caption is numbered automatically: «شکل ۱: caption») ·
a line `: caption {#tbl1}` directly below a table = its caption below the
table (`table_caption: above` moves it above) · `@fig1`, `@tbl1`, `@eq1` = cross references («شکل ۱») ·
`$$ E = mc^2 $$ {#eq1}` = numbered display equation and `$x^2$` inline math
(LaTeX via matplotlib: `pip install "virasta[math]"`; without it they are
written as text with a warning) · `[@key]` or `[@a; @b]` = citation from
`refs:` (the references section is generated at the end).

One resolver (`virasta.refs`) numbers figures/tables/equations, replaces
cross references and citations, numbers headings and builds the TOC, lists and
bibliography before any writer runs, so DOCX, Chrome PDF and lite PDF always
agree.  Warnings cover duplicate labels, unknown `@label`s, citations with no
`refs:`, missing citation keys, and equations without matplotlib.

Persian layout standard (all three writers): an RTL document keeps RTL
paragraph direction for every block, including mixed Persian/English sentences
and Latin-only headings such as «۶-۳ IPv6», so mixed text stays readable and
right-aligned; set `direction: ltr` on a single block to override.  Table
captions sit below the table, header cells are centred, body cells are
right-aligned (start) and vertically centred, and column widths are computed
from content so Latin terms in parentheses do not break awkwardly.  A number
followed by a Latin unit is joined as one LTR token with ASCII digits
(«۱۰۰ m» → `100m`, «۱ Gbps» → `1Gbps`, «۱۰–۵۰ m» → `10–50m`), since Word and
Chrome otherwise reverse the number and unit in an RTL line.  Numeric ranges,
IP/CIDR/MAC addresses, parenthetical codes and Latin references (`۴۶–۱۵۰۰`,
`۲۵۵.۲۵۵.۲۵۵.۲۵۲`, `/30`, `FCS (CRC-32)`, `RFC ۷۹۱`) are likewise isolated as
LTR tokens with ASCII digits so they never flip under bidi.  Bare Persian
numbers, `{{placeholders}}`, plain Latin words and LTR documents are untouched.
Images share one geometry resolver (`virasta.images`) in DOCX, Chrome PDF and
lite PDF: aspect ratio is always preserved (`width`+`height` is a contain box,
never a stretch), automatic sizing honours DPI/EXIF without upscaling small
rasters, oversized images are clamped to the printable width and height, and
each image stays together with its centred caption below it; `align=start/end`
is logical in RTL documents.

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
{"set": {"block": 5, "cell": [row, col], "text": "…"}}  table cell (0-based)
{"insert": {"after": 2, "md": "## عنوان\n- مورد"}}      Markdown; "after": "start" = top
{"append": {"md": "…"}}                                 at the end
{"delete": 7}   {"delete": [2, 3]}   {"delete": {"from": 2, "to": 5}}
{"header": {"text": "…"}}   {"footer": {"text": "صفحه {page} از {total}", "align": "center"}}
{"meta": {"title": "…", "author": "…"}}
{"page": {"size": "A4", "landscape": true, "margin": 20, "rtl": true}}
```

Add `"if_missing": "ignore"` to a `fill`/`replace` op when unfilled placeholders
or a non-matching text must not be an error.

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
```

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
virasta fonts [--persian-only]
```

`--engine lite` renders DOCX → PDF with PyMuPDF alone (no Word, no browser):
basic layout, good enough for plain documents. PDFs from the `lite` engine
shape Persian correctly but `pdf extract` / `pdf search` may read a few shaped
letters wrong (`این` → `ا…ن`); use Chrome/Edge when text must be searchable.

## verify

After producing a file, check it cheaply: `pdf info` (page count),
`pdf render` + look at the image, `docx outline` (did the edit land?), and
`pdf search` (is the text there?). Report the output paths to the user.

## lint

`virasta lint FILE [--fix -o OUT | --in-place] [--select ...] [--ignore ...] [--strict]`
copy-edits Persian Markdown / `.txt` prose: Arabic letters (`ي`→`ی`, `ك`→`ک`),
Arabic/mixed digits, missing ZWNJ (`می‌کند`, «خطاهای»), punctuation spacing,
quotation marks, repeated words, `...`→`…` and trailing whitespace.  Code
fences, inline code, URLs, HTML tags and front matter are untouched.  Every
issue carries `line`, `col`, `rule`, `message`, `original` and `fix`; `--fix`
writes the corrected text to `-o OUT` (or overwrites with `--in-place`).
`--strict` exits `2` when issues remain.  Rules:
`arabic_letters`, `arabic_digits`, `mixed_digits`, `missing_zwnj_prefix`,
`missing_zwnj_suffix`, `space_before_punct`, `missing_space_after_punct`,
`quote_spacing`, `double_space`, `repeated_word`, `ellipsis`, `trailing_space`.
`virasta stats FILE` reports words, Persian/Latin words, headings, figures,
tables, equations, citations and `@label` cross references.

## mcp

`virasta mcp` runs a newline-delimited JSON-RPC 2.0 (MCP stdio) server for
tool-calling agents.  Register it as `command: "virasta", args: ["mcp"]`.
Tools: `guide`, `build` (pass Markdown or a JSON spec in `content` and output
paths in `out`), `docx_outline`, `docx_edit`, `pdf_info`, `pdf_extract`,
`pdf_search`, `doctor`, `fonts`.  Every tool delegates to the CLI, so the
result is the same JSON and `warnings` as on the command line.  `initialize`,
`tools/list`, `tools/call` and `ping` are supported; errors come back as
`isError: true` with a message saying what to fix.

## spec

Markdown covers ordinary documents. For anything else (coloured runs, column
widths, image data, native lists, multi-line headers) build from a JSON spec:
run `virasta guide spec`.
