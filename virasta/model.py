"""Document specification model.

A *spec* is a JSON-serialisable description of a document.  The same spec is
consumed by the DOCX writer and the PDF renderer, so both outputs always share
layout, direction and font decisions.

The parser is strict on purpose: for an agent-facing tool, a loud, precise
error is much better than silently dropping a property.
"""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import fonts as fontlib
from .text import (
    LIST_NUMBER_FORMATS,
    auto_script_unicode,
    document_direction,
    join_latin_units,
    normalize_persian,
    smart_quotes,
)

# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class SpecError(ValueError):
    """Raised when a document spec is malformed."""

    def __init__(self, message: str, path: str = ""):
        self.path = path
        super().__init__(f"{path}: {message}" if path else message)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

PAGE_SIZES_MM = {
    "a3": (297.0, 420.0),
    "a4": (210.0, 297.0),
    "a5": (148.0, 210.0),
    "b5": (176.0, 250.0),
    "letter": (215.9, 279.4),
    "legal": (215.9, 355.6),
}

DEFAULT_FONT = fontlib.PREFERRED_DEFAULT
DEFAULT_LATIN_FONT = "Times New Roman"
DEFAULT_SIZE_PT = 12.0

ALIGNMENTS = {"left", "right", "center", "justify", "start", "end", "auto"}

#: Educational / advisory callout boxes: variant -> (fa label, en label,
#: background colour, border colour).
CALLOUT_VARIANTS: dict[str, tuple[str, str, str, str]] = {
    "note": ("یادداشت", "Note", "EAF2FF", "2F6FE4"),
    "tip": ("نکته", "Tip", "E8F7EE", "1F9D55"),
    "important": ("مهم", "Important", "F3ECFF", "7A4FD8"),
    "warning": ("هشدار", "Warning", "FFF4E5", "D97706"),
    "caution": ("احتیاط", "Caution", "FDECEC", "D64545"),
    "example": ("مثال", "Example", "EEF7F6", "0F8B8D"),
    "definition": ("تعریف", "Definition", "F1F5F9", "475569"),
    "theorem": ("قضیه", "Theorem", "F5F3FF", "5B52C9"),
    "key": ("نکتهٔ کلیدی", "Key point", "FFF9DB", "B08900"),
    "objective": ("هدف یادگیری", "Learning objective", "EAF6FF", "0B74B8"),
    "exercise": ("تمرین", "Exercise", "F0FDF4", "2E7D32"),
    "summary": ("خلاصه", "Summary", "F7F7F2", "6B7280"),
}

_HEX_COLOR_RE = re.compile(r"^(?:#|0x)?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


# ---------------------------------------------------------------------------
# Low level validation helpers
# ---------------------------------------------------------------------------


def _fail(path: str, msg: str) -> None:
    raise SpecError(msg, path)


def _as_dict(value: Any, path: str) -> dict:
    if not isinstance(value, dict):
        _fail(path, f"expected an object, got {type(value).__name__}")
    return value


def _str(value: Any, path: str, *, allow_empty: bool = True, default: str | None = None) -> str:
    if value is None and default is not None:
        return default
    if not isinstance(value, str):
        _fail(path, f"expected a string, got {type(value).__name__}")
    if not allow_empty and not value.strip():
        _fail(path, "must not be empty")
    return value


def _num(value: Any, path: str, *, default: float | None = None,
         minimum: float | None = None, maximum: float | None = None) -> float:
    if value is None and default is not None:
        return float(default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, f"expected a number, got {type(value).__name__}")
    value = float(value)
    if minimum is not None and value < minimum:
        _fail(path, f"must be >= {minimum:g}, got {value:g}")
    if maximum is not None and value > maximum:
        _fail(path, f"must be <= {maximum:g}, got {value:g}")
    return value


def _bool(value: Any, path: str, *, default: bool = False) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        _fail(path, f"expected true/false, got {type(value).__name__}")
    return value


def _color(value: Any, path: str, *, default: str = "000000") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        _fail(path, "expected a colour such as '#1a2b3c'")
    m = _HEX_COLOR_RE.match(value.strip())
    if not m:
        _fail(path, f"invalid colour {value!r}; use '#RGB' or '#RRGGBB'")
    hexpart = m.group(1)
    if len(hexpart) == 3:
        hexpart = "".join(c * 2 for c in hexpart)
    return hexpart.lower()


def _choice(value: Any, path: str, choices: set[str], *, default: str | None = None) -> str:
    if value is None:
        if default is None:
            _fail(path, f"required (one of {sorted(choices)})")
        return default
    if not isinstance(value, str) or value.lower() not in choices:
        _fail(path, f"expected one of {sorted(choices)}, got {value!r}")
    return value.lower()


_LIST_FORMAT_LOOKUP = {
    name.lower(): name for name in LIST_NUMBER_FORMATS
}


_LABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-.:]*$")


def _label(value: Any, path: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _LABEL_RE.match(value.strip()):
        _fail(path, f"label must start with a letter or '_' and use letters, digits, '-', '_', '.' or ':', got {value!r}")
    return value.strip()


def _list_format(value: Any, path: str, *, default: str = "decimal") -> str:
    """Validate a list number format (OOXML ``w:numFmt`` name, case-insensitive)."""
    if value is None:
        return default
    if isinstance(value, str):
        key = value.lower().replace("_", "").replace("-", "")
        if key in _LIST_FORMAT_LOOKUP:
            return _LIST_FORMAT_LOOKUP[key]
    _fail(path, f"expected one of {sorted(LIST_NUMBER_FORMATS)}, got {value!r}")
    return default  # pragma: no cover - _fail raises


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    code: bool = False
    color: str | None = None
    size_pt: float | None = None
    font: str | None = None
    link: str | None = None
    superscript: bool = False
    subscript: bool = False
    #: ``@label`` cross-reference, ``[@key]`` citation or ``$...$`` inline math
    #: before :mod:`virasta.refs` turns them into text / an image.
    ref: str | None = None
    cite: str | None = None
    math: str | None = None
    footnote: str | None = None
    #: Topic-index term from ``{{index:term}}`` (resolved into an IndexBlock).
    index: str | None = None
    #: Original LaTeX of an inline equation (kept for native Word OMML).
    omml_tex: str | None = None
    #: Set on a run by the resolver: a rendered inline equation image.
    image: str | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    #: Generated heading numbers keep their localized (e.g. Persian) digits
    #: and are not rewritten to ASCII by LTR-token isolation.
    preserve_digits: bool = False


@dataclass
class Block:
    kind: str


@dataclass
class TextBlock(Block):
    """A paragraph, heading, quote or code block."""

    text: str = ""
    runs: list[Run] = field(default_factory=list)
    kind: str = "paragraph"
    level: int = 0
    align: str = "auto"
    direction: str = "auto"
    font: str | None = None
    size_pt: float | None = None
    color: str | None = None
    bold: bool = False
    italic: bool = False
    underline: bool = False
    line_spacing: float | None = None
    space_before_pt: float | None = None
    space_after_pt: float | None = None
    indent_first_mm: float = 0.0
    indent_left_mm: float = 0.0
    indent_right_mm: float = 0.0
    keep_with_next: bool = False
    page_break_before: bool = False
    list_kind: str | None = None      # "bullet" | "number"
    list_level: int = 0
    list_start: int = 1
    list_index: int = 0               # filled by the list expansion
    list_format: str = "decimal"      # w:numFmt name for numbered lists
    #: True on the first item of a list block: numbering restarts here.  Items
    #: read back from a DOCX carry it only where a new list starts, so a
    #: sequence of list paragraphs is one list, as in Word.
    list_first: bool = False
    background: str | None = None
    border: bool = False
    #: Callout box variant (``note``, ``tip``, ``warning``, ``example`` …) and
    #: optional title overriding the variant's default label.
    variant: str | None = None
    title: str | None = None
    #: Cross-reference label / anchor id (``{#sec-intro}`` in Markdown).
    label: str | None = None
    #: Generated headings (references) stay out of heading numbering.
    unnumbered: bool = False
    #: Sequential chapter number assigned to a heading, when numbered.
    number: str | None = None

    @property
    def is_heading(self) -> bool:
        return self.kind == "heading"


@dataclass
class TableBlock(Block):
    rows: list[list[str]] = field(default_factory=list)
    #: Merged regions: ``{"row", "col", "rowspan", "colspan"}`` (0-based
    #: logical grid).  Covered cells keep empty strings in ``rows``.
    merges: list[dict] = field(default_factory=list)
    header: bool = True
    widths_pct: list[float] | None = None
    align: str = "auto"
    col_aligns: list[str] | None = None
    direction: str = "auto"
    size_pt: float | None = None
    font: str | None = None
    header_bg: str = "F2F2F2"
    header_bold: bool = True
    borders: bool = True
    cell_padding_pt: float = 4.0
    caption: str | None = None
    label: str | None = None
    number: int | str | None = None
    numbered: bool = True
    kind: str = "table"


@dataclass
class ImageBlock(Block):
    path: str | None = None
    data: bytes | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    align: str = "center"
    #: Alternative text for screen readers / DOCX ``descr``; defaults to the caption.
    alt: str | None = None
    caption: str | None = None
    label: str | None = None
    number: int | str | None = None
    numbered: bool = True
    kind: str = "image"


@dataclass
class ChartBlock(Block):
    """A data-driven chart (bar / line / pie) rendered to an image."""

    chart_type: str = "bar"
    labels: list[str] = field(default_factory=list)
    series: list[dict] = field(default_factory=list)
    title: str | None = None
    x_label: str | None = None
    y_label: str | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    caption: str | None = None
    label: str | None = None
    alt: str | None = None
    numbered: bool = True
    kind: str = "chart"


@dataclass
class EquationBlock(Block):
    """A display equation (LaTeX source rendered to an image)."""

    latex: str = ""
    label: str | None = None
    number: int | str | None = None
    numbered: bool = True
    path: str | None = None           # rendered PNG, or a user-supplied image
    width_mm: float | None = None
    height_mm: float | None = None
    kind: str = "equation"


@dataclass
class AlgorithmBlock(Block):
    """Numbered pseudocode / algorithm box (caption above, code below)."""

    lines: list[str] = field(default_factory=list)
    caption: str | None = None
    label: str | None = None
    number: int | str | None = None
    numbered: bool = True
    direction: str = "auto"
    kind: str = "algorithm"


@dataclass
class TocEntry:
    level: int
    title: str
    anchor: str
    page: int | None = None


@dataclass
class TocBlock(Block):
    """Table of contents / list of figures / list of tables."""

    entries: list[TocEntry] = field(default_factory=list)
    title: str = ""
    kind: str = "toc"


@dataclass
class IndexEntry:
    """One topic-index entry: its term, occurrence anchors and page numbers."""

    term: str = ""
    anchors: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)


