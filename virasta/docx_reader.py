"""Read an existing .docx into a document spec (dict).

This makes existing Word files editable with the same pipeline: read -> change
the JSON -> rebuild DOCX or PDF.  The reader understands the RTL features this
package writes (bidi paragraphs, rtl runs, complex-script fonts) plus the
common Word constructs: headings, lists (Word numbering and literal markers),
tables, images, page breaks, quotes, code blocks, dividers, spacers,
headers/footers with several lines, page-number fields and first-page rules.

The output is meant to be *edited*, so attributes that merely repeat the
document default (body font, size, colour, line spacing) are folded into
``defaults`` instead of being repeated on every run.
"""

from __future__ import annotations

import base64
import re
from collections import Counter
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from . import fonts as fontlib
from .docx_digits import original_family
from .text import (LIST_NUMBER_FORMATS, first_strong_direction, has_rtl,
                   strip_bidi_controls, to_latin_digits, to_subscript,
                   to_superscript)

_EMU_PER_MM = 36000
_TWIPS_PER_MM = 56.69291338582677
_TWIPS_PER_PT = 20.0

#: Font names that mark a shaded paragraph as a code block.
_MONO_FONTS = ("consolas", "cascadia mono", "cascadia code", "courier new",
               "courier", "lucida console", "menlo", "dejavu sans mono",
               "source code pro", "fira code", "jetbrains mono")


def _text_of(el) -> str:
    parts: list[str] = []
    for r in el.iter(qn("w:r")):
        text = "".join(t.text or "" for t in r.findall(qn("w:t")))
        if not text:
            continue
        rPr = r.find(qn("w:rPr"))
        va = rPr.find(qn("w:vertAlign")) if rPr is not None else None
        val = va.get(qn("w:val")) if va is not None else None
        if val == "superscript":
            text = to_superscript(text)
        elif val == "subscript":
            text = to_subscript(text)
        parts.append(text)
    return "".join(parts)


def _int_attr(el, name: str) -> int | None:
    if el is None:
        return None
    raw = el.get(qn(name))
    if raw is None:
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


def _border_sides(pPr) -> set[str]:
    """Names of the paragraph border sides that are actually drawn."""
    pBdr = pPr.find(qn("w:pBdr")) if pPr is not None else None
    if pBdr is None:
        return set()
    return {child.tag.rsplit("}", 1)[-1] for child in pBdr
            if child.get(qn("w:val")) not in (None, "nil", "none")}


def _shading_fill(pPr) -> str:
    shd = pPr.find(qn("w:shd")) if pPr is not None else None
    fill = (shd.get(qn("w:fill")) or "").upper() if shd is not None else ""
    return "" if fill == "AUTO" else fill


def _para_runs(p_el):
    runs = []
    # w:r directly and inside w:hyperlink
    for child in p_el.iterchildren():
        if child.tag == qn("w:r"):
            runs.append((child, None))
        elif child.tag == qn("w:hyperlink"):
            rid = child.get(qn("r:id"))
            for r in child.iter(qn("w:r")):
                runs.append((r, rid))
    return runs


def _run_info(r_el):
    rPr = r_el.find(qn("w:rPr"))
    text = ""
    breaks = 0
    for node in r_el.iterchildren():
        if node.tag == qn("w:t"):
            text += node.text or ""
        elif node.tag == qn("w:tab"):
            text += "\t"
        elif node.tag == qn("w:br"):
            if node.get(qn("w:type")) == "page":
                breaks += 1
            else:
                text += "\n"
    info = {
        "text": strip_bidi_controls(text), "bold": False, "italic": False, "underline": False,
        "strike": False, "superscript": False, "subscript": False,
        "color": None, "size_pt": None, "font": None,
        "rtl": False, "link": None, "page_breaks": breaks,
    }
    if rPr is None:
        return info
    info["bold"] = rPr.find(qn("w:b")) is not None and \
        rPr.find(qn("w:b")).get(qn("w:val"), "1") not in ("0", "false")
    info["italic"] = rPr.find(qn("w:i")) is not None and \
        rPr.find(qn("w:i")).get(qn("w:val"), "1") not in ("0", "false")
    info["underline"] = rPr.find(qn("w:u")) is not None and \
        rPr.find(qn("w:u")).get(qn("w:val"), "single") != "none"
    info["strike"] = rPr.find(qn("w:strike")) is not None
    va = rPr.find(qn("w:vertAlign"))
    if va is not None:
        val = va.get(qn("w:val"))
        info["superscript"] = val == "superscript"
        info["subscript"] = val == "subscript"
    # Newer files rely on the paragraph's w:bidi and omit run-level w:rtl
    # (Word reorders runs around inline formatting when both are present), so
    # infer the script from the text for font selection on roundtrip.
    info["rtl"] = (rPr.find(qn("w:rtl")) is not None
                   or has_rtl(info["text"]))
    color = rPr.find(qn("w:color"))
    if color is not None and color.get(qn("w:val")) not in (None, "auto"):
        info["color"] = "#" + color.get(qn("w:val"))
    sz = rPr.find(qn("w:szCs"))
    if sz is None:
        sz = rPr.find(qn("w:sz"))
    if sz is not None and sz.get(qn("w:val")):
        try:
            info["size_pt"] = float(sz.get(qn("w:val"))) / 2.0
        except ValueError:
            pass
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is not None:
        # Latin text uses w:ascii; complex-script (Persian) text uses w:cs.
        cs = rFonts.get(qn("w:cs"))
        latin = rFonts.get(qn("w:ascii"))
        if cs:
            cs = original_family(cs)
        if latin:
            latin = original_family(latin)
        info["font"] = cs if (info["rtl"] and cs) else (latin or cs)
    return info


