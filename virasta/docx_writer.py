"""Write a :class:`virasta.model.DocumentSpec` to a .docx file.

Persian / mixed-direction handling is done with explicit OOXML:

* ``<w:bidi/>`` on the paragraph marks it as right-to-left.
* ``<w:rtl/>`` on a run marks that run as right-to-left.
* ``<w:rFonts w:cs="..."/>`` selects the complex-script font; ``ascii``/``hAnsi``
  select the Latin font.  Word picks the right slot per character, which is
  what makes mixed Persian/English lines render consistently.
* ``<w:szCs/>`` mirrors ``<w:sz/>`` for complex scripts.

For right-to-left paragraphs Word's ``<w:jc/>`` values are *logical*: "left"
means the leading (right) edge.  This was verified against Word itself, and is
why right alignment in an RTL paragraph is written without a ``jc``.

The same applies to ``<w:ind>``: Word 2013+ reads ``w:left`` as the *start*
indent of a bidi paragraph and ``w:right`` as the *end* indent, so a Persian
list is indented from the right by writing ``w:left`` (plus the explicit
``w:start``).  Paragraph borders, by contrast, are physical: ``w:left`` is
always drawn on the left-hand side.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from . import fonts as fontlib
from . import omml
from .docx_embed import embed_fonts
from .model import (
    AlgorithmBlock,
    DividerBlock,
    DocumentSpec,
    EquationBlock,
    HeaderFooter,
    ImageBlock,
    IndexBlock,
    PageBreakBlock,
    PageNumbers,
    SpacerBlock,
    TableBlock,
    TextBlock,
    TocBlock,
    block_spans_columns,
    load_spec,
    parse_spec,
    table_merge_maps,
)
from .images import image_align, image_size_mm
from .refs import callout_style, caption_text, labels_for, localize_digits
from .text import (
    auto_column_widths_pct,
    detect_direction,
    document_direction,
    format_list_number,
    has_ltr,
    has_rtl,
    is_mixed_script,
    isolate_caption_label,
    isolate_rtl_ltr_tokens,
    latin_script_size,
    script_segments,
    to_persian_digits,
)

# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------

RPR_ORDER = [
    "w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps",
    "w:smallCaps", "w:strike", "w:dstrike", "w:outline", "w:shadow",
    "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish",
    "w:webHidden", "w:color", "w:spacing", "w:w", "w:kern", "w:position",
    "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd",
    "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang",
    "w:eastAsianLayout", "w:specVanish", "w:oMath",
]

PPR_ORDER = [
    "w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr",
    "w:widowControl", "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd",
    "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
    "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
    "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
    "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
    "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
    "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
    "w:pPrChange",
]

SECTPR_ORDER = [
    "w:footnotePr", "w:endnotePr", "w:type", "w:pgSz", "w:pgMar",
    "w:paperSrc", "w:pgBorders", "w:lnNumType", "w:pgNumType", "w:cols",
    "w:formProt", "w:vAlign", "w:noEndnote", "w:titlePg", "w:textDirection",
    "w:bidi", "w:rtlGutter", "w:docGrid", "w:printerSettings", "w:sectPrChange",
]

TBLPR_ORDER = [
    "w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual",
    "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc",
    "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout",
    "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription",
]

TWIPS_PER_MM = 56.69291338582677

TCPR_ORDER = [
    "w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders",
    "w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText",
    "w:vAlign", "w:hideMark", "w:cellIns", "w:cellDel", "w:cellMerge",
    "w:tcPrChange",
]


def _insert_ordered(parent, child, order: list[str]) -> None:
    """Insert *child* into *parent* at its schema-correct position."""
    qorder = [qn(t) for t in order]
    tag = child.tag
    idx = qorder.index(tag) if tag in qorder else len(qorder)
    successors = set(qorder[idx + 1:])
    for existing in parent:
        if existing.tag in successors:
            existing.addprevious(child)
            return
    parent.append(child)


def _make(tag: str, **attrs: str):
    el = OxmlElement(tag)
    for k, v in attrs.items():
        el.set(qn(k), v)
    return el


def _ensure(parent, tag: str, order: list[str] | None = None):
    el = parent.find(qn(tag))
    if el is None:
        el = _make(tag)
        if order:
            _insert_ordered(parent, el, order)
        else:
            parent.append(el)
    return el


def _twips(mm: float) -> str:
    return str(int(round(mm * TWIPS_PER_MM)))


def _set_indent(ind, *, start: float | None = None, end: float | None = None,
                first: float | None = None, hanging: float | None = None) -> None:
    """Write *logical* indents (millimetres) onto a ``w:ind`` element.

    ``start``/``end`` are relative to the leading/trailing edge of the
    paragraph, whatever its direction.  Word 2013+ reads ``w:left``/``w:right``
    logically inside bidi paragraphs (left = start); ``w:start``/``w:end`` say
    the same thing explicitly.  Both spellings are written so that Word,
    LibreOffice and the OOXML schema agree on the result.
    """
    if start is not None:
        ind.set(qn("w:start"), _twips(start))
        ind.set(qn("w:left"), _twips(start))
    if end is not None:
        ind.set(qn("w:end"), _twips(end))
        ind.set(qn("w:right"), _twips(end))
    if first is not None:
        ind.set(qn("w:firstLine"), _twips(first))
    if hanging is not None:
        ind.set(qn("w:hanging"), _twips(hanging))


# ---------------------------------------------------------------------------
# Text direction / alignment resolution
# ---------------------------------------------------------------------------


class _Ctx:
    def __init__(self, spec: DocumentSpec):
        self.spec = spec
        self.rtl_doc = document_direction(spec) == "rtl"
        self.default_direction = self._default_direction()
        self.counters: dict[int, int] = {}
        self.in_list = False
        self.native_lists = spec.defaults.list_numbering == "native"
        self.numbering: _NativeNumbering | None = None
        self.current_num_id: int | None = None
        self.list_group_key: tuple[str, str] | None = None
        self.bookmark_id = 0
        self.warnings: list[str] = []

    def next_bookmark(self) -> int:
        self.bookmark_id += 1
        return self.bookmark_id

    def _default_direction(self) -> str:
        d = self.spec.defaults.direction
        if d in ("rtl", "ltr"):
            return d
        if self.spec.page.rtl:
            return "rtl"
        return "ltr"

    def direction(self, text: str, explicit: str = "auto") -> str:
        if explicit in ("rtl", "ltr"):
            return explicit
        base = document_direction(self.spec)
        if base == "rtl":
            # An RTL document stays RTL even when a block begins with a Latin
            # word (e.g. "HTTP ..." or the heading "IPv6"), so mixed Persian /
            # English lines keep their reading order and right alignment.
            return "rtl"
        return detect_direction(text, default=base)

    def align(self, align: str, direction: str, *, body: bool = True) -> str:
        """Resolve 'auto'/'start'/'end' to a *visual* alignment.

        ``auto`` is justified for body text (last line on the start edge) and
        start-aligned for structural blocks (``body=False``: headings, titles,
        lists, code, table cells).  An explicit ``defaults.align`` overrides
        both.
        """
        if align == "auto":
            if self.spec.defaults.align in ("left", "right", "center", "justify"):
                align = self.spec.defaults.align
            else:
                align = "justify" if body else "start"
        if align == "start":
            return "right" if direction == "rtl" else "left"
        if align == "end":
            return "left" if direction == "rtl" else "right"
        return align


class _NativeNumbering:
    """Emit real ``w:numbering`` definitions for opt-in native lists.

    A separate abstract definition is created per (kind, direction, format)
    triple so Persian lists can carry RTL runs and a ``fa-IR`` numbering
    language while English lists stay LTR, and so letter/roman outlines get
    the matching ``w:numFmt``.  Each list run gets its own ``w:num`` entry,
    which is what makes a list that follows body text restart at the
    requested ``start`` value.
    """

    _BULLET_MARKS = ["•", "◦", "▪", "–"]

    def __init__(self, doc):
        self.element = doc.part.numbering_part.element
        self.abstract_ids: dict[tuple[str, bool, str], int] = {}
        next_abstract = 0
        for an in self.element.findall(qn("w:abstractNum")):
            try:
                next_abstract = max(next_abstract,
                                    int(an.get(qn("w:abstractNumId"))) + 1)
            except (TypeError, ValueError):
                pass
        next_num = 1
        for num in self.element.findall(qn("w:num")):
            try:
                next_num = max(next_num, int(num.get(qn("w:numId"))) + 1)
            except (TypeError, ValueError):
                pass
        self.next_abstract = next_abstract
        self.next_num = next_num
        self._cs_font = fontlib.default_family()
        self._last_num_el = None
        existing = self.element.findall(qn("w:num"))
        self._last_num_el = existing[-1] if existing else None

    def _abstract(self, kind: str, rtl: bool, fmt: str = "decimal") -> int:
        key = (kind, rtl, fmt)
        if key in self.abstract_ids:
            return self.abstract_ids[key]
        aid = self.next_abstract
        self.next_abstract += 1
        el = _make("w:abstractNum", **{"w:abstractNumId": str(aid)})
        el.append(_make("w:multiLevelType", **{"w:val": "hybridMultilevel"}))
        for level in range(9):
            el.append(self._level(kind, rtl, level, fmt))
        # Abstract definitions precede all w:num entries in the schema.
        first_num = self.element.find(qn("w:num"))
        if first_num is not None:
            first_num.addprevious(el)
        else:
            self.element.append(el)
        self.abstract_ids[key] = aid
        return aid

    def _level(self, kind: str, rtl: bool, level: int, fmt: str = "decimal"):
        lvl = _make("w:lvl", **{"w:ilvl": str(level)})
        lvl.append(_make("w:start", **{"w:val": "1"}))
        if kind == "bullet":
            mark = self._BULLET_MARKS[min(level, len(self._BULLET_MARKS) - 1)]
            lvl.append(_make("w:numFmt", **{"w:val": "bullet"}))
            lvl.append(_make("w:lvlText", **{"w:val": mark}))
        else:
            lvl.append(_make("w:numFmt", **{"w:val": fmt}))
            lvl.append(_make("w:lvlText", **{"w:val": f"%{level + 1}."}))
        lvl.append(_make("w:lvlJc", **{"w:val": "left"}))

        pPr = _make("w:pPr")
        indent_mm = 7.0 + 7.0 * level
        ind = _make("w:ind")
        _set_indent(ind, start=indent_mm, hanging=6)
        pPr.append(ind)
        lvl.append(pPr)

        rPr = _make("w:rPr")
        rFonts = _make("w:rFonts")
        family = fontlib.canonical_family(self._cs_font)
        for attr in ("w:ascii", "w:hAnsi", "w:cs"):
            rFonts.set(qn(attr), family)
        rPr.append(rFonts)
        if rtl:
            rPr.append(_make("w:rtl"))
        rPr.append(_make("w:lang", **{"w:val": "en-US",
                                      "w:bidi": "fa-IR" if rtl else "en-US"}))
        lvl.append(rPr)
        return lvl

    def new_num(self, kind: str, rtl: bool, start: int, level: int,
                cs_font: str, fmt: str = "decimal") -> int:
        self._cs_font = cs_font
        aid = self._abstract(kind, rtl, fmt)
        num_id = self.next_num
        self.next_num += 1
        num = _make("w:num", **{"w:numId": str(num_id)})
        num.append(_make("w:abstractNumId", **{"w:val": str(aid)}))
        if start != 1:
            override = _make("w:lvlOverride", **{"w:ilvl": str(level)})
            override.append(_make("w:startOverride", **{"w:val": str(start)}))
            num.append(override)
        if self._last_num_el is not None:
            self._last_num_el.addnext(num)
        else:
            self.element.append(num)
        self._last_num_el = num
        return num_id



def _visual_align(align: str, rtl: bool) -> WD_ALIGN_PARAGRAPH | None:
    """Map a visual alignment to Word's value for a (possibly bidi) paragraph."""
    if align == "center":
        return WD_ALIGN_PARAGRAPH.CENTER
    if align == "justify":
        return WD_ALIGN_PARAGRAPH.JUSTIFY
    if rtl:
        # Logical values: 'left' is the leading edge (visually right).
        return None if align == "right" else WD_ALIGN_PARAGRAPH.RIGHT
    return WD_ALIGN_PARAGRAPH.RIGHT if align == "right" else None