@dataclass
class IndexBlock(Block):
    """The generated topic index at the end of the document."""

    entries: list[IndexEntry] = field(default_factory=list)
    title: str = ""
    kind: str = "index"


@dataclass
class PageBreakBlock(Block):
    kind: str = "page_break"


@dataclass
class SectionBreakBlock(Block):
    """Start a new page-numbering section (resolved into ``page_sections``)."""

    name: str = ""
    kind: str = "section"


@dataclass
class SpacerBlock(Block):
    height_pt: float = 12.0
    kind: str = "spacer"


@dataclass
class DividerBlock(Block):
    color: str = "CCCCCC"
    width_pt: float = 0.75
    kind: str = "divider"


@dataclass
class Margins:
    top: float = 25.0
    bottom: float = 25.0
    left: float = 25.0
    right: float = 25.0


@dataclass
class PageSpec:
    width_mm: float = 210.0
    height_mm: float = 297.0
    margins: Margins = field(default_factory=Margins)
    rtl: bool = False
    page_break_before: bool = False
    #: Body columns (1 = single column; 2 for journal layout).  Chrome and
    #: DOCX honour it; the lite PDF engine warns and stays single-column.
    columns: int = 1
    column_gap_mm: float = 8.0


@dataclass
class Defaults:
    font: str = field(default_factory=fontlib.default_family)
    latin_font: str = DEFAULT_LATIN_FONT
    size_pt: float = DEFAULT_SIZE_PT
    color: str = "000000"
    line_spacing: float = 1.4
    direction: str = "auto"       # "auto" | "rtl" | "ltr"
    align: str = "auto"
    #: Latin/English segments in a mixed-script RTL line render at this
    #: fraction of the Persian size (16 pt -> 14.5 pt by default; 1 disables).
    latin_size_ratio: float = 0.9
    #: ``literal`` writes the bullet/number glyph into the paragraph (DOCX and
    #: PDF look identical); ``native`` emits real ``w:numbering`` definitions.
    list_numbering: str = "literal"


@dataclass
class HeaderFooterLine:
    """One line of a header or footer."""

    text: str = ""
    runs: list[Run] = field(default_factory=list)
    align: str | None = None          # None -> use the parent's align
    direction: str = "auto"
    size_pt: float | None = None      # None -> use the parent's size
    color: str | None = None          # None -> use the parent's colour


@dataclass
class HeaderFooter:
    text: str = ""
    runs: list[Run] = field(default_factory=list)
    align: str = "center"
    direction: str = "auto"
    size_pt: float = 9.0
    color: str = "666666"
    distance_mm: float = 12.0
    show_on_first_page: bool = True
    lines: list[HeaderFooterLine] = field(default_factory=list)

    def resolved_lines(self) -> list[HeaderFooterLine]:
        """Return explicit lines, or synthesise them from ``text``/``runs``.

        A newline in ``text`` means a new line, so documents read back from
        Word keep their stacked header/footer paragraphs.
        """
        if self.lines:
            return self.lines
        plain_single_run = (not self.runs
                            or (len(self.runs) == 1
                                and self.runs[0].text == self.text))
        if self.text and "\n" in self.text and plain_single_run:
            return [HeaderFooterLine(text=chunk)
                    for chunk in self.text.split("\n")]
        if self.runs and self.text:
            return [HeaderFooterLine(text=self.text, runs=self.runs)]
        if self.text:
            return [HeaderFooterLine(text=self.text)]
        if self.runs:
            return [HeaderFooterLine(text="".join(r.text for r in self.runs),
                                     runs=self.runs)]
        return []


@dataclass
class PageNumbers:
    enabled: bool = False
    position: str = "footer"       # "footer" | "header"
    align: str = "center"
    direction: str = "auto"        # "auto" | "rtl" | "ltr"
    format: str = "{page} / {total}"
    digits: str = "fa"             # "fa" | "en"
    size_pt: float = 9.0
    color: str = "666666"
    distance_mm: float = 10.0
    show_on_first_page: bool = True


@dataclass
class Normalization:
    arabic_letters: bool = True
    tatweel: bool = True
    digits: str | None = None      # None | "fa" | "en"
    #: Convert straight ``"``/``'`` to « » / “ ” (opt-in).
    quotes: bool = False


@dataclass
class DocumentSpec:
    blocks: list[Block] = field(default_factory=list)
    page: PageSpec = field(default_factory=PageSpec)
    defaults: Defaults = field(default_factory=Defaults)
    meta: dict[str, str] = field(default_factory=dict)
    header: HeaderFooter | None = None
    footer: HeaderFooter | None = None
    page_numbers: PageNumbers | None = None
    normalization: Normalization = field(default_factory=Normalization)
    source_dir: str = ""
    raw: dict = field(default_factory=dict)
    # -- generated document parts (see refs.resolve_document) ---------------
    toc: bool = False
    toc_levels: int = 3
    heading_numbers: bool = False
    heading_number_depth: int = 3
    bookmarks: bool = False
    list_of_figures: bool = False
    list_of_tables: bool = False
    #: Caption / title templates: figure, table, equation, toc,
    #: list_of_figures, list_of_tables, references.
    labels: dict[str, str] = field(default_factory=dict)
    citation_style: str = "numeric"
    #: Parsed CSL subset style (see csl.parse_csl); overrides citation_style.
    csl_style: dict | None = None
    references: dict[str, dict[str, str]] = field(default_factory=dict)
    #: Citation keys actually cited in the body (filled by refs.resolve).
    cited_keys: list[str] = field(default_factory=list)
    footnotes: dict[str, str] = field(default_factory=dict)
    cover: bool = False
    word_toc: bool = False
    #: Structured author metadata for papers, theses and reports.  Each entry
    #: is ``{"name", "affiliations": [str], "email", "orcid",
    #: "corresponding": bool}``.
    authors: list[dict] = field(default_factory=list)
    affiliations: list[str] = field(default_factory=list)
    abstract: str | None = None
    keywords: list[str] = field(default_factory=list)
    #: Paper/report declarations (funding, competing interests, data
    #: availability, author contributions, acknowledgements, AI statement).
    statements: dict[str, str] = field(default_factory=dict)
    #: Empty lines that precede a figure/table/equation with its chapter number
    #: (``۲-۱``) instead of a document-wide counter.
    chapter_numbering: bool = False
    #: Back-matter entries: ``[{"term": "...", "definition": "..."}]`` and
    #: ``[{"short": "...", "long": "..."}]``.
    glossary: list[dict[str, str]] = field(default_factory=list)
    abbreviations: list[dict[str, str]] = field(default_factory=list)
    #: Where table captions go: ``"below"`` (Persian standard) or ``"above"``.
    table_caption: str = "below"
    #: Named page-numbering sections from the spec (`sections`)
    #: matched against ``<!-- section: NAME -->`` markers / section blocks.
    sections: list[dict] = field(default_factory=list)
    #: Computed by refs.resolve: ``[{start, name, numbering, restart}, ...]``
    #: where ``start`` is a 0-based index into ``blocks``.  Empty means one
    #: implicit section with the document's normal numbering.
    page_sections: list[dict] = field(default_factory=list)
    #: Shortcut: Roman front matter, Arabic body from the first numbered chapter.
    front_matter_roman: bool = False
    #: Generate a topic index from ``{{index:term}}`` markers (auto-enabled
    #: when any marker exists).
    index: bool = False
    #: Equations in DOCX: native Word OMML (default, image fallback) or "image".
    equations: str = "omml"
    #: Tagged (accessible) PDF output: Chrome tags natively; lite gets basic
    #: page-level Structure tags unless this is False.
    tagged: bool = True
    warnings: list[str] = field(default_factory=list)

    # -- convenience -------------------------------------------------------
    def all_text(self) -> str:
        parts: list[str] = []
        for b in self.blocks:
            if isinstance(b, TextBlock):
                parts.append(b.text or "".join(r.text for r in b.runs))
            elif isinstance(b, TableBlock):
                for row in b.rows:
                    parts.extend(row)
            elif isinstance(b, AlgorithmBlock):
                parts.append(b.caption or "")
                parts.extend(b.lines)
        return "\n".join(parts)

    def is_rtl_document(self) -> bool:
        return self.page.rtl


# ---------------------------------------------------------------------------
# Spec parsing
# ---------------------------------------------------------------------------


def _normalize(text: str, norm: Normalization, path: str) -> str:
    if not text:
        return text
    try:
        text = normalize_persian(
            text,
            digits=norm.digits,
            arabic_letters=norm.arabic_letters,
            tatweel=norm.tatweel,
        )
    except ValueError as exc:  # pragma: no cover - guarded by parser
        _fail(path, str(exc))
        return text
    if norm.quotes:
        text = smart_quotes(text)
    return text


