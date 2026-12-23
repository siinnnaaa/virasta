# Quickstart

## Install

```console
pip install "git+https://github.com/siinnnaaa/virasta"
virasta --version
virasta guide --brief
```

Optional: `pip install matplotlib` to typeset LaTeX equations
(`pip install "virasta[math]"` from PyPI once published).

## Markdown in, DOCX + PDF out

Create `report.md`:

```markdown
---
title: گزارش‌کار آزمایشگاه مخابرات
author: نام دانشجو
rtl: true
toc: true
heading_numbers: true
refs: refs.bib
---

# هدف آزمایش {#aim}

مطابق @fig-1 و [@proakis2008].

![منحنی BER](img/ber.png){width=110mm #fig-1}

$$ P_b = Q\left(\sqrt{\frac{2E_b}{N_0}}\right) $$
```

Then:

```console
virasta build report.md -o report.docx -o report.pdf
```

Every command prints one compact JSON line; read `warnings` and fix anything
it reports.  `--engine lite` builds a PDF without Chrome/Edge.

## Check and polish the result

```console
virasta lint report.md                 # Persian copy-editing issues
virasta lint report.md --fix -o clean.md
virasta stats report.md                # words, figures, tables, citations
virasta pdf info report.pdf
virasta pdf render report.pdf -o pages/ --dpi 80
virasta docx outline report.docx
```

## For AI agents

- `virasta prompt` / `virasta prompt --lang fa --task lab-report` — a
  copy-paste instruction for a browser chat with a Python sandbox.
- `virasta skill --install [--format claude,codex,cursor,gemini,opencode,agents]`
  — installs the standard skill with generated `references/*.md`.
- `virasta mcp` — MCP stdio server for tool-calling clients.

See the [full README](https://github.com/siinnnaaa/virasta/blob/main/README.md)
for every front-matter key, command and example.
