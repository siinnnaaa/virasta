# Changelog

All notable changes to this project are documented here.

## 1.7.0 — 2026-12-23

Academic style presets and more citation standards (roadmap phase 4, first slice).

### Added

* **`style:` preset** in front matter or a JSON spec: `ieee` (US Letter,
  Times New Roman 10 pt, `Fig. {n}` / `TABLE {n}`, numbered headings),
  `persian-journal` (A4, Vazirmatn, RTL, numbered headings), `thesis`
  (A4, Vazirmatn, RTL, TOC + lists of figures/tables + Persian page numbers).
  Explicit keys always win (`virasta/styles.py`).
* **New citation styles:** `vancouver` (`[1]`, `Authors. Title. Journal.
  Year;Vol(Issue):Pages.`) and `apa` (`(Author, Year)`,
  `Author (Year). Title. Journal, Vol(Issue), Pages.`) alongside `numeric`
  and `author-year`.  Locators `[@key, p. 12]` are supported.
* `tests/test_styles.py` (6 tests), `examples/article_ieee.md`, docs in
  `AGENT_GUIDE.md`, `BRIEF.md` and `README.md`.

## 1.6.0 — 2026-12-23

Persian copy-editing (roadmap phase 3).

### Added

* **`virasta lint FILE`**: conservative Persian prose linter with 12 rules —
  Arabic letters (`ي`→`ی`, `ك`→`ک`), Arabic and mixed digits, missing ZWNJ
  (`می‌کند`، نیم‌فاصلهٔ پیش از «های/ها/ترین»), punctuation spacing, quotation marks,
  repeated words, `...`→`…`, trailing whitespace (Markdown hard breaks kept).
  Code fences, inline code, URLs, link targets, HTML tags and YAML front
  matter are protected.  `--fix -o OUT` / `--in-place` writes corrected prose,
  `--select`/`--ignore` pick rules, `--strict` exits `2` when issues remain.
  Each issue reports `line`, `col`, `rule`, `message`, `original` and `fix`.
* **`virasta stats FILE`**: compact word, Persian/Latin word, heading, figure,
  table, equation, citation and cross-reference counts.
* `## lint` section in `virasta guide`, a line in `guide --brief`, README
  CLI table and Persian feature list; `tests/test_lint.py` (7 tests).

## 1.5.0 — 2026-12-23

Agent experience (roadmap phase 2).

### Added

* **Standard skill package.**  `virasta/SKILL.md` is now a compact entry
  point; `virasta skill --install` writes `SKILL.md` plus generated
  `references/{md,docx,pdf,convert,verify,mcp,spec}.md` (sections of
  `AGENT_GUIDE.md` / `SPEC_REFERENCE.md`, so they never drift).  New
  `--format opencode,claude,agents,codex,cursor,gemini` selects targets;
  default remains OpenCode, Claude Code and generic agents.
* **`virasta guide --brief`**: a ~35-line cheat sheet for cheap token use;
  `virasta guide` still prints the full manual.
* **`virasta prompt --task lab-report|article|letter|cv`** appends
  task-specific requirements to the copy-paste prompt (English or `--lang fa`).
* **`virasta mcp`**: newline-delimited JSON-RPC 2.0 (MCP stdio) server with
  `guide`, `build`, `docx_outline`, `docx_edit`, `pdf_info`, `pdf_extract`,
  `pdf_search`, `doctor` and `fonts` tools.  Every tool delegates to the CLI,
  so results and warnings match exactly (`tests/test_mcp.py`).
* **Helpful typo suggestion** for unknown front-matter keys
  (`fint: Vazirmatn` → `did you mean 'font'?`).
* CI: GitHub Actions versions bumped (checkout@v7, setup-python@v7,
  upload-artifact@v7, download-artifact@v8); the macOS fast suite runs on
  manual `workflow_dispatch` because hosted macOS arm64 runners often cannot
  be acquired for public repositories.

## 1.4.2 — 2026-12-23

Project maturity: community files, linting and cross-platform CI.

### Added

* `CONTRIBUTING.md`, `SECURITY.md` (private vulnerability reporting),
  `CODE_OF_CONDUCT.md`, `CITATION.cff`, issue forms and a pull-request
  template, and Dependabot for pip and GitHub Actions.