def _parse_run(raw: Any, path: str, norm: Normalization) -> Run:
    if isinstance(raw, str):
        return Run(text=_normalize(raw, norm, path))
    d = _as_dict(raw, path)
    text_raw = d.get("text", "")
    text = _str(text_raw, f"{path}.text") if text_raw is not None else ""
    run = Run(
        text=_normalize(text, norm, f"{path}.text"),
        bold=_bool(d.get("bold"), f"{path}.bold"),
        italic=_bool(d.get("italic"), f"{path}.italic"),
        underline=_bool(d.get("underline"), f"{path}.underline"),
        strike=_bool(d.get("strike"), f"{path}.strike"),
        code=_bool(d.get("code"), f"{path}.code"),
        color=_color(d["color"], f"{path}.color") if d.get("color") else None,
        size_pt=_num(d["size_pt"], f"{path}.size_pt", minimum=2, maximum=300)
        if d.get("size_pt") is not None else None,
        font=_str(d["font"], f"{path}.font", allow_empty=False) if d.get("font") else None,
        link=_str(d["link"], f"{path}.link", allow_empty=False) if d.get("link") else None,
        superscript=_bool(d.get("superscript"), f"{path}.superscript"),
        subscript=_bool(d.get("subscript"), f"{path}.subscript"),
        ref=_str(d["ref"], f"{path}.ref", allow_empty=False) if d.get("ref") else None,
        cite=_str(d["cite"], f"{path}.cite", allow_empty=False) if d.get("cite") else None,
        math=_str(d["math"], f"{path}.math", allow_empty=False) if d.get("math") else None,
        footnote=_str(d["footnote"], f"{path}.footnote", allow_empty=False)
        if d.get("footnote") else None,
        index=_str(d["index"], f"{path}.index", allow_empty=False).strip()
        if d.get("index") else None,
    )
    if run.superscript and run.subscript:
        _fail(path, "a run cannot be both superscript and subscript")
    if sum(1 for value in (run.ref, run.cite, run.math, run.footnote) if value) > 1:
        _fail(path, "a run can carry only one of 'ref', 'cite', 'math' or 'footnote'")
    return run


def _parse_runs(d: dict, path: str, norm: Normalization) -> tuple[str, list[Run]]:
    runs_raw = d.get("runs")
    if runs_raw is not None:
        if not isinstance(runs_raw, list):
            _fail(f"{path}.runs", "expected an array of runs")
        runs = [_parse_run(r, f"{path}.runs[{i}]", norm) for i, r in enumerate(runs_raw)]
        return "".join(r.text for r in runs), runs
    text_raw = d.get("text", "")
    text = _str(text_raw, f"{path}.text") if text_raw is not None else ""
    text = _normalize(text, norm, f"{path}.text")
    return text, ([Run(text=text)] if text else [])


def _parse_text_block(raw: dict, path: str, norm: Normalization) -> TextBlock:
    kind = _choice(raw.get("type"), f"{path}.type",
                   {"paragraph", "heading", "quote", "code", "title", "callout"},
                   default="paragraph")
    text, runs = _parse_runs(raw, path, norm)
    b = TextBlock(kind=kind, text=text, runs=runs)
    b.align = _choice(raw.get("align"), f"{path}.align", ALIGNMENTS, default="auto")
    b.direction = _choice(raw.get("direction"), f"{path}.direction",
                          {"auto", "rtl", "ltr"}, default="auto")
    b.font = _str(raw["font"], f"{path}.font", allow_empty=False) if raw.get("font") else None
    b.size_pt = _num(raw["size_pt"], f"{path}.size_pt", minimum=2, maximum=300) \
        if raw.get("size_pt") is not None else None
    b.color = _color(raw["color"], f"{path}.color") if raw.get("color") else None
    b.bold = _bool(raw.get("bold"), f"{path}.bold")
    b.italic = _bool(raw.get("italic"), f"{path}.italic")
    b.underline = _bool(raw.get("underline"), f"{path}.underline")
    b.line_spacing = _num(raw["line_spacing"], f"{path}.line_spacing", minimum=0.5, maximum=5) \
        if raw.get("line_spacing") is not None else None
    b.space_before_pt = _num(raw["space_before_pt"], f"{path}.space_before_pt", minimum=0, maximum=500) \
        if raw.get("space_before_pt") is not None else None
    b.space_after_pt = _num(raw["space_after_pt"], f"{path}.space_after_pt", minimum=0, maximum=500) \
        if raw.get("space_after_pt") is not None else None
    b.indent_first_mm = _num(raw.get("indent_first_mm"), f"{path}.indent_first_mm", default=0, minimum=-200, maximum=200)
    # ``indent_left_mm``/``indent_right_mm`` are *logical* start/end indents
    # (in a right-to-left block the start is the right-hand edge), which is
    # how Word, the HTML renderer and CSS margin-inline treat them.  The
    # ``_start_``/``_end_`` spellings say so explicitly and take precedence.
    for alias, name in (("indent_start_mm", "indent_left_mm"),
                        ("indent_end_mm", "indent_right_mm")):
        if raw.get(alias) is not None:
            if raw.get(name) is not None:
                _fail(f"{path}.{alias}", f"set either {name} or {alias}, not both")
            raw = dict(raw)
            raw[name] = raw[alias]
    b.indent_left_mm = _num(raw.get("indent_left_mm"), f"{path}.indent_left_mm", default=0, minimum=0, maximum=200)
    b.indent_right_mm = _num(raw.get("indent_right_mm"), f"{path}.indent_right_mm", default=0, minimum=0, maximum=200)
    b.keep_with_next = _bool(raw.get("keep_with_next"), f"{path}.keep_with_next")
    b.page_break_before = _bool(raw.get("page_break_before"), f"{path}.page_break_before")
    b.background = _color(raw["background"], f"{path}.background") if raw.get("background") else None
    b.border = _bool(raw.get("border"), f"{path}.border")
    if kind == "callout":
        b.variant = _choice(raw.get("variant"), f"{path}.variant",
                            set(CALLOUT_VARIANTS), default="note")
        if raw.get("title") is not None:
            b.title = _normalize(_str(raw["title"], f"{path}.title"), norm,
                                 f"{path}.title")
    b.label = _label(raw.get("label"), f"{path}.label")
    b.unnumbered = _bool(raw.get("unnumbered"), f"{path}.unnumbered")

    if kind == "heading":
        b.level = int(_num(raw.get("level"), f"{path}.level", default=1, minimum=1, maximum=6))
    elif kind == "title":
        b.level = 1
    if kind == "code":
        b.font = b.font or "Consolas"
        b.direction = b.direction if b.direction != "auto" else "ltr"

    lst = raw.get("list")
    if lst is not None:
        ld = _as_dict(lst, f"{path}.list")
        b.list_kind = _choice(ld.get("kind"), f"{path}.list.kind",
                              {"bullet", "number"}, default="bullet")
        b.list_level = int(_num(ld.get("level"), f"{path}.list.level", default=0, minimum=0, maximum=8))
        b.list_start = int(_num(ld.get("start"), f"{path}.list.start", default=1, minimum=0, maximum=10**6))
        b.list_format = _list_format(ld.get("format"), f"{path}.list.format")
        b.list_first = _bool(ld.get("first"), f"{path}.list.first")
    return b


def _parse_table(raw: dict, path: str, norm: Normalization) -> TableBlock:
    rows_raw = raw.get("rows")
    if not isinstance(rows_raw, list) or not rows_raw:
        _fail(f"{path}.rows", "expected a non-empty array of rows")
    rows: list[list[str]] = []
    width = None
    for ri, row in enumerate(rows_raw):
        if not isinstance(row, list):
            _fail(f"{path}.rows[{ri}]", "expected an array of cells")
        cells: list[str] = []
        for ci, cell in enumerate(row):
            if isinstance(cell, dict):
                cell = cell.get("text", "")
            cells.append(_normalize(_str(cell, f"{path}.rows[{ri}][{ci}]"), norm,
                                    f"{path}.rows[{ri}][{ci}]"))
        if width is None:
            width = len(cells)
        elif len(cells) != width:
            _fail(f"{path}.rows[{ri}]", f"expected {width} cells, got {len(cells)}")
        rows.append(cells)
    if width == 0:
        _fail(f"{path}.rows", "rows must contain at least one cell")

    t = TableBlock(rows=rows)
    t.merges = _parse_table_merges(raw.get("merges"), f"{path}.merges",
                                   len(rows), width)
    t.header = _bool(raw.get("header"), f"{path}.header", default=True)
    t.align = _choice(raw.get("align"), f"{path}.align", ALIGNMENTS, default="auto")
    if raw.get("col_aligns") is not None:
        ca = raw["col_aligns"]
        if not isinstance(ca, list) or len(ca) != width:
            _fail(f"{path}.col_aligns", f"expected {width} alignments")
        t.col_aligns = [_choice(v, f"{path}.col_aligns[{i}]", ALIGNMENTS,
                                default="auto") for i, v in enumerate(ca)]
    t.direction = _choice(raw.get("direction"), f"{path}.direction",
                          {"auto", "rtl", "ltr"}, default="auto")
    t.borders = _bool(raw.get("borders"), f"{path}.borders", default=True)
    t.header_bold = _bool(raw.get("header_bold"), f"{path}.header_bold", default=True)
    t.header_bg = _color(raw["header_bg"], f"{path}.header_bg", default="F2F2F2") \
        if raw.get("header_bg") is not None else "F2F2F2"
    t.cell_padding_pt = _num(raw.get("cell_padding_pt"), f"{path}.cell_padding_pt",
                             default=4, minimum=0, maximum=40)
    if raw.get("size_pt") is not None:
        t.size_pt = _num(raw["size_pt"], f"{path}.size_pt", minimum=2, maximum=300)
    if raw.get("font"):
        t.font = _str(raw["font"], f"{path}.font", allow_empty=False)
    if raw.get("caption"):
        t.caption = _normalize(_str(raw["caption"], f"{path}.caption"), norm, f"{path}.caption")
    t.label = _label(raw.get("label"), f"{path}.label")
    t.numbered = _bool(raw.get("numbered"), f"{path}.numbered", default=True)
    widths = raw.get("widths_pct")
    if widths is not None:
        if not isinstance(widths, list) or len(widths) != width:
            _fail(f"{path}.widths_pct", f"expected {width} numbers")
        parsed = [_num(w, f"{path}.widths_pct[{i}]", minimum=1) for i, w in enumerate(widths)]
        total = sum(parsed)
        if total <= 0:
            _fail(f"{path}.widths_pct", "widths must sum to a positive value")
        t.widths_pct = [w * 100.0 / total for w in parsed]
    return t


