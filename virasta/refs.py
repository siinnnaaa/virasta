"""Resolve captions, cross references, citations, TOC entries and equations.

Everything that needs to see the whole document at once lives here.  The
pass runs once at the end of :func:`virasta.model.parse_spec` and rewrites
the document in place:

* figures, tables and equations get sequential numbers, caption labels and
  an anchor id (``fig-1``, ``tbl-1``, ``eq-1`` unless the author named one);
* ``@label`` cross references and ``[@key]`` citations become text;
* ``$...$`` / ``$$...$$`` LaTeX becomes small cached PNG images;
* headings are numbered, given anchors, and the table of contents / list of
  figures / list of tables / bibliography blocks are inserted.

The writers (DOCX, HTML/Chrome and the browser-free lite engine) only see the
resolved spec, so all three outputs agree on every number.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import csl as csl_lib
from .model import (
    AlgorithmBlock,
    CALLOUT_VARIANTS,
    ChartBlock,
    DocumentSpec,
    EquationBlock,
    ImageBlock,
    IndexBlock,
    IndexEntry,
    PageBreakBlock,
    Run,
    SectionBreakBlock,
    SpecError,
    TableBlock,
    TextBlock,
    TocBlock,
    TocEntry,
)
from .text import to_persian_digits

_PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")


# ---------------------------------------------------------------------------
# Labels and digit policy
# ---------------------------------------------------------------------------


def labels_for(spec: DocumentSpec) -> dict[str, str]:
    """Caption templates with language defaults filled in."""
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    defaults = {
        "figure": "شکل {n}" if rtl else "Figure {n}",
        "table": "جدول {n}" if rtl else "Table {n}",
        "equation": "معادله {n}" if rtl else "Equation {n}",
        "algorithm": "الگوریتم {n}" if rtl else "Algorithm {n}",
        "toc": "فهرست مطالب" if rtl else "Contents",
        "list_of_figures": "فهرست شکل‌ها" if rtl else "List of Figures",
        "list_of_tables": "فهرست جدول‌ها" if rtl else "List of Tables",
        "references": "مراجع" if rtl else "References",
        "footnotes": "پانویس" if rtl else "Footnotes",
        "abstract": "چکیده" if rtl else "Abstract",
        "keywords": "واژگان کلیدی" if rtl else "Keywords",
        "declarations": "بیانیه‌ها" if rtl else "Declarations",
        "glossary": "واژه‌نامه" if rtl else "Glossary",
        "abbreviations": "فهرست اختصارات" if rtl else "List of Abbreviations",
        "index": "نمایه" if rtl else "Index",
    }
    for key, value in spec.labels.items():
        if value:
            defaults[key] = value
    return defaults


_DECLARATION_LABELS = {
    "funding": ("تأمین مالی", "Funding"),
    "competing_interests": ("تعارض منافع", "Competing interests"),
    "data_availability": ("دسترس‌پذیری داده و کد", "Data and code availability"),
    "author_contributions": ("سهم نویسندگان", "Author contributions"),
    "acknowledgements": ("قدردانی", "Acknowledgements"),
    "ai_statement": ("استفاده از هوش مصنوعی", "AI use statement"),
    "ethics": ("ملاحظات اخلاقی", "Ethics statement"),
    "limitations": ("محدودیت‌ها", "Limitations"),
    "broader_impact": ("پیامدهای گسترده", "Broader impact"),
    "reproducibility": ("بازتولیدپذیری", "Reproducibility"),
    "code_availability": ("دسترس‌پذیری کد", "Code availability"),
    "license": ("مجوز", "License"),
}


def callout_style(variant: str | None, *, rtl: bool = True,
                  title: str | None = None) -> tuple[str, str, str]:
    """``(title, background, border)`` colours for a callout block."""
    key = (variant or "note").lower()
    fa, en, bg, border = CALLOUT_VARIANTS.get(key, CALLOUT_VARIANTS["note"])
    return (title or (fa if rtl else en)), bg, border


def declaration_label(key: str, *, rtl: bool = True) -> str:
    """Human label for a paper/report declaration key."""
    pair = _DECLARATION_LABELS.get(str(key).strip().lower())
    if pair:
        return pair[0] if rtl else pair[1]
    return str(key).replace("_", " ").strip().title()


def localize_digits(spec: DocumentSpec, text: str) -> str:
    """Apply the document digit policy (``digits: fa|en|auto``)."""
    mode = spec.normalization.digits
    if mode == "en":
        return text
    if mode == "fa" or (mode is None and spec.page.rtl):
        return to_persian_digits(text)
    return text


def caption_label(spec: DocumentSpec, kind: str, number: int | str | None,
                  labels: dict[str, str] | None = None) -> str:
    """``شکل ۱`` / ``Figure 1`` for a figure, table or equation number."""
    if number is None:
        return ""
    labels = labels or labels_for(spec)
    template = labels.get(kind, "{n}")
    return template.replace("{n}", localize_digits(spec, str(number)))


def caption_text(spec: DocumentSpec, kind: str, number: int | str | None,
                 caption: str | None, labels: dict[str, str] | None = None):
    """``(label, caption)``: the rendered bold label and the caption body."""
    label = caption_label(spec, kind, number, labels)
    return label, (caption or "").strip()


# ---------------------------------------------------------------------------
# LaTeX -> PNG via matplotlib (an optional dependency)
# ---------------------------------------------------------------------------


def _eq_dir() -> Path:
    directory = Path(tempfile.gettempdir()) / "virasta-eq"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def render_latex_png(latex: str, fontsize: float = 14.0,
                     dpi: int = 300) -> tuple[str, float, float]:
    """Render *latex* with matplotlib mathtext; return ``(path, w_mm, h_mm)``.

    Raises ``ImportError`` when matplotlib is not installed and ``ValueError``
    when mathtext rejects the source; callers degrade to plain text with a
    warning.  Results are cached by content in the system temp folder.
    """
    source = latex.strip()
    if source.startswith("$$") and source.endswith("$$") and len(source) > 4:
        source = source[2:-2].strip()
    if source.startswith("$") and source.endswith("$") and len(source) > 2:
        source = source[1:-1].strip()
    key = hashlib.sha256(
        f"{dpi}|{fontsize}|{source}".encode("utf-8")).hexdigest()[:24]
    out = _eq_dir() / f"eq-{key}.png"
    if not out.exists():
        import matplotlib
        matplotlib.use("Agg", force=False)
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        fig = Figure(figsize=(0.1, 0.1))
        FigureCanvasAgg(fig)
        fig.patch.set_facecolor("white")
        fig.text(0, 0, f"${source}$", fontsize=fontsize, color="black")
        tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp.png")
        try:
            fig.savefig(str(tmp), dpi=dpi, bbox_inches="tight",
                        pad_inches=0.03, facecolor="white")
            os.replace(tmp, out)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    from PIL import Image

    with Image.open(out) as im:
        width_px, height_px = im.size
        dpi_x = im.info.get("dpi", (dpi, dpi))[0] or dpi
    return str(out), width_px / float(dpi_x) * 25.4, height_px / float(dpi_x) * 25.4


# ---------------------------------------------------------------------------
# BibTeX (the subset that academic reports use)
# ---------------------------------------------------------------------------


def parse_bibtex(text: str,
                 warnings: list[str] | None = None) -> dict[str, dict[str, str]]:
    """Parse ``@type{key, field = {value}, ...}`` entries into a dict.

    Handles braced, quoted and bare values, nested braces and ``@comment`` /
    ``@string`` / ``@preamble`` blocks (ignored).  A malformed entry is skipped
    rather than failing the whole document.  A duplicate citation key keeps
    the later entry and appends a message to *warnings* when given.
    """
    entries: dict[str, dict[str, str]] = {}
    i, n = 0, len(text)
    while True:
        at = text.find("@", i)
        if at < 0:
            break
        j = at + 1
        while j < n and (text[j].isalnum() or text[j] in "_-"):
            j += 1
        etype = text[at + 1:j].strip().lower()
        while j < n and text[j].isspace():
            j += 1
        if j >= n or text[j] not in "{(":
            i = j + 1
            continue
        opener = text[j]
        closer = "}" if opener == "{" else ")"
        if etype in ("comment", "string", "preamble"):
            depth, j = 1, j + 1
            while j < n and depth:
                if text[j] == opener:
                    depth += 1
                elif text[j] == closer:
                    depth -= 1
                j += 1
            i = j
            continue
        j += 1
        comma = text.find(",", j)
        if comma < 0:
            break
        key = text[j:comma].strip()
        j = comma + 1
        fields: dict[str, str] = {}
        while j < n:
            while j < n and (text[j].isspace() or text[j] == ","):
                j += 1
            if j >= n:
                break
            if text[j] == closer:
                j += 1
                break
            k = j
            while j < n and (text[j].isalnum() or text[j] in "_-:"):
                j += 1
            name = text[k:j].strip().lower()
            while j < n and text[j].isspace():
                j += 1
            if j >= n or text[j] != "=":
                if j < n and text[j] in ",{}":
                    j += 1
                else:
                    j += 1
                continue
            j += 1
            while j < n and text[j].isspace():
                j += 1
            if j < n and text[j] == "{":
                depth, start = 1, j + 1
                j += 1
                while j < n and depth:
                    if text[j] == "{":
                        depth += 1
                    elif text[j] == "}":
                        depth -= 1
                    j += 1
                value = text[start:j - 1]
            elif j < n and text[j] == '"':
                start = j + 1
                j += 1
                while j < n and text[j] != '"':
                    j += 1
                value = text[start:j]
                j += 1
            else:
                start = j
                while j < n and text[j] not in ",}" + closer:
                    j += 1
                value = text[start:j]
            value = re.sub(r"\s+", " ", value.replace("{", "").replace("}", "")).strip()
            if name:
                fields[name] = value
        if (key and etype not in ("comment", "string", "preamble")
                and fields):
            fields.setdefault("type", etype)
            if key in entries and warnings is not None:
                warnings.append(
                    f"duplicate citation key '{key}' in the BibTeX file; "
                    "the later entry is used")
            entries[key] = fields
        i = j
    return entries


def _is_persian(text: str) -> bool:
    return bool(_PERSIAN_RE.search(text or ""))


def _author_list(entry: dict[str, str]) -> list[str]:
    raw = entry.get("author") or entry.get("editor") or ""
    return [part.strip() for part in re.split(r"\s+and\s+", raw) if part.strip()]


def _format_author(name: str) -> str:
    name = name.strip()
    if not name:
        return ""
    if _is_persian(name):
        return name
    if "," in name:
        last, first = [p.strip() for p in name.split(",", 1)]
    else:
        parts = name.split()
        if len(parts) == 1:
            return name
        last, first = parts[-1], " ".join(parts[:-1])
    initials = " ".join(token[0].upper() + "." for token in re.split(r"[\s\-]+", first)
                        if token)
    return f"{initials} {last}".strip()


def _format_authors(entry: dict[str, str]) -> str:
    authors = [_format_author(a) for a in _author_list(entry)]
    authors = [a for a in authors if a]
    if not authors:
        return ""
    if len(authors) == 1:
        return authors[0]
    if len(authors) == 2:
        joiner = " و " if _is_persian(authors[0]) else " and "
        return joiner.join(authors)
    joiner = "، " if _is_persian(authors[0]) else ", "
    tail = " و " if _is_persian(authors[0]) else ", and "
    return joiner.join(authors[:-1]) + tail + authors[-1]


def _surname(name: str) -> str:
    name = name.strip()
    if not name:
        return ""
    if _is_persian(name):
        if "،" in name:
            return name.split("،", 1)[0].strip()
        return name.split()[-1]
    if "," in name:
        return name.split(",", 1)[0].strip()
    return name.split()[-1]


def format_reference(entry: dict[str, str], number: int | None = None,
                     digits=None) -> str:
    """One bibliography entry in a compact IEEE-like style."""
    etype = (entry.get("type") or "misc").lower()
    authors = _format_authors(entry)
    title = entry.get("title", "").strip()
    year = entry.get("year", "").strip()
    pages = entry.get("pages", "").strip().replace("--", "–")
    volume = entry.get("volume", "").strip()
    issue = entry.get("number", "").strip()
    publisher = entry.get("publisher", entry.get("institution", "")).strip()
    journal = entry.get("journal", entry.get("journaltitle", "")).strip()
    booktitle = entry.get("booktitle", "").strip()
    url = entry.get("url", entry.get("doi", "")).strip()
    edition = entry.get("edition", "").strip()

    parts: list[str] = []
    if authors:
        parts.append(authors)
    if etype in ("article",):
        if title:
            parts.append(f'"{title}"')
        if journal:
            parts.append(journal)
        if volume:
            parts.append(f"vol. {volume}")
        if issue:
            parts.append(f"no. {issue}")
        if pages:
            parts.append(f"pp. {pages}")
    elif etype in ("inproceedings", "conference", "incollection"):
        if title:
            parts.append(f'"{title}"')
        parts.append("in " + (booktitle or "Proceedings"))
        if pages:
            parts.append(f"pp. {pages}")
    elif etype in ("book", "booklet", "manual"):
        if title:
            text = title if _is_persian(title) else f"{title}"
            if edition:
                text += f", {edition}"
            parts.append(text)
        if publisher:
            parts.append(publisher)
    elif etype in ("phdthesis", "mastersthesis", "thesis"):
        if title:
            parts.append(f'"{title}"')
        parts.append(entry.get("type", "thesis") + " thesis")
        school = entry.get("school", "").strip()
        if school:
            parts.append(school)
    elif etype in ("techreport", "report"):
        if title:
            parts.append(f'"{title}"')
        if publisher:
            parts.append(publisher)
    else:
        if title:
            parts.append(f'"{title}"')
        if publisher:
            parts.append(publisher)
        if url and etype in ("online", "electronic", "website", "misc"):
            parts.append(f"[Online]. Available: {url}")
    if year:
        # The year is normally the last item; for online sources a URL may
        # follow it, so keep the order readable.
        if url and etype in ("online", "electronic", "website", "misc"):
            parts.insert(len(parts) - (1 if parts and parts[-1].startswith("[Online]") else 0), year)
        else:
            parts.append(year)
    if url and etype not in ("online", "electronic", "website", "misc"):
        parts.append(url)
    text = ", ".join(p for p in parts if p)
    if text and not text.endswith((".", "?", "!")):
        text += "."
    if number is not None:
        num = str(number)
        if digits is not None:
            num = digits(num)
        text = f"[{num}] {text}"
    return text


def _format_authors_apa(entry: dict[str, str]) -> str:
    authors = [_format_author(a) for a in _author_list(entry)]
    authors = [a for a in authors if a]
    if not authors:
        return ""
    if len(authors) == 1:
        return authors[0]
    if len(authors) == 2:
        return f"{authors[0]} & {authors[1]}"
    return ", ".join(authors[:-1]) + f", & {authors[-1]}"


def _format_reference_vancouver(entry: dict[str, str],
                                number: int | None = None, digits=None) -> str:
    authors = ", ".join(_format_author(a) for a in _author_list(entry)
                        if _format_author(a))
    title = entry.get("title", "").strip()
    year = entry.get("year", "").strip()
    journal = entry.get("journal", entry.get("journaltitle", "")).strip()
    volume = entry.get("volume", "").strip()
    issue = entry.get("number", "").strip()
    pages = entry.get("pages", "").strip().replace("--", "–")
    if not authors:
        authors = title
        title = ""
    parts = []
    if authors:
        parts.append(authors.rstrip(".") + ".")
    if title:
        parts.append(title.rstrip(".") + ".")
    if journal:
        parts.append(journal.rstrip(".") + ".")
    tail = year
    if volume:
        tail += f";{volume}"
        if issue:
            tail += f"({issue})"
    if pages:
        tail += f":{pages}." if tail else f"{pages}."
    elif tail and not tail.endswith("."):
        tail += "."
    if tail:
        parts.append(tail)
    url = entry.get("url", "").strip()
    if url:
        parts.append(url)
    text = " ".join(parts)
    if number is not None:
        num = str(number)
        if digits:
            num = digits(num)
        text = f"[{num}] {text}"
    return text


def _format_reference_apa(entry: dict[str, str]) -> str:
    authors = _format_authors_apa(entry)
    year = entry.get("year", "n.d.").strip() or "n.d."
    title = entry.get("title", "").strip()
    journal = entry.get("journal", entry.get("journaltitle", "")).strip()
    volume = entry.get("volume", "").strip()
    issue = entry.get("number", "").strip()
    pages = entry.get("pages", "").strip().replace("--", "–")
    parts = []
    if authors:
        parts.append(f"{authors} ({year}).")
    else:
        parts.append(f"({year}).")
    if title:
        parts.append(title.rstrip(".") + ".")
    if journal:
        loc = journal
        if volume:
            loc += f", {volume}"
            if issue:
                loc += f"({issue})"
        if pages:
            loc += f", {pages}"
        parts.append(loc.rstrip(".") + ".")
    elif entry.get("publisher"):
        parts.append(entry["publisher"].strip().rstrip(".") + ".")
    url = entry.get("url", entry.get("doi", "")).strip()
    if url:
        parts.append(url)
    return " ".join(parts)


def _cite_author_year(key: str, entry: dict[str, str], *, apa: bool = False) -> str:
    authors = _author_list(entry)
    if not authors:
        name = _surname(entry.get("title", "") or key) or key
    elif len(authors) == 1:
        name = _surname(authors[0])
    elif len(authors) == 2:
        sep = " & " if (apa or not _is_persian(authors[0])) else " و "
        name = _surname(authors[0]) + sep + _surname(authors[1])
    else:
        tail = " et al." if (apa or not _is_persian(authors[0])) else " و همکاران"
        name = _surname(authors[0]) + tail
    year = entry.get("year", "n.d.").strip() or "n.d."
    if apa and _is_persian(name):
        return f"{name}، {year}"
    return f"{name}, {year}"


# ---------------------------------------------------------------------------
# The resolver
# ---------------------------------------------------------------------------


@dataclass
class _Target:
    kind: str
    number: int | str | None
    title: str


def _parse_cite(raw: str) -> list[tuple[str, str | None, str]]:
    """``"@a; @b, p. 3"`` -> ``[(key, locator, original_piece), ...]``."""
    out = []
    for piece in raw.split(";"):
        piece = piece.strip()
        if not piece:
            continue
        body = piece[1:] if piece.startswith("@") else piece
        key, sep, loc = body.partition(",")
        out.append((key.strip(), loc.strip() if sep and loc.strip() else None,
                    piece))
    return out


def resolve_document(spec: DocumentSpec) -> list[str]:
    """Number captions, resolve references/citations and insert generated
    blocks.  Returns warnings and modifies *spec* in place."""
    warnings: list[str] = []
    labels = labels_for(spec)
    spec.cited_keys.clear()

    targets: dict[str, _Target] = {}
    used_ids: set[str] = set()

    def unique_id(preferred: str) -> str:
        candidate = preferred
        suffix = 2
        while candidate in used_ids:
            candidate = f"{preferred}-{suffix}"
            suffix += 1
        used_ids.add(candidate)
        return candidate

    def register(block, preferred: str, info: _Target) -> str:
        if preferred in targets or preferred in used_ids:
            fixed = unique_id(preferred)
            warnings.append(
                f"duplicate label '{preferred}'; the later {info.kind} uses "
                f"'{fixed}' instead")
            block.label = fixed
            shared = fixed
        else:
            shared = unique_id(preferred)
            block.label = shared
        targets[shared] = info
        return shared

    # -- 0. data charts -> image (or a data table when matplotlib is absent)
    if any(isinstance(b, ChartBlock) for b in spec.blocks):
        from .charts import chart_table_rows, render_chart_png
        converted = []
        chart_warned = False
        for block in spec.blocks:
            if not isinstance(block, ChartBlock):
                converted.append(block)
                continue
            caption = block.caption if block.caption is not None else block.title
            try:
                path, width, height = render_chart_png(
                    block.chart_type, block.labels, block.series,
                    title=block.title, x_label=block.x_label,
                    y_label=block.y_label)
            except ImportError:
                if not chart_warned:
                    warnings.append(
                        "charts are shown as data tables: install matplotlib "
                        "for chart images (pip install \"virasta[math]\")")
                chart_warned = True
                converted.append(TableBlock(
                    rows=chart_table_rows(block.labels, block.series),
                    header=True, numbered=False))
                continue
            except Exception as exc:
                warnings.append(
                    f"chart could not be rendered ({exc}); shown as a data table")
                converted.append(TableBlock(
                    rows=chart_table_rows(block.labels, block.series),
                    header=True, numbered=False))
                continue
            converted.append(ImageBlock(
                path=path,
                width_mm=block.width_mm or width,
                height_mm=block.height_mm or height,
                caption=caption,
                label=block.label,
                alt=block.alt or caption or block.title,
                numbered=block.numbered))
        spec.blocks = converted

    # -- 1. number figures, tables and equations ---------------------------
    fig_no = tbl_no = eq_no = alg_no = 0
    chapter = 0
    figures: list[tuple[str, str]] = []
    tables: list[tuple[str, str]] = []
    new_blocks = []
    eq_failed = False

    def scoped(counter: int) -> int | str:
        if spec.chapter_numbering:
            return f"{chapter or 1}-{counter}"
        return counter

    def scoped_label(kind: str, counter: int) -> str:
        if spec.chapter_numbering:
            return f"{kind}-{chapter or 1}-{counter}"
        return f"{kind}-{counter}"

    for block in spec.blocks:
        if (isinstance(block, TextBlock) and block.kind == "heading"
                and (block.level or 1) == 1 and not block.unnumbered):
            chapter += 1
            if spec.chapter_numbering:
                fig_no = tbl_no = eq_no = alg_no = 0
            new_blocks.append(block)
            continue
        if isinstance(block, ImageBlock):
            if block.caption and block.numbered:
                fig_no += 1
                number = scoped(fig_no)
                block.number = number
                label = register(block, block.label or scoped_label("fig", fig_no),
                                 _Target("figure", number, block.caption))
                figures.append((label, f"{caption_label(spec, 'figure', number, labels)}: {block.caption}"))
            elif block.label:
                block.label = unique_id(block.label)
            new_blocks.append(block)
        elif isinstance(block, TableBlock):
            if block.caption and block.numbered:
                tbl_no += 1
                number = scoped(tbl_no)
                block.number = number
                label = register(block, block.label or scoped_label("tbl", tbl_no),
                                 _Target("table", number, block.caption))
                tables.append((label, f"{caption_label(spec, 'table', number, labels)}: {block.caption}"))
            elif block.label:
                block.label = unique_id(block.label)
            new_blocks.append(block)
        elif isinstance(block, AlgorithmBlock):
            if block.numbered:
                alg_no += 1
                number = scoped(alg_no)
                block.number = number
                register(block, block.label or scoped_label("alg", alg_no),
                         _Target("algorithm", number, block.caption or ""))
            elif block.label:
                block.label = unique_id(block.label)
            new_blocks.append(block)
        elif isinstance(block, EquationBlock):
            if block.numbered:
                eq_no += 1
                number = scoped(eq_no)
                block.number = number
                register(block, block.label or scoped_label("eq", eq_no),
                         _Target("equation", number, block.latex))
            elif block.label:
                block.label = unique_id(block.label)
            if block.path is None:
                try:
                    path, width, height = render_latex_png(block.latex, fontsize=14.0)
                    block.path = path
                    block.width_mm = width
                    block.height_mm = height
                except ImportError:
                    if not eq_failed:
                        warnings.append(
                            "equations were written as plain text: install "
                            "matplotlib for typeset formulas (pip install "
                            "\"virasta[math]\")")
                    eq_failed = True
                    new_blocks.append(TextBlock(
                        kind="paragraph", text=block.latex,
                        runs=[Run(text=block.latex)], align="center",
                        direction="ltr"))
                    continue
                except Exception as exc:
                    warnings.append(
                        f"equation could not be typeset ({exc}); written as "
                        f"plain text: {block.latex[:60]}")
                    new_blocks.append(TextBlock(
                        kind="paragraph", text=block.latex,
                        runs=[Run(text=block.latex)], align="center",
                        direction="ltr"))
                    continue
            new_blocks.append(block)
        else:
            new_blocks.append(block)
    spec.blocks = new_blocks

    # -- 2. references, citations, footnotes and inline math ---------------
    cited_order: list[str] = []
    cite_numbers: dict[str, int] = {}
    footnote_order: list[str] = []
    footnote_numbers: dict[str, int] = {}
    warned_refs: set[str] = set()
    warned_cites: set[str] = set()
    citations_seen = False
    math_failed = False
    csl_style = spec.csl_style
    csl_numbers: dict[str, int] = {}
    if csl_style is not None and spec.references:
        pre_cited: list[str] = []
        for block in spec.blocks:
            if not isinstance(block, TextBlock):
                continue
            for run in block.runs:
                if not run.cite:
                    continue
                for key, _locator, _piece in _parse_cite(run.cite.strip()):
                    if key in spec.references and key not in pre_cited:
                        pre_cited.append(key)
        csl_order = csl_lib.bibliography_order(
            csl_style, spec.references, pre_cited)
        csl_numbers = {key: index for index, key in enumerate(csl_order, 1)}

    def resolve_runs(runs: list[Run]) -> None:
        nonlocal citations_seen, math_failed
        for run in runs:
            if run.math:
                math_source = run.math
                try:
                    path, width, height = render_latex_png(math_source, fontsize=11.0)
                    run.image = path
                    run.width_mm = width
                    run.height_mm = height
                    run.omml_tex = math_source
                    run.text = ""
                    run.math = None
                except Exception as exc:
                    if not math_failed:
                        warnings.append(
                            "inline equations could not be typeset "
                            f"({exc}); they are shown as text")
                    math_failed = True
                    run.text = f"${run.math}$"
                    run.math = None
            if run.ref:
                target = targets.get(run.ref)
                if target is None:
                    if run.ref not in warned_refs:
                        warned_refs.add(run.ref)
                        warnings.append(
                            f"unknown reference '@{run.ref}': no figure, table "
                            "or equation has that label")
                    run.text = "@" + run.ref
                else:
                    run.text = caption_label(spec, target.kind, target.number, labels)
                run.ref = None
            if run.cite:
                citations_seen = True
                raw = run.cite.strip()
                if not spec.references:
                    warnings.append(
                        f"citation [@{raw.lstrip('@').split(';')[0].strip()}] has no "
                        "references; add 'refs: refs.bib' to the front matter or "
                        "a \"references\" object to the spec")
                    run.text = "[@" + raw + "]"
                    run.cite = None
                    continue
                items = _parse_cite(raw)
                valid: list[tuple[str, str | None]] = []
                for key, locator, _piece in items:
                    if key in spec.references:
                        valid.append((key, locator))
                    elif key not in warned_cites:
                        warned_cites.add(key)
                        warnings.append(
                            f"citation key '{key}' is not in the references")
                if not valid:
                    run.text = "[@" + raw + "]"
                    run.cite = None
                    continue
                for key, _locator in valid:
                    if key not in spec.cited_keys:
                        spec.cited_keys.append(key)
                if csl_style is not None:
                    for key, _locator in valid:
                        if key not in cited_order:
                            cited_order.append(key)
                    rendered = csl_lib.format_citation(csl_style, [
                        {"entry": spec.references[key],
                         "number": csl_numbers.get(key),
                         "locator": locator}
                        for key, locator in valid])
                    run.text = localize_digits(spec, rendered)
                    run.cite = None
                    continue
                if spec.citation_style in ("author-year", "apa"):
                    apa = spec.citation_style == "apa"
                    pieces = []
                    for key, locator in valid:
                        text = _cite_author_year(key, spec.references[key], apa=apa)
                        if locator:
                            text += (("، " if _is_persian(text) else ", ") + locator)
                        pieces.append(text)
                    sep = "; " if (apa or not any(_is_persian(p) for p in pieces)) else "؛ "
                    rendered = "(" + sep.join(pieces) + ")"
                    run.text = localize_digits(spec, rendered)
                else:
                    nums = []
                    for key, locator in valid:
                        if key not in cite_numbers:
                            cite_numbers[key] = len(cite_numbers) + 1
                            cited_order.append(key)
                        n = cite_numbers[key]
                        nums.append(f"{n} {locator}" if locator else str(n))
                    run.text = "[" + localize_digits(spec, ", ".join(nums)) + "]"
                run.cite = None
            if run.footnote:
                key = run.footnote
                run.footnote = None
                if key not in spec.footnotes:
                    warnings.append(
                        f"footnote [^{key}] has no definition; add a line "
                        f"'[^{key}]: ...' to the Markdown")
                    run.text = "[^" + key + "]"
                else:
                    if key not in footnote_numbers:
                        footnote_numbers[key] = len(footnote_numbers) + 1
                        footnote_order.append(key)
                    run.text = localize_digits(spec, str(footnote_numbers[key]))
                    run.superscript = True

    for block in spec.blocks:
        if isinstance(block, TextBlock):
            resolve_runs(block.runs)

    # -- 2b. footnotes section ---------------------------------------------
    if footnote_order:
        title = labels["footnotes"]
        spec.blocks.append(TextBlock(
            kind="heading", level=1, text=title, runs=[Run(text=title)],
            unnumbered=True))
        size = max(8.0, spec.defaults.size_pt - 1.5)
        for key in footnote_order:
            marker = localize_digits(spec, str(footnote_numbers[key]))
            text = f"{marker} {spec.footnotes[key]}"
            spec.blocks.append(TextBlock(
                kind="paragraph", text=text, runs=[Run(text=text)],
                size_pt=size, indent_left_mm=6, indent_first_mm=-6,
                space_after_pt=2))

    # -- 2c. declarations (funding, competing interests, data, AI, ...) ----
    if spec.statements:
        rtl_doc = spec.page.rtl or spec.defaults.direction == "rtl"
        title = labels["declarations"]
        spec.blocks.append(TextBlock(
            kind="heading", level=1, text=title, runs=[Run(text=title)],
            unnumbered=True))
        for key, text in spec.statements.items():
            if not text.strip():
                continue
            label = declaration_label(key, rtl=rtl_doc)
            body_runs = [Run(text=label + ": ", bold=True), Run(text=text)]
            spec.blocks.append(TextBlock(
                kind="paragraph", text=label + ": " + text, runs=body_runs,
                space_after_pt=4))

    # -- 3. bibliography ---------------------------------------------------
    if spec.references:
        keys = list(spec.references)
        title = labels["references"]
        spec.blocks.append(TextBlock(
            kind="heading", level=1, text=title, runs=[Run(text=title)],
            unnumbered=True))
        if csl_style is not None:
            order = csl_lib.bibliography_order(
                csl_style, spec.references, cited_order)
            numbers = {key: index for index, key in enumerate(order, 1)}
            for key in order:
                text = csl_lib.format_bibliography_entry(
                    csl_style, key, spec.references[key], numbers.get(key))
                spec.blocks.append(TextBlock(
                    kind="paragraph", text=text, runs=[Run(text=text)],
                    indent_left_mm=8, indent_first_mm=-8, space_after_pt=4))
        else:
            numeric_style = spec.citation_style in ("numeric", "vancouver")
            if numeric_style:
                order = [k for k in cited_order if k in spec.references]
                order += sorted(k for k in keys if k not in cite_numbers)
            else:
                order = sorted(keys, key=lambda k: (
                    _surname((_author_list(spec.references[k]) or [""])[0]),
                    spec.references[k].get("year", ""), k))
            digit_fn = (lambda t: localize_digits(spec, t)) if numeric_style else None
            for index, key in enumerate(order, 1):
                entry = spec.references[key]
                number = index if numeric_style else None
                if spec.citation_style == "apa":
                    text = _format_reference_apa(entry)
                elif spec.citation_style == "vancouver":
                    text = _format_reference_vancouver(entry, number=number, digits=digit_fn)
                else:
                    text = format_reference(entry, number=number, digits=digit_fn)
                spec.blocks.append(TextBlock(
                    kind="paragraph", text=text, runs=[Run(text=text)],
                    indent_left_mm=8, indent_first_mm=-8, space_after_pt=4))

    # -- 3b. glossary and abbreviations ------------------------------------
    rtl_back = spec.page.rtl or spec.defaults.direction == "rtl"
    for kind, entries, header in (
        ("glossary", spec.glossary,
         ["واژه", "تعریف"] if rtl_back else ["Term", "Definition"]),
        ("abbreviations", spec.abbreviations,
         ["اختصار", "معنی"] if rtl_back else ["Abbreviation", "Meaning"]),
    ):
        if not entries:
            continue
        title = labels[kind]
        key_a, key_b = (("short", "long") if kind == "abbreviations"
                        else ("term", "definition"))
        spec.blocks.append(TextBlock(
            kind="heading", level=1, text=title, runs=[Run(text=title)],
            unnumbered=True))
        rows = [header] + [[entry.get(key_a, ""), entry.get(key_b, "")]
                           for entry in entries]
        spec.blocks.append(TableBlock(rows=rows, header=True, numbered=False))

    # -- 4. headings: numbering, anchors, TOC source -----------------------
    counters = [0] * 7
    headings: list[tuple[int, str, str]] = []
    heading_index = 0
    for block in spec.blocks:
        if not (isinstance(block, TextBlock) and block.kind == "heading"):
            continue
        level = min(max(block.level or 1, 1), 6)
        if (spec.heading_numbers and level <= spec.heading_number_depth
                and not block.unnumbered):
            counters[level] += 1
            for deeper in range(level + 1, 7):
                counters[deeper] = 0
            number = localize_digits(
                spec, "-".join(str(counters[i] or 1) for i in range(1, level + 1)))
            block.number = number
            prefix = Run(text=number + " ", preserve_digits=True)
            if block.runs:
                block.runs.insert(0, prefix)
            else:
                block.runs = [prefix]
            block.text = number + " " + (block.text or "")
        heading_index += 1
        preferred = block.label or f"sec-{heading_index}"
        block.label = unique_id(preferred)
        title = block.text or "".join(r.text for r in block.runs)
        headings.append((level, title, block.label))

    # -- 5. insert TOC / lists of figures and tables -----------------------
    generated: list = []
    if spec.toc:
        entries = [TocEntry(level=min(level, spec.toc_levels), title=title, anchor=anchor)
                   for level, title, anchor in headings
                   if level <= spec.toc_levels]
        if entries:
            generated.append(TocBlock(entries=entries, title=labels["toc"], kind="toc"))
    if spec.list_of_figures and figures:
        generated.append(TocBlock(
            entries=[TocEntry(level=0, title=text, anchor=anchor)
                     for anchor, text in figures],
            title=labels["list_of_figures"], kind="figures"))
    if spec.list_of_tables and tables:
        generated.append(TocBlock(
            entries=[TocEntry(level=0, title=text, anchor=anchor)
                     for anchor, text in tables],
            title=labels["list_of_tables"], kind="tables"))
    cover_blocks: list = []
    if spec.cover:
        meta = spec.meta
        rtl_doc = spec.page.rtl or spec.defaults.direction == "rtl"
        base = spec.defaults.size_pt
        cover_parts = [
            (meta.get("title", ""), "title", (base * 2.2), 0, 16, False, "center"),
            (meta.get("subject", ""), "paragraph", (base * 1.4), 0, 10, False, "center"),
            (meta.get("institution", ""), "paragraph", (base * 1.2), 0, 10, False, "center"),
        ]
        if spec.authors:
            names = "، ".join(a["name"] for a in spec.authors) if rtl_doc else \
                ", ".join(a["name"] for a in spec.authors)
            cover_parts.append((names, "paragraph", base * 1.15, 20, 6, False,
                                "center"))
            affiliation_lines: list[str] = []
            for author in spec.authors:
                for aff in author.get("affiliations", []):
                    if aff not in affiliation_lines:
                        affiliation_lines.append(aff)
            for aff in spec.affiliations:
                if aff not in affiliation_lines:
                    affiliation_lines.append(aff)
            for line in affiliation_lines:
                cover_parts.append((line, "paragraph", base, 0, 4, False, "center"))
            corresponding = [a["email"] for a in spec.authors
                             if a.get("corresponding") and a.get("email")]
            if not corresponding:
                corresponding = [a["email"] for a in spec.authors if a.get("email")][:1]
            for email in corresponding:
                label = ("رایانامهٔ نویسندهٔ مسئول" if rtl_doc
                         else "Corresponding author")
                cover_parts.append((f"{label}: {email}", "paragraph", base * 0.95,
                                    4, 4, False, "center"))
            for author in spec.authors:
                if author.get("orcid"):
                    cover_parts.append((f"ORCID: {author['orcid']}", "paragraph",
                                        base * 0.9, 0, 2, False, "center"))
        else:
            cover_parts.append((meta.get("author", ""), "paragraph", base * 1.1,
                                20, 6, False, "center"))
        cover_parts.append((meta.get("date", ""), "paragraph", base, 6, 6, False,
                            "center"))
        if spec.abstract:
            cover_parts.append((labels["abstract"], "paragraph", base * 1.15,
                                16, 4, True, "center"))
            cover_parts.append((spec.abstract, "paragraph", base, 0, 8, False,
                                "justify"))
        if spec.keywords:
            sep = "، " if rtl_doc else ", "
            cover_parts.append((f"{labels['keywords']}: {sep.join(spec.keywords)}",
                                "paragraph", base, 4, 6, False, "justify"))
        for text, kind, size, before, after, bold, align in cover_parts:
            if not text:
                continue
            runs = _script_runs(text)
            cover_blocks.append(TextBlock(
                kind=kind, text="".join(r.text for r in runs), runs=runs,
                align=align, bold=bold, size_pt=size,
                space_before_pt=before, space_after_pt=after))
        cover_blocks.append(PageBreakBlock())

    if generated or cover_blocks:
        if cover_blocks:
            spec.blocks[0:0] = cover_blocks + generated
        else:
            position = 0
            while (position < len(spec.blocks)
                   and isinstance(spec.blocks[position], TextBlock)
                   and spec.blocks[position].kind == "title"):
                position += 1
            spec.blocks[position:position] = generated

    _resolve_page_sections(spec)
    _resolve_index(spec, labels)
    return warnings


def _script_runs(text: str) -> list[Run]:
    """Split ``<sup>``/``<sub>`` markup in plain metadata into styled runs."""
    runs: list[Run] = []
    for part in re.split(r"(<(?:sup|sub)>.*?</(?:sup|sub)>)", text,
                         flags=re.IGNORECASE | re.DOTALL):
        if not part:
            continue
        match = re.fullmatch(r"<(sup|sub)>(.*?)</\1>", part,
                             flags=re.IGNORECASE | re.DOTALL)
        if match:
            kind = match.group(1).lower()
            runs.append(Run(text=match.group(2), superscript=kind == "sup",
                            subscript=kind == "sub"))
        else:
            runs.append(Run(text=part))
    return runs


def _resolve_index(spec: DocumentSpec, labels: dict[str, str]) -> None:
    """Collect ``{{index:term}}`` runs and append the generated IndexBlock."""
    from .text import fold_for_match

    display: dict[str, str] = {}
    block_terms: dict[int, list[str]] = {}
    for index, block in enumerate(spec.blocks):
        if not isinstance(block, TextBlock):
            continue
        for run in block.runs:
            if not run.index:
                continue
            term = run.index.strip()
            if not term:
                continue
            norm = fold_for_match(term)
            display.setdefault(norm, term)
            block_terms.setdefault(index, [])
            if norm not in block_terms[index]:
                block_terms[index].append(norm)
    if not block_terms:
        return
    spec.index = True
    section_anchor = {sec["start"]: f"__vsec-{i + 1}"
                      for i, sec in enumerate(spec.page_sections)}
    term_anchors: dict[str, list[str]] = {}
    counter = 0
    for block_index in sorted(block_terms):
        anchor = section_anchor.get(block_index)
        if anchor is None:
            counter += 1
            anchor = f"idx-{counter}"
        setattr(spec.blocks[block_index], "index_anchor", anchor)
        for norm in block_terms[block_index]:
            term_anchors.setdefault(norm, []).append(anchor)
    entries = [
        IndexEntry(term=display[norm], anchors=term_anchors[norm])
        for norm in sorted(term_anchors, key=lambda n: (n, display[n]))
    ]
    spec.blocks.append(IndexBlock(entries=entries, title=labels["index"]))


def _resolve_page_sections(spec: DocumentSpec) -> None:
    """Turn section markers / ``front_matter_roman`` into ``page_sections``.

    Every entry is ``{"start", "name", "numbering", "restart"}`` where
    ``start`` indexes into the final ``spec.blocks``.  Marker blocks are
    removed from the document so writers never see them.
    """
    blocks = spec.blocks
    definitions = {s["name"]: s for s in spec.sections}
    markers = [(index, block.name) for index, block in enumerate(blocks)
               if isinstance(block, SectionBreakBlock)]
    for _index, name in markers:
        if name not in definitions:
            raise SpecError(
                f"section marker 'section: {name}' has no definition; add "
                f"sections: [{{name: \"{name}\", numbering: \"roman\" or "
                "\"arabic\"}}] to the front matter/spec", "sections")
    if not markers and not spec.sections and not spec.front_matter_roman:
        spec.page_sections = []
        return

    def entry(start: int, definition: dict) -> dict:
        return {"start": start, "name": definition["name"],
                "numbering": definition.get("numbering", "arabic"),
                "restart": definition.get("restart")}

    out: list[dict] = []
    if markers:
        ordered: list[tuple[int, str]] = []
        kept = []
        for block in blocks:
            if isinstance(block, SectionBreakBlock):
                index = len(kept)
                if ordered and ordered[-1][0] == index:
                    ordered[-1] = (index, block.name)
                else:
                    ordered.append((index, block.name))
            else:
                kept.append(block)
        spec.blocks = blocks = kept
        if ordered and ordered[0][0] == 0:
            out.append(entry(0, definitions[ordered[0][1]]))
            ordered = ordered[1:]
        else:
            used = {name for _, name in ordered}
            unused = [s for s in spec.sections if s["name"] not in used]
            if spec.front_matter_roman:
                pick = {"name": "front", "numbering": "roman", "restart": 1}
            elif "front" in definitions and "front" not in used:
                pick = definitions["front"]
            elif unused:
                pick = unused[0]
            else:
                pick = {"name": "start", "numbering": "arabic", "restart": None}
            out.append(entry(0, pick))
        for start, name in ordered:
            out.append(entry(max(start, out[-1]["start"]), definitions[name]))
    elif spec.front_matter_roman:
        body_start = None
        for index, block in enumerate(blocks):
            if (isinstance(block, TextBlock) and block.kind == "heading"
                    and (block.level or 1) == 1 and not block.unnumbered):
                body_start = index
                break
        if body_start is None:
            out.append({"start": 0, "name": "front", "numbering": "roman",
                        "restart": 1})
        elif body_start > 0:
            out.append({"start": 0, "name": "front", "numbering": "roman",
                        "restart": 1})
            out.append({"start": body_start, "name": "body",
                        "numbering": "arabic", "restart": 1})
    elif spec.sections:
        if len(spec.sections) == 1:
            out.append(entry(0, spec.sections[0]))
        else:
            raise SpecError(
                "sections with several entries needs '<!-- section: NAME -->' "
                "markers in the text, or front_matter_roman: true", "sections")
    spec.page_sections = out