# ---------------------------------------------------------------------------
# Run formatting
# ---------------------------------------------------------------------------


def _set_run_fonts(rPr, latin: str, cs: str) -> None:
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = _make("w:rFonts")
        _insert_ordered(rPr, rFonts, RPR_ORDER)
    rFonts.set(qn("w:ascii"), latin)
    rFonts.set(qn("w:hAnsi"), latin)
    rFonts.set(qn("w:cs"), cs)
    # Theme font attributes override explicit fonts in Word; strip them.
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        if rFonts.get(qn(attr)) is not None:
            del rFonts.attrib[qn(attr)]


def _set_rpr_child(rPr, tag: str, **attrs: str):
    el = rPr.find(qn(tag))
    if el is None:
        el = _make(tag)
        _insert_ordered(rPr, el, RPR_ORDER)
    for k, v in attrs.items():
        el.set(qn(k), v)
    if tag == "w:color":
        # Theme colours win over an explicit w:val; drop them.
        for attr in ("w:themeColor", "w:themeShade", "w:themeTint"):
            if el.get(qn(attr)) is not None:
                del el.attrib[qn(attr)]
    return el


def _in_bidi_paragraph(run) -> bool:
    """True when the run sits in a paragraph marked ``<w:bidi/>``."""
    el = run._r
    while el is not None:
        if el.tag == qn("w:p"):
            pPr = el.find(qn("w:pPr"))
            return pPr is not None and pPr.find(qn("w:bidi")) is not None
        el = el.getparent()
    return False


def format_run(run, *, latin_font: str, cs_font: str, size_pt: float | None,
               color: str | None, bold: bool, italic: bool, underline: bool,
               strike: bool, rtl: bool, vertical: str | None = None,
               language: str = "fa-IR",
               latin_size_pt: float | None = None) -> None:
    rPr = run._r.get_or_add_rPr()
    _set_run_fonts(rPr, latin_font, cs_font)
    if size_pt is not None:
        run.font.size = Pt(size_pt)
        _set_rpr_child(rPr, "w:szCs", **{"w:val": str(int(round(size_pt * 2)))})
    if latin_size_pt is not None and size_pt is not None:
        _set_rpr_child(rPr, "w:sz",
                       **{"w:val": str(int(round(latin_size_pt * 2)))})
    if color:
        run.font.color.rgb = RGBColor.from_string(color.upper())
    if bold:
        run.bold = True
        _set_rpr_child(rPr, "w:bCs", **{"w:val": "1"})
    if italic:
        run.italic = True
        _set_rpr_child(rPr, "w:iCs", **{"w:val": "1"})
    if underline:
        run.underline = True
    if strike:
        run.font.strike = True
    if vertical == "superscript":
        run.font.superscript = True
    elif vertical == "subscript":
        run.font.subscript = True
    # In an RTL (w:bidi) paragraph Word runs the Unicode bidi algorithm over
    # the whole paragraph correctly when the runs do not also carry w:rtl.
    # Marking individual runs as RTL makes Word reorder runs around inline
    # code/formatting boundaries (mixed Persian/English lines and punctuation
    # end up scrambled).  Runs in LTR paragraphs still need the flag.
    if rtl and not _in_bidi_paragraph(run):
        _set_rpr_child(rPr, "w:rtl")
    _set_rpr_child(rPr, "w:lang", **{"w:val": "en-US", "w:bidi": language})


def _add_hyperlink(paragraph, url: str, text: str, fmt: dict) -> None:
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = _make("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = paragraph.add_run(text)
    fmt = dict(fmt)
    fmt["color"] = fmt.get("color") or "0563C1"
    fmt["underline"] = True
    format_run(run, **fmt)
    hyperlink.append(run._r)
    paragraph._p.append(hyperlink)


def _bookmark_name(anchor: str) -> str:
    """Word bookmark name for an anchor (Word allows 40 chars, no leading digit)."""
    clean = re.sub(r"[^A-Za-z0-9_]", "_", anchor or "anchor")
    name = "_v_" + clean
    return name[:40]


def _wrap_bookmark(paragraph, ctx: _Ctx, anchor: str | None) -> None:
    if not anchor:
        return
    bid = str(ctx.next_bookmark())
    start = _make("w:bookmarkStart", **{"w:id": bid, "w:name": _bookmark_name(anchor)})
    end = _make("w:bookmarkEnd", **{"w:id": bid})
    p = paragraph._p
    pPr = p.find(qn("w:pPr"))
    if pPr is not None:
        pPr.addnext(start)
    else:
        p.insert(0, start)
    p.append(end)


def _add_internal_link(paragraph, anchor: str, text: str, fmt: dict) -> None:
    hyperlink = _make("w:hyperlink")
    hyperlink.set(qn("w:anchor"), _bookmark_name(anchor))
    run = paragraph.add_run(text)
    fmt = dict(fmt)
    fmt["underline"] = False
    format_run(run, **fmt)
    hyperlink.append(run._r)
    paragraph._p.append(hyperlink)


def _add_complex_field(paragraph, instr: str, cached: str, fmt_func=None) -> None:
    """Insert a complex field (e.g. ``PAGEREF _v_sec_1 \\h``)."""

    def fld(kind: str, child_tag: str | None = None, attrs: dict | None = None,
            text: str | None = None):
        run = paragraph.add_run()
        if fmt_func:
            fmt_func(run)
        if kind == "begin" or kind == "separate" or kind == "end":
            el = _make("w:fldChar", **{"w:fldCharType": kind})
            run._r.append(el)
        elif kind == "instr":
            el = _make(child_tag, **attrs)
            el.text = text
            run._r.append(el)
        elif kind == "text":
            t = _make("w:t")
            t.set(qn("xml:space"), "preserve")
            t.text = text
            run._r.append(t)

    fld("begin")
    fld("instr", "w:instrText", {"xml:space": "preserve"}, f" {instr} ")
    fld("separate")
    fld("text", text=cached)
    fld("end")


# ---------------------------------------------------------------------------
# Paragraph construction
# ---------------------------------------------------------------------------


def _apply_par_format(p, block: TextBlock, ctx: _Ctx, rtl: bool,
                      align: str) -> None:
    pf = p.paragraph_format
    spacing = block.line_spacing
    if spacing is None and block.kind in ("heading", "title"):
        # Headings inherit the style's tighter leading, as in the PDF.
        spacing = None
    elif spacing is None and block.kind == "code":
        spacing = 1.35
    else:
        spacing = ctx.spec.defaults.line_spacing if spacing is None else spacing
    if spacing is not None:
        pf.line_spacing = float(spacing)
    if block.space_before_pt is not None:
        pf.space_before = Pt(block.space_before_pt)
    if block.space_after_pt is not None:
        pf.space_after = Pt(block.space_after_pt)
    if block.keep_with_next:
        pf.keep_with_next = True
    if block.page_break_before:
        pf.page_break_before = True

    pPr = p._p.get_or_add_pPr()
    if rtl:
        _ensure(pPr, "w:bidi", PPR_ORDER)

    jc = _visual_align(align, rtl)
    if jc is not None:
        p.alignment = jc
    elif pPr.find(qn("w:jc")) is not None:
        pPr.remove(pPr.find(qn("w:jc")))

    start_mm = block.indent_left_mm
    end_mm = block.indent_right_mm
    first_mm = block.indent_first_mm
    if start_mm or end_mm or first_mm:
        ind = _ensure(pPr, "w:ind", PPR_ORDER)
        kw: dict = {}
        if start_mm:
            kw["start"] = start_mm
        if end_mm:
            kw["end"] = end_mm
        if first_mm > 0:
            kw["first"] = first_mm
        elif first_mm < 0:
            kw["hanging"] = -first_mm
        _set_indent(ind, **kw)

    if block.background:
        shd = _ensure(pPr, "w:shd", PPR_ORDER)
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), block.background.upper())
    if block.border:
        pBdr = _ensure(pPr, "w:pBdr", PPR_ORDER)
        for side in ("top", "left", "bottom", "right"):
            el = _make(f"w:{side}", **{"w:val": "single", "w:sz": "4",
                                       "w:space": "4", "w:color": "BFBFBF"})
            pBdr.append(el)