def _parse_table_merges(raw: Any, path: str, nrows: int,
                        ncols: int) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail(path, "expected an array of {row, col, rowspan, colspan} objects")
    out: list[dict] = []
    used: set[tuple[int, int]] = set()
    for i, item in enumerate(raw):
        p = f"{path}[{i}]"
        d = _as_dict(item, p)
        unknown = sorted(set(d) - {"row", "col", "rowspan", "colspan"})
        if unknown:
            _fail(p, f"unknown key(s): {', '.join(unknown)}; "
                     "valid keys: row, col, rowspan, colspan")
        row = d.get("row")
        col = d.get("col")
        if isinstance(row, bool) or not isinstance(row, int):
            _fail(f"{p}.row", "expected an integer row index")
        if isinstance(col, bool) or not isinstance(col, int):
            _fail(f"{p}.col", "expected an integer column index")
        rowspan = d.get("rowspan", 1)
        colspan = d.get("colspan", 1)
        if isinstance(rowspan, bool) or not isinstance(rowspan, int) or rowspan < 1:
            _fail(f"{p}.rowspan", "expected an integer >= 1")
        if isinstance(colspan, bool) or not isinstance(colspan, int) or colspan < 1:
            _fail(f"{p}.colspan", "expected an integer >= 1")
        if row < 0 or row >= nrows or col < 0 or col >= ncols:
            _fail(p, f"merge starts outside the table ({nrows} rows x {ncols} cols)")
        if row + rowspan > nrows or col + colspan > ncols:
            _fail(p, "merged region extends past the table")
        cells = {(r, c) for r in range(row, row + rowspan)
                 for c in range(col, col + colspan)}
        if cells & used:
            _fail(p, "merged regions overlap")
        used |= cells
        out.append({"row": row, "col": col, "rowspan": rowspan,
                    "colspan": colspan})
    return out


def table_merge_maps(block: TableBlock) -> tuple[dict[tuple[int, int], tuple[int, int]],
                                                  set[tuple[int, int]]]:
    """``(top-left spans, covered cells)`` for *block*'s valid merges."""
    tops: dict[tuple[int, int], tuple[int, int]] = {}
    covered: set[tuple[int, int]] = set()
    nrows = len(block.rows)
    ncols = len(block.rows[0]) if block.rows else 0
    for merge in getattr(block, "merges", []) or []:
        try:
            r, c = int(merge["row"]), int(merge["col"])
            rs = max(1, int(merge.get("rowspan", 1)))
            cs = max(1, int(merge.get("colspan", 1)))
        except (KeyError, TypeError, ValueError):
            continue
        if r < 0 or c < 0 or r >= nrows or c >= ncols:
            continue
        rs = min(rs, nrows - r)
        cs = min(cs, ncols - c)
        tops[(r, c)] = (rs, cs)
        for rr in range(r, r + rs):
            for cc in range(c, c + cs):
                if (rr, cc) != (r, c):
                    covered.add((rr, cc))
    return tops, covered


def _parse_image(raw: dict, path: str, norm: Normalization, source_dir: str) -> ImageBlock:
    img = ImageBlock()
    img.align = _choice(raw.get("align"), f"{path}.align", ALIGNMENTS, default="center")
    if raw.get("width_mm") is not None:
        img.width_mm = _num(raw["width_mm"], f"{path}.width_mm", minimum=1, maximum=2000)
    if raw.get("height_mm") is not None:
        img.height_mm = _num(raw["height_mm"], f"{path}.height_mm", minimum=1, maximum=2000)
    if raw.get("caption"):
        img.caption = _normalize(_str(raw["caption"], f"{path}.caption"), norm, f"{path}.caption")
    if raw.get("alt"):
        img.alt = _normalize(_str(raw["alt"], f"{path}.alt"), norm, f"{path}.alt")
    img.label = _label(raw.get("label"), f"{path}.label")
    img.numbered = _bool(raw.get("numbered"), f"{path}.numbered", default=True)
    data = raw.get("data")
    if data is not None:
        if not isinstance(data, str):
            _fail(f"{path}.data", "expected a base64 string")
        try:
            import base64
            img.data = base64.b64decode(data, validate=True)
        except Exception:
            _fail(f"{path}.data", "invalid base64 data")
    elif raw.get("path"):
        p = _str(raw["path"], f"{path}.path", allow_empty=False)
        if not os.path.isabs(p):
            p = os.path.join(source_dir or os.getcwd(), p)
        if not os.path.exists(p):
            _fail(f"{path}.path", f"file not found: {p}")
        img.path = os.path.abspath(p)
    else:
        _fail(path, "image needs 'path' or 'data'")
    return img


def _parse_chart(raw: dict, path: str, norm: Normalization) -> ChartBlock:
    chart = ChartBlock()
    chart.chart_type = _choice(
        raw.get("chart", raw.get("chart_type", raw.get("kind"))),
        f"{path}.chart", {"bar", "line", "pie"}, default="bar")
    labels = raw.get("labels")
    if not isinstance(labels, list) or not labels:
        _fail(f"{path}.labels", "expected a non-empty array of category labels")
    chart.labels = [str(label) for label in labels]
    series_raw = raw.get("series")
    if series_raw is None and raw.get("values") is not None:
        series_raw = [{"name": raw.get("name", ""), "values": raw["values"]}]
    if not isinstance(series_raw, list) or not series_raw:
        _fail(f"{path}.series", "expected a non-empty array of {name, values} objects")
    n = len(chart.labels)
    for i, item in enumerate(series_raw):
        p = f"{path}.series[{i}]"
        if isinstance(item, list):
            item = {"name": "", "values": item}
        d = _as_dict(item, p)
        values = d.get("values")
        if not isinstance(values, list):
            _fail(f"{p}.values", "expected an array of numbers")
        nums: list[float] = []
        for j, v in enumerate(values):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                _fail(f"{p}.values[{j}]", f"expected a number, got {type(v).__name__}")
            nums.append(float(v))
        if len(nums) != n:
            _fail(f"{p}.values", f"expected {n} values to match labels, got {len(nums)}")
        chart.series.append({"name": _str(d.get("name", ""), f"{p}.name"),
                             "values": nums})
    if chart.chart_type == "pie" and len(chart.series) != 1:
        _fail(path, "a pie chart needs exactly one series")
    for key in ("title", "x_label", "y_label", "caption", "alt"):
        if raw.get(key) is not None:
            setattr(chart, key, _normalize(_str(raw[key], f"{path}.{key}"), norm,
                                           f"{path}.{key}"))
    if chart.title is None and chart.caption is None:
        chart.caption = None
    chart.label = _label(raw.get("label"), f"{path}.label")
    chart.numbered = _bool(raw.get("numbered"), f"{path}.numbered", default=True)
    if raw.get("width_mm") is not None:
        chart.width_mm = _num(raw["width_mm"], f"{path}.width_mm", minimum=10, maximum=2000)
    if raw.get("height_mm") is not None:
        chart.height_mm = _num(raw["height_mm"], f"{path}.height_mm", minimum=10, maximum=2000)
    return chart


def _parse_algorithm(raw: dict, path: str, norm: Normalization) -> AlgorithmBlock:
    alg = AlgorithmBlock()
    raw_lines = raw.get("lines", raw.get("text"))
    if raw_lines is None:
        _fail(path, "algorithm needs 'lines' (array/string) or 'text'")
    if isinstance(raw_lines, str):
        lines = raw_lines.splitlines()
    elif isinstance(raw_lines, list):
        lines = [_str(line, f"{path}.lines[{i}]") for i, line in enumerate(raw_lines)]
    else:
        _fail(f"{path}.lines", "expected an array of strings or a string")
    lines = [_normalize(line, norm, f"{path}.lines[{i}]")
             for i, line in enumerate(lines)]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        _fail(f"{path}.lines", "expected at least one non-empty line")
    alg.lines = lines
    caption = raw.get("caption", raw.get("title"))
    if caption is not None:
        alg.caption = _normalize(_str(caption, f"{path}.caption"), norm,
                                 f"{path}.caption")
    alg.direction = _choice(raw.get("direction"), f"{path}.direction",
                            {"auto", "rtl", "ltr"}, default="auto")
    alg.label = _label(raw.get("label"), f"{path}.label")
    alg.numbered = _bool(raw.get("numbered"), f"{path}.numbered", default=True)
    return alg


def _parse_equation(raw: dict, path: str, norm: Normalization, source_dir: str) -> EquationBlock:
    eq = EquationBlock()
    latex = raw.get("latex", raw.get("text"))
    if not isinstance(latex, str) or not latex.strip():
        _fail(f"{path}.latex", "expected the equation source (LaTeX)")
    eq.latex = latex.strip()
    eq.label = _label(raw.get("label"), f"{path}.label")
    eq.numbered = _bool(raw.get("numbered"), f"{path}.numbered", default=True)
    if raw.get("width_mm") is not None:
        eq.width_mm = _num(raw["width_mm"], f"{path}.width_mm", minimum=1, maximum=2000)
    if raw.get("height_mm") is not None:
        eq.height_mm = _num(raw["height_mm"], f"{path}.height_mm", minimum=1, maximum=2000)
    if raw.get("path"):
        p = _str(raw["path"], f"{path}.path", allow_empty=False)
        if not os.path.isabs(p):
            p = os.path.join(source_dir or os.getcwd(), p)
        if not os.path.exists(p):
            _fail(f"{path}.path", f"file not found: {p}")
        eq.path = os.path.abspath(p)
    return eq


