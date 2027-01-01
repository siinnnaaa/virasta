---
name: virasta
description: Create and edit Word (.docx) and PDF files with the `virasta` CLI (Persian/RTL aware, bundled fonts embedded). Use for any task that produces, fills, converts, merges, splits, stamps, signs, highlights, redacts, watermarks, numbers or reads .docx/.pdf files — instead of writing python-docx or PyMuPDF code.
---

# virasta (ویراستا)

`virasta` is installed on this machine (Python package + command-line tool).
Use it for every Word/PDF task; do not write python-docx, PyMuPDF, ReportLab
or raw OOXML code.

1. **First command of a session:** `virasta guide --brief` (about 35 lines)
   or `virasta guide` (full manual). For one area: `virasta guide md`,
   `docx`, `pdf`, `convert`, `verify`, `new`, `lint`, `mcp`, `spec`.
   Installed `references/*.md` next to this file are the same sections for
   reading without a shell.
2. **Create:** write a `.md` file, then
   `virasta build doc.md -o doc.docx -o doc.pdf`
   (use `--engine lite` when no Chrome/Edge is available). Starter projects:
   `virasta new --list`, `virasta new TEMPLATE -o DIR` (thesis, article,
   ml-paper, ml-paper-fa, letter, cv, report, invoice, proforma, memo, proposal, minutes, sop).
   Folders build recursively: `virasta build DIR -o OUT [--watch]`.
   **Paper metadata:** front matter `authors`/`affiliations`/`abstract`/
   `keywords`/`funding`/`competing_interests`/`data_availability`/`ai_statement`
   (JSON values may span lines); `chapter_numbering: true` gives `۲-۱`
   captions; `glossary`/`abbreviations` add back-matter tables; `columns: 2`
   or `style: journal` gives two-column layout in Chrome/DOCX (lite warns);
   `csl: style.csl` (subset, inline XML allowed; samples `examples/ieee.csl`,
   `apa.csl`) overrides `citation_style`; body paragraphs are justified by
   default (`align: auto`; headings, lists and code stay
   start-aligned; table cells are centred by default); numeric exponents use `<sup>` (`10<sup>6</sup>`, not
   `10^6` or math) and every number beside Latin letters or units (`C8`,
   `SRC10`, `Is=1e-15`, `0.3V`, `10MHz`, `100pF`, `6G`, `10km`) keeps ASCII
   digits in Persian text/tables and Word output (DOCX uses a digit-safe font
   alias); `x^2`, `GF(2^5)`, `Z_7`, `s_{i-2}` and
   `37^(-1)` auto-convert to real superscripts/subscripts, and arithmetic
   (`17 mod 5 = 2`, `37×(-46) + 131 = 85`) stays ordered LTR inside RTL prose; in mixed RTL lines Latin segments render at
   `latin_size_ratio` of the Persian size (default `0.9`; 16 pt → 14.5 pt;
   `1` disables); generated heading/caption numbers keep one digit style at
   every level (`۳`, `۳-۱` in RTL; `3`, `3-1` in LTR); `front_matter_roman: true` or
   `sections:` + `<!-- section: name -->` markers give Roman/arabic page
   sections; `{{index:term}}` markers generate a topic index; `equations: omml`
   (default) writes native Word math for the supported LaTeX subset, falling
   back to an image with a warning (`equations: image` forces images); PDFs
   are tagged by default (`tagged: true`, Chrome full tree / lite basic page
   tags; `verify` warns `pdf_not_tagged` when missing).
   **Rich blocks:** `> [!TIP]`/`[!THEOREM]`/`[!EXAMPLE]`/`[!WARNING]`/… callout
   boxes; fenced `invoice` JSON (invoice/proforma with computed totals and
   amount in words); fenced `chart` JSON (`bar`/`line`/`pie`, needs
   matplotlib; otherwise a table with a warning); fenced `algorithm` JSON
   (numbered `Algorithm N` box with `caption`/`title`, `lines`, `label`,
   cross-referenced with `@label`).  Paper statements also support
   `limitations`, `broader_impact`, `reproducibility` and `code_availability`.
   **Edit Word in place:** `virasta docx outline in.docx` →
   `virasta docx edit in.docx -o out.docx --ops patch.json` (all sections for
   header/footer/page ops; `cell:[row,col]` uses the logical grid for merged
   cells; text boxes/content controls are rejected with a clear message). Review:
   `docx comments`, `docx accept`, `docx reject`, `docx compare`.
   **Back to Markdown:** `virasta read in.docx -o out.md` (or a JSON spec) —
   edits and rebuilds cheaply; embedded images go to `<out>_assets/`, and
   `warnings` lists formatting Markdown cannot express.
   **PDF:** `virasta pdf <info|extract|search|render|redact|highlight|stamp|merge|split|forms|fill|edit|…>`;
   `pdf edit in.pdf -o out.pdf --ops ops.json` chains several ops atomically.
   **Fonts:** Persian defaults to the bundled Vazirmatn on every platform;
   nine more bundled families (Sahel, Samim, Amiri, Lateef, Scheherazade New,
   Lalezar, Rakkas, Jomhuria, Gulzar) and installed fonts such as B Nazanin
   work by name in `font:`; Latin text defaults to Times New Roman (`latin_font:`).
   **Verify:** `virasta verify doc.pdf` (or `doc.md`) checks blank pages,
   margins, overlapping text, fonts, images, captions, alt text, references
   (invalid/missing BibTeX fields, malformed or uncited entries) and missing
   text (also for lite); `--check-doi`
   resolves DOIs online; `--sheet sheet.png` renders a contact sheet to look
   at. Also `virasta pdf info`, `pdf render`, `docx outline`.
3. **One compact JSON line per command.** Exit `0` = ok, `2` = bad input
   (`message` says what to change), `1` = bug. Results go to files (`-o`);
   always report `warnings` to the user. On Windows PowerShell pass JSON via
   `-`, a file or `key=value,key=value`.
4. **Across chat sandboxes (no skill folder):** `virasta prompt` (or
   `virasta prompt --lang fa --task lab-report`) prints a copy-paste
   bootstrap. For tool-calling agents, `virasta mcp` serves these operations
   over MCP stdio; `virasta skill --install` installs this skill for
   OpenCode, Claude Code, Codex, Cursor, Gemini CLI and generic agents.

Tell the user the output paths and any warnings; never claim a file was
created unless the command returned its path.