def _run_format(block: TextBlock, run_spec, ctx: _Ctx,
                force_italic: bool = False) -> dict:
    fam = fontlib.canonical_family(run_spec.font or block.font or ctx.spec.defaults.font)
    if block.kind == "code":
        # Code is monospace for both scripts, as in the HTML renderer.
        latin = fam
    else:
        latin = fontlib.canonical_family(ctx.spec.defaults.latin_font or fam)
    # Headings and the title inherit their size from the Word style; forcing
    # the body size onto every run would override the style and make headings
    # render as plain 12 pt text.
    if run_spec.size_pt is not None or block.size_pt is not None:
        size = run_spec.size_pt or block.size_pt
    elif block.kind in ("heading", "title"):
        size = None
    elif block.kind == "code":
        size = 9.5
    else:
        size = ctx.spec.defaults.size_pt
    if run_spec.color is not None:
        color = run_spec.color
    elif block.color is not None:
        color = block.color
    elif block.kind in ("heading", "title"):
        color = None
    elif block.kind == "quote":
        color = "444444"
    else:
        color = ctx.spec.defaults.color
    full_text = block.text or "".join(r.text for r in block.runs)
    mixed = (ctx.rtl_doc and block.kind != "code"
             and is_mixed_script(full_text))
    latin_size_pt = None
    if (mixed and size is not None and not run_spec.code
            and not run_spec.superscript and not run_spec.subscript
            and has_ltr(run_spec.text)):
        latin_size_pt = latin_script_size(
            size, ctx.spec.defaults.latin_size_ratio)
    vertical = None
    if run_spec.superscript:
        vertical = "superscript"
    elif run_spec.subscript:
        vertical = "subscript"
    return {
        "latin_font": latin,
        "cs_font": fam,
        "size_pt": size,
        "latin_size_pt": latin_size_pt,
        "color": color,
        "bold": bool(run_spec.bold or block.bold),
        # ``force_italic`` is used for quotes.  It has to travel through
        # ``format_run`` so that ``w:iCs`` is set too: Word takes the italic
        # flag of complex-script (Persian) text from ``w:iCs``, not ``w:i``.
        "italic": bool(run_spec.italic or block.italic or force_italic),
        "underline": bool(run_spec.underline or block.underline),
        "strike": bool(run_spec.strike),
        "vertical": vertical,
    }


def _add_runs(p, block: TextBlock, ctx: _Ctx, direction: str,
              force_italic: bool = False) -> None:
    base_rtl = direction == "rtl"
    for run_spec in block.runs:
        if run_spec.omml_tex and ctx.spec.equations != "image":
            xml = omml.latex_to_omml(run_spec.omml_tex)
            if xml is not None:
                p._p.append(parse_xml(xml.encode("utf-8")))
                continue
            message = ("inline equation is outside the OMML subset; DOCX "
                       f"uses an image: {run_spec.omml_tex[:60]}")
            if message not in ctx.warnings:
                ctx.warnings.append(message)
        if run_spec.image and not run_spec.text:
            # Rendered inline equation fallback.
            available = (ctx.spec.page.width_mm - ctx.spec.page.margins.left
                         - ctx.spec.page.margins.right)
            width = run_spec.width_mm or 18.0
            width = max(5.0, min(width, available * 0.8))
            try:
                r = p.add_run()
                r.add_picture(run_spec.image, width=Mm(width))
                continue
            except Exception:
                pass
        fmt = _run_format(block, run_spec, ctx, force_italic=force_italic)
        # Emit one run per formatted span with the paragraph's direction: Word
        # resolves bidi ordering for the whole paragraph with the Unicode
        # algorithm.  Splitting at script boundaries and tagging neutral
        # punctuation runs separately makes Word reorder Latin phrases wrongly.
        # Pure-Latin runs stay LTR so their Latin font is preserved on roundtrip;
        # numbering/digit runs inherit the paragraph direction.
        if not run_spec.text:
            continue
        text = (isolate_rtl_ltr_tokens(run_spec.text)
                if ctx.rtl_doc and base_rtl and not run_spec.preserve_digits
                else run_spec.text)
        rtl = base_rtl and (has_rtl(run_spec.text) or not has_ltr(run_spec.text))
        chunks = ([(text, "normal")] if run_spec.code
                  else script_segments(text))
        for chunk_text, script_kind in chunks:
            if not chunk_text:
                continue
            chunk_fmt = dict(fmt)
            if script_kind == "normal":
                pass
            elif script_kind == "superscript":
                chunk_fmt["vertical"] = "superscript"
            elif script_kind == "subscript":
                chunk_fmt["vertical"] = "subscript"
            if script_kind != "normal":
                chunk_fmt["latin_size_pt"] = None
            if run_spec.link:
                _add_hyperlink(p, run_spec.link, chunk_text,
                               {**chunk_fmt, "rtl": rtl})
            else:
                r = p.add_run(chunk_text)
                format_run(r, rtl=rtl, **chunk_fmt)


def _list_marker(block: TextBlock, direction: str, number: int,
                 digits: str | None = None) -> str:
    if block.list_kind == "bullet":
        marks = ["•", "◦", "▪", "–"]
        return marks[min(block.list_level, len(marks) - 1)]
    if digits == "en":
        use_fa = False
    elif digits == "fa":
        use_fa = True
    else:
        use_fa = direction == "rtl"
    raw = format_list_number(number, block.list_format)
    return (to_persian_digits(raw) if use_fa else raw) + "."


def _apply_list_indent(p, block: TextBlock, rtl: bool) -> None:
    """Indent a list item from its leading edge, marker hanging into the gap.

    This mirrors the HTML renderer (``padding-inline-start`` +
    ``text-indent:-1.3em``): the text sits 7 mm per level from the start edge
    and the marker is pulled back 6 mm towards the margin.
    """
    base_mm = 7.0 + 7.0 * block.list_level
    pPr = p._p.get_or_add_pPr()
    ind = _ensure(pPr, "w:ind", PPR_ORDER)
    _set_indent(ind, start=base_mm + block.indent_left_mm, hanging=6)