def _parse_list_block(raw: dict, path: str, norm: Normalization, kind: str,
                      doc_direction: str = "ltr") -> list[TextBlock]:
    items = raw.get("items")
    if not isinstance(items, list) or not items:
        _fail(f"{path}.items", "expected a non-empty array of strings")
    level = int(_num(raw.get("level"), f"{path}.level", default=0, minimum=0, maximum=8))
    start = int(_num(raw.get("start"), f"{path}.start", default=1, minimum=0, maximum=10**6))
    block_direction = _choice(raw.get("direction"), f"{path}.direction",
                              {"auto", "rtl", "ltr"}, default="auto")
    number_format = _list_format(raw.get("format"), f"{path}.format")
    out: list[TextBlock] = []
    for i, item in enumerate(items):
        p = f"{path}.items[{i}]"
        if isinstance(item, dict):
            text, runs = _parse_runs(item, p, norm)
            b = TextBlock(text=text, runs=runs)
            b.bold = _bool(item.get("bold"), f"{p}.bold")
            b.italic = _bool(item.get("italic"), f"{p}.italic")
            b.direction = _choice(item.get("direction"), f"{p}.direction",
                                  {"auto", "rtl", "ltr"}, default="auto")
        else:
            text = _normalize(_str(item, p), norm, p)
            b = TextBlock(text=text, runs=[Run(text=text)], direction="auto")
        b.list_kind = kind
        b.list_level = level
        b.list_start = start
        b.list_index = i
        b.list_format = number_format
        b.list_first = i == 0
        out.append(b)
    if block_direction == "auto":
        # A list has one direction.  In an RTL document every list inherits the
        # document direction (even when an item starts with a Latin acronym);
        # otherwise detect it from all items together so one English item does
        # not flip the whole list.
        if doc_direction == "rtl":
            block_direction = "rtl"
        else:
            from .text import detect_direction
            block_direction = detect_direction(" ".join(b.text for b in out), default="ltr")
    for b in out:
        if b.direction == "auto":
            b.direction = block_direction
    return out


def _parse_block(raw: Any, path: str, norm: Normalization, source_dir: str,
                 doc_direction: str = "ltr") -> list[Block]:
    if isinstance(raw, str):
        text = _normalize(raw, norm, path)
        return [TextBlock(text=text, runs=[Run(text=text)])]
    d = _as_dict(raw, path)
    btype = _choice(d.get("type"), f"{path}.type",
                    {"paragraph", "heading", "quote", "code", "title", "callout",
                     "table", "image", "equation", "algorithm", "chart", "page_break",
                     "spacer", "divider", "bullets", "numbers", "ordered_list",
                     "bullet_list", "invoice", "section", "section_break"},
                    default="paragraph")
    if btype in ("paragraph", "heading", "quote", "code", "title", "callout"):
        return [_parse_text_block(d, path, norm)]
    if btype == "table":
        return [_parse_table(d, path, norm)]
    if btype == "image":
        return [_parse_image(d, path, norm, source_dir)]
    if btype == "equation":
        return [_parse_equation(d, path, norm, source_dir)]
    if btype == "algorithm":
        return [_parse_algorithm(d, path, norm)]
    if btype == "chart":
        return [_parse_chart(d, path, norm)]
    if btype == "page_break":
        return [PageBreakBlock()]
    if btype in ("section", "section_break"):
        name = _str(d.get("name"), f"{path}.name", allow_empty=False).strip()
        return [SectionBreakBlock(name=name)]
    if btype == "spacer":
        return [SpacerBlock(height_pt=_num(d.get("height_pt"), f"{path}.height_pt",
                                           default=12, minimum=0, maximum=2000))]
    if btype == "divider":
        return [DividerBlock(color=_color(d.get("color"), f"{path}.color", default="CCCCCC"),
                             width_pt=_num(d.get("width_pt"), f"{path}.width_pt",
                                           default=0.75, minimum=0.1, maximum=12))]
    if btype in ("bullets", "bullet_list"):
        return _parse_list_block(d, path, norm, "bullet", doc_direction)
    if btype == "invoice":
        from .business import invoice_blocks
        try:
            generated = invoice_blocks(d, path)
        except ValueError as exc:
            _fail(path, str(exc))
            return []  # pragma: no cover
        out: list[Block] = []
        for j, block in enumerate(generated):
            out.extend(_parse_block(block, f"{path}.invoice[{j}]", norm,
                                    source_dir, doc_direction))
        return out
    return _parse_list_block(d, path, norm, "number", doc_direction)


def _text_flags(d: dict, path: str) -> dict:
    """bold/italic/underline/strike set on a header, footer or line object."""
    flags = {key: _bool(d.get(key), f"{path}.{key}")
             for key in ("bold", "italic", "underline", "strike")}
    return {key: value for key, value in flags.items() if value}


def _parse_header_footer(raw: Any, path: str, norm: Normalization) -> HeaderFooter | None:
    if raw is None:
        return None
    d = _as_dict(raw, path)
    hf = HeaderFooter()
    flags = _text_flags(d, path)
    if "runs" in d:
        hf.text, hf.runs = _parse_runs(d, path, norm)
        for run in hf.runs:          # the flags apply to every run
            for key, value in flags.items():
                setattr(run, key, value)
    else:
        hf.text = _normalize(_str(d.get("text", ""), f"{path}.text"), norm, f"{path}.text")
        hf.runs = [Run(text=hf.text, **flags)] if hf.text else []
    hf.align = _choice(d.get("align"), f"{path}.align", ALIGNMENTS, default="center")
    hf.direction = _choice(d.get("direction"), f"{path}.direction",
                           {"auto", "rtl", "ltr"}, default="auto")
    hf.size_pt = _num(d.get("size_pt"), f"{path}.size_pt", default=9, minimum=4, maximum=72)
    hf.color = _color(d.get("color"), f"{path}.color", default="666666")
    hf.distance_mm = _num(d.get("distance_mm"), f"{path}.distance_mm", default=12, minimum=0, maximum=80)
    hf.show_on_first_page = _bool(d.get("show_on_first_page"), f"{path}.show_on_first_page", default=True)

    lines_raw = d.get("lines")
    if lines_raw is not None:
        if not isinstance(lines_raw, list) or not lines_raw:
            _fail(f"{path}.lines", "expected a non-empty array of lines")
        for i, line in enumerate(lines_raw):
            lp = f"{path}.lines[{i}]"
            if isinstance(line, str):
                text = _normalize(line, norm, lp)
                hf.lines.append(HeaderFooterLine(text=text,
                                                 runs=[Run(text=text)] if text else []))
                continue
            ld = _as_dict(line, lp)
            text, runs = _parse_runs(ld, lp, norm)
            flags = _text_flags(ld, lp)
            if flags and runs:
                for run in runs:
                    for key, value in flags.items():
                        setattr(run, key, value)
            hf.lines.append(HeaderFooterLine(
                text=text,
                runs=runs,
                align=_choice(ld["align"], f"{lp}.align", ALIGNMENTS, default="auto")
                if ld.get("align") is not None else None,
                direction=_choice(ld.get("direction"), f"{lp}.direction",
                                  {"auto", "rtl", "ltr"}, default="auto"),
                size_pt=_num(ld["size_pt"], f"{lp}.size_pt", minimum=4, maximum=72)
                if ld.get("size_pt") is not None else None,
                color=_color(ld["color"], f"{lp}.color") if ld.get("color") else None,
            ))
        if hf.lines:
            # Keep ``text`` meaningful for callers that only look at it.
            hf.text = "\n".join(line.text for line in hf.lines)
    return hf


def _parse_page(raw: Any, path: str) -> PageSpec:
    page = PageSpec()
    if raw is None:
        return page
    d = _as_dict(raw, path)
    size = d.get("size")
    if size is not None:
        if isinstance(size, str) and size.lower() in PAGE_SIZES_MM:
            page.width_mm, page.height_mm = PAGE_SIZES_MM[size.lower()]
        elif (isinstance(size, (list, tuple)) and len(size) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        for v in size)):
            page.width_mm, page.height_mm = float(size[0]), float(size[1])
        else:
            _fail(f"{path}.size",
                  f"expected one of {sorted(PAGE_SIZES_MM)} or a [width_mm, height_mm] pair")
    if d.get("width_mm") is not None:
        page.width_mm = _num(d["width_mm"], f"{path}.width_mm", minimum=20, maximum=2000)
    if d.get("height_mm") is not None:
        page.height_mm = _num(d["height_mm"], f"{path}.height_mm", minimum=20, maximum=2000)
    orientation = _choice(d.get("orientation"), f"{path}.orientation",
                          {"portrait", "landscape"}, default="portrait")
    if orientation == "landscape" and page.height_mm > page.width_mm:
        page.width_mm, page.height_mm = page.height_mm, page.width_mm
    elif orientation == "portrait" and page.width_mm > page.height_mm:
        page.width_mm, page.height_mm = page.height_mm, page.width_mm

    margins = d.get("margins_mm")
    if margins is not None:
        if isinstance(margins, (int, float)):
            m = _num(margins, f"{path}.margins_mm", minimum=0, maximum=100)
            page.margins = Margins(m, m, m, m)
        else:
            md = _as_dict(margins, f"{path}.margins_mm")
            page.margins = Margins(
                top=_num(md.get("top"), f"{path}.margins_mm.top", default=25, minimum=0, maximum=200),
                bottom=_num(md.get("bottom"), f"{path}.margins_mm.bottom", default=25, minimum=0, maximum=200),
                left=_num(md.get("left"), f"{path}.margins_mm.left", default=25, minimum=0, maximum=200),
                right=_num(md.get("right"), f"{path}.margins_mm.right", default=25, minimum=0, maximum=200),
            )
    page.rtl = _bool(d.get("rtl"), f"{path}.rtl", default=False)
    cols = d.get("columns")
    if cols is not None:
        if isinstance(cols, bool) or not isinstance(cols, int) or not 1 <= cols <= 4:
            _fail(f"{path}.columns", "expected an integer from 1 to 4")
        page.columns = cols
    page.column_gap_mm = _num(d.get("column_gap_mm"), f"{path}.column_gap_mm",
                              default=8.0, minimum=0, maximum=50)
    return page