def _compact_run(info: dict) -> dict:
    """Drop the flags that are off and the values that are unset.

    ``rtl`` is dropped unconditionally: the spec has no per-run direction
    (the writers split runs at bidi boundaries themselves), so it is noise.
    """
    info.pop("rtl", None)
    for key in ("bold", "italic", "underline", "strike", "superscript",
                "subscript", "page_breaks"):
        if not info.get(key):
            info.pop(key, None)
    for key in list(info):
        if info[key] is None and key != "text":
            info.pop(key)
    return info


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------


def _numbering_info(doc) -> dict[int, dict]:
    """Map numId -> {kind, levels, starts} for list detection."""
    out: dict[int, dict] = {}
    try:
        numbering = doc.part.numbering_part.element
    except Exception:
        return out
    abstract = {}
    abstract_starts = {}
    for an in numbering.findall(qn("w:abstractNum")):
        aid = an.get(qn("w:abstractNumId"))
        lvls = {}
        starts = {}
        for lvl in an.findall(qn("w:lvl")):
            ilvl = int(lvl.get(qn("w:ilvl"), "0"))
            fmt = lvl.find(qn("w:numFmt"))
            lvls[ilvl] = fmt.get(qn("w:val")) if fmt is not None else "decimal"
            start = lvl.find(qn("w:start"))
            if start is not None:
                try:
                    starts[ilvl] = int(start.get(qn("w:val")))
                except (TypeError, ValueError):
                    pass
        abstract[aid] = lvls
        abstract_starts[aid] = starts
    for num in numbering.findall(qn("w:num")):
        nid = int(num.get(qn("w:numId")))
        aid_el = num.find(qn("w:abstractNumId"))
        aid = aid_el.get(qn("w:val")) if aid_el is not None else None
        lvls = abstract.get(aid, {})
        starts = dict(abstract_starts.get(aid, {}))
        # A list that follows body text usually carries a start override.
        for override in num.findall(qn("w:lvlOverride")):
            try:
                ilvl = int(override.get(qn("w:ilvl"), "0"))
            except (TypeError, ValueError):
                continue
            for tag in ("w:startOverride", "w:start"):
                el = override.find(qn(tag))
                if el is not None:
                    try:
                        starts[ilvl] = int(el.get(qn("w:val")))
                    except (TypeError, ValueError):
                        pass
                    break
        out[nid] = {
            "levels": lvls,
            "kind": "bullet" if any(v == "bullet" for v in lvls.values()) else "number",
            "starts": starts,
        }
    return out


def _para_list_info(p_el, numbering):
    """List properties of a paragraph using Word numbering (``w:numPr``).

    The ``num_id`` key is private: it lets the caller see where a new list
    starts (a different ``w:num``), and is removed before the spec is built.
    """
    pPr = p_el.find(qn("w:pPr"))
    if pPr is None:
        return None
    numPr = pPr.find(qn("w:numPr"))
    if numPr is None:
        return None
    num_id_el = numPr.find(qn("w:numId"))
    ilvl_el = numPr.find(qn("w:ilvl"))
    num_id = _int_attr(num_id_el, "w:val") or 0
    if num_id == 0:
        # w:numId 0 means "no numbering".
        return None
    level = _int_attr(ilvl_el, "w:val") or 0
    info = numbering.get(num_id, {"kind": "bullet", "levels": {}, "starts": {}})
    # Prefer the format of this specific level; a definition can mix bullets
    # and decimal levels.
    fmt = info["levels"].get(level)
    if fmt == "bullet":
        kind = "bullet"
    elif fmt is not None:
        kind = "number"
    else:
        kind = info["kind"]
    result: dict = {"kind": kind, "level": level, "num_id": num_id}
    if kind == "number" and fmt in LIST_NUMBER_FORMATS and fmt != "decimal":
        result["format"] = fmt
    start = info.get("starts", {}).get(level)
    if start and start != 1:
        result["start"] = start
    return result


_BULLET_MARKS = "•◦▪–"
_BULLET_MARKER_RE = re.compile(r"^\s*([•◦▪–])\s*")
_NUMBER_MARKER_RE = re.compile(r"^\s*([0-9۰-۹]{1,4})\.\s*")
_LETTER_MARKER_RE = re.compile(r"^\s*([a-z]|[A-Z]|[ivxlcdm]+|[IVXLCDM]+)\.\s*")
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}


def _roman_to_int(text: str) -> int:
    values = [_ROMAN_VALUES[ch.lower()] for ch in text]
    total = 0
    for i, value in enumerate(values):
        if i + 1 < len(values) and values[i + 1] > value:
            total -= value
        else:
            total += value
    return total