def add_text_block(doc, block: TextBlock, ctx: _Ctx, container=None) -> None:
    container = container if container is not None else doc

    text = block.text or "".join(r.text for r in block.runs)
    direction = ctx.direction(text, block.direction)
    rtl = direction == "rtl"
    body_text = not (block.is_heading or block.kind in ("title", "code")
                     or block.list_kind)
    align = ctx.align(block.align, direction, body=body_text)

    if block.is_heading:
        style = f"Heading {min(block.level or 1, 6)}"
        p = container.add_paragraph(style=style)
    elif block.kind == "title":
        p = container.add_paragraph(style="Title")
    else:
        p = container.add_paragraph()

    _apply_par_format(p, block, ctx, rtl, align)

    if block.kind in ("quote", "code"):
        pPr = p._p.get_or_add_pPr()
        ind = _ensure(pPr, "w:ind", PPR_ORDER)
        extra = block.indent_left_mm or 8
        # Indent from the *leading* edge, like ``padding-inline-start`` in the
        # HTML renderer.  The quote rule is a border, which is physical.
        _set_indent(ind, start=extra)
        if block.kind == "code":
            shd = _ensure(pPr, "w:shd", PPR_ORDER)
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), "F5F5F5")
        else:  # quote: the same inline-start rule the HTML renderer draws
            pBdr = _ensure(pPr, "w:pBdr", PPR_ORDER)
            pBdr.append(_make("w:right" if rtl else "w:left",
                              **{"w:val": "single", "w:sz": "20",
                                 "w:space": "8", "w:color": "D0D0D0"}))

    if block.kind == "callout":
        title_text, bg, border = callout_style(block.variant, rtl=rtl,
                                               title=block.title)
        pPr = p._p.get_or_add_pPr()
        shd = _ensure(pPr, "w:shd", PPR_ORDER)
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), (block.background or bg).upper())
        pBdr = _ensure(pPr, "w:pBdr", PPR_ORDER)
        pBdr.append(_make("w:right" if rtl else "w:left",
                          **{"w:val": "single", "w:sz": "24",
                             "w:space": "8", "w:color": border.upper()}))
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(8)
        p.paragraph_format.keep_together = True
        title_run = p.add_run(title_text)
        latin_family = fontlib.canonical_family(ctx.spec.defaults.latin_font)
        cs_family = fontlib.canonical_family(ctx.spec.defaults.font)
        format_run(title_run, rtl=rtl, latin_font=latin_family,
                   cs_font=cs_family,
                   size_pt=block.size_pt or ctx.spec.defaults.size_pt,
                   color=block.color or ctx.spec.defaults.color,
                   bold=True, italic=False, underline=False, strike=False)
        title_run.add_break()

    if block.list_kind:
        level = block.list_level
        # A new list starts at the first item of a list block, after any
        # non-list block, or when the kind/format changes.  Numbering then
        # restarts at ``start``; deeper levels are reset, as in Word.
        new_list = (block.list_first or not ctx.in_list
                    or ctx.list_group_key != (block.list_kind, block.list_format))
        if ctx.native_lists and ctx.numbering is not None:
            if new_list or ctx.current_num_id is None:
                ctx.current_num_id = ctx.numbering.new_num(
                    block.list_kind, rtl, block.list_start, level,
                    block.font or ctx.spec.defaults.font, block.list_format)
            _apply_list_indent(p, block, rtl)
            pPr = p._p.get_or_add_pPr()
            numPr = _ensure(pPr, "w:numPr", PPR_ORDER)
            for child in list(numPr):
                numPr.remove(child)
            numPr.append(_make("w:ilvl", **{"w:val": str(level)}))
            numPr.append(_make("w:numId",
                               **{"w:val": str(ctx.current_num_id)}))
        else:
            if new_list:
                ctx.counters.clear()
            if block.list_kind == "number":
                ctx.counters[level] = ctx.counters.get(level, block.list_start - 1) + 1
                for deeper in [k for k in ctx.counters if k > level]:
                    del ctx.counters[deeper]
                number = ctx.counters[level]
            else:
                number = block.list_start + block.list_index
            marker = _list_marker(block, direction, number,
                                  ctx.spec.normalization.digits)
            _apply_list_indent(p, block, rtl)
            mr = p.add_run(marker + " ")
            fmt = {
                "latin_font": fontlib.canonical_family(ctx.spec.defaults.latin_font),
                "cs_font": fontlib.canonical_family(ctx.spec.defaults.font),
                "size_pt": block.size_pt or ctx.spec.defaults.size_pt,
                "color": block.color or ctx.spec.defaults.color,
                "bold": block.bold, "italic": False, "underline": False,
                "strike": False, "vertical": None,
            }
            format_run(mr, rtl=rtl, **fmt)
        ctx.in_list = True
        ctx.list_group_key = (block.list_kind, block.list_format)
    else:
        ctx.in_list = False
        ctx.list_group_key = None
        ctx.current_num_id = None

    _add_runs(p, block, ctx, direction, force_italic=block.kind == "quote")
    if block.is_heading and block.label:
        _wrap_bookmark(p, ctx, block.label)
    index_anchor = getattr(block, "index_anchor", None)
    if index_anchor:
        _wrap_bookmark(p, ctx, index_anchor)
    if block.keep_with_next:
        p.paragraph_format.keep_with_next = True


# ---------------------------------------------------------------------------
# Tables, images, misc blocks
# ---------------------------------------------------------------------------


def _table_borders(borders: bool, color: str = "BFBFBF") -> OxmlElement:
    el = _make("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        if borders:
            el.append(_make(f"w:{side}", **{"w:val": "single", "w:sz": "4",
                                            "w:space": "0", "w:color": color}))
        else:
            el.append(_make(f"w:{side}", **{"w:val": "nil"}))
    return el


def _caption_paragraph(container, block, ctx: _Ctx, kind: str,
                       keep_with_next: bool = False, anchor: str | None = None):
    """Centred caption paragraph with a bold generated label (``شکل ۱:``)."""
    labels = labels_for(ctx.spec)
    label, body = caption_text(ctx.spec, kind, block.number, block.caption, labels)
    cp = container.add_paragraph()
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cp.paragraph_format.space_before = Pt(8 if keep_with_next else 3)
    cp.paragraph_format.space_after = Pt(2 if keep_with_next else 10)
    cp.paragraph_format.keep_with_next = bool(keep_with_next)
    sample = f"{label} {body}".strip()
    direction = ctx.direction(sample or body or label)
    if direction == "rtl":
        _ensure(cp._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
    latin_family = fontlib.canonical_family(ctx.spec.defaults.latin_font)
    cs_family = fontlib.canonical_family(ctx.spec.defaults.font)
    size = max(7.0, ctx.spec.defaults.size_pt - 1.5)
    color = getattr(ctx.spec, "caption_color", None) or "444444"

    def fmt(bold: bool):
        return dict(
            latin_font=latin_family, cs_font=cs_family, size_pt=size,
            color=color, bold=bold, italic=False, underline=False,
            strike=False, rtl=direction == "rtl", vertical=None)

    if ctx.rtl_doc and direction == "rtl":
        label = isolate_caption_label(label)
        body = isolate_rtl_ltr_tokens(body)
    if label:
        r = cp.add_run(label + (": " if body else ""))
        format_run(r, **fmt(True))
    if body:
        r = cp.add_run(body)
        format_run(r, **fmt(False))
    if anchor:
        _wrap_bookmark(cp, ctx, anchor)
    return cp


def add_table(doc, block: TableBlock, ctx: _Ctx) -> None:
    caption_above = getattr(ctx.spec, "table_caption", "below") == "above"
    if block.caption and caption_above:
        _caption_paragraph(doc, block, ctx, "table", keep_with_next=True,
                           anchor=block.label)
    n_cols = len(block.rows[0])
    table = doc.add_table(rows=len(block.rows), cols=n_cols)
    table.autofit = False
    tbl = table._tbl
    tblPr = tbl.tblPr

    sample_text = " ".join(" ".join(row) for row in block.rows[:3])
    direction = ctx.direction(sample_text, block.direction)
    rtl = direction == "rtl"
    if rtl:
        _insert_ordered(tblPr, _make("w:bidiVisual"), TBLPR_ORDER)

    available_mm = (ctx.spec.page.width_mm - ctx.spec.page.margins.left
                    - ctx.spec.page.margins.right)
    total_twips = int(round(available_mm * TWIPS_PER_MM))

    layout = _ensure(tblPr, "w:tblLayout", TBLPR_ORDER)
    layout.set(qn("w:type"), "fixed")
    width_el = _ensure(tblPr, "w:tblW", TBLPR_ORDER)
    width_el.set(qn("w:w"), str(total_twips))
    width_el.set(qn("w:type"), "dxa")
    existing_borders = tblPr.find(qn("w:tblBorders"))
    if existing_borders is not None:
        tblPr.remove(existing_borders)
    _insert_ordered(tblPr, _table_borders(block.borders), TBLPR_ORDER)

    existing_mar = tblPr.find(qn("w:tblCellMar"))
    if existing_mar is not None:
        tblPr.remove(existing_mar)
    mar = _make("w:tblCellMar")
    pad = str(int(round(block.cell_padding_pt * 20)))
    for side in ("top", "left", "bottom", "right"):
        mar.append(_make(f"w:{side}", **{"w:w": pad, "w:type": "dxa"}))
    _insert_ordered(tblPr, mar, TBLPR_ORDER)

    if block.widths_pct:
        widths_mm = [available_mm * pct / 100.0 for pct in block.widths_pct]
    else:
        widths_pct = auto_column_widths_pct(block.rows)
        widths_mm = [available_mm * pct / 100.0 for pct in widths_pct]

    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths_mm):
            gc.set(qn("w:w"), str(int(round(w * TWIPS_PER_MM))))

    tops, covered = table_merge_maps(block)
    for (r, c), (rs, cs) in sorted(tops.items()):
        if rs > 1 or cs > 1:
            try:
                table.cell(r, c).merge(table.cell(r + rs - 1, c + cs - 1))
            except Exception:
                pass

    size = block.size_pt or ctx.spec.defaults.size_pt
    font_family = fontlib.canonical_family(block.font or ctx.spec.defaults.font)
    latin_family = fontlib.canonical_family(ctx.spec.defaults.latin_font or font_family)
    cell_align = ctx.align(block.align, direction, body=False)
    if cell_align == "justify":
        cell_align = "right" if direction == "rtl" else "left"

    for r_idx, row in enumerate(block.rows):
        is_header = block.header and r_idx == 0
        tr = table.rows[r_idx]
        trPr = tr._tr.get_or_add_trPr()
        if is_header:
            trPr.append(_make("w:tblHeader"))
        trPr.append(_make("w:cantSplit"))
        for c_idx, value in enumerate(row):
            if (r_idx, c_idx) in covered:
                continue
            cell = table.cell(r_idx, c_idx)
            span_cols = tops.get((r_idx, c_idx), (1, 1))[1]
            cell.width = Mm(sum(widths_mm[c_idx:c_idx + span_cols])
                            or widths_mm[c_idx])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            for extra in cell.paragraphs[1:]:
                extra._p.getparent().remove(extra._p)

            if is_header and block.header_bg:
                tcPr = cell._tc.get_or_add_tcPr()
                shd = _make("w:shd", **{"w:val": "clear", "w:color": "auto",
                                        "w:fill": block.header_bg.upper()})
                _insert_ordered(tcPr, shd, TCPR_ORDER)

            p = cell.paragraphs[0]
            cell_dir = direction
            cell_rtl = cell_dir == "rtl"
            col_align = (block.col_aligns[c_idx]
                         if block.col_aligns and c_idx < len(block.col_aligns)
                         else None)
            if is_header:
                jc = WD_ALIGN_PARAGRAPH.CENTER
            elif col_align and col_align != "auto":
                effective = ctx.align(col_align, direction, body=False)
                jc = _visual_align(effective, cell_rtl)
            elif ctx.spec.defaults.align in ("left", "right", "center", "justify"):
                jc = _visual_align(ctx.spec.defaults.align, cell_rtl)
            else:
                jc = WD_ALIGN_PARAGRAPH.CENTER
            if jc is not None:
                p.alignment = jc
            if cell_rtl:
                _ensure(p._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15

            mixed_cell = (ctx.rtl_doc and cell_rtl
                          and is_mixed_script(value))
            latin_size = (latin_script_size(
                size, ctx.spec.defaults.latin_size_ratio)
                if mixed_cell else None)
            if value:
                if ctx.rtl_doc and cell_rtl:
                    value = isolate_rtl_ltr_tokens(value)
                for chunk, script in script_segments(value):
                    if not chunk:
                        continue
                    r = p.add_run(chunk)
                    format_run(r, latin_font=latin_family, cs_font=font_family,
                               size_pt=size, color=ctx.spec.defaults.color,
                               bold=bool(is_header and block.header_bold),
                               italic=False, underline=False, strike=False,
                               rtl=cell_rtl,
                               vertical=None if script == "normal" else script,
                               latin_size_pt=latin_size)


    if block.caption and not caption_above:
        _caption_paragraph(doc, block, ctx, "table", keep_with_next=False,
                           anchor=block.label)


def _image_stream(block: ImageBlock):
    if block.data is not None:
        return io.BytesIO(block.data)
    return open(block.path, "rb")


def add_image(doc, block: ImageBlock, ctx: _Ctx) -> None:
    reserve = 14.0 if block.caption else 4.0
    width, height = image_size_mm(block, ctx.spec.page, reserve_mm=reserve)

    p = doc.add_paragraph()
    align = image_align(block.align, ctx.rtl_doc)
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT,
                   "center": WD_ALIGN_PARAGRAPH.CENTER,
                   "right": WD_ALIGN_PARAGRAPH.RIGHT}[align]
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2 if block.caption else 6)
    p.paragraph_format.keep_with_next = bool(block.caption)
    run = p.add_run()
    stream = _image_stream(block)
    try:
        shape = run.add_picture(stream, width=Mm(width), height=Mm(height))
    finally:
        if block.data is None and hasattr(stream, "close"):
            stream.close()
    alt_text = block.alt
    if not alt_text and block.caption:
        label, body = caption_text(ctx.spec, "figure", block.number, block.caption)
        alt_text = f"{label}: {body}" if label and body else (label or body)
    if alt_text:
        try:
            shape._inline.docPr.set("descr", alt_text)
        except Exception:
            pass

    if block.caption:
        _caption_paragraph(doc, block, ctx, "figure", keep_with_next=False,
                           anchor=block.label)