def block_spans_columns(block, spec: "DocumentSpec") -> bool:
    """True when *block* should span all columns in a multi-column layout.

    Titles, code blocks, tables with four or more columns, wide images and
    wide equations break out of the column flow; normal paragraphs, headings,
    lists, callouts, quotes, small tables and narrow figures stay in a column.
    """
    page = spec.page
    if page.columns <= 1:
        return False
    usable = page.width_mm - page.margins.left - page.margins.right
    gap = page.column_gap_mm
    col_w = max(10.0, (usable - gap * (page.columns - 1)) / page.columns)
    if isinstance(block, (TocBlock, IndexBlock, PageBreakBlock, AlgorithmBlock)):
        return True
    if isinstance(block, TextBlock):
        return block.kind in ("title", "code")
    if isinstance(block, TableBlock):
        return max((len(row) for row in block.rows), default=0) >= 4
    if isinstance(block, EquationBlock):
        return bool(block.width_mm and block.width_mm > col_w)
    if isinstance(block, ImageBlock):
        if block.width_mm is not None:
            return block.width_mm > col_w
        try:
            from .images import image_size_mm
            width, _height = image_size_mm(block, page,
                                           reserve_mm=14.0 if block.caption else 4.0)
            return width > col_w
        except Exception:
            return False
    if isinstance(block, ChartBlock):
        return bool(block.width_mm and block.width_mm > col_w)
    return False


_SECTION_NUMBERING = {"arabic", "roman", "upper-roman"}


def _parse_sections(raw: Any, path: str) -> list[dict]:
    """Validate top-level ``sections``: named page-numbering sections."""
    if raw is None:
        return []
    items: list[tuple[str | None, Any]] = []
    if isinstance(raw, list):
        items = [(None, item) for item in raw]
    elif isinstance(raw, dict):
        items = list(raw.items())
    else:
        _fail(path, "expected an array of {name, numbering, restart} objects "
                    "or an object keyed by section name")
    out: list[dict] = []
    seen: set[str] = set()
    for i, (key, item) in enumerate(items):
        p = f"{path}[{i}]" if key is None else f"{path}.{key}"
        d = _as_dict(item, p)
        unknown = sorted(set(d) - {"name", "numbering", "restart"})
        if unknown:
            _fail(p, f"unknown key(s): {', '.join(unknown)}; "
                     "valid keys: name, numbering, restart")
        if key is not None:
            name = key
        else:
            name = d.get("name")
            if not isinstance(name, str) or not name.strip():
                _fail(f"{p}.name", "section needs a non-empty name")
            name = name.strip()
        if name in seen:
            _fail(p, f"duplicate section name {name!r}")
        seen.add(name)
        numbering = _choice(d.get("numbering"), f"{p}.numbering",
                            _SECTION_NUMBERING, default="arabic")
        restart_raw = d.get("restart")
        restart: int | None = None
        if restart_raw is not None:
            if isinstance(restart_raw, bool):
                restart = 1 if restart_raw else None
            elif isinstance(restart_raw, int) and 1 <= restart_raw <= 100000:
                restart = restart_raw
            else:
                _fail(f"{p}.restart",
                      "expected a page number (integer >= 1), true or false")
        out.append({"name": name, "numbering": numbering, "restart": restart})
    return out


_ROMAN_PAIRS = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"),
                (100, "c"), (90, "xc"), (50, "l"), (40, "xl"),
                (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))


def to_roman(number: int, *, upper: bool = False) -> str:
    """Roman numeral for *number* (lowercase by default)."""
    n = max(1, int(number))
    out: list[str] = []
    for value, letters in _ROMAN_PAIRS:
        while n >= value:
            out.append(letters)
            n -= value
    text = "".join(out)
    return text.upper() if upper else text


def page_number_labels(spec: "DocumentSpec",
                       section_pages: list[int] | None,
                       page_count: int) -> list[tuple[str, str]]:
    """``(page_label, total_label)`` for every physical page (1-based).

    *section_pages* holds the 1-based physical page where each entry of
    ``spec.page_sections`` starts.  Arabic labels stay ASCII here; callers
    apply the document digit policy afterwards.
    """
    if not spec.page_sections or not section_pages:
        return [(str(n), str(page_count)) for n in range(1, page_count + 1)]
    starts = list(section_pages)
    labels: list[tuple[str, str]] = [("", "")] * page_count
    counter = 0
    for index, sec in enumerate(spec.page_sections):
        start = max(1, int(starts[index])) if index < len(starts) else 1
        end = (int(starts[index + 1]) - 1
               if index + 1 < len(starts) and index + 1 < len(spec.page_sections)
               else page_count)
        end = min(max(end, start), page_count)
        restart = sec.get("restart")
        if index == 0:
            counter = restart if isinstance(restart, int) and restart > 0 else 1
        elif isinstance(restart, int) and restart > 0:
            counter = restart
        elif not counter:
            counter = 1
        total = str(max(1, end - start + 1))
        numbering = sec.get("numbering", "arabic")
        for page in range(start, end + 1):
            if numbering == "roman":
                label = to_roman(counter)
            elif numbering == "upper-roman":
                label = to_roman(counter, upper=True)
            else:
                label = str(counter)
            labels[page - 1] = (label, total)
            counter += 1
    return [(label or str(i + 1), total or str(page_count))
            for i, (label, total) in enumerate(labels)]


def marker_anchors(spec: "DocumentSpec") -> list[str]:
    """Anchor ids of hidden page markers in document order.

    Includes one ``__vsec-N`` marker per page section and one ``idx-N`` marker
    per block carrying index terms.  When an index block is also a page-section
    start it reuses the section anchor so no two markers share a position.
    """
    section_at = {sec["start"]: f"__vsec-{i + 1}"
                  for i, sec in enumerate(spec.page_sections)}
    out: list[str] = []
    for index, block in enumerate(spec.blocks):
        section_anchor = section_at.get(index)
        if section_anchor:
            out.append(section_anchor)
        anchor = getattr(block, "index_anchor", None)
        if anchor and anchor != section_anchor and anchor not in out:
            out.append(anchor)
    return out


def _parse_page_numbers(raw: Any, path: str) -> PageNumbers | None:
    if raw is None:
        return None
    pn = PageNumbers(enabled=True)
    if isinstance(raw, bool):
        pn.enabled = raw
        return pn
    d = _as_dict(raw, path)
    pn.enabled = _bool(d.get("enabled"), f"{path}.enabled", default=True)
    pn.position = _choice(d.get("position"), f"{path}.position", {"footer", "header"}, default="footer")
    pn.align = _choice(d.get("align"), f"{path}.align", ALIGNMENTS, default="center")
    if pn.align == "auto":
        pn.align = "center"
    pn.direction = _choice(d.get("direction"), f"{path}.direction",
                           {"auto", "rtl", "ltr"}, default="auto")
    pn.format = _str(d.get("format"), f"{path}.format", default="{page} / {total}")
    if "{page}" not in pn.format:
        _fail(f"{path}.format", "must contain the {page} placeholder")
    pn.digits = _choice(d.get("digits"), f"{path}.digits", {"fa", "en"}, default="fa")
    pn.size_pt = _num(d.get("size_pt"), f"{path}.size_pt", default=9, minimum=4, maximum=72)
    pn.color = _color(d.get("color"), f"{path}.color", default="666666")
    pn.distance_mm = _num(d.get("distance_mm"), f"{path}.distance_mm", default=10, minimum=0, maximum=80)
    pn.show_on_first_page = _bool(d.get("show_on_first_page"), f"{path}.show_on_first_page", default=True)
    return pn


def _parse_defaults(raw: Any, path: str) -> Defaults:
    d = Defaults()
    if raw is None:
        return d
    rd = _as_dict(raw, path)
    d.font = _str(rd.get("font"), f"{path}.font", default=fontlib.default_family(),
                  allow_empty=False)
    d.latin_font = _str(rd.get("latin_font"), f"{path}.latin_font", default=DEFAULT_LATIN_FONT, allow_empty=False)
    d.size_pt = _num(rd.get("size_pt"), f"{path}.size_pt", default=DEFAULT_SIZE_PT, minimum=4, maximum=200)
    d.color = _color(rd.get("color"), f"{path}.color", default="000000")
    d.line_spacing = _num(rd.get("line_spacing"), f"{path}.line_spacing", default=1.4, minimum=0.5, maximum=5)
    d.direction = _choice(rd.get("direction"), f"{path}.direction", {"auto", "rtl", "ltr"}, default="auto")
    d.align = _choice(rd.get("align"), f"{path}.align", ALIGNMENTS, default="auto")
    d.latin_size_ratio = _num(rd.get("latin_size_ratio"),
                              f"{path}.latin_size_ratio", default=0.9,
                              minimum=0.5, maximum=1.5)
    d.list_numbering = _choice(rd.get("list_numbering"), f"{path}.list_numbering",
                               {"literal", "native"}, default="literal")
    return d