* Ruff configuration in `pyproject.toml` (`python -m ruff check virasta tests`),
  a pre-commit config, and ruff in the CI fast suite.
* `virasta/py.typed` (PEP 561 marker) and the `Typing :: Typed` classifier.
* macOS job in CI (fast suite on Python 3.12) alongside Windows and Ubuntu.
* PyPI and Ruff badges in the README; a "Citing Virasta" section.

### Fixed

* Removed unused imports/variables flagged by ruff (no behaviour change).

## 1.4.1 — 2026-12-22

### Added

* `virasta prompt` (and `virasta prompt --lang fa`): prints a copy-paste
  instruction for a browser chat model with a Python sandbox — install,
  `virasta guide`, build with `--engine lite`, fix warnings, return the files.
* `llms.txt` at the repository root: the compact public map for LLM crawlers
  (install, guide links, quick flow) and an "AI agents" block at the top of
  the README, so giving the GitHub link alone is enough for an agent that can
  run code.
* `.github/workflows/publish.yml`: build the sdist/wheel and upload to PyPI
  with Trusted Publishing on a GitHub Release (needs the `pypi` environment
  and trusted-publisher entry on PyPI).

## 1.4.0 — 2026-12-22

Academic-report layer on top of the same spec and writers.

### Added

* **Automatic captions and numbering.**  Figure captions
  (`![text](img.png){#fig1}`) are numbered in the document language
  («شکل ۱: text» / «Figure 1: text»; `numbered=false` turns it off); a
  Pandoc-style `: caption {#tbl1}` line directly below a table captions it
  above the table.  `labels` / `figure_label`, `table_label`,
  `equation_label` change the templates.
* **Cross references and labels.**  `@fig1`, `@tbl1`, `@eq1` (or
  `{"ref": "fig1"}` in a spec run) become «شکل ۱» etc.; labels default to
  `fig-N`, `tbl-N`, `eq-N`; duplicate labels are renamed and unknown labels
  produce warnings.
* **Heading numbering, TOC and lists.**  `heading_numbers: true`
  (`1`, `1-1`, `1-1-1`; `heading_number_depth`), `toc: true` (or a depth /
  title), `list_of_figures`, `list_of_tables`.  The TOC and lists have
  clickable entries with page numbers: Chrome PDFs use a second print pass
  (anchor links are read back from the PDF), DOCX writes hyperlinks with
  `PAGEREF` fields and asks Word to refresh fields, the lite engine resolves
  its own links.  `bookmarks: true` adds a PDF outline (automatic with `toc`).
* **Equations.**  `$$ … $$` display equations with `(1)` numbers and
  `$…$` inline math, typeset with matplotlib mathtext (optional dependency:
  `pip install "virasta[math]"`; without it the source is written as text
  with a warning).  Equation blocks are `{"type": "equation", "latex": …}`
  in the JSON spec.
* **Citations and bibliography.**  `refs: refs.bib` (a built-in BibTeX
  parser) plus `[@key]` / `[@a; @b]` citations; `citation_style: numeric`
  (`[1]`) or `author-year` (`(Knuth, 1984)`).  The references section is
  generated at the end (IEEE-like formatting, hanging indent, RTL aware).
  JSON specs can carry `references` directly.  Missing keys / refs files
  produce clear warnings.
* **`examples/lab_report.md` + `examples/refs.bib`**: a complete Persian lab
  report using every feature above.
* New resolver module `virasta/refs.py` shared by the DOCX, Chrome and lite
  writers; `tests/test_refs.py` (12 fast + 1 Chrome) covers resolution,
  DOCX fields/bookmarks, lite TOC page numbers and the PDF outline.

### Changed

* DOCX captions are bold-labeled at the caption size; image and caption stay
  together and table captions keep with their table.
* `build` reports resolver warnings (unknown references, missing citation
  keys, equations without matplotlib, duplicate labels) in `warnings`.

## 1.3.0 — 2026-12-22

First public release, published as **Virasta** (formerly `wordpdf`) at
<https://github.com/siinnnaaa/virasta>.

### Changed

