---
name: virasta
description: Create and edit Word (.docx) and PDF files with the `virasta` CLI (Persian/RTL aware, fonts embedded). Use for any task that produces, fills, converts, merges, splits, stamps, signs, highlights, redacts, watermarks, numbers or reads .docx/.pdf files - instead of writing python-docx or PyMuPDF code.
---

# virasta

`virasta` is installed on this machine (Python package, command `virasta`).
Use it for every Word/PDF task; do not write document-generation code.

1. Before the first `virasta` command of a session, run `virasta guide` (plain
   Markdown, ~140 lines) and follow it. For a specific area run
   `virasta guide md` (create from Markdown), `virasta guide docx` (edit a
   Word file in place), `virasta guide pdf` (PDF commands) or
   `virasta guide spec` (JSON document spec).
2. Typical flow — create: write a `.md` file, then
   `virasta build doc.md -o doc.docx -o doc.pdf`.
   Edit Word: `virasta docx outline in.docx` → `virasta docx edit in.docx -o out.docx --ops patch.json`.
   PDF: `virasta pdf <info|extract|search|render|redact|highlight|stamp|merge|split|...>`.
3. Every command prints one JSON line; exit code 2 means bad input — read
   `message`, fix, retry once. Output goes to files; verify with
   `pdf render` / `pdf info` / `docx outline`, then tell the user the paths.