def _parse_meta(raw: Any, path: str) -> dict[str, str]:
    if raw is None:
        return {}
    d = _as_dict(raw, path)
    out: dict[str, str] = {}
    for k in ("title", "subject", "author", "creator", "description",
              "language", "date", "institution"):
        if d.get(k) is not None:
            out[k] = _str(d[k], f"{path}.{k}")
    if d.get("keywords") is not None:
        value = d["keywords"]
        if isinstance(value, list):
            out["keywords"] = "، ".join(str(v).strip() for v in value if str(v).strip())
        else:
            out["keywords"] = _str(value, f"{path}.keywords")
    return out


def _parse_keywords(raw: Any, path: str) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return []
        if raw[:1] == "[":
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                return _parse_keywords(parsed, path)
        return [part.strip() for part in re.split(r"[،,;؛\n]", raw)
                if part.strip()]
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    _fail(path, "expected a string or an array of keywords")
    return []  # pragma: no cover


def _parse_affiliations(raw: Any, path: str) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(";") if part.strip()]
    if not isinstance(raw, list):
        _fail(path, "expected an array of affiliation names")
    out: list[str] = []
    for i, item in enumerate(raw):
        if isinstance(item, str):
            out.append(item.strip())
            continue
        if isinstance(item, dict):
            parts = [str(item[k]).strip() for k in
                     ("name", "organization", "department", "institution",
                      "address", "country")
                     if item.get(k)]
            if not parts:
                _fail(f"{path}[{i}]", "affiliation needs a name or organization")
            out.append("، ".join(parts) if any(
                re.search(r"[\u0600-\u06FF]", p) for p in parts
            ) else ", ".join(parts))
            continue
        _fail(f"{path}[{i}]", "expected a string or an object")
    return out


def _parse_authors(raw: Any, path: str) -> list[dict]:
    if raw is None:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        if text[:1] == "[":
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                return _parse_authors(parsed, path)
        return [{"name": name.strip(), "affiliations": [], "email": None,
                 "orcid": None, "corresponding": False}
                for name in re.split(r"[;؛]", text) if name.strip()]
    if not isinstance(raw, list):
        _fail(path, "expected an array of authors")
    out: list[dict] = []
    for i, item in enumerate(raw):
        p = f"{path}[{i}]"
        if isinstance(item, str):
            if not item.strip():
                _fail(p, "author name must not be empty")
            out.append({"name": item.strip(), "affiliations": [],
                        "email": None, "orcid": None, "corresponding": False})
            continue
        d = _as_dict(item, p)
        name = d.get("name", d.get("author"))
        if not isinstance(name, str) or not name.strip():
            _fail(f"{p}.name", "author needs a non-empty name")
        aff_full = d.get("affiliation", d.get("affiliations"))
        if aff_full is None:
            affiliations: list[str] = []
        elif isinstance(aff_full, str):
            affiliations = [part.strip() for part in aff_full.split(";") if part.strip()]
        elif isinstance(aff_full, list):
            affiliations = _parse_affiliations(aff_full, f"{p}.affiliation")
        else:
            _fail(f"{p}.affiliation", "expected a string or an array")
        email = d.get("email")
        if email is not None and not isinstance(email, str):
            _fail(f"{p}.email", "expected an email address string")
        orcid = d.get("orcid")
        if orcid is not None and not isinstance(orcid, str):
            _fail(f"{p}.orcid", "expected an ORCID string")
        out.append({
            "name": name.strip(),
            "affiliations": affiliations,
            "email": email.strip() if email and email.strip() else None,
            "orcid": orcid.strip() if orcid and orcid.strip() else None,
            "corresponding": _bool(d.get("corresponding"), f"{p}.corresponding"),
        })
    return out


_STATEMENT_ALIASES = {
    "conflicts": "competing_interests",
    "conflict_of_interest": "competing_interests",
    "conflict_of_interests": "competing_interests",
    "competing_interests": "competing_interests",
    "data": "data_availability",
    "data_availability": "data_availability",
    "data_and_code_availability": "data_availability",
    "contributions": "author_contributions",
    "author_contributions": "author_contributions",
    "acknowledgments": "acknowledgements",
    "acknowledgements": "acknowledgements",
    "ai_use": "ai_statement",
    "ai": "ai_statement",
    "ai_statement": "ai_statement",
    "funding": "funding",
    "ethics": "ethics",
    "limitations": "limitations",
    "limitations_and_future_work": "limitations",
    "broader_impact": "broader_impact",
    "broader_impacts": "broader_impact",
    "impact_statement": "broader_impact",
    "societal_impact": "broader_impact",
    "reproducibility": "reproducibility",
    "reproducibility_statement": "reproducibility",
    "code": "code_availability",
    "code_availability": "code_availability",
    "license": "license",
}


def _parse_statements(raw: Any, path: str) -> dict[str, str]:
    if raw is None:
        return {}
    d = _as_dict(raw, path)
    out: dict[str, str] = {}
    for key, value in d.items():
        if value is None:
            continue
        name = _STATEMENT_ALIASES.get(str(key).strip().lower(), str(key).strip().lower())
        out[name] = _str(value, f"{path}.{key}")
    return out


def _parse_glossary(raw: Any, path: str, *, kind: str) -> list[dict[str, str]]:
    """Glossary entries (term/definition) or abbreviations (short/long)."""
    if raw is None:
        return []
    key_a, key_b = ("short", "long") if kind == "abbreviations" else ("term", "definition")
    aliases_b = (("meaning", "expansion", "description") if kind == "abbreviations"
                 else ("meaning", "description"))
    out: list[dict[str, str]] = []
    if isinstance(raw, dict):
        for key, value in raw.items():
            out.append({key_a: _str(str(key), path, allow_empty=False),
                        key_b: _str(value, f"{path}.{key}")})
        return out
    if not isinstance(raw, list):
        _fail(path, "expected an object or an array of entries")
    for i, item in enumerate(raw):
        p = f"{path}[{i}]"
        if isinstance(item, (list, tuple)) and len(item) == 2:
            out.append({key_a: _str(str(item[0]), p, allow_empty=False),
                        key_b: _str(str(item[1]), p)})
            continue
        d = _as_dict(item, p)
        first = d.get(key_a)
        if first is None and kind == "abbreviations":
            first = d.get("abbreviation", d.get("term"))
        second = d.get(key_b)
        if second is None:
            for alias in aliases_b:
                if d.get(alias) is not None:
                    second = d[alias]
                    break
        if first is None:
            _fail(f"{p}.{key_a}", "entry needs this field")
        out.append({key_a: _str(str(first), f"{p}.{key_a}", allow_empty=False),
                    key_b: _str(second if second is not None else
                                d.get("meaning", d.get("description", "")),
                                f"{p}.{key_b}")})
    return out


def _parse_normalization(raw: Any, path: str) -> Normalization:
    n = Normalization()
    if raw is None:
        return n
    if isinstance(raw, bool):
        if not raw:
            n.arabic_letters = False
            n.tatweel = False
        return n
    d = _as_dict(raw, path)
    n.arabic_letters = _bool(d.get("arabic_letters"), f"{path}.arabic_letters", default=True)
    n.tatweel = _bool(d.get("tatweel"), f"{path}.tatweel", default=True)
    n.quotes = _bool(d.get("quotes"), f"{path}.quotes", default=False)
    digits = d.get("digits")
    if digits is not None:
        n.digits = _choice(digits, f"{path}.digits", {"fa", "en"}, default=None)  # type: ignore[arg-type]
    return n


_LABEL_KEYS = ("figure", "table", "equation", "toc", "list_of_figures",
               "list_of_tables", "references", "footnotes", "abstract",
               "keywords", "declarations", "glossary", "abbreviations",
               "index")


def _parse_labels(raw: Any, path: str) -> dict[str, str]:
    if raw is None:
        return {}
    d = _as_dict(raw, path)
    out: dict[str, str] = {}
    for key, value in d.items():
        if key not in _LABEL_KEYS:
            _fail(f"{path}.{key}", f"unknown key; valid keys: {', '.join(_LABEL_KEYS)}")
        text = _str(value, f"{path}.{key}", allow_empty=False)
        try:
            text.format(n=1)
        except (KeyError, IndexError, ValueError):
            _fail(f"{path}.{key}", "a caption template may only use the {n} placeholder")
        out[key] = text
    return out


def _parse_references(raw: Any, path: str) -> dict[str, dict[str, str]]:
    """References as ``{key: {field: value}}`` or ``[{key: ..., ...}]``."""
    if raw is None:
        return {}
    out: dict[str, dict[str, str]] = {}
    items: list[tuple[str | None, Any]] = []
    if isinstance(raw, dict):
        items = list(raw.items())
    elif isinstance(raw, list):
        items = [(None, item) for item in raw]
    else:
        _fail(path, "expected an object keyed by citation key or an array of entries")
    for i, (key, entry) in enumerate(items):
        p = f"{path}.{key}" if key is not None else f"{path}[{i}]"
        d = _as_dict(entry, p)
        if key is None:
            key = _str(d.get("key", d.get("id")), f"{p}.key", allow_empty=False)
        if not isinstance(key, str) or not key.strip():
            _fail(p, "a reference needs a non-empty citation key")
        fields: dict[str, str] = {}
        for name, value in d.items():
            if name in ("key", "id"):
                continue
            if value is None:
                continue
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            fields[str(name).lower()] = str(value)
        out.setdefault(key.strip(), fields)
    return out


def _parse_footnotes(raw: Any, path: str, norm: Normalization) -> dict[str, str]:
    if raw is None:
        return {}
    d = _as_dict(raw, path)
    out: dict[str, str] = {}
    for key, value in d.items():
        out[str(key)] = _normalize(_str(value, f"{path}.{key}"), norm, f"{path}.{key}")
    return out


def _convert_auto_script_run(run: Run) -> None:
    if (run.superscript or run.subscript or run.code or run.link or run.math
            or run.ref or run.cite or run.footnote or run.index or run.image):
        return
    run.text = auto_script_unicode(run.text)