* **Project renamed to Virasta** (ویراستا): the package, the CLI command and
  the skill are now `virasta` (`pip install virasta` / `pip install
  "git+https://github.com/siinnnaaa/virasta"`), and the environment variables
  are `VIRASTA_BROWSER` / `VIRASTA_PRETTY`.  `wp.py` / `wp.cmd` remain as a
  source entry point.
* **Default font family is the bundled Vazirmatn** instead of B Nazanin (a
  proprietary font that is not shipped), so a fresh install uses one portable
  face everywhere.  `B Nazanin` still works by name where it is installed.
* **MIT licence** (`LICENSE`, Copyright © 2026 the Virasta authors) and the
  `license` / `license-files` metadata in `pyproject.toml`.

### Added

* **Two more bundled Persian fonts: Sahel and Samim** (both SIL OFL 1.1,
  regular + bold, in `virasta/fonts/`).  `font: Sahel` / `font: Samim` works
  without installing anything: the HTML print engine declares every bundled
  family as an inline `@font-face`, the DOCX embeds the faces (`ODTTF`) and
  Word renders them, and `virasta fonts` / `virasta guide` list them.  The
  licence texts are in `virasta/fonts/LICENSES/` (`Sahel-OFL.txt`,
  `Samim-OFL.txt`); the Samim notice also carries the Apache 2.0 / Bitstream
  Vera terms of its Open Sans glyphs.  `tests/test_fonts.py` covers the
  registry, DOCX embedding and Chrome PDF rendering.
* **Browser-free PDF engine (`lite`).**  `virasta/pdf_lite.py` renders a
  document spec with PyMuPDF's `Story` HTML layout: no Chrome, Edge or
  subprocess.  It keeps page size/margins, direction and alignment, Persian
  shaping and bidi, embedded fonts (bundled and installed, with automatic
  glyph fallback to Vazirmatn where a legacy face lacks a symbol), headings,
  paragraphs with runs, bullets and numbered lists, tables (RTL column order),
  images with captions, page breaks, rules, spacers, headers, footers and page
  numbers.  `build` takes `--engine auto|native|lite`: `auto` uses Chrome/Edge
  when found and otherwise falls back to `lite` with a warning and
  `engine: "lite"` in the result; `--engine lite` forces it; `convert` and
  `docx edit --pdf` accept `lite` too.  Limits: simpler pagination, no hanging
  indent on wrapped list lines, and `pdf extract` / `pdf search` may fold a few
  shaped Persian letters in a lite PDF.  Covered by `tests/test_pdf_lite.py`.

## 1.2.0 — 2026-12-07

AI-first release.  The tool is handed to an AI agent so the agent can produce
and edit documents with few tokens instead of writing python-docx / PyMuPDF
code: Markdown input, in-place DOCX editing, compact one-line JSON output, an
agent guide and a skill file.

### Added

* **Markdown input for `build`.**  `virasta build doc.md -o doc.docx -o doc.pdf`
  turns Markdown (headings, inline formats, nested lists, pipe tables with
  column widths, quotes, code fences, rules, page breaks, images) into the
  document spec and builds every requested output (`virasta/md.py`).  An
  optional flat front matter sets page, fonts and header/footer: `title`,
  `author`, `rtl`, `size`, `landscape`, `margin`, `font`, `font_size`, `color`,
  `line_spacing`, `header`, `footer`, `page_numbers`, `digits`, `lists`,
  `quotes`, `lang`, …; RTL, fonts and page size are detected when the keys are
  absent, and an unknown key is rejected.
* **Templates and batches.**  `{{placeholder}}` in the Markdown is filled from
  `--data`: a JSON file, inline JSON, stdin (`-`) or `key=value,key=value`.  A
  JSON array builds one document per record; the `-o` paths then carry a
  placeholder.  `--save-spec` also writes the resolved JSON spec.
* **In-place Word editing.**  `virasta docx outline in.docx` lists the numbered
  blocks (`--chars`, `--full`, `-o`); `virasta docx edit in.docx -o out.docx
  --ops patch.json` applies the ops `fill`, `replace`, `set` (text, style, run
  and paragraph properties, table cell), `insert` (Markdown or spec blocks,
  native lists), `append`, `delete`, `header`, `footer`, `meta` and `page`
  (`virasta/docx_edit.py`).  Shortcuts `--fill` and `--find` / `--with`;
  optional `--pdf`.  A patch is atomic (the file is written only if every op
  succeeds) and everything the patch does not name stays untouched.