def _list_start_twips(ind) -> int | None:
    """Indent of a list item's leading edge, in twips.

    The writer stores the list indent on the *start* side (``w:start`` +
    ``w:left``).  Earlier versions wrote ``w:right`` for right-to-left lists,
    and third-party files only carry ``w:left``/``w:right``, so all three
    spellings are accepted.
    """
    for attr in ("w:start", "w:left", "w:right"):
        value = _int_attr(ind, attr)
        if value:
            return value
    return None


def _indent_level(p_el) -> int:
    pPr = p_el.find(qn("w:pPr"))
    if pPr is None:
        return 0
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        return 0
    value = _list_start_twips(ind)
    if not value:
        return 0
    mm = value / _TWIPS_PER_MM
    return max(0, min(8, round((mm - 7.0) / 7.0)))


def _has_list_indent(p_el) -> bool:
    """True for the hanging indent the writer gives every list item."""
    pPr = p_el.find(qn("w:pPr"))
    ind = pPr.find(qn("w:ind")) if pPr is not None else None
    if ind is None:
        return False
    return bool(_int_attr(ind, "w:hanging")) and bool(_list_start_twips(ind))


def _marker_list_info(p_el, prev_format: str | None = None,
                      prev_seq: int | None = None) -> tuple[dict | None, int, int | None]:
    """Detect the literal list markers this package writes.

    Word's own numbering (``w:numPr``) is handled separately; this covers the
    bullet/number glyphs that the DOCX writer places in the paragraph itself,
    so that reading a generated file restores the list semantics.  The third
    value is the detected number, used to notice a restarted list.
    """
    text = _text_of(p_el)
    match = _BULLET_MARKER_RE.match(text)
    if match:
        return ({"kind": "bullet", "level": _BULLET_MARKS.index(match.group(1))},
                match.end(), None)
    match = _NUMBER_MARKER_RE.match(text)
    if match:
        seq = int(to_latin_digits(match.group(1)))
        return ({"kind": "number", "level": _indent_level(p_el)},
                match.end(), seq)
    # Letter and roman markers are only trusted with the hanging indent the
    # writer uses, so "A. N. Whitehead" stays a plain paragraph.
    match = _LETTER_MARKER_RE.match(text)
    if match and _has_list_indent(p_el):
        mark = match.group(1)
        number_format, seq = _marker_format(mark, prev_format, prev_seq)
        return ({"kind": "number", "level": _indent_level(p_el),
                 "format": number_format}, match.end(), seq)
    return None, 0, None


def _marker_format(mark: str, prev_format: str | None,
                   prev_seq: int | None) -> tuple[str, int]:
    """Decide whether *mark* is a letter or a roman numeral.

    "i", "v" and "x" are both.  When the previous item was a letter and this
    one is the next letter, keep letters; otherwise prefer roman numerals,
    which is the more common outline style.
    """
    single = len(mark) == 1
    if single and prev_format in ("lowerLetter", "upperLetter") and \
            prev_seq is not None and ord(mark[-1].upper()) - 64 == prev_seq + 1:
        return prev_format, prev_seq + 1
    if single:
        if mark.islower() and mark not in _ROMAN_VALUES:
            return "lowerLetter", ord(mark) - 96
        if mark.isupper() and mark.lower() not in _ROMAN_VALUES:
            return "upperLetter", ord(mark) - 64
    if mark.islower():
        return "lowerRoman", _roman_to_int(mark)
    return "upperRoman", _roman_to_int(mark)


# ---------------------------------------------------------------------------
# Paragraph geometry
# ---------------------------------------------------------------------------


def _is_bidi(p_el) -> bool:
    pPr = p_el.find(qn("w:pPr"))
    return pPr is not None and pPr.find(qn("w:bidi")) is not None


def _para_alignment(p_el, bidi: bool) -> str | None:
    """Visual alignment of a paragraph.

    Word 2013+ reads ``w:jc`` *logically* inside a bidi paragraph: ``left``
    (and ``start``) is the leading edge, which is the right-hand side on
    screen, and ``right`` (and ``end``) is the trailing, left-hand side.  The
    spec uses visual alignment, so the value is mapped back accordingly.
    Without a ``w:jc`` a bidi paragraph starts at the right.
    """
    pPr = p_el.find(qn("w:pPr"))
    jc = pPr.find(qn("w:jc")) if pPr is not None else None
    if jc is None:
        # Without a w:jc a bidi paragraph starts on the right and an LTR
        # paragraph on the left.  The spec's default body alignment is
        # justify, so the reader must state "left" explicitly to keep an
        # ordinary Word paragraph left-aligned on a rebuild.
        return "right" if bidi else "left"
    val = jc.get(qn("w:val"))
    if val in ("left", "start"):
        return "right" if bidi else "left"
    if val in ("right", "end"):
        return "left" if bidi else "right"
    if val == "center":
        return "center"
    if val == "both":
        return "justify"
    return None


def _exact_line_pt(p_el) -> float | None:
    """Line height of a paragraph with exact spacing (spacers use it)."""
    pPr = p_el.find(qn("w:pPr"))
    spacing = pPr.find(qn("w:spacing")) if pPr is not None else None
    if spacing is None or spacing.get(qn("w:lineRule")) != "exact":
        return None
    line = _int_attr(spacing, "w:line")
    return line / _TWIPS_PER_PT if line else None


