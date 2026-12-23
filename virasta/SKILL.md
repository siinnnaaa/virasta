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
   `docx`, `pdf`, `convert`, `verify`, `spec`. Installed `references/*.md`
   next to this file are the same sections for reading without a shell.
2. **Create:** write a `.md` file, then
   `virasta build doc.md -o doc.docx -o doc.pdf`
   (use `--engine lite` when no Chrome/Edge is available).
   **Edit Word in place:** `virasta docx outline in.docx` →
   `virasta docx edit in.docx -o out.docx --ops patch.json`.
   **PDF:** `virasta pdf <info|extract|search|render|redact|highlight|stamp|merge|split|…>`.
   **Verify:** `virasta pdf info`, `virasta pdf render`, `virasta docx outline`.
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