def add_spacer(doc, block: SpacerBlock) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = Pt(max(block.height_pt, 1))
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    r = p.add_run("")
    r.font.size = Pt(1)


def add_divider(doc, block: DividerBlock) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(6)
    pPr = p._p.get_or_add_pPr()
    pBdr = _ensure(pPr, "w:pBdr", PPR_ORDER)
    pBdr.append(_make("w:bottom", **{"w:val": "single",
                                     "w:sz": str(int(round(block.width_pt * 8))),
                                     "w:space": "1", "w:color": block.color.upper()}))


def _plain_table(doc, rows: int, cols: int, widths_mm: list[float],
                 ctx: _Ctx, rtl: bool):
    table = doc.add_table(rows=rows, cols=cols)
    table.autofit = False
    tbl = table._tbl
    tblPr = tbl.tblPr
    if rtl:
        _insert_ordered(tblPr, _make("w:bidiVisual"), TBLPR_ORDER)
    existing = tblPr.find(qn("w:tblBorders"))
    if existing is not None:
        tblPr.remove(existing)
    _insert_ordered(tblPr, _table_borders(False), TBLPR_ORDER)
    existing_mar = tblPr.find(qn("w:tblCellMar"))
    if existing_mar is not None:
        tblPr.remove(existing_mar)
    mar = _make("w:tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        mar.append(_make(f"w:{side}", **{"w:w": "20", "w:type": "dxa"}))
    _insert_ordered(tblPr, mar, TBLPR_ORDER)
    layout = _ensure(tblPr, "w:tblLayout", TBLPR_ORDER)
    layout.set(qn("w:type"), "fixed")
    total = int(round(sum(widths_mm) * TWIPS_PER_MM))
    width_el = _ensure(tblPr, "w:tblW", TBLPR_ORDER)
    width_el.set(qn("w:w"), str(total))
    width_el.set(qn("w:type"), "dxa")
    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths_mm):
            gc.set(qn("w:w"), str(int(round(w * TWIPS_PER_MM))))
    for row in table.rows:
        trPr = row._tr.get_or_add_trPr()
        trPr.append(_make("w:cantSplit"))
        for idx, cell in enumerate(row.cells):
            cell.width = Mm(widths_mm[idx])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    return table


def add_equation(doc, block: EquationBlock, ctx: _Ctx) -> None:
    spec = ctx.spec
    omml_xml = None
    if spec.equations != "image":
        omml_xml = omml.latex_to_omml(block.latex)
        if omml_xml is None:
            message = ("equation is outside the OMML subset; DOCX uses an "
                       f"image: {block.latex[:60]}")
            if message not in ctx.warnings:
                ctx.warnings.append(message)
    image_path = block.path
    width, height = block.width_mm, block.height_mm
    if omml_xml is None and (not image_path or not Path(image_path).exists()):
        from .refs import render_latex_png
        try:
            image_path, width, height = render_latex_png(block.latex, fontsize=14.0)
        except Exception:
            text = block.latex
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(text)
            format_run(r, latin_font=fontlib.canonical_family(spec.defaults.latin_font),
                       cs_font=fontlib.canonical_family(spec.defaults.font),
                       size_pt=spec.defaults.size_pt, color=spec.defaults.color,
                       bold=False, italic=False, underline=False, strike=False,
                       rtl=False, vertical=None)
            return
    available = (spec.page.width_mm - spec.page.margins.left
                 - spec.page.margins.right)
    widths = [available * 0.12, available * 0.76, available * 0.12]
    rtl = spec.page.rtl or ctx.default_direction == "rtl"
    table = _plain_table(doc, 1, 3, widths, ctx, rtl)
    row = table.rows[0]
    # Column order in OOXML is logical: with bidiVisual the number ends up on
    # the outer edge (left for RTL, right for LTR).
    img_p = row.cells[1].paragraphs[0]
    img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    img_p.paragraph_format.space_before = Pt(4)
    img_p.paragraph_format.space_after = Pt(4)
    if omml_xml is not None:
        img_p._p.append(parse_xml(omml_xml.encode("utf-8")))
    else:
        max_w = available * 0.74
        add_w = min(width or max_w, max_w)
        add_h = (height * add_w / width) if (width and height and width > 0) else None
        run = img_p.add_run()
        kwargs = {"width": Mm(add_w)}
        if add_h:
            kwargs["height"] = Mm(add_h)
        run.add_picture(image_path, **kwargs)

    num_p = row.cells[2].paragraphs[0]
    num_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if block.number is not None:
        text = localize_digits(spec, f"({block.number})")
        r = num_p.add_run(text)
        format_run(r, latin_font=fontlib.canonical_family(spec.defaults.latin_font),
                   cs_font=fontlib.canonical_family(spec.defaults.font),
                   size_pt=spec.defaults.size_pt, color=spec.defaults.color,
                   bold=False, italic=False, underline=False, strike=False,
                   rtl=False, vertical=None)
    num_p.paragraph_format.keep_with_next = False
    if block.label:
        _wrap_bookmark(num_p, ctx, block.label)