def _para_format(p_el) -> dict:
    """Paragraph formatting the spec can express (only what is actually set)."""
    out: dict = {}
    pPr = p_el.find(qn("w:pPr"))
    if pPr is None:
        return out
    spacing = pPr.find(qn("w:spacing"))
    if spacing is not None:
        line = _int_attr(spacing, "w:line")
        rule = spacing.get(qn("w:lineRule"), "auto")
        if line and rule == "auto":
            out["line_spacing"] = round(line / 240, 2)
        before = _int_attr(spacing, "w:before")
        after = _int_attr(spacing, "w:after")
        if before:
            out["space_before_pt"] = round(before / _TWIPS_PER_PT, 1)
        if after:
            out["space_after_pt"] = round(after / _TWIPS_PER_PT, 1)
    ind = pPr.find(qn("w:ind"))
    if ind is not None:
        left = _int_attr(ind, "w:left") or _int_attr(ind, "w:start")
        right = _int_attr(ind, "w:right") or _int_attr(ind, "w:end")
        first = _int_attr(ind, "w:firstLine")
        hanging = _int_attr(ind, "w:hanging")
        if left and left > 0:
            out["indent_left_mm"] = round(left / _TWIPS_PER_MM, 2)
        if right and right > 0:
            out["indent_right_mm"] = round(right / _TWIPS_PER_MM, 2)
        if first and first > 0:
            out["indent_first_mm"] = round(first / _TWIPS_PER_MM, 2)
        elif hanging and hanging > 0:
            out["indent_first_mm"] = -round(hanging / _TWIPS_PER_MM, 2)
    if pPr.find(qn("w:keepNext")) is not None:
        out["keep_with_next"] = True
    if pPr.find(qn("w:pageBreakBefore")) is not None:
        out["page_break_before"] = True
    fill = _shading_fill(pPr)
    if fill and fill != "FFFFFF":
        out["background"] = "#" + fill
    if len(_border_sides(pPr)) >= 3:
        out["border"] = True
    return out


def _special_kind(p_el, runs, lst) -> str | None:
    """Recognise the quote/code/divider/spacer constructs this package writes."""
    pPr = p_el.find(qn("w:pPr"))
    sides = _border_sides(pPr)
    if runs:
        if lst:
            return None
        if sides in ({"left"}, {"right"}):
            return "quote"
        if (_shading_fill(pPr) == "F5F5F5" and runs
                and all((r.get("font") or "").lower() in _MONO_FONTS for r in runs)):
            return "code"
        return None
    if sides == {"bottom"}:
        return "divider"
    if not sides and _exact_line_pt(p_el):
        return "spacer"
    return None


def _divider_spec(p_el) -> dict:
    pPr = p_el.find(qn("w:pPr"))
    bottom = pPr.find(qn("w:pBdr")).find(qn("w:bottom"))
    out: dict = {"type": "divider"}
    color = (bottom.get(qn("w:color")) or "").upper()
    if color and color != "AUTO":
        out["color"] = "#" + color
    size = _int_attr(bottom, "w:sz")
    if size:
        out["width_pt"] = round(size / 8, 2)
    return out


def _spacer_spec(p_el) -> dict:
    height = _exact_line_pt(p_el) or 12.0
    return {"type": "spacer", "height_pt": round(height, 1)}


# ---------------------------------------------------------------------------
# Images and tables
# ---------------------------------------------------------------------------


def _image_blocks(p_el, doc) -> list[dict]:
    out = []
    for blip in p_el.iter(qn("a:blip")):
        rid = blip.get(qn("r:embed"))
        if not rid:
            continue
        try:
            part = doc.part.related_parts[rid]
            blob = part.blob
        except Exception:
            continue
        out.append({
            "type": "image",
            "data": base64.b64encode(blob).decode("ascii"),
            "width_mm": None,
            "height_mm": None,
        })
    return out


def _extent_mm(p_el) -> tuple[float | None, float | None]:
    for ext in p_el.iter(qn("wp:extent")):
        cx = ext.get("cx")
        cy = ext.get("cy")
        if cx and cy:
            return int(cx) / _EMU_PER_MM, int(cy) / _EMU_PER_MM
    return None, None


def _cell_span(tc) -> tuple[int, str | int | None]:
    """``(gridSpan, vMerge)`` for a ``w:tc``; vMerge is None/``restart``/``continue``."""
    tcPr = tc.find(qn("w:tcPr"))
    span = 1
    vmerge: str | int | None = None
    if tcPr is not None:
        gs = tcPr.find(qn("w:gridSpan"))
        if gs is not None:
            try:
                span = max(1, int(gs.get(qn("w:val")) or 1))
            except (TypeError, ValueError):
                span = 1
        vm = tcPr.find(qn("w:vMerge"))
        if vm is not None:
            vmerge = "restart" if (vm.get(qn("w:val")) or "").lower() == "restart" \
                else "continue"
    return span, vmerge


