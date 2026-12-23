# Contributing to Virasta

Thanks for helping!  Virasta is an **AI-first** toolkit: an AI agent should be
able to create and edit Persian/RTL Word and PDF files with as few tokens and
commands as possible.  Every change should keep that direction.

## Setup

```console
git clone https://github.com/siinnnaaa/virasta
cd virasta
python -m pip install -e ".[dev]"
```

Optional but useful: `pip install matplotlib` (for equations), `pre-commit install`
(ruff + whitespace hooks).

## Tests and checks

```console
python -m pytest -m "not slow" -q -p no:cacheprovider   # fast suite, ~35 s
python -m pytest -q -p no:cacheprovider                 # full suite, needs Chrome/Edge (few minutes)
python -m ruff check virasta tests
```

- Add a test with every behaviour change (`tests/test_refs.py` shows the style
  for the resolver, DOCX fields and the lite/Chrome PDF engines).
- Browser tests skip themselves when no Chromium-based browser is found; Word
  tests skip when Word is not installed.
- Run the smoke test in the local `HANDOFF.md` if you have it, and look at the
  rendered pages (`virasta pdf render out.pdf -o pages/ --dpi 80`) whenever
  layout changes.

## Design rules (do not break)

- **One command, one compact JSON line.**  Results go to files (`-o`); stdout
  is a short summary only.  No verbose logs, no interactive prompts.
- **Errors say what to change**: exit `2` with a `message` that names the
  option, block or Markdown line.
- **`warnings`** means the file was produced but something was substituted
  (fallback font, unscaled text, unknown reference, missing citation key,
  equation without matplotlib) — never hide it.
- **One resolver, three writers.**  Captions, labels, TOC, equations,
  citations and heading numbers are resolved in `virasta/refs.py`; the DOCX,
  Chrome HTML and lite engines only read the resolved spec.  A new generated
  part must work in all three.
- **Keep the manual in sync.**  `virasta/AGENT_GUIDE.md` is what AI users see
  via `virasta guide`; update it with `SPEC_REFERENCE.md`, `README.md`,
  `CHANGELOG.md` and `virasta/version.py` whenever a command or key changes.
- **Do not add proprietary assets.**  Bundled fonts must be redistributable
  (SIL OFL or similar) with their licence text.
- **No internal notes in public files.**  Personal paths, scratch files and
  local handoff notes stay out of git.

## Commits and pull requests

- Small, focused commits; write what changed and why in the message.
- Keep the working tree clean of build output (`*.egg-info`, `build/`,
  `examples/output/` are ignored).
- PRs should pass the fast suite and ruff; the CI workflow runs both on
  Windows and Ubuntu on every push, plus the full Chrome suite on Ubuntu.
  The macOS fast suite runs on manual workflow dispatch (GitHub's hosted macOS
  arm64 runners are frequently unavailable to public repositories).

## Public repository rules

Be kind and constructive; participation follows `CODE_OF_CONDUCT.md`.
Security problems go through the private channel in `SECURITY.md`, not a
public issue.