def add_algorithm(doc, block: AlgorithmBlock, ctx: _Ctx) -> None:
    """Numbered pseudocode: caption above, bordered monospace box below."""
    spec = ctx.spec
    lines_text = "\n".join(block.lines)
    if block.direction in ("rtl", "ltr"):
        rtl = block.direction == "rtl"
    else:
        rtl = detect_direction(lines_text, default="ltr") == "rtl"
    label, caption = caption_text(spec, "algorithm", block.number,
                                  block.caption)
    sample = f"{label} {caption or ''}"
    cap_direction = ctx.direction(sample)
    cap_rtl = cap_direction == "rtl"
    if ctx.rtl_doc and cap_rtl:
        label = isolate_caption_label(label)
        caption = isolate_rtl_ltr_tokens(caption)
    cap = doc.add_paragraph()
    cap.paragraph_format.space_before = Pt(6)
    cap.paragraph_format.space_after = Pt(2)
    cap.paragraph_format.keep_with_next = True
    if cap_rtl:
        _ensure(cap._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
    latin_family = fontlib.canonical_family(spec.defaults.latin_font)
    cs_family = fontlib.canonical_family(spec.defaults.font)
    size = max(7.0, spec.defaults.size_pt - 1.5)
    fmt = dict(latin_font=latin_family, cs_font=cs_family, size_pt=size,
               color=spec.defaults.color, bold=True, italic=False,
               underline=False, strike=False, rtl=cap_rtl, vertical=None)
    if label:
        r = cap.add_run(label + (": " if caption else ""))
        format_run(r, **fmt)
    if caption:
        r = cap.add_run(caption)
        format_run(r, **{**fmt, "bold": False})
    if block.label:
        _wrap_bookmark(cap, ctx, block.label)

    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(10)
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.keep_together = True
    pPr = p._p.get_or_add_pPr()
    if rtl:
        _ensure(pPr, "w:bidi", PPR_ORDER)
    pBdr = _ensure(pPr, "w:pBdr", PPR_ORDER)
    for side in ("top", "left", "bottom", "right"):
        pBdr.append(_make(f"w:{side}", **{"w:val": "single", "w:sz": "4",
                                          "w:space": "6", "w:color": "CBD5E1"}))
    shd = _ensure(pPr, "w:shd", PPR_ORDER)
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), "F8FAFC")
    r = p.add_run(lines_text)
    format_run(r, latin_font="Consolas", cs_font=cs_family, size_pt=9.5,
               color=spec.defaults.color, bold=False, italic=False,
               underline=False, strike=False, rtl=rtl, vertical=None)