def _table_spec(el) -> dict | None:
    """Convert a ``w:tbl`` element into a table block dict (with merges)."""
    rows: list[list[str]] = []
    merges: list[dict] = []
    active: dict[int, dict] = {}
    header = False
    grid = el.find(qn("w:tblGrid"))
    grid_cols = len(grid.findall(qn("w:gridCol"))) if grid is not None else 0
    trs = el.findall(qn("w:tr"))
    for r_idx, tr in enumerate(trs):
        trPr = tr.find(qn("w:trPr"))
        if r_idx == 0 and trPr is not None and trPr.find(qn("w:tblHeader")) is not None:
            header = True
        row: list[str] = [""] * grid_cols
        col = 0
        for tc in tr.findall(qn("w:tc")):
            span, vmerge = _cell_span(tc)
            text = strip_bidi_controls(
                "\n".join(_text_of(p) for p in tc.findall(qn("w:p"))))
            if vmerge == "continue" and col in active:
                entry = active[col]
                if col == entry["col"]:
                    entry["rowspan"] += 1
                for k in range(col, col + span):
                    active[k] = entry
            else:
                if col + span > len(row):
                    row.extend([""] * (col + span - len(row)))
                row[col] = text
                entry = None
                if vmerge == "restart":
                    entry = {"row": r_idx, "col": col, "rowspan": 1,
                             "colspan": span}
                    merges.append(entry)
                elif span > 1:
                    entry = {"row": r_idx, "col": col, "rowspan": 1,
                             "colspan": span}
                    merges.append(entry)
                for k in range(col, col + span):
                    if entry is not None:
                        active[k] = entry
                    else:
                        active.pop(k, None)
            col += span
        if len(row) < max(grid_cols, col):
            row.extend([""] * (max(grid_cols, col) - len(row)))
        grid_cols = max(grid_cols, len(row))
        rows.append(row)
    if not rows or not rows[0]:
        return None
    for row in rows:
        if len(row) < grid_cols:
            row.extend([""] * (grid_cols - len(row)))

    table: dict = {"type": "table", "header": header, "rows": rows}
    merged = [m for m in merges
              if m["rowspan"] > 1 or m["colspan"] > 1]
    if merged:
        table["merges"] = merged

    tblPr = el.find(qn("w:tblPr"))
    if tblPr is not None and tblPr.find(qn("w:bidiVisual")) is not None:
        table["direction"] = "rtl"
    if tblPr is not None:
        borders = tblPr.find(qn("w:tblBorders"))
        if borders is not None and all(
                side.get(qn("w:val")) in ("nil", "none") for side in borders):
            table["borders"] = False

    if grid is not None:
        widths = []
        for gc in grid.findall(qn("w:gridCol")):
            widths.append(float(gc.get(qn("w:w")) or 0))
        if len(widths) == grid_cols and sum(widths) > 0:
            total = sum(widths)
            table["widths_pct"] = [round(w * 100.0 / total, 2) for w in widths]
    return table


# ---------------------------------------------------------------------------
# Headers, footers, page numbers
# ---------------------------------------------------------------------------

_PAGE_INSTR_RE = re.compile(r"\b(PAGE|NUMPAGES)\b", re.IGNORECASE)


def _instr_placeholder(instr: str) -> str | None:
    up = instr.upper()
    if "NUMPAGES" in up:
        return "{total}"
    if _PAGE_INSTR_RE.search(up):
        return "{page}"
    return None


def _paragraph_tokens(p_el) -> tuple[str, bool]:
    """Return ``(text, has_page_field)`` for a header/footer paragraph.

    ``PAGE`` and ``NUMPAGES`` fields are replaced by ``{page}`` / ``{total}``
    placeholders.  Both the simple (``w:fldSimple``) and the complex
    (``fldChar`` begin/separate/end) field forms are understood.
    """
    parts: list[str] = []
    has_page = False
    state = "normal"
    instr: list[str] = []

    def finish_field() -> None:
        nonlocal has_page
        token = _instr_placeholder(" ".join(instr))
        if token:
            parts.append(token)
            has_page = True

    def walk(el) -> None:
        nonlocal state, instr, has_page
        for child in el.iterchildren():
            tag = child.tag
            if tag == qn("w:fldSimple"):
                token = _instr_placeholder(child.get(qn("w:instr")) or "")
                if token:
                    parts.append(token)
                    has_page = True
                else:
                    parts.append(_text_of(child))
            elif tag == qn("w:r"):
                for fld in child.findall(qn("w:fldChar")):
                    kind = fld.get(qn("w:fldCharType"))
                    if kind == "begin":
                        state = "instr"
                        instr = []
                    elif kind == "separate":
                        finish_field()
                        state = "result"
                    elif kind == "end":
                        state = "normal"
                if state == "instr":
                    for it in child.findall(qn("w:instrText")):
                        instr.append(it.text or "")
                    continue
                if state == "result":
                    continue
                parts.append("".join(t.text or "" for t in child.findall(qn("w:t"))))
            elif tag in (qn("w:hyperlink"), qn("w:ins"), qn("w:smartTag"),
                         qn("w:sdt"), qn("w:sdtContent")):
                walk(child)

    walk(p_el)
    return "".join(parts), has_page


def _paragraph_style(p_el) -> tuple[float | None, str | None]:
    """Size and colour shared by every text run of *p_el* (else ``None``)."""
    sizes: set = set()
    colors: set = set()
    for r_el in p_el.iter(qn("w:r")):
        info = _run_info(r_el)
        if not info["text"]:
            continue
        sizes.add(info["size_pt"])
        colors.add(info["color"])
    size = next(iter(sizes)) if len(sizes) == 1 else None
    color = next(iter(colors)) if len(colors) == 1 else None
    return size, color


