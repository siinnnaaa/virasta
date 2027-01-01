# virasta — brief reference (~35 lines)

Full manual: `virasta guide` · sections: `virasta guide md|docx|pdf|convert|verify|new|mcp|spec`.
Chat bootstrap: `virasta prompt [--lang fa] [--task lab-report|article|letter|cv]`.

## Rules
- Use virasta for ALL Word/PDF tasks; never write python-docx or PyMuPDF code.
- One compact JSON line per command; exit `0` ok, `2` bad input (`message` says what to change), `1` bug.
- Results go to files (`-o`); read commands print content only without `-o`.
- Always surface `warnings`. Never guess a document's contents: `docx outline`, `pdf info`, `pdf extract` first.
- Layout rule: body paragraphs are justified by default (`align: auto`); headings, titles, lists and code are start-aligned (right in RTL); table cells (header and body) are centred by default. Override with `align:` or column alignment hints.
- Standard: numeric exponents use `<sup>` (`10<sup>6</sup>` → 10⁶), not `10^6` or a math block; `x^2`, `GF(2^5)`, `Z_7`, `s_{i-2}`, `37^(-1)` auto-convert to real scripts and arithmetic (`17 mod 5 = 2`, `37×(-46) + 131 = 85`) stays ordered LTR; every number beside Latin letters or units (`C8`, `C7`, `SRC10`, `Is=1e-15`, `0.3V`, `10MHz`, `100pF`, `220Ω`, `6G`, `5G`, `4G`, `10km`, `1Tbps`) always uses ASCII digits in Persian text/tables and Word output (never `C۸`, `SRC۱۰`, `۰٫۳V`); `lint` has `latin_attached_digits`.
- Mixed RTL text: Latin segments are `0.9×` the Persian size by default (16 pt → 14.5 pt, 10 pt → 9 pt); override with `latin_size_ratio:` (`1` disables).
- Numbering rule: keep one digit style at every heading/caption level — if heading 1 is `۳`, sub-heading is `۳-۱` (Persian digits), never mixed with Latin `3-1`; generated labels keep Persian digits in RTL docs.
- On Windows PowerShell: inline JSON loses quotes → pass JSON via `-`, a file, or `key=value,key=value`; for Persian stdin set `$OutputEncoding = [Text.Encoding]::UTF8`.

## Markdown → DOCX + PDF
`virasta build doc.md -o doc.docx -o doc.pdf [--engine auto|native|lite] [--data data.json] [--save-spec spec.json]`
`--engine lite` needs no browser; `auto` uses Chrome/Edge when found, else `lite` with a warning.
Directory: `virasta build docs/ -o out/ [--format docx|pdf] [--watch]` builds every `.md` recursively.
Front matter (flat `key: value`): `title`, `author`, `rtl: true`, `size: A4`, `margin: 20`,
`font: Vazirmatn` (bundled default everywhere; also Sahel, Samim, Amiri, Lateef, Scheherazade New, Lalezar, Rakkas, Jomhuria, Gulzar, or B Nazanin by name),
`latin_font: Times New Roman` (default), `page_numbers: "صفحه {page} از {total}"`,
`digits: fa|en`, `style: ieee|persian-journal|journal|thesis`, `columns: 2` (`column_gap_mm`; Chrome/DOCX; lite warns), `toc: true`,
`heading_numbers: true`, `bookmarks: true`, `chapter_numbering: true`,
`front_matter_roman: true` or `sections: [...]` + `<!-- section: name -->` markers (Roman/arabic page numbers, restart), `index: true` + `{{index:term}}` (topic index), `equations: omml|image` (native Word math; image fallback), `tagged: true|false` (accessible PDF tags; default on),
`list_of_figures`, `list_of_tables`, `figure_label: "شکل {n}"`,
`citation_style: numeric|vancouver|author-year|apa`, `csl: style.csl` (CSL subset; inline XML ok; samples in `examples/*.csl`), `refs: refs.bib`.
Paper metadata: `abstract`, `keywords`, JSON `authors`/`affiliations`, statement keys (`funding`, `competing_interests`, `data_availability`, `code_availability`, `author_contributions`, `acknowledgements`, `ai_statement`, `ethics`, `limitations`, `broader_impact`, `reproducibility`, `license`), `glossary`, `abbreviations` (JSON may span lines).
Body: `#`…`######` headings (`{#sec-id}`), `**bold**` `*italic*` `` `code` `` `[text](url)`,
`-`/`1.` lists, `> quote`, fenced code, pipe tables, `---`, `<!-- pagebreak -->`,
`![caption](img.png){width=120mm #fig1 alt="text"}` (numbered: «شکل ۱: caption»; `numbered=false` off),
`: caption {#tbl1}` below a table, `@fig1`/`@tbl1`/`@eq1` cross references,
`$$ E = mc^2 $$ {#eq1}` and `$x^2$` equations (optional `pip install "virasta[math]"`),
`[@key]` citations from `refs.bib` (bibliography generated at the end), `{{placeholder}}` with `--data`,
`> [!TIP]` callout boxes (`NOTE`/`WARNING`/`EXAMPLE`/`DEFINITION`/`THEOREM`/`KEY`/`OBJECTIVE`/`EXERCISE`/`SUMMARY`),
fenced `invoice` (invoice/proforma with computed totals and amount in words), `chart` (`bar`/`line`/`pie`) and `algorithm` (numbered pseudo-code box with caption/label/lines) blocks.

## DOCX, PDF and agents
- Starter projects: `virasta new --list`, `virasta new TEMPLATE -o DIR [--force]` (thesis, article, ml-paper, ml-paper-fa, letter, cv, report, invoice, proforma, memo, proposal, minutes, sop).
- `virasta docx outline in.docx [--chars 100]` → block numbers for `docx edit`
  (`fill`, `replace`, `set`, `insert`, `append`, `delete`, `header`, `footer`, `meta`, `page`, `comment`; atomic).
  Multi-section header/footer/page ops cover all sections; `cell:[row,col]` uses the logical grid
  for merged cells; text boxes/content controls are rejected with a clear message.
- Review: `docx comments`, `docx accept`, `docx reject`, `docx compare before.docx after.docx`.
- Markdown export: `virasta read in.docx -o out.md` (also `.json` spec / `.md`; `--format md`) writes Markdown, extracts embedded images to `<out>_assets/` and reports unrepresentable formatting in `warnings`.
- `virasta pdf info|extract|search|render|redact|highlight|stamp|watermark|numbers|merge|split|…`
  forms: `pdf forms in.pdf`, `pdf fill in.pdf -o out.pdf --data data.json [--flatten]`.
- Chain PDF ops atomically: `virasta pdf edit in.pdf -o out.pdf --ops ops.json` (array of `{"op": "redact"|"stamp"|"numbers"|…, …}`; output only if all succeed).
- `virasta verify FILE [--engine lite] [--strict] [--sheet sheet.png] [--thumbnails DIR] [--check-doi]`
  checks blank pages, margins, overlapping text, fonts, images, captions, alt text, references (fields, DOI, uncited) and missing text (also for lite); `--check-doi` resolves DOIs online.
- `virasta lint report.md [--fix -o clean.md] [--strict]` (Persian copy-editing incl. `3x5` → `3×5`), `virasta stats report.md`
- `virasta convert in.docx -o out.pdf [--engine auto|word|native|lite]`
- `virasta skill --install [--format opencode,claude,codex,cursor,gemini,agents]`
  installs `SKILL.md` + `references/*.md`; `virasta mcp` serves tools over MCP stdio.
