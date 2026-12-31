# Examples

Five documents, one BibTeX file and one image.  Run the commands from the project root;
`examples/output/` is ignored by git, so it is a convenient place for the files
you build.

| File | What it shows |
|---|---|
| `fa_report.md` | Markdown with front matter (`title`, `rtl`, `header`, `footer`, `font_size`, `margin`, `keywords`, `author`): headings, bold / italic / code / strike-through / link / underline, mixed Persian–English text, a nested bullet list, a numbered list, a quote, a pipe table whose separator row sets the column widths, a fenced code block, a page break (`<!-- pagebreak -->`), a hard line break (two trailing spaces), an image, a rule, and the two placeholders `{{name}}` and `{{date}}` |
| `fa_report.json` | The same kind of report as a JSON spec: a `direction: ltr` paragraph, a paragraph built from coloured `runs`, bullets, numbers, an RTL table with `widths_pct`, an image with a caption, a quote, a divider, header / footer and Persian page numbers |
| `en_letter.json` | LTR letter on Letter-size paper, set in the bundled Vazirmatn: inline formatting, a Persian phrase inside an English sentence, bullets, a table, a quote, a small grey note, English page numbers |
| `lab_report.md` + `refs.bib` | A complete Persian lab report: numbered headings, TOC, list of figures/tables, figure and table captions (`شکل ۱: …`, `جدول ۱: …`), `@fig-ber`/`@tbl-results`/`@eq-snr` cross references, display `$$…$$` and inline `$…$` equations, BibTeX citations (`[@proakis2008]`) and a generated bibliography, PDF bookmarks and page numbers |
| `article_ieee.md` | The same academic workflow with `style: ieee`: Letter, Times New Roman 10 pt, `Fig. {n}` / `TABLE {n}`, numbered headings, numeric citations from `refs.bib` |
| `crypto_practice_fa.md` | Persian cryptography practice sheet with arithmetic (`17 mod 5 = 2`, `37×(-46) + 131 = 85`), auto scripts (`x^2`, `Z_7`, `37^(-1)`), tables and exercises; verifies with 0 errors in Chrome and lite (the display equation emits the documented `equation_fallback` warning when matplotlib is not installed) |
| `ieee.csl`, `apa.csl` | Sample CSL style files for the supported subset (`csl:` in front matter) |
| `assets/sample.png` | The 600 × 220 image used by both reports (`assets/sample.png`, relative to the document file) |
| `README.md` | This file |

`fa_report.json` names B Nazanin explicitly (an installed Persian font on
Windows); the default on every platform is now the bundled Vazirmatn.
`fa_report.md` names no font, so it uses that default, and `en_letter.json`
uses Vazirmatn explicitly.  Latin
text (English words, numbers, equations) uses **Times New Roman** by default
in every document; set `latin_font:` in front matter or `defaults.latin_font`
in a spec to change it.  The other bundled Persian families (`Sahel`, `Samim`,
`Amiri`, `Lateef`, `Scheherazade New`, `Lalezar`, `Rakkas`, `Jomhuria`,
`Gulzar`) are listed by `virasta fonts`.

## Build them

```console
virasta build examples/fa_report.md   -o examples/output/fa_report.docx   -o examples/output/fa_report.pdf
virasta build examples/fa_report.json -o examples/output/fa_report_json.docx -o examples/output/fa_report_json.pdf
virasta build examples/en_letter.json -o examples/output/en_letter.docx   -o examples/output/en_letter.pdf
virasta build examples/lab_report.md  -o examples/output/lab_report.docx  -o examples/output/lab_report.pdf
```

Each command prints one JSON line with the output paths, the number of blocks
and, for a single PDF, the page count.  Missing folders are created.  PDFs are
printed by Chrome or Edge when present (check with `virasta doctor`); without a
browser `build` falls back to the bundled `lite` engine, and the DOCX output
needs neither.

Look at what you built:

```console
virasta docx outline examples/output/fa_report.docx      # numbered blocks, their text, vars
virasta pdf info    examples/output/fa_report.pdf        # pages, size, fonts
virasta pdf render  examples/output/fa_report.pdf -o examples/output/pages --dpi 60
virasta verify      examples/output/fa_report.pdf -o examples/output/verify.json
```

## Templates: `fa_report.md` with `--data`

The last line of `fa_report.md` is `پایان گزارش. تهیه‌کننده: {{name}} و تاریخ: {{date}}.`
— two placeholders.

**1. Without `--data`** the placeholders stay in the document and are reported:

```console
$ virasta build examples/fa_report.md -o examples/output/report.docx
{"ok":true,"out":["examples/output/report.docx"],"blocks":21,"format":"docx","warnings":["placeholders without a value were left as is: name, date"]}
```

**2. With values.**  `--data` takes `key=value,key=value` (safe in every shell,
including Windows PowerShell 5.1), a JSON file, inline JSON or `-` for stdin:

```console
virasta build examples/fa_report.md -o examples/output/report.docx -o examples/output/report.pdf --data 'name=سینا,date=۱۴۰۴/۰۹/۱۷'
virasta docx outline examples/output/report.docx --chars 0
```

The outline's last block is then
`{"i":22,"type":"paragraph","text":"پایان گزارش. تهیه‌کننده: سینا و تاریخ: ۱۴۰۴/۰۹/۱۷."}`
and the result has no `vars` key.

A value that itself contains a comma cannot be written as `key=value`; put the
values in a JSON file instead (`--data data.json`).

**3. Several documents from one file.**  A JSON array builds one document per
record; every `-o` path must contain a placeholder that tells the records
apart.  Save this as `records.json` (UTF-8):

```json
[
  {"name": "سینا", "date": "۱۴۰۴/۰۹/۱۷"},
  {"name": "Sara", "date": "2026-12-08"}
]
```

```console
virasta build examples/fa_report.md -o 'examples/output/{{name}}.docx' -o 'examples/output/{{name}}.pdf' --data records.json
```

writes `examples/output/سینا.docx`, `examples/output/سینا.pdf`,
`examples/output/Sara.docx` and `examples/output/Sara.pdf`, and reports
`"documents":2`.  `--save-spec` cannot be combined with an array.

**4. Keep the JSON spec.**  `--save-spec` writes the resolved spec — the JSON
the Markdown was turned into, placeholders already filled:

```console
virasta build examples/fa_report.md -o examples/output/report.docx --data 'name=سینا,date=۱۴۰۴/۰۹/۱۷' --save-spec examples/output/report.spec.json
```

Edit `report.spec.json` (colours, column widths, native lists — anything
Markdown has no syntax for; see `virasta guide spec`) and build it again with
`virasta build examples/output/report.spec.json -o …`.  Image paths in a spec
are relative to the spec file, and `--save-spec` rewrites them for the folder
it writes to (here `"path": "../assets/sample.png"`), so the saved spec
builds from where it is.

## Edit the result in place

`docx outline` numbers the blocks; `docx edit` changes only what a patch names
and writes a new file:

```console
virasta docx outline examples/output/fa_report.docx
virasta docx edit examples/output/fa_report.docx -o examples/output/edited.docx --find 'Sara Smith' --with 'Sara Ahmadi'
virasta docx edit examples/output/fa_report.docx -o examples/output/edited.docx --fill 'name=علی,date=۱۴۰۴' --pdf examples/output/edited.pdf
```

The op reference is `virasta guide docx`.