def _line_runs(p_el) -> list[dict]:
    """Formatted runs of one header/footer line, without direction flags."""
    runs = []
    for r_el, _rid in _para_runs(p_el):
        info = _run_info(r_el)
        if not info["text"]:
            continue
        info.pop("link", None)
        runs.append(_compact_run(info))
    return runs


def _runs_are_formatted(runs: list[dict]) -> bool:
    """True when run-level formatting is needed to rebuild the line."""
    if not runs:
        return False
    if any(k in r for r in runs for k in ("bold", "italic", "underline", "strike")):
        return True
    if len(runs) < 2:
        return False

    def fmt(run: dict):
        return tuple(sorted((k, v) for k, v in run.items() if k != "text"))

    first = fmt(runs[0])
    return any(fmt(r) != first for r in runs[1:])


def _container_info(container) -> dict:
    """Describe a header/footer: its text lines, page-number format, formatting."""
    info: dict = {"text": "", "lines": [], "page_numbers": None,
                  "direction": None, "align": None, "size_pt": None, "color": None}
    if container is None:
        return info
    text_parts: list[str] = []
    sizes: set = set()
    colors: set = set()
    for p in container.paragraphs:
        text, is_number = _paragraph_tokens(p._p)
        bidi = _is_bidi(p._p)
        # A header/footer defaults to centre alignment in the spec, so the
        # visual alignment of an untagged paragraph must be stated.
        align = _para_alignment(p._p, bidi) or ("right" if bidi else "left")
        size, color = _paragraph_style(p._p)
        if is_number:
            if info["page_numbers"] is None:
                pn: dict = {"enabled": True, "format": text.strip() or "{page}"}
                if bidi:
                    pn["direction"] = "rtl"
                    pn["digits"] = "fa"
                elif re.search(r"[۰-۹٠-٩]", text):
                    pn["digits"] = "fa"
                else:
                    pn["digits"] = "en"
                pn["align"] = align
                if size is not None:
                    pn["size_pt"] = size
                if color is not None:
                    pn["color"] = color
                info["page_numbers"] = pn
        elif text.strip():
            line_text = text.strip()
            text_parts.append(line_text)
            info["lines"].append({
                "text": line_text,
                "align": align,
                "direction": "rtl" if bidi else "ltr",
                "size_pt": size,
                "color": color,
                "runs": _line_runs(p._p),
            })
            if info["direction"] is None:
                info["direction"] = "rtl" if bidi else "ltr"
                info["align"] = align
            if size is not None:
                sizes.add(size)
            if color is not None:
                colors.add(color)
    info["text"] = "\n".join(text_parts)
    if len(sizes) == 1:
        info["size_pt"] = next(iter(sizes))
    if len(colors) == 1:
        info["color"] = next(iter(colors))
    return info


def _first_page_rules(section, which: str) -> dict[str, bool]:
    """Which parts are hidden on the first page.

    ``w:titlePg`` makes Word use separate first-page parts; a missing or
    empty first-page part means "nothing on the first page".  Text and page
    numbers are decided separately because either can be shown or hidden.
    """
    none = {"text": False, "page_numbers": False}
    sectPr = section._sectPr
    if sectPr.find(qn("w:titlePg")) is None:
        return none
    try:
        first = (section.first_page_header if which == "header"
                 else section.first_page_footer)
        info = _container_info(first)
    except Exception:
        return none
    return {"text": not info["text"],
            "page_numbers": info["page_numbers"] is None}


def _hf_spec(info: dict, hidden: bool, *, default_font: str | None = None,
             latin_font: str | None = None) -> dict:
    """Turn ``_container_info`` output into a spec ``header``/``footer`` object."""
    lines = info["lines"]

    def clean(line_runs: list[dict], size_pt, color) -> list[dict]:
        return _strip_run_defaults(line_runs, font=default_font,
                                   latin_font=latin_font,
                                   size_pt=size_pt, color=color)

    out: dict = {}
    per_line = len(lines) > 1 and (
        len({(ln["align"], ln["direction"], ln["size_pt"], ln["color"])
             for ln in lines}) > 1
        or any(_runs_are_formatted(ln["runs"]) for ln in lines))
    if per_line:
        out["lines"] = []
        for ln in lines:
            line: dict = {"text": ln["text"]}
            if ln["align"]:
                line["align"] = ln["align"]
            line["direction"] = ln["direction"]
            if ln["size_pt"] is not None:
                line["size_pt"] = ln["size_pt"]
            if ln["color"] is not None:
                line["color"] = ln["color"]
            if _runs_are_formatted(ln["runs"]):
                line["runs"] = clean(ln["runs"], ln["size_pt"], ln["color"])
            out["lines"].append(line)
    else:
        out["text"] = info["text"]
        if info["direction"]:
            out["direction"] = info["direction"]
        if info["align"]:
            out["align"] = info["align"]
        if info["size_pt"] is not None:
            out["size_pt"] = info["size_pt"]
        if info["color"] is not None:
            out["color"] = info["color"]
        if len(lines) == 1 and _runs_are_formatted(lines[0]["runs"]):
            out["runs"] = clean(lines[0]["runs"], info["size_pt"], info["color"])
    if hidden:
        out["show_on_first_page"] = False
    return out


