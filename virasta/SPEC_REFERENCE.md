# virasta — JSON document spec

A spec is one JSON object; only `blocks` is required. Build it with
`virasta build spec.json -o out.docx -o out.pdf`, get one from an existing file
with `virasta read in.docx -o spec.json` (or Markdown with
`virasta read in.docx -o doc.md`), or convert Markdown with
`virasta build doc.md --save-spec spec.json`. For ordinary documents write
Markdown instead (`virasta guide md`).

## Top level

| Key | Fields |
|---|---|
| `page` | `size` (`a3`…`legal`) or `[width_mm, height_mm]`, `orientation` (`portrait`/`landscape`), `margins_mm` (number or `{top,bottom,left,right}`), `rtl`, `columns` (1–4), `column_gap_mm` |
| `defaults` | `font` (complex-script family, default bundled `Vazirmatn` on every platform; `B Nazanin` works by name when installed), `latin_font` (default `Times New Roman`), `size_pt`, `color`, `line_spacing`, `direction` (`auto`/`rtl`/`ltr`), `align` (default `auto`: justify body text, start-align headings/titles/lists/code, centre table cells; set `left`/`right`/`center`/`justify` to override), `latin_size_ratio` (default `0.9`: Latin segments in mixed RTL text render at this share of the Persian size, e.g. 16 pt → 14.5 pt; `1` disables), `list_numbering` (`literal`/`native`) |
| `header` / `footer` | `text` or `runs` (a newline in `text` = new line), or `lines: [{text, align, direction, size_pt, color, runs}]`; `align`, `direction`, `size_pt`, `color`, `distance_mm`, `show_on_first_page`, `bold`, `italic` |
| `page_numbers` | `enabled`, `position` (`footer`/`header`), `align`, `direction`, `format` (must contain `{page}`, may contain `{total}`), `digits` (`fa`/`en`), `size_pt`, `color`, `distance_mm`, `show_on_first_page` |
| `normalize` | `arabic_letters` (default true), `tatweel` (true), `digits` (`fa`/`en`/null), `quotes` (straight quotes → « » / “ ”) |
| `meta` | `title`, `subject`, `author`, `keywords` (string or array), `creator`, `description`, `language`, `abstract`, `authors` (`[{name, affiliation(s), email, orcid, corresponding}]`), `affiliations` (array), `statements` (`{funding, competing_interests, data_availability, code_availability, author_contributions, acknowledgements, ai_statement, ethics, limitations, broader_impact, reproducibility, license}`), plus `date`/`institution` for the cover |
| generated parts | `toc` (bool), `toc_levels` (1–6, default 3), `heading_numbers` (bool), `heading_number_depth` (default 3), `bookmarks` (bool, PDF outline), `list_of_figures`, `list_of_tables` (bool), `labels` (`figure`/`table`/`equation`/`algorithm`/`toc`/`list_of_figures`/`list_of_tables`/`references`/`footnotes`/`abstract`/`keywords`/`declarations`/`glossary`/`abbreviations` templates with `{n}`), `citation_style` (`numeric`/`vancouver`/`author-year`/`apa`), `csl` (CSL subset file path, relative to the spec, or inline XML; overrides `citation_style`), `references` (`{key: {type, author, title, journal, year, ...}}` or an array with `key`), `chapter_numbering` (bool: number figures/tables/equations per chapter as `chapter-n`), `glossary` (`[{term, definition}]`), `abbreviations` (`[{short, long}]`) |
| `sections` | `[{name, numbering: arabic\|roman\|upper-roman, restart: int\|bool}]` page-numbering sections; blocks of type `section` with `name` (Markdown `<!-- section: name -->`) start them |
| `front_matter_roman` | bool: Roman front matter, Arabic body from the first numbered level-1 heading |
| `index` | bool: topic index (auto-enabled by `{{index:term}}` / run field `index`); `labels.index` sets its title |
| `equations` | `omml` (default: native Word math when the LaTeX is in the supported subset, else image/text fallback with a warning) or `image` |
| `tagged` | bool, default true: accessible PDF structure tags (Chrome full structure tree; lite basic page-level tags) |
| `blocks` | array, see below |

Colours: `#RGB`, `#RRGGBB`, `0xRRGGBB` or bare hex. Unknown keys are rejected
with the exact path of the problem.

## Blocks