def add_toc(doc, block: TocBlock, ctx: _Ctx) -> None:
    spec = ctx.spec
    rtl = spec.page.rtl or ctx.default_direction == "rtl"
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(14)
    title_p.paragraph_format.space_after = Pt(8)
    title_p.paragraph_format.keep_with_next = True
    if rtl:
        _ensure(title_p._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
    title_run = title_p.add_run(block.title)
    format_run(title_run, latin_font=fontlib.canonical_family(spec.defaults.latin_font),
               cs_font=fontlib.canonical_family(spec.defaults.font),
               size_pt=max(spec.defaults.size_pt + 3, 15.0),
               color=spec.defaults.color, bold=True, italic=False,
               underline=False, strike=False, rtl=rtl, vertical=None)
    if not block.entries:
        return
    available = (spec.page.width_mm - spec.page.margins.left
                 - spec.page.margins.right)
    latin = fontlib.canonical_family(spec.defaults.latin_font)
    cs = fontlib.canonical_family(spec.defaults.font)
    size = max(8.0, spec.defaults.size_pt - 1.0)

    if spec.word_toc and block.kind == "toc":
        # A real Word TOC field: Word builds the entire hierarchy (with live
        # page numbers) from Heading styles when fields are updated.  No
        # cached PAGEREF rows are written, so wrong placeholder numbers never
        # leak into an exported PDF.
        fld = _make("w:fldSimple",
                    **{"w:instr": ' TOC \\o "1-3" \\h \\z \\u ',
                       "w:dirty": "true"})
        title_p._p.addnext(fld)
        return
    available = (spec.page.width_mm - spec.page.margins.left
                 - spec.page.margins.right)
    widths = [available * 0.86, available * 0.14]
    table = _plain_table(doc, len(block.entries), 2, widths, ctx, rtl)
    for r_idx, entry in enumerate(block.entries):
        row = table.rows[r_idx]
        title_cell = row.cells[0].paragraphs[0]
        if entry.level > 1:
            title_cell.paragraph_format.left_indent = Mm(5.0 * (entry.level - 1))
            size_here = size
        else:
            size_here = size + (0.5 if block.kind != "toc" else 0.0)
        if rtl:
            _ensure(title_cell._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
        fmt = dict(latin_font=latin, cs_font=cs, size_pt=size_here,
                   color=spec.defaults.color, bold=False, italic=False,
                   underline=False, strike=False, rtl=rtl, vertical=None)
        if entry.anchor:
            _add_internal_link(title_cell, entry.anchor, entry.title, fmt)
        else:
            run = title_cell.add_run(entry.title)
            format_run(run, **fmt)
        page_cell = row.cells[1].paragraphs[0]
        page_cell.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if rtl:
            _ensure(page_cell._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
        page_fmt = dict(fmt)
        page_fmt["rtl"] = False

        def apply_page(run, pf=page_fmt):
            format_run(run, **pf)

        cached = str(entry.page) if entry.page is not None else "1"
        bookmark = _bookmark_name(entry.anchor)
        _add_complex_field(page_cell, f"PAGEREF {bookmark} \\h", cached, apply_page)


# ---------------------------------------------------------------------------
# Header / footer / page numbers
# ---------------------------------------------------------------------------


def add_index(doc, block: IndexBlock, ctx: _Ctx) -> None:
    spec = ctx.spec
    rtl = spec.page.rtl or ctx.default_direction == "rtl"
    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(14)
    title_p.paragraph_format.space_after = Pt(8)
    title_p.paragraph_format.keep_with_next = True
    if rtl:
        _ensure(title_p._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
    title_run = title_p.add_run(block.title)
    format_run(title_run,
               latin_font=fontlib.canonical_family(spec.defaults.latin_font),
               cs_font=fontlib.canonical_family(spec.defaults.font),
               size_pt=max(spec.defaults.size_pt + 3, 15.0),
               color=spec.defaults.color, bold=True, italic=False,
               underline=False, strike=False, rtl=rtl, vertical=None)
    if not block.entries:
        return
    available = (spec.page.width_mm - spec.page.margins.left
                 - spec.page.margins.right)
    widths = [available * 0.78, available * 0.22]
    table = _plain_table(doc, len(block.entries), 2, widths, ctx, rtl)
    latin = fontlib.canonical_family(spec.defaults.latin_font)
    cs = fontlib.canonical_family(spec.defaults.font)
    size = max(8.0, spec.defaults.size_pt - 1.0)
    sep = "، " if rtl else ", "
    for r_idx, entry in enumerate(block.entries):
        row = table.rows[r_idx]
        term_p = row.cells[0].paragraphs[0]
        if rtl:
            _ensure(term_p._p.get_or_add_pPr(), "w:bidi", PPR_ORDER)
        fmt = dict(latin_font=latin, cs_font=cs, size_pt=size,
                   color=spec.defaults.color, bold=False, italic=False,
                   underline=False, strike=False, rtl=rtl, vertical=None)
        run = term_p.add_run(entry.term)
        format_run(run, **fmt)
        pages_p = row.cells[1].paragraphs[0]
        pages_p.alignment = WD_ALIGN_PARAGRAPH.CENTER

        def apply_page(page_run, pf=dict(fmt, rtl=False)):
            format_run(page_run, **pf)

        for i, anchor in enumerate(entry.anchors):
            if i:
                sep_run = pages_p.add_run(sep)
                format_run(sep_run, **fmt)
            cached = str(entry.pages[i]) if i < len(entry.pages) else "1"
            _add_complex_field(
                pages_p, f"PAGEREF {_bookmark_name(anchor)} \\h", cached,
                apply_page)


def _add_field(paragraph, instr: str, placeholder: str, fmt: dict) -> None:
    fld = _make("w:fldSimple")
    fld.set(qn("w:instr"), f" {instr} ")
    run = paragraph.add_run(placeholder)
    format_run(run, **fmt)
    fld.append(run._r)
    paragraph._p.append(fld)


def _format_hf_paragraph(p, hf: HeaderFooter | PageNumbers, ctx: _Ctx,
                         text: str, size_pt: float, color: str,
                         align: str, direction: str,
                         runs=None) -> None:
    rtl = direction == "rtl"
    pPr = p._p.get_or_add_pPr()
    if rtl:
        _ensure(pPr, "w:bidi", PPR_ORDER)
    jc = _visual_align(align, rtl)
    if jc is not None:
        p.alignment = jc
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.0

    fmt_base = {
        "latin_font": fontlib.canonical_family(ctx.spec.defaults.latin_font),
        "cs_font": fontlib.canonical_family(ctx.spec.defaults.font),
        "size_pt": size_pt,
        "latin_size_pt": (latin_script_size(
            size_pt, ctx.spec.defaults.latin_size_ratio)
            if ctx.rtl_doc and is_mixed_script(text) else None),
        "color": color,
        "bold": False, "italic": False, "underline": False, "strike": False,
        "vertical": None,
    }
    if runs:
        for run_spec in runs:
            if not run_spec.text:
                continue
            fmt = dict(fmt_base)
            if run_spec.size_pt is not None:
                fmt["size_pt"] = run_spec.size_pt
            if run_spec.color is not None:
                fmt["color"] = run_spec.color
            fmt["bold"] = run_spec.bold
            fmt["italic"] = run_spec.italic
            fmt["underline"] = run_spec.underline
            fmt["strike"] = run_spec.strike
            run_text = (isolate_rtl_ltr_tokens(run_spec.text)
                        if ctx.rtl_doc and rtl else run_spec.text)
            r = p.add_run(run_text)
            format_run(r, rtl=rtl, **fmt)
        return
    hf_text = isolate_rtl_ltr_tokens(text) if ctx.rtl_doc and rtl else text
    r = p.add_run(hf_text)
    format_run(r, rtl=rtl, **fmt_base)


def _reset_container(container) -> None:
    """Remove every paragraph from a header/footer part.

    The content is rebuilt from scratch by :func:`_add_header_footer`; a
    part without paragraphs is fine while building because the caller adds
    one back when it ends up empty.
    """
    for paragraph in list(container.paragraphs):
        el = paragraph._p
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)


def _add_header_footer(section, spec: DocumentSpec, ctx: _Ctx) -> None:
    hdr = spec.header
    ftr = spec.footer
    pn = spec.page_numbers
    need_hf = bool(hdr or ftr or (pn and pn.enabled))
    if not need_hf:
        return

    hide_first = False
    if hdr and not hdr.show_on_first_page:
        hide_first = True
    if ftr and not ftr.show_on_first_page:
        hide_first = True
    if pn and pn.enabled and not pn.show_on_first_page:
        hide_first = True
    if hide_first:
        section.different_first_page_header_footer = True

    def fill_hf(container, content: HeaderFooter, which: str):
        lines = content.resolved_lines()
        for idx, line in enumerate(lines):
            text = line.text or "".join(r.text for r in line.runs)
            direction = ctx.direction(text, line.direction)
            align = ctx.align(line.align or content.align, direction, body=False)
            if idx == 0 and container.paragraphs:
                p = container.paragraphs[0]
            else:
                p = container.add_paragraph()
            _format_hf_paragraph(
                p, content, ctx, text,
                line.size_pt or content.size_pt,
                line.color or content.color,
                align, direction, runs=line.runs)

    def fill_numbers(container, numbers: PageNumbers):
        text_sample = numbers.format.replace("{page}", "1").replace("{total}", "1")
        direction = ctx.direction(text_sample, numbers.direction)
        align = ctx.align(numbers.align, direction, body=False)
        p = container.add_paragraph()
        pPr = p._p.get_or_add_pPr()
        if direction == "rtl":
            _ensure(pPr, "w:bidi", PPR_ORDER)
        jc = _visual_align(align, direction)
        if jc is not None:
            p.alignment = jc
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.0

        rtl = direction == "rtl"
        fmt = {
            "latin_font": fontlib.canonical_family(ctx.spec.defaults.latin_font),
            "cs_font": fontlib.canonical_family(ctx.spec.defaults.font),
            "size_pt": numbers.size_pt,
            "color": numbers.color,
            "bold": False, "italic": False, "underline": False,
            "strike": False, "vertical": None, "rtl": rtl,
        }
        token_re = re.compile(r"\{(page|total)\}")
        pos = 0
        for m in token_re.finditer(numbers.format):
            literal = numbers.format[pos:m.start()]
            if literal:
                r = p.add_run(literal)
                format_run(r, **fmt)
            if m.group(1) == "page":
                _add_field(p, "PAGE", "1", fmt)
            else:
                total_field = ("SECTIONPAGES" if ctx.spec.page_sections
                               else "NUMPAGES")
                _add_field(p, total_field, "1", fmt)
            pos = m.end()
        tail = numbers.format[pos:]
        if tail:
            r = p.add_run(tail)
            format_run(r, **fmt)

    if hdr:
        section.header.is_linked_to_previous = False
        section.header_distance = Mm(hdr.distance_mm)
        fill_hf(section.header, hdr, "header")
    if ftr:
        section.footer.is_linked_to_previous = False
        section.footer_distance = Mm(ftr.distance_mm)
        fill_hf(section.footer, ftr, "footer")

    if pn and pn.enabled:
        container = section.header if pn.position == "header" else section.footer
        container.is_linked_to_previous = False
        if pn.position == "header":
            section.header_distance = Mm(pn.distance_mm)
        else:
            section.footer_distance = Mm(pn.distance_mm)
        fill_numbers(container, pn)

    if not hide_first:
        return

    # ``w:titlePg`` is document-wide, but a blank first-page part is
    # indistinguishable from "not defined".  Populate both first-page parts
    # explicitly so read-docx can recover per-part show_on_first_page.
    first_header = section.first_page_header
    first_footer = section.first_page_footer
    for part in (first_header, first_footer):
        part.is_linked_to_previous = False
        _reset_container(part)
    if hdr and hdr.show_on_first_page:
        fill_hf(first_header, hdr, "header")
    if pn and pn.enabled and pn.position == "header" and pn.show_on_first_page:
        fill_numbers(first_header, pn)
    if ftr and ftr.show_on_first_page:
        fill_hf(first_footer, ftr, "footer")
    if pn and pn.enabled and pn.position == "footer" and pn.show_on_first_page:
        fill_numbers(first_footer, pn)
    for part in (first_header, first_footer):
        if not part.paragraphs:
            part.add_paragraph()


# ---------------------------------------------------------------------------
# Document setup
# ---------------------------------------------------------------------------


def _setup_styles(doc, spec: DocumentSpec) -> None:
    fam = fontlib.canonical_family(spec.defaults.font)
    latin = fontlib.canonical_family(spec.defaults.latin_font or fam)
    color = spec.defaults.color
    size = spec.defaults.size_pt

    def style_fonts(style, *, size_pt=None, bold=None, color_hex=None):
        rPr = style.element.get_or_add_rPr()
        _set_run_fonts(rPr, latin, fam)
        if size_pt is not None:
            _set_rpr_child(rPr, "w:sz", **{"w:val": str(int(round(size_pt * 2)))})
            _set_rpr_child(rPr, "w:szCs", **{"w:val": str(int(round(size_pt * 2)))})
        if bold is not None:
            _set_rpr_child(rPr, "w:b", **{"w:val": "1" if bold else "0"})
            _set_rpr_child(rPr, "w:bCs", **{"w:val": "1" if bold else "0"})
        if color_hex is not None:
            _set_rpr_child(rPr, "w:color", **{"w:val": color_hex.upper()})

    try:
        normal = doc.styles["Normal"]
    except KeyError:  # pragma: no cover
        normal = doc.styles.add_style("Normal", 1)
    style_fonts(normal, size_pt=size, color_hex=color)
    normal.paragraph_format.line_spacing = spec.defaults.line_spacing
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.space_before = Pt(0)

    heading_sizes = {1: 20.0, 2: 16.0, 3: 13.5, 4: 12.0, 5: 11.0, 6: 10.5}
    for level, hsize in heading_sizes.items():
        try:
            st = doc.styles[f"Heading {level}"]
        except KeyError:  # pragma: no cover
            continue
        style_fonts(st, size_pt=hsize, bold=True, color_hex=color)
        st.paragraph_format.space_before = Pt(14 if level <= 2 else 10)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True
        st.paragraph_format.line_spacing = 1.15

    try:
        title = doc.styles["Title"]
        style_fonts(title, size_pt=26, bold=True, color_hex=color)
        title.paragraph_format.space_after = Pt(12)
        # The stock template draws a blue rule under Title; it is a Word
        # template decoration, not part of the document model.
        title_pPr = title.element.find(qn("w:pPr"))
        if title_pPr is not None:
            border = title_pPr.find(qn("w:pBdr"))
            if border is not None:
                title_pPr.remove(border)
    except KeyError:  # pragma: no cover
        pass

    # Remove the default template's theme fonts from docDefaults so that a
    # missing theme does not reintroduce Calibri.
    styles_el = doc.styles.element
    docDefaults = styles_el.find(qn("w:docDefaults"))
    if docDefaults is not None:
        rPrDefault = docDefaults.find(qn("w:rPrDefault"))
        if rPrDefault is not None:
            rPr = rPrDefault.find(qn("w:rPr"))
            if rPr is not None:
                _set_run_fonts(rPr, latin, fam)


def _setup_section(section, spec: DocumentSpec, *,
                   columns: int | None = None) -> None:
    sec = section
    sec.page_width = Mm(spec.page.width_mm)
    sec.page_height = Mm(spec.page.height_mm)
    if spec.page.width_mm > spec.page.height_mm:
        sec.orientation = WD_ORIENT.LANDSCAPE
    sec.left_margin = Mm(spec.page.margins.left)
    sec.right_margin = Mm(spec.page.margins.right)
    sec.top_margin = Mm(spec.page.margins.top)
    sec.bottom_margin = Mm(spec.page.margins.bottom)
    count = spec.page.columns if columns is None else columns
    if count > 1 or columns is not None:
        sectPr = sec._sectPr
        cols = _ensure(sectPr, "w:cols", SECTPR_ORDER)
        cols.set(qn("w:num"), str(count))
        if count > 1:
            cols.set(qn("w:space"), _twips(spec.page.column_gap_mm))
            cols.set(qn("w:equalWidth"), "1")
        else:
            for attr in ("w:space", "w:equalWidth"):
                if cols.get(qn(attr)) is not None:
                    del cols.attrib[qn(attr)]
    if spec.page.rtl:
        sectPr = sec._sectPr
        _ensure(sectPr, "w:bidi", SECTPR_ORDER)


_DOCX_NUMBERING = {
    "arabic": "decimal",
    "roman": "lowerRoman",
    "upper-roman": "upperRoman",
}


def _set_page_numbering(section, section_def: dict, *, is_first: bool) -> None:
    """Write ``w:pgNumType`` (format and optional restart) on *section*."""
    sectPr = section._sectPr
    el = _ensure(sectPr, "w:pgNumType", SECTPR_ORDER)
    numbering = section_def.get("numbering", "arabic")
    el.set(qn("w:fmt"), _DOCX_NUMBERING.get(numbering, "decimal"))
    restart = section_def.get("restart")
    if is_first and not isinstance(restart, int):
        restart = 1
    if isinstance(restart, int) and restart > 0:
        el.set(qn("w:start"), str(restart))
    elif el.get(qn("w:start")) is not None:
        del el.attrib[qn("w:start")]


def _apply_metadata(doc, spec: DocumentSpec) -> None:
    cp = doc.core_properties
    meta = spec.meta
    if meta.get("title"):
        cp.title = meta["title"]
    if meta.get("subject"):
        cp.subject = meta["subject"]
    if spec.authors:
        cp.author = "; ".join(author["name"] for author in spec.authors)
    elif meta.get("author"):
        cp.author = meta["author"]
    if meta.get("keywords"):
        cp.keywords = meta["keywords"]
    elif spec.keywords:
        cp.keywords = ", ".join(spec.keywords)
    if meta.get("description"):
        cp.comments = meta["description"]
    if meta.get("creator"):
        cp.last_modified_by = meta["creator"]
    cp.language = meta.get("language", "fa-IR" if spec.page.rtl else "en-US")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _coerce_spec(spec) -> DocumentSpec:
    if isinstance(spec, DocumentSpec):
        return spec
    if isinstance(spec, (str, Path)):
        return load_spec(spec)
    return parse_spec(spec)


def build_docx(spec, out_path: str | Path, *, embed: bool = True) -> dict:
    """Build a .docx file from a spec and return a report dict."""
    spec = _coerce_spec(spec)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()
    ctx = _Ctx(spec)
    if ctx.native_lists:
        try:
            ctx.numbering = _NativeNumbering(doc)
        except Exception:
            # Older templates may not carry a numbering part; literal markers
            # still produce a correct document.
            ctx.native_lists = False
    _setup_styles(doc, spec)

    section = doc.sections[0]
    columns_mode = spec.page.columns > 1 and bool(spec.blocks)
    layout_mode = columns_mode or bool(spec.page_sections)
    initial_columns = None
    if columns_mode:
        cover_end = -1
        if spec.cover:
            for idx, block in enumerate(spec.blocks):
                if isinstance(block, PageBreakBlock):
                    cover_end = idx
                    break
        first_spans = (0 <= cover_end or
                       block_spans_columns(spec.blocks[0], spec))
        initial_columns = 1 if first_spans else spec.page.columns
    _setup_section(section, spec, columns=initial_columns)
    if spec.page_sections:
        _set_page_numbering(section, spec.page_sections[0], is_first=True)
    _add_header_footer(section, spec, ctx)

    if layout_mode:
        _add_blocks_with_columns(doc, spec, ctx, initial_columns, columns_mode)
    else:
        add_blocks(doc, spec, ctx)

    if any(isinstance(b, (TocBlock, IndexBlock)) for b in spec.blocks):
        # Ask Word to refresh PAGEREF fields (TOC / lists page numbers) on open.
        try:
            settings = doc.settings.element
            if settings.find(qn("w:updateFields")) is None:
                el = _make("w:updateFields", **{"w:val": "true"})
                settings.append(el)
        except Exception:
            pass

    _apply_metadata(doc, spec)
    doc.save(str(out_path))

    embedded = 0
    if embed:
        families = _used_families(spec)
        font_map = {}
        for fam in families:
            files = fontlib.resolve_font_files(fam)
            styles = {}
            for style in ("regular", "bold", "italic", "bolditalic"):
                path = files.get(style)
                if path and fontlib.can_embed(path):
                    styles[style] = path
            if styles:
                font_map[fam] = styles
        if font_map:
            report = embed_fonts(out_path, font_map)
            embedded = report["embedded"]

    report = {
        "path": str(out_path),
        "format": "docx",
        "blocks": len(spec.blocks),
        "fonts_embedded": embedded,
        "size_bytes": out_path.stat().st_size,
    }
    warnings = list(spec.warnings)
    for message in ctx.warnings:
        if message not in warnings:
            warnings.append(message)
    if warnings:
        report["warnings"] = warnings
    return report


def _add_block(doc, block, ctx: _Ctx) -> None:
    if isinstance(block, TextBlock):
        add_text_block(doc, block, ctx)
    elif isinstance(block, TableBlock):
        ctx.in_list = False
        add_table(doc, block, ctx)
        doc.add_paragraph().paragraph_format.space_after = Pt(4)
    elif isinstance(block, ImageBlock):
        ctx.in_list = False
        add_image(doc, block, ctx)
    elif isinstance(block, EquationBlock):
        ctx.in_list = False
        add_equation(doc, block, ctx)
    elif isinstance(block, AlgorithmBlock):
        ctx.in_list = False
        add_algorithm(doc, block, ctx)
    elif isinstance(block, TocBlock):
        ctx.in_list = False
        add_toc(doc, block, ctx)
    elif isinstance(block, IndexBlock):
        ctx.in_list = False
        add_index(doc, block, ctx)
    elif isinstance(block, PageBreakBlock):
        ctx.in_list = False
        doc.add_page_break()
    elif isinstance(block, SpacerBlock):
        add_spacer(doc, block)
    elif isinstance(block, DividerBlock):
        add_divider(doc, block)
    else:  # pragma: no cover
        raise TypeError(f"unsupported block: {block!r}")


def add_blocks(doc, spec: DocumentSpec, ctx: _Ctx | None = None) -> None:
    """Append every block of *spec* to *doc* (the body of a document)."""
    ctx = ctx or _Ctx(spec)
    for block in spec.blocks:
        _add_block(doc, block, ctx)


def _add_blocks_with_columns(doc, spec: DocumentSpec, ctx: _Ctx,
                             initial_columns: int | None,
                             columns_mode: bool = True) -> None:
    """Lay out blocks in columns and/or page-numbering sections.

    Page sections start on a new page (``WD_SECTION.NEW_PAGE``); span-all
    blocks in column mode get continuous single-column sections.
    """
    blocks = spec.blocks
    cover_end = -1
    if columns_mode and spec.cover:
        for idx, block in enumerate(blocks):
            if isinstance(block, PageBreakBlock):
                cover_end = idx
                break
    columns = spec.page.columns
    current = (initial_columns or 1) if columns_mode else 1
    page_sections = spec.page_sections
    start_map = {sec["start"]: idx for idx, sec in enumerate(page_sections)}
    for index, block in enumerate(blocks):
        if (isinstance(block, PageBreakBlock)
                and (index + 1) in start_map and index + 1 != 0):
            # The next page section starts a new page by itself.
            continue
        span = (columns_mode and
                (index <= cover_end or block_spans_columns(block, spec)))
        page_idx = start_map.get(index)
        if page_idx is not None and index != 0:
            target = 1 if (not columns_mode or span) else columns
            section = doc.add_section(WD_SECTION.NEW_PAGE)
            _setup_section(section, spec,
                           columns=target if columns_mode else None)
            _set_page_numbering(section, page_sections[page_idx], is_first=False)
            current = target
        elif columns_mode:
            target = 1 if span else columns
            if target != current:
                section = doc.add_section(WD_SECTION.CONTINUOUS)
                _setup_section(section, spec, columns=target)
                current = target
        _add_block(doc, block, ctx)


def _used_families(spec: DocumentSpec) -> set[str]:
    fams = {fontlib.canonical_family(spec.defaults.font),
            fontlib.canonical_family(spec.defaults.latin_font)}
    for block in spec.blocks:
        if isinstance(block, TextBlock):
            if block.font:
                fams.add(fontlib.canonical_family(block.font))
            for r in block.runs:
                if r.font:
                    fams.add(fontlib.canonical_family(r.font))
        elif isinstance(block, TableBlock) and block.font:
            fams.add(fontlib.canonical_family(block.font))
    return fams