def _strip_run_defaults(runs: list[dict], *, font=None, latin_font=None,
                        size_pt=None, color=None) -> list[dict]:
    """Remove run attributes that only repeat the enclosing defaults."""
    out = []
    for run in runs:
        run = dict(run)
        if run.get("font") in (font, latin_font):
            run.pop("font")
        if run.get("size_pt") is not None and size_pt is not None and \
                abs(run["size_pt"] - size_pt) < 0.05:
            run.pop("size_pt")
        if run.get("color") == color:
            run.pop("color")
        out.append(run)
    return out


# ---------------------------------------------------------------------------
# Main reader
# ---------------------------------------------------------------------------


def read_docx(path: str | Path) -> dict:
    """Return a document spec dict describing *path*."""
    path = Path(path)
    doc = Document(str(path))
    numbering = _numbering_info(doc)

    blocks: list[dict] = []
    body = doc.element.body
    # Key of the previous list item: ("num", num_id) for Word numbering or
    # ("marker", kind, number, level) for literal markers.
    prev_list: tuple | None = None
    prev_marker_fmt: str | None = None
    for el in body.iterchildren():
        if el.tag == qn("w:p"):
            p_el = el
            style_name = "Normal"
            pPr = p_el.find(qn("w:pPr"))
            if pPr is not None:
                ps = pPr.find(qn("w:pStyle"))
                if ps is not None:
                    style_id = ps.get(qn("w:val"))
                    try:
                        style_name = doc.styles.get_by_id(style_id, 1).name
                    except Exception:
                        style_name = style_id or "Normal"

            bidi = _is_bidi(p_el)
            runs_raw = _para_runs(p_el)
            runs = []
            had_page_break = False
            for r_el, rid in runs_raw:
                info = _run_info(r_el)
                if info["page_breaks"]:
                    had_page_break = True
                if rid:
                    try:
                        info["link"] = doc.part.rels[rid].target_ref
                    except Exception:
                        pass
                if info["text"]:
                    runs.append(_compact_run(info))
                if had_page_break:
                    blocks.append({"type": "page_break"})
                    had_page_break = False
                    prev_list = None

            images = _image_blocks(p_el, doc)
            if images:
                w, h = _extent_mm(p_el)
                image_align = _para_alignment(p_el, bidi) or (
                    "right" if bidi else "left")
                for img in images:
                    img["width_mm"] = round(w, 2) if w else None
                    img["height_mm"] = round(h, 2) if h else None
                    if image_align in ("center", "left", "right"):
                        img["align"] = image_align
                    blocks.append(img)

            from_marker = bool(prev_list and prev_list[0] == "marker")
            marker_list, marker_len, marker_seq = _marker_list_info(
                p_el,
                prev_marker_fmt if from_marker else None,
                prev_list[2] if from_marker else None)
            if marker_list and marker_len:
                remaining = marker_len
                stripped = []
                for r in runs:
                    if remaining:
                        t = r["text"]
                        if remaining >= len(t):
                            remaining -= len(t)
                            continue
                        r = dict(r)
                        r["text"] = t[remaining:]
                        remaining = 0
                    stripped.append(r)
                runs = stripped

            # List semantics: Word numbering first, then literal markers.
            lst = _para_list_info(p_el, numbering)
            if lst is None:
                lst = marker_list
                if lst:
                    prev_marker_fmt = lst.get("format", "decimal")
            if lst:
                if "num_id" in lst:
                    key: tuple = ("num", lst.pop("num_id"))
                    first = key != prev_list
                else:
                    key = ("marker", lst["kind"], marker_seq, lst["level"],
                           lst.get("format", "decimal"))
                    prev = prev_list
                    if lst["kind"] == "number":
                        # A literal number that does not advance, or a change
                        # of number format, starts a new list.
                        first = (prev is None or prev[0] != "marker"
                                 or prev[1] != "number" or prev[4] != key[4]
                                 or (lst["level"] == prev[3] and marker_seq <= prev[2]))
                    else:
                        first = prev != key
                if first:
                    lst = dict(lst, first=True)
                    # Keep a literal list's starting number ("V." is not 1).
                    if "num_id" not in key and marker_seq and marker_seq != 1:
                        lst["start"] = marker_seq
                else:
                    # A continuing item has no start of its own.
                    lst.pop("start", None)
                prev_list = key
            else:
                prev_list = None

            text = "".join(r["text"] for r in runs).strip()
            if not text:
                # An image is represented by its image block; emitting the
                # anchor paragraph as well would add a blank line below
                # every image on each rebuild.
                if not _has_drawing(p_el):
                    kind = _special_kind(p_el, [], lst)
                    if kind == "divider":
                        blocks.append(_divider_spec(p_el))
                    elif kind == "spacer":
                        blocks.append(_spacer_spec(p_el))
                continue

            kind = _special_kind(p_el, runs, lst)
            fmt = _para_format(p_el)
            if lst or kind in ("quote", "code"):
                # List indents and the quote/code gutter are regenerated by
                # the writer; keeping them here would double them.
                for key_name in ("indent_left_mm", "indent_right_mm",
                                 "indent_first_mm"):
                    fmt.pop(key_name, None)
            if kind == "code":
                fmt.pop("background", None)

            align = _para_alignment(p_el, bidi)
            block: dict = {"type": kind or "paragraph", "runs": runs}
            style_lower = style_name.lower()
            if style_lower.startswith("heading"):
                m = re.search(r"(\d+)", style_name)
                block["type"] = "heading"
                block["level"] = int(m.group(1)) if m else 1
            elif style_lower == "title":
                block["type"] = "title"
            if align:
                block["align"] = align
            if bidi:
                block["direction"] = "rtl"
            elif first_strong_direction(text) == "rtl":
                # Left-to-right on purpose: auto-detection would have made
                # this Persian paragraph RTL, so the choice must be kept.
                block["direction"] = "ltr"
            block.update(fmt)
            if lst:
                block["list"] = lst
            blocks.append(block)

        elif el.tag == qn("w:tbl"):
            table = _table_spec(el)
            if table is not None:
                blocks.append(table)
            prev_list = None

    # Defaults: the most common complex-script font, size, colour and line
    # spacing, which are then dropped from the runs that merely repeat them.
    fonts_seen = Counter()
    sizes_seen = Counter()
    colors_seen = Counter()
    spacings_seen = Counter()
    for b in blocks:
        if b.get("line_spacing") is not None:
            spacings_seen[b["line_spacing"]] += 1
        for r in b.get("runs", []):
            weight = len(r.get("text", ""))
            if r.get("font"):
                fonts_seen[r["font"]] += weight
            if r.get("size_pt"):
                sizes_seen[round(r["size_pt"], 1)] += weight
            if r.get("color"):
                colors_seen[r["color"]] += weight
    default_font = (fonts_seen.most_common(1)[0][0] if fonts_seen
                    else fontlib.default_family())
    default_size = sizes_seen.most_common(1)[0][0] if sizes_seen else 12.0
    default_color = colors_seen.most_common(1)[0][0] if colors_seen else None
    default_spacing = spacings_seen.most_common(1)[0][0] if spacings_seen else None
    latin_font = "Times New Roman"
    for b in blocks:
        for r in b.get("runs", []):
            txt = r.get("text", "")
            if txt and not any("؀" <= ch <= "ۿ" for ch in txt):
                if r.get("font"):
                    latin_font = r["font"]
                    break
        else:
            continue
        break
    for b in blocks:
        if default_spacing is not None and b.get("line_spacing") == default_spacing:
            b.pop("line_spacing")
        if b.get("runs"):
            b["runs"] = _strip_run_defaults(
                b["runs"], font=default_font, latin_font=latin_font,
                size_pt=default_size, color=default_color)

    section = doc.sections[0]
    page = {
        "width_mm": round(section.page_width / _EMU_PER_MM, 2),
        "height_mm": round(section.page_height / _EMU_PER_MM, 2),
        "margins_mm": {
            "top": round(section.top_margin / _EMU_PER_MM, 2),
            "bottom": round(section.bottom_margin / _EMU_PER_MM, 2),
            "left": round(section.left_margin / _EMU_PER_MM, 2),
            "right": round(section.right_margin / _EMU_PER_MM, 2),
        },
        "rtl": _section_is_rtl(section),
    }

    defaults: dict = {
        "font": default_font,
        "latin_font": latin_font,
        "size_pt": default_size,
    }
    if default_color:
        defaults["color"] = default_color
    if default_spacing:
        defaults["line_spacing"] = default_spacing
    spec: dict = {
        "page": page,
        "defaults": defaults,
        "blocks": blocks or [{"type": "paragraph", "text": ""}],
    }

    meta = {}
    cp = doc.core_properties
    for key, attr in (("title", "title"), ("subject", "subject"),
                      ("author", "author"), ("keywords", "keywords"),
                      ("description", "comments")):
        value = getattr(cp, attr, None)
        if value:
            meta[key] = value
    if meta:
        spec["meta"] = meta

    header = _container_info(section.header)
    footer = _container_info(section.footer)
    header_rules = _first_page_rules(section, "header")
    footer_rules = _first_page_rules(section, "footer")

    if header["text"]:
        spec["header"] = _hf_spec(header, header_rules["text"],
                                  default_font=default_font, latin_font=latin_font)
    if footer["text"]:
        spec["footer"] = _hf_spec(footer, footer_rules["text"],
                                  default_font=default_font, latin_font=latin_font)
    if footer["page_numbers"] is not None:
        pn = dict(footer["page_numbers"])
        if footer_rules["page_numbers"]:
            pn["show_on_first_page"] = False
        spec["page_numbers"] = pn
    elif header["page_numbers"] is not None:
        pn = dict(header["page_numbers"])
        if header_rules["page_numbers"]:
            pn["show_on_first_page"] = False
        spec["page_numbers"] = pn
    return spec


def _has_drawing(p_el) -> bool:
    return p_el.find(".//" + qn("w:drawing")) is not None


def _section_is_rtl(section) -> bool:
    sectPr = section._sectPr
    return sectPr.find(qn("w:bidi")) is not None