def _apply_auto_scripts(spec: DocumentSpec) -> None:
    """Turn ``x^2`` / ``Z_7`` markers into Unicode super/subscript characters.

    Keeping the base, exponent and surrounding expression in one run text
    lets the bidi isolator keep a whole formula such as ``37⁻¹ ≡ 46`` as one
    LTR span; the writers then split the script characters into real
    superscript/subscript runs or spans.  Code, links, LaTeX math, equations
    and URLs are left untouched; table cells, captions, footnotes and
    headers/footers get the same notation.
    """
    for block in spec.blocks:
        if isinstance(block, TextBlock):
            if block.kind == "code":
                continue
            for run in block.runs:
                _convert_auto_script_run(run)
            block.text = "".join(r.text for r in block.runs)
            if block.title:
                block.title = auto_script_unicode(block.title)
        elif isinstance(block, TableBlock):
            block.rows = [[auto_script_unicode(cell) for cell in row]
                          for row in block.rows]
            if block.caption:
                block.caption = auto_script_unicode(block.caption)
        elif isinstance(block, ImageBlock) and block.caption:
            block.caption = auto_script_unicode(block.caption)
        elif isinstance(block, ChartBlock):
            if block.title:
                block.title = auto_script_unicode(block.title)
            if block.caption:
                block.caption = auto_script_unicode(block.caption)
        elif isinstance(block, TocBlock):
            block.title = auto_script_unicode(block.title)
            for entry in block.entries:
                entry.title = auto_script_unicode(entry.title)
    if spec.abstract:
        spec.abstract = auto_script_unicode(spec.abstract)
    spec.keywords = [auto_script_unicode(k) for k in spec.keywords]
    spec.statements = {k: auto_script_unicode(v)
                       for k, v in spec.statements.items()}
    for key, text in spec.footnotes.items():
        spec.footnotes[key] = auto_script_unicode(text)
    for hf in (spec.header, spec.footer):
        if hf is None:
            continue
        hf.text = auto_script_unicode(hf.text)
        for run in hf.runs:
            _convert_auto_script_run(run)
        for line in hf.lines:
            line.text = auto_script_unicode(line.text)
            for run in line.runs:
                _convert_auto_script_run(run)


def _join_latin_units_in_spec(spec: DocumentSpec) -> None:
    """Apply :func:`join_latin_units` to every prose text in an RTL spec.

    Tables, paragraphs, captions, footnotes, TOC entries and headers/footers
    are covered.  Code blocks, inline code, links, LaTeX and bibliographic
    records are left untouched.
    """
    for block in spec.blocks:
        if isinstance(block, TextBlock):
            if block.kind == "code":
                continue
            for run in block.runs:
                if not (run.code or run.link or run.math):
                    run.text = join_latin_units(run.text)
            block.text = "".join(r.text for r in block.runs)
        elif isinstance(block, TableBlock):
            block.rows = [[join_latin_units(cell) for cell in row]
                          for row in block.rows]
            if block.caption:
                block.caption = join_latin_units(block.caption)
        elif isinstance(block, ImageBlock) and block.caption:
            block.caption = join_latin_units(block.caption)
        elif isinstance(block, TocBlock):
            block.title = join_latin_units(block.title)
            for entry in block.entries:
                entry.title = join_latin_units(entry.title)
    for key, text in spec.footnotes.items():
        spec.footnotes[key] = join_latin_units(text)
    for hf in (spec.header, spec.footer):
        if hf is None:
            continue
        hf.text = join_latin_units(hf.text)
        for line in hf.lines:
            line.text = join_latin_units(line.text)
            for run in line.runs:
                if not (run.code or run.link):
                    run.text = join_latin_units(run.text)


def parse_spec(raw: Any, *, source_dir: str | os.PathLike | None = None,
               resolve: bool = True) -> DocumentSpec:
    """Validate *raw* and return a :class:`DocumentSpec`."""
    if not isinstance(raw, dict):
        raise SpecError(f"document spec must be a JSON object, got {type(raw).__name__}")

    raw = dict(raw)
    style_name = raw.pop("style", None)
    if style_name is not None:
        from .styles import apply_style
        apply_style(raw, style_name)

    norm = _parse_normalization(raw.get("normalize"), "normalize")
    base_dir = os.path.abspath(os.fspath(source_dir)) if source_dir else os.getcwd()

    blocks_raw = raw.get("blocks")
    if blocks_raw is None:
        raise SpecError("missing required property 'blocks' (an array of content blocks)", "blocks")
    if not isinstance(blocks_raw, list):
        raise SpecError(f"expected an array of blocks, got {type(blocks_raw).__name__}", "blocks")

    defaults_raw = raw.get("defaults") if isinstance(raw.get("defaults"), dict) else {}
    page_raw = raw.get("page") if isinstance(raw.get("page"), dict) else {}
    doc_direction = (defaults_raw.get("direction")
                     if defaults_raw.get("direction") in ("rtl", "ltr")
                     else ("rtl" if page_raw.get("rtl") else "ltr"))

    blocks: list[Block] = []
    for i, b in enumerate(blocks_raw):
        blocks.extend(_parse_block(b, f"blocks[{i}]", norm, base_dir, doc_direction))

    citation_style = _choice(raw.get("citation_style"), "citation_style",
                             {"numeric", "author-year", "apa", "vancouver"},
                             default="numeric")
    csl_style = None
    if raw.get("csl") is not None:
        from .csl import parse_csl
        csl_raw = raw.get("csl")
        if not isinstance(csl_raw, str) or not csl_raw.strip():
            _fail("csl", "expected a CSL file path or XML text")
        if csl_raw.lstrip().startswith("<"):
            csl_xml = csl_raw
        else:
            csl_path = Path(csl_raw)
            if not csl_path.is_absolute():
                csl_path = Path(base_dir) / csl_path
            if not csl_path.exists():
                raise SpecError(f"csl file not found: {csl_path}", "csl")
            csl_xml = csl_path.read_text(encoding="utf-8-sig")
        csl_style = parse_csl(csl_xml)
    meta_raw = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
    meta = _parse_meta(raw.get("meta"), "meta")
    abstract = meta_raw.get("abstract")
    if abstract is not None:
        abstract = _str(abstract, "meta.abstract")
    keywords = _parse_keywords(
        meta_raw.get("keywords", raw.get("keywords")), "meta.keywords")
    authors = _parse_authors(meta_raw.get("authors", raw.get("authors")),
                             "meta.authors")
    affiliations = _parse_affiliations(
        meta_raw.get("affiliations", raw.get("affiliations")),
        "meta.affiliations")
    statements = _parse_statements(
        meta_raw.get("statements", raw.get("statements")), "meta.statements")
    spec = DocumentSpec(
        blocks=blocks,
        page=_parse_page(raw.get("page"), "page"),
        defaults=_parse_defaults(raw.get("defaults"), "defaults"),
        meta=meta,
        header=_parse_header_footer(raw.get("header"), "header", norm),
        footer=_parse_header_footer(raw.get("footer"), "footer", norm),
        page_numbers=_parse_page_numbers(raw.get("page_numbers"), "page_numbers"),
        normalization=norm,
        source_dir=base_dir,
        raw=copy.deepcopy(raw),
        toc=_bool(raw.get("toc"), "toc"),
        toc_levels=int(_num(raw.get("toc_levels"), "toc_levels", default=3, minimum=1, maximum=6)),
        heading_numbers=_bool(raw.get("heading_numbers"), "heading_numbers"),
        heading_number_depth=int(_num(raw.get("heading_number_depth"),
                                      "heading_number_depth", default=3, minimum=1, maximum=6)),
        bookmarks=_bool(raw.get("bookmarks"), "bookmarks"),
        list_of_figures=_bool(raw.get("list_of_figures"), "list_of_figures"),
        list_of_tables=_bool(raw.get("list_of_tables"), "list_of_tables"),
        labels=_parse_labels(raw.get("labels"), "labels"),
        citation_style=citation_style,
        csl_style=csl_style,
        references=_parse_references(raw.get("references"), "references"),
        footnotes=_parse_footnotes(raw.get("footnotes"), "footnotes", norm),
        cover=_bool(raw.get("cover"), "cover"),
        word_toc=_bool(raw.get("word_toc"), "word_toc"),
        authors=authors,
        affiliations=affiliations,
        abstract=abstract,
        keywords=keywords,
        statements=statements,
        chapter_numbering=_bool(raw.get("chapter_numbering"), "chapter_numbering"),
        glossary=_parse_glossary(raw.get("glossary"), "glossary", kind="glossary"),
        abbreviations=_parse_glossary(raw.get("abbreviations"), "abbreviations",
                                       kind="abbreviations"),
        table_caption=_choice(raw.get("table_caption"), "table_caption",
                              {"above", "below"}, default="below"),
        sections=_parse_sections(raw.get("sections"), "sections"),
        front_matter_roman=_bool(raw.get("front_matter_roman"),
                                 "front_matter_roman"),
        index=_bool(raw.get("index"), "index"),
        equations=_choice(raw.get("equations"), "equations",
                          {"omml", "image"}, default="omml"),
        tagged=_bool(raw.get("tagged"), "tagged", default=True),
    )
    if not blocks:
        # An empty document is valid (blank page) but almost always a mistake.
        raise SpecError("document has no content blocks", "blocks")
    _apply_auto_scripts(spec)
    if resolve:
        from .refs import resolve_document
        spec.warnings.extend(resolve_document(spec))
    if document_direction(spec) == "rtl":
        _join_latin_units_in_spec(spec)
    return spec


def load_spec(path: str | os.PathLike) -> DocumentSpec:
    """Load and validate a spec from a JSON file."""
    path = os.fspath(path)
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        raise SpecError(f"no such file: {path}", "spec") from None
    except json.JSONDecodeError as exc:
        raise SpecError(f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}", "spec") from None
    return parse_spec(raw, source_dir=os.path.dirname(os.path.abspath(path)))


#: Backwards-friendly alias.
validate_spec = load_spec