* **PDF commands.**  `pdf render` (PNG/JPG per page), `pdf highlight`, `pdf
  redact` (`--fill none` or a hex colour, `--rect-mm`), `pdf watermark`,
  `pdf crop`, `pdf encrypt` / `pdf decrypt` and `pdf toc` (read and write).
  `pdf search` takes `--limit` and `--context` and reports `bbox_mm` in
  millimetres from the top-left.  `search`, `redact` and `highlight` match
  Persian text in logical order (MuPDF's own search misses most Persian
  phrases).  `pdf stamp` accepts multi-line text, sizes its box to the text
  and reports text that had to be scaled in `warnings`.
* **Agent manual.**  `virasta guide` and `virasta guide <topic>` print
  `virasta/AGENT_GUIDE.md` by section (`rules`, `md`, `docx`, `pdf`,
  `convert`, `verify`, `spec`); `virasta skill [--install | --dir DIR]` prints
  or installs `SKILL.md` for OpenCode / Claude Code / other agents.
  `virasta/SPEC_REFERENCE.md` is the JSON spec reference.
* **Legacy `.doc` conversion.**  `virasta convert in.doc -o out.docx` (or
  `.pdf`) through Microsoft Word (`virasta/convert.py`).
* **Compact output.**  Every command prints one compact JSON line and exits
  `0` (ok), `2` (bad input; `message` says what to change) or `1` (bug).
  `--pretty` indents the output.
* `examples/fa_report.md`: Markdown with front matter and placeholders.
* Tests: `tests/test_md.py` (Markdown converter), `tests/test_docx_edit.py`
  (edit engine), and additions to `tests/test_pdf_tools.py` (search with
  position, limit and context; Persian search; redact fill; highlight;
  render; multi-line stamp), `tests/test_cli.py` (Markdown build, batches,
  stdin, `docx outline` / `docx edit`, guide, skill, saved specs) and
  `tests/test_text.py`.
* `.github/workflows/ci.yml`: the fast suite on Windows and Ubuntu with
  Python 3.10–3.14, and the full suite with Chrome on Ubuntu.

### Changed

* `build` accepts a `.md` file, a `.json` spec or `-` (stdin) and several `-o`
  outputs in one command; missing output folders are created.
* PDF → DOCX is deliberately not offered: `convert` refuses it because the
  result cannot be lossless.  Use `pdf extract`, then build from Markdown.
* Under Windows PowerShell 5.1 the CLI also accepts `key=value,key=value` for
  `--data` and `--fill` (inline JSON loses its quotes there), and it refuses
  stdin that contains `???` runs — the sign that the pipe turned non-ASCII
  text into question marks — with an explanation.