| `type` | Fields |
|---|---|
| `paragraph`, `heading`, `quote`, `code`, `title` | `text` or `runs`; `align` (`left`/`right`/`center`/`justify`), `direction`, `font`, `size_pt`, `bold`, `italic`, `underline`, `color`, `line_spacing`, `space_before_pt`, `space_after_pt`, `indent_first_mm`, `indent_left_mm` (= start), `indent_right_mm` (= end), `background`, `border`, `keep_with_next`, `page_break_before`, `label` (anchor id), `unnumbered`; `heading` has `level` 1–6; a run can carry `index: "term"` for the topic index |
| `bullets` / `numbers` | `items` (strings or `{text|runs, bold, italic}`), `level` 0–8, `start`, `format` (`decimal`, `lowerLetter`, `upperLetter`, `lowerRoman`, `upperRoman`), `direction` |
| `table` | `rows` (2-D array of strings; all rows the same length), `merges` (`[{row, col, rowspan, colspan}]` 0-based logical grid; covered cells are `""`), `header` (default true), `header_bg`, `header_bold`, `borders`, `widths_pct`, `cell_padding_pt`, `align`, `direction`, `font`, `size_pt`, `caption`, `label`, `numbered` |
| `image` | `path` (relative to the spec file) or base64 `data`, `width_mm`, `height_mm`, `align`, `caption`, `alt` (screen-reader text; defaults to the caption), `label`, `numbered` |
| `equation` | `latex` (LaTeX mathtext source), `label`, `numbered` (default true), optional `path` (pre-rendered PNG), `width_mm`, `height_mm` |
| `callout` | `variant` (`note`/`tip`/`important`/`warning`/`caution`/`example`/`definition`/`theorem`/`key`/`objective`/`exercise`/`summary`), `title`, `text`/`runs`, plus paragraph fields |
| `chart` | `chart` (`bar`/`line`/`pie`), `labels`, `series` (`[{name, values}]`) or `values`, `title`, `caption`, `alt`, `x_label`, `y_label`, `width_mm`, `height_mm`, `label`, `numbered` |
| `algorithm` | `lines` (array of strings) or `text` (newline-separated), `caption`/`title`, `direction`, `label`, `numbered` (default true); numbered `Algorithm N` box with cross-references `@label` |
| `invoice` | `kind` (`invoice`/`proforma`), `lang` (`fa`/`en`), `title`, `seller`, `buyer`, `items` (`[{description, code, qty, unit, unit_price, discount, tax_rate}]`), `discount`, `tax_rate`, `shipping`, `currency`, `number`, `date`, `due_date`, `order_no`, `contract_no`, `incoterms`, `delivery`, `payment_terms`, `validity`, `notes`, `exclusions`, `show_signatures` — expands to tables, totals and amount in words |
| `page_break`, `spacer` (`height_pt`), `divider` (`color`, `width_pt`) | |
| `section` (`name`) | start a page-numbering section (uses the matching `sections` definition) |

A block that is a plain string is a paragraph. A run object accepts `text`,
`bold`, `italic`, `underline`, `strike`, `code`, `color`, `size_pt`, `font`,
`link`, `superscript`, `subscript`, and the resolver inputs `ref` (`@label`
cross reference — `text` may be omitted), `cite` (`@key; @key2` citation) or
`math` (inline LaTeX). A `\n` in paragraph text is a line break.

Captions are numbered automatically (`number` is filled by the resolver:
`figure`/`table`/`equation`), labels default to `fig-N`, `tbl-N`, `eq-N`;
`toc`/`list_of_figures`/`list_of_tables` insert their blocks after the title.
Reference headings and citations become text before the writers run.

A paragraph may carry a `list` object (`{kind: bullet|number, level, start,
format, first}`) to become one list item; `bullets`/`numbers` blocks are the
convenient form.

Default alignment: body paragraphs, quotes, callouts, footnotes, references,
statements and cover abstract/keywords are `justify` (`align: auto`; last line
on the start edge); headings, titles, lists and code stay start-aligned
(`right` in RTL, `left` in LTR); table cells (header and body, numbers and
letters) are centred by default, with explicit column hints overriding.
Set `align` on a block to override.  Markdown table cells accept
`<sup>`/`<sub>` markup (`10<sup>6</sup>` is stored as `10⁶` and written as a
real superscript run in DOCX/HTML/PDF); every number attached to Latin
letters or units uses ASCII digits (`C8`, `SRC10`, `Is=1e-15`, `0.3V`, `10MHz`,
`100pF`, `220Ω`, `6G`, `10km`) in Persian text, tables and DOCX/Word; Persian
digits are only for standalone Persian numbers and generated numbering.  In
mixed RTL text, Latin segments use
`latin_size_ratio` of the Persian size (default 0.9; 16 pt → 14.5 pt).
Generated numbering keeps one digit style at every level: Persian digits for
all heading levels and chapter captions in RTL docs (`۳`, `۳-۱`), ASCII in
LTR docs.

## Example

```json
{
  "page": {"size": "A4", "rtl": true, "margins_mm": {"top": 25, "bottom": 25, "left": 22, "right": 22}},
  "defaults": {"font": "Vazirmatn", "latin_font": "Times New Roman", "size_pt": 13, "line_spacing": 1.5},
  "header": {"text": "گزارش نمونه — نسخه ۱", "size_pt": 9, "color": "#777777"},
  "page_numbers": {"enabled": true, "format": "صفحه {page} از {total}", "digits": "fa"},
  "blocks": [
    {"type": "title", "text": "گزارش نمونه", "align": "center"},
    {"type": "paragraph", "align": "justify",
     "runs": [{"text": "متن "}, {"text": "پررنگ", "bold": true}, {"text": " و "}, {"text": "رنگی", "color": "#b00020"}]},
    {"type": "heading", "level": 2, "text": "فهرست نکات"},
    {"type": "bullets", "items": ["نکتهٔ اول", "Second point"]},
    {"type": "numbers", "items": ["مرحلهٔ اول", "Second step"]},
    {"type": "table", "widths_pct": [34, 22, 44],
     "rows": [["نام", "سن", "شهر"], ["علی رضایی", "۳۲", "تهران"], ["Sara Smith", "28", "Shiraz"]]},
    {"type": "image", "path": "assets/sample.png", "width_mm": 120, "caption": "تصویر نمونه"},
    {"type": "quote", "text": "«زبان فارسی شیرین است»"},
    {"type": "divider"},
    {"type": "page_break"}
  ]
}
```

## Python (only when the CLI is not enough)

```python
from virasta import (parse_spec, load_markdown, build_docx, build_pdf, read_docx,
                     docx_to_markdown, spec_to_markdown, pdf_tools)
from virasta.docx_edit import apply_ops

spec, warnings = load_markdown("doc.md")
build_docx(spec, "out.docx")                 # or build_pdf(spec, "out.pdf")
markdown, warnings, assets = docx_to_markdown("in.docx", out="out.md")
apply_ops("in.docx", "out.docx", [{"replace": {"find": "a", "with": "b"}}])
```