* `build` on a machine without a browser (a chat agent's Python sandbox) still
  writes the `.docx` and reports the PDF under `skipped` with a warning,
  instead of exiting 2; a request for a PDF alone still exits 2 with advice.
* Version bumped to 1.2.0.

### Fixed

* Markdown: a stray `**` vanished from the text, and a list item with
  formatted runs crashed the text scan (`KeyError: 'text'`).
* A changed bullet marker (`*` → `+`) starts a new list block, as in
  CommonMark.
* A Persian list whose items all carry formatting got direction `ltr`; the
  direction is now detected from the parsed text of every item.
* `docx outline` never reported `header` / `footer`.
* Runs emptied by `replace` / `fill` / `set` were left in the file.
* `docx outline` glued the words around a line break (`خط اولو خط دوم`); a
  line break is now `\n` and a tab `\t`, and every entry carries `text`
  (`""` for a table or an image).
* `docx edit`: `underline: true` is written as `w:val="single"`, so every
  reader sees the underline; a `fill` value that is not a string or a number
  is rejected before anything is changed; a patch that is not an array of
  operation objects gets a clear error.
* `pdf search --context` repeated the first character of the match in front
  of the brackets (`Ne[eed]le`).
* `pdf render --zoom` was ignored: PyMuPDF lets `--dpi` win when both are
  given, so only one of them is passed now.
* stdin (`-`) is read as UTF-8 whatever the console encoding is (a byte order
  mark is dropped), so in Windows PowerShell 5.1 `$OutputEncoding =
  [Text.Encoding]::UTF8` alone is enough to pipe Persian text; text the pipe
  turned into `???` is refused with exit 2 and an explanation.
* `pdf stamp`: a literal `\n` in `--text` starts a new line, as the help
  says; text without a Persian letter is written with the bundled font,
  because the default Persian font draws Latin digits in Persian shapes.
* `digits: fa` also changed the digits inside a Latin token; in a
  right-to-left line Word then moved them to the other end of the word
  (`M/M/1` was read `۱/M/M`, `NS-3` was read `۳-NS`).  Digits that belong to
  a token with a Latin letter, and IPv4 addresses, now stay Latin; every
  other number is still Persian.
* `pdf search --limit`: `truncated` is reported only when a hit was really
  cut, and `limit` must be a positive integer.
* `build` reports placeholders that were left without a value also when no
  `--data` was given (as `warnings`).
* `skill --install` writes the file with the same line endings as the package.
* `--save-spec` wrote image paths relative to the Markdown file's folder, so a
  spec saved elsewhere could not be built again; the paths are now rewritten
  for the folder the spec is written to.
* `pdf extract` / `pdf search` read every word with a lam-alef ligature
  (لازم، سلام، خلاصه، اطلاعات) wrong in PDFs that Chrome made with B Nazanin
  (`الزم`): the two halves of the glyph are now one letter cluster again.

## 1.1.0 — 2026-12-06

Finishing pass: correctness, packaging, tests and documentation.

### Fixed

* **DOCX headings and titles rendered at body size.**  Every run received the
  default 12–13 pt size, overriding the Heading/Title style.  Heading and
  title runs now inherit the style size (20/16/13.5/… pt, 26 pt title), matching
  the PDF output.
* **Word `Title` style blue rule** is removed, so DOCX and PDF titles match.
* **Landscape documents crashed** (`WD_ORIENT` was not imported).
* **`read-docx` crashed** with `KeyError: '_rtl'` on any document.
* **Page-number round-trip** — `PAGE`/`NUMPAGES` fields are now understood in
  both simple and complex field forms, so `read-docx` produces the right
  `{page} / {total}` format instead of corrupting it, and page-number text no
  longer leaks into the footer text.
* **Footer/page-number overlap** in generated PDFs when both sit in the same
  margin band; they are now stacked with a real gap.
* **PDF stamp alignment** — right-aligned Persian text was placed on the left
  because MuPDF's Story engine resolves `text-align` against block direction.
* **Whitespace-only runs** were rejected by the spec parser, though they are
  meaningful for inline spacing.
* **`read-docx` list detection** now recognises the bullet/number markers the
  writer emits and strips them from the paragraph text.
* **Latin font detection** in `read-docx` now uses `w:ascii` for LTR runs and
  `w:cs` for complex-script runs.
* Font-index cache moved out of the package into the user cache directory;
  bundled fonts moved inside the package so wheels work after installation.
* `python -m virasta` now works (`virasta/__main__.py`), and `parse_spec` is
  exported from the package root.

### Changed

* **PDF text extraction rebuilt.**  `pdf extract` now reconstructs each line
  from glyph boxes (`virasta.text.visual_to_logical`): visual run order is
  converted back to logical order, ZWNJ and Persian digits survive, lam-alef
  ligatures and combining marks are handled, and list markers are tidied.
  Extracted Persian text is now readable instead of mirror-ordered.
* Tables read from DOCX now carry `widths_pct`, RTL direction and the real
  header flag.
* Version bumped to 1.1.0.

### Added

* `pyproject.toml` packaging with a `virasta` console script and bundled font
  data; `requirements.txt`; `.gitignore`.
* Full `README.md` with install, CLI, spec reference and limitations.
* `examples/en_letter.json` (LTR showcase) and `examples/README.md`.
* Pytest suite (64 tests) covering text/bidi, spec validation, DOCX round-trip,
  PDF tools, CLI behaviour and Chrome rendering.
