"""Edit an existing .docx in place, and describe it compactly.

The read-modify-rebuild loop (``read`` -> change the spec -> ``build``) is fine
for documents this package wrote itself, but it rebuilds the file from what the
reader understands, so everything it does not understand (sections, text boxes,
comments, custom styles, tracked changes, ...) would be lost.  The operations
here work on the real document instead: they change only what they name and
leave the rest of the file alone.

Block numbers are the ones ``virasta docx outline`` prints.  A patch is applied
in memory and the file is only written when every operation succeeded, so a
failed patch never leaves a half-edited document behind.
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm
from docx.text.paragraph import Paragraph

from . import md
from .docx_reader import (
    _BULLET_MARKER_RE,
    _has_list_indent,
    _indent_level,
    _border_sides,
    _LETTER_MARKER_RE,
    _numbering_info,
    _NUMBER_MARKER_RE,
    _para_list_info,
    _section_is_rtl,
    _shading_fill,
)
from .docx_writer import (
    PPR_ORDER,
    SECTPR_ORDER,
    _Ctx,
    _NativeNumbering,
    _ensure,
    _make,
    _set_indent,
    _set_rpr_child,
    _set_run_fonts,
    _setup_section,
    _setup_styles,
    _visual_align,
    add_blocks,
)
from .model import (
    Defaults,
    DocumentSpec,
    Margins,
    PAGE_SIZES_MM,
    PageSpec,
    parse_spec,
)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_EMU_PER_MM = 36000.0
_HEADING_SIZES = {1: 20.0, 2: 16.0, 3: 13.5, 4: 12.0, 5: 11.0, 6: 10.5}
_TOKEN_RE = re.compile(r"\{(page|total)\}")
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.\-]*)\s*\}\}")

#: The action keys of a patch, and what each one changes.
ACTIONS = ("fill", "replace", "set", "insert", "append", "delete", "header",
           "footer", "meta", "page", "comment")
_RUN_KEYS = ("bold", "italic", "underline", "strike", "color", "size_pt",
             "font", "code")
_PARA_KEYS = ("align", "direction", "style", "level", "space_before_pt",
              "space_after_pt", "line_spacing", "indent_mm", "keep_with_next",
              "page_break_before")
_SET_KEYS = ("block", "cell", "text") + _RUN_KEYS + _PARA_KEYS


class EditError(ValueError):
    """An edit cannot be carried out; nothing has been written."""


def _t(name: str) -> str:
    return _W + name


_SKIP = (_t("txbxContent"), _t("del"), _t("moveFrom"))


def _within(el, root, tags=_SKIP) -> bool:
    """True when an ancestor of *el* below *root* has one of the tags."""
    parent = el.getparent()
    while parent is not None and parent is not root:
        if parent.tag in tags:
            return True
        parent = parent.getparent()
    return False


# ---------------------------------------------------------------------------
# Reading text
# ---------------------------------------------------------------------------


def _runs(p_el) -> list:
    return [r for r in p_el.iter(_t("r"))
            if not _within(r, p_el, (_t("txbxContent"), _t("del"), _t("moveFrom")))]


#: Run children that stand for a character without holding text of their own.
_BREAK_TEXT = {_t("br"): "\n", _t("cr"): "\n", _t("tab"): "\t"}


def _text_nodes(p_el) -> list:
    """``w:t``, line-break and tab elements in reading order.

    A page or column break (``w:br w:type="page"``) is layout, not text, and
    is left out so that replacing the text of a paragraph keeps it.
    """
    return [c for r in _runs(p_el) for c in r
            if c.tag == _t("t") or (c.tag in _BREAK_TEXT and (
                c.tag != _t("br")
                or (c.get(_t("type")) or "textWrapping") == "textWrapping"))]


def _node_text(node) -> str:
    return (node.text or "") if node.tag == _t("t") else _BREAK_TEXT[node.tag]


def paragraph_text(p_el) -> str:
    """The text a reader sees: line breaks are ``\\n`` and tabs ``\\t``."""
    return "".join(_node_text(node) for node in _text_nodes(p_el))


def _set_text(node, text: str) -> None:
    if node.tag != _t("t"):
        # A break or tab can only be covered whole by a replaced range.
        if not text:
            node.getparent().remove(node)
        return
    node.text = text
    if text != text.strip():
        node.set(qn("xml:space"), "preserve")
    else:
        node.attrib.pop(qn("xml:space"), None)


def _text_element(text: str):
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    return t


def _style_name(doc, p_el) -> str:
    pPr = p_el.find(_t("pPr"))
    ps = pPr.find(_t("pStyle")) if pPr is not None else None
    if ps is None:
        return ""
    try:
        return doc.styles.get_by_id(ps.get(_t("val")), 1).name or ""
    except Exception:
        return ""


def _cut(text: str, chars: int) -> str:
    """Shorten *text* to at most *chars* characters, the ellipsis included."""
    if chars and len(text) > chars:
        return (text[:max(chars - 1, 0)].rstrip() if chars > 1 else "") + "…"
    return text


# ---------------------------------------------------------------------------
# Writing runs
# ---------------------------------------------------------------------------


def _apply_run_style(rPr, style: dict) -> None:
    for key, (main, cs) in (("bold", ("w:b", "w:bCs")), ("italic", ("w:i", "w:iCs"))):
        if style.get(key) is None:
            continue
        for tag in (main, cs):
            el = _set_rpr_child(rPr, tag, **({} if style[key] else {"w:val": "0"}))
            if style[key]:
                el.attrib.pop(qn("w:val"), None)
    for key, tag, off in (("underline", "w:u", "none"), ("strike", "w:strike", "0")):
        if style.get(key) is None:
            continue
        # Underline on is w:val="single": without the attribute readers see
        # "not set" and strict validators reject the element.
        attrs = {"w:val": "single"} if key == "underline" and style[key] else (
            {} if style[key] else {"w:val": off})
        _set_rpr_child(rPr, tag, **attrs)
    if style.get("code"):
        _set_run_fonts(rPr, "Consolas", "Consolas")
    if style.get("color"):
        _set_rpr_child(rPr, "w:color", **{"w:val": style["color"].lstrip("#").upper()})
    if style.get("superscript"):
        _set_rpr_child(rPr, "w:vertAlign", **{"w:val": "superscript"})
    elif style.get("subscript"):
        _set_rpr_child(rPr, "w:vertAlign", **{"w:val": "subscript"})


def _new_run(template, text: str, style: dict):
    r = OxmlElement("w:r")
    if template is not None or style:
        rPr = copy.deepcopy(template) if template is not None else OxmlElement("w:rPr")
        _apply_run_style(rPr, style)
        if len(rPr):
            r.append(rPr)
    for k, part in enumerate(text.split("\n")):
        if k:
            r.append(OxmlElement("w:br"))
        if part:
            r.append(_text_element(part))
    return r


def _content_runs(template, text: str, style: dict, *, fields: bool) -> list:
    """Runs for *text*; ``{page}``/``{total}`` become Word fields when asked."""
    if not fields or not _TOKEN_RE.search(text):
        return [_new_run(template, text, style)]
    out = []
    pos = 0
    for m in _TOKEN_RE.finditer(text):
        if m.start() > pos:
            out.append(_new_run(template, text[pos:m.start()], style))
        fld = OxmlElement("w:fldSimple")
        fld.set(qn("w:instr"), " PAGE " if m.group(1) == "page" else " NUMPAGES ")
        fld.append(_new_run(template, "1", style))
        out.append(fld)
        pos = m.end()
    if pos < len(text) or not out:
        out.append(_new_run(template, text[pos:], style))
    return out


def _replace_with_runs(p_el, start: int, end: int, runs: list, part=None,
                       *, fields: bool = False) -> None:
    """Replace the characters ``start:end`` of a paragraph by new runs.

    Text is kept where it is: the characters before the range stay in their
    run, those after it move to a copy of their run placed behind the new
    runs.  The new runs take the formatting of the run the range ends in, so
    a replaced word looks like the word it replaces even when Word had split
    it over several runs.
    """
    nodes = [t for t in _text_nodes(p_el) if _node_text(t)]
    if not nodes:
        if not runs:
            return
        for text, style in runs:
            _append(p_el, _content_runs(None, text, style, fields=fields), style, part)
        return
    lengths = [len(_node_text(t)) for t in nodes]
    total = sum(lengths)
    start = max(0, min(start, total))
    end = max(start, min(end, total))
    offsets, pos = [], 0
    for length in lengths:
        offsets.append(pos)
        pos += length
    a = next((k for k in range(len(nodes)) if offsets[k] + lengths[k] > start),
             len(nodes) - 1)
    b = next((k for k in range(a, len(nodes)) if offsets[k] + lengths[k] >= end),
             len(nodes) - 1)
    # The new runs go behind the run the range ends in and look like it.  Both
    # are taken before clearing: a break loses its parent once it is removed.
    run_b = nodes[b].getparent()
    template = run_b.find(_t("rPr"))
    touched: list = []
    for k in range(a, b + 1):
        run = nodes[k].getparent()
        if not any(run is seen for seen in touched):
            touched.append(run)
    suffix = nodes[b].text[end - offsets[b]:] if nodes[b].tag == _t("t") else ""
    if b != a:
        for k in range(a + 1, b):
            _set_text(nodes[k], "")
        _set_text(nodes[b], "")
    # Written last: when the match sits inside one text node, the prefix must
    # not be wiped by emptying that node.
    _set_text(nodes[a], _node_text(nodes[a])[:start - offsets[a]])
    new: list = []
    for text, style in runs:
        _append_to(new, _content_runs(template, text, style, fields=fields), style, part)
    if suffix:
        tail = _new_run(template, suffix, {})
        new.append(tail)
    ref = run_b
    for el in new:
        ref.addnext(el)
        ref = el
    # Runs that held only the replaced text are now empty; drop them so the
    # paragraph does not accumulate hollow runs over many edits.
    for run in touched:
        if run.getparent() is not None and all(
                child.tag == _t("rPr") or (child.tag == _t("t") and not child.text)
                for child in run):
            run.getparent().remove(run)


def _append_to(container: list, elements: list, style: dict, part) -> None:
    """Put *elements* into *container*, inside a hyperlink for a styled link."""
    if style.get("link") and part is not None:
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), part.relate_to(style["link"], RT.HYPERLINK,
                                                 is_external=True))
        for el in elements:
            hyperlink.append(el)
        container.append(hyperlink)
    else:
        container.extend(elements)


def _append(p_el, elements: list, style: dict, part) -> None:
    """Append *elements* to a paragraph, inside a hyperlink for a styled link."""
    if style.get("link") and part is not None:
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), part.relate_to(style["link"], RT.HYPERLINK,
                                                 is_external=True))
        for el in elements:
            hyperlink.append(el)
        p_el.append(hyperlink)
    else:
        p_el.extend(elements)


def _runs_from_markdown(text: str) -> list:
    return [(r["text"], {k: v for k, v in r.items() if k != "text"})
            for r in md.inline_runs(text)]


def _clear(p_el) -> None:
    for child in list(p_el):
        if child.tag != _t("pPr"):
            p_el.remove(child)


def _marker_length(doc, p_el, numbering) -> int:
    """Length of a literal bullet/number marker at the start of a list item."""
    if _para_list_info(p_el, numbering) or not _has_list_indent(p_el):
        # Word numbering keeps the marker out of the text; without the hanging
        # indent a leading "•" is ordinary text, not a list marker.
        return 0
    text = paragraph_text(p_el)
    for regex in (_BULLET_MARKER_RE, _NUMBER_MARKER_RE, _LETTER_MARKER_RE):
        m = regex.match(text)
        if m:
            return m.end()
    return 0


def set_paragraph_text(doc, p_el, text: str, numbering=None) -> None:
    """Replace the text of a paragraph, keeping its formatting (and list marker)."""
    numbering = numbering if numbering is not None else _numbering_info(doc)
    start = _marker_length(doc, p_el, numbering)
    runs = _runs_from_markdown(text)
    _replace_with_runs(p_el, start, len(paragraph_text(p_el)), runs, doc.part,
                       fields=True)


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


def _open_docx(path) -> Document:
    """Open a .docx, with a message that tells a legacy ``.doc`` apart from a missing file."""
    from docx.opc.exceptions import PackageNotFoundError
    try:
        return Document(str(path))
    except PackageNotFoundError:
        if not Path(path).exists():
            raise EditError(f"no such file: {path}") from None
        raise EditError(f"{path} is not a Word .docx file; a legacy .doc file must be "
                        "converted first (virasta convert in.doc -o out.docx, needs "
                        "Microsoft Word)") from None


def scan(doc) -> list[dict]:
    """The document's top-level content items, in order (what block numbers refer to)."""
    items: list[dict] = []
    body = doc.element.body

    def visit(el) -> None:
        tag = el.tag
        if tag == _t("p"):
            has_drawing = (el.find(".//" + _t("drawing")) is not None
                           or el.find(".//" + _t("pict")) is not None)
            kind = "image" if has_drawing and not paragraph_text(el).strip() else "paragraph"
            items.append({"kind": kind, "el": el})
        elif tag == _t("tbl"):
            items.append({"kind": "table", "el": el})
        elif tag in (_t("sdt"), _t("customXml"), _t("ins"), _t("smartTag")):
            content = el.find(_t("sdtContent"))
            for child in (content if content is not None else el).iterchildren():
                visit(child)
        elif tag.endswith("}AlternateContent"):
            for child in el.iterchildren():
                for grandchild in child.iterchildren():
                    visit(grandchild)

    for el in body.iterchildren():
        visit(el)
    return items


def _item(items: list, index, what: str = "block") -> dict:
    if isinstance(index, bool) or not isinstance(index, int):
        raise EditError(f"{what} must be an integer block number")
    if not 0 <= index < len(items):
        raise EditError(f"{what} {index} is out of range (the document has "
                        f"{len(items)} blocks; see 'virasta docx outline')")
    item = items[index]
    if item["el"].getparent() is None:
        raise EditError(f"{what} {index} was deleted by an earlier operation")
    return item


def _logical_cell_grid(tbl) -> list[list]:
    """Map every logical grid position of a table to its owning ``w:tc``.

    ``gridSpan`` repeats the cell across its columns; a ``vMerge``
    continuation resolves to the top cell that started the vertical merge.
    """
    rows: list[list] = []
    active: dict[int, object] = {}
    width = 0
    for tr in tbl.findall(_t("tr")):
        row: list = []
        col = 0
        for tc in tr.findall(_t("tc")):
            tcPr = tc.find(_t("tcPr"))
            span = 1
            vmerge = None
            if tcPr is not None:
                gs = tcPr.find(_t("gridSpan"))
                if gs is not None:
                    try:
                        span = max(1, int(gs.get(_t("val")) or 1))
                    except (TypeError, ValueError):
                        span = 1
                vm = tcPr.find(_t("vMerge"))
                if vm is not None:
                    vmerge = ("restart"
                              if (vm.get(_t("val")) or "").lower() == "restart"
                              else "continue")
            if vmerge == "continue" and col in active:
                owner = active[col]
                for k in range(col, col + span):
                    row.append(owner)
                    active[k] = owner
            else:
                for k in range(col, col + span):
                    row.append(tc)
                if vmerge == "restart":
                    for k in range(col, col + span):
                        active[k] = tc
                else:
                    for k in range(col, col + span):
                        active.pop(k, None)
            col += span
        rows.append(row)
        width = max(width, col)
    for row in rows:
        while len(row) < width:
            row.append(None)
    return rows


def _table_matrix(tbl) -> list[list[str]]:
    rows = []
    for row in _logical_cell_grid(tbl):
        rows.append([("\n".join(paragraph_text(p) for p in tc.iter(_t("p")))
                     if tc is not None else "") for tc in row])
    return rows


def outline(path, *, chars: int = 100) -> dict:
    """A compact description of a .docx: one line per block plus the page setup."""
    doc = _open_docx(path)
    items = scan(doc)
    numbering = _numbering_info(doc)
    entries = []
    for i, item in enumerate(items):
        el = item["el"]
        if item["kind"] == "table":
            matrix = _table_matrix(el)
            # Every entry carries "text" ("" for a table), so a caller can
            # always ask for it.
            entry = {"i": i, "type": "table", "text": "", "rows": len(matrix),
                     "cols": max((len(r) for r in matrix), default=0)}
            if matrix:
                if chars:
                    entry["head"] = [_cut(c.split("\n")[0], chars) for c in matrix[0]]
                else:
                    entry["data"] = matrix
            entries.append(entry)
            continue
        if item["kind"] == "image":
            entry = {"i": i, "type": "image", "text": ""}
            for ext in el.iter("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent"):
                entry["width_mm"] = round(int(ext.get("cx")) / _EMU_PER_MM, 1)
                entry["height_mm"] = round(int(ext.get("cy")) / _EMU_PER_MM, 1)
                break
            entries.append(entry)
            continue
        text = paragraph_text(el)
        entry = {"i": i, "type": "paragraph", "text": _cut(text, chars)}
        name = _style_name(doc, el).lower()
        list_info = _para_list_info(el, numbering)
        if list_info:
            entry["type"] = "list"
            entry["list"] = list_info["kind"]
            if list_info.get("level"):
                entry["level"] = list_info["level"]
            if list_info.get("format", "decimal") != "decimal":
                entry["format"] = list_info["format"]
        elif name == "title":
            entry["type"] = "title"
        elif name.startswith("heading") or "عنوان" in name:
            m = re.search(r"(\d+)", name)
            entry["type"] = "heading"
            entry["level"] = int(m.group(1)) if m else 1
        elif _border_sides(el.find(_t("pPr"))) in ({"left"}, {"right"}) and text.strip():
            entry["type"] = "quote"
        elif _shading_fill(el.find(_t("pPr"))) == "F5F5F5" and text.strip():
            entry["type"] = "code"
        elif not text.strip() and _border_sides(el.find(_t("pPr"))) == {"bottom"}:
            entry["type"] = "divider"
        else:
            m = _BULLET_MARKER_RE.match(text) or _NUMBER_MARKER_RE.match(text) \
                or (_LETTER_MARKER_RE.match(text) if _has_list_indent(el) else None)
            if m and _has_list_indent(el):
                entry["type"] = "list"
                entry["list"] = "bullet" if m.re is _BULLET_MARKER_RE else "number"
                entry["level"] = _indent_level(el)
        entries.append(entry)

    section = doc.sections[0]
    width = round(section.page_width / _EMU_PER_MM, 1)
    height = round(section.page_height / _EMU_PER_MM, 1)
    size = None
    for name, (w, h) in PAGE_SIZES_MM.items():
        if abs(w - width) < 1.5 and abs(h - height) < 1.5:
            size = name
            break
    page: dict = {"size": size or [width, height]}
    page["margins_mm"] = [round(section.top_margin / _EMU_PER_MM, 1),
                          round(section.right_margin / _EMU_PER_MM, 1),
                          round(section.bottom_margin / _EMU_PER_MM, 1),
                          round(section.left_margin / _EMU_PER_MM, 1)]
    if _section_is_rtl(section):
        page["rtl"] = True
    result: dict = {"path": str(path), "blocks": len(entries), "page": page}
    for which in ("header", "footer"):
        text = _container_text(doc, which)
        if text:
            result[which] = _cut(text.replace("\n", " | "), chars or 100)
    names: list[str] = []
    for container in _parts(doc):
        for m in _PLACEHOLDER_RE.finditer("".join(
                t.text or "" for t in container.iter(_t("t")))):
            if m.group(1) not in names:
                names.append(m.group(1))
    if names:
        result["vars"] = names
    result["items"] = entries
    return result


# ---------------------------------------------------------------------------
# Text containers
# ---------------------------------------------------------------------------


def _hf_elements(doc) -> list:
    """Root elements of every header/footer part the sections reference."""
    out, seen = [], set()
    for ref in doc.element.body.iter(_t("headerReference"), _t("footerReference")):
        rid = ref.get(_R + "id")
        try:
            part = doc.part.rels[rid].target_part
        except Exception:
            continue
        if part.partname not in seen:
            seen.add(part.partname)
            out.append(part.element)
    return out


def _parts(doc) -> list:
    return [doc.element.body] + _hf_elements(doc)


def _container_text(doc, which: str) -> str:
    texts: list[str] = []
    tag = _t("hdr" if which == "header" else "ftr")
    for element in _hf_elements(doc):
        if element.tag == tag:
            for p in element.iter(_t("p")):
                text = paragraph_text(p)
                if text.strip():
                    shown = _field_text(p)
                    if shown not in texts:
                        texts.append(shown)
    return "\n".join(texts)


def _field_text(p_el) -> str:
    """Paragraph text with ``PAGE``/``NUMPAGES`` fields shown as placeholders."""
    parts = []
    for child in p_el.iterchildren():
        if child.tag == _t("fldSimple"):
            instr = (child.get(qn("w:instr")) or "").upper()
            parts.append("{total}" if "NUMPAGES" in instr else
                         "{page}" if "PAGE" in instr else "".join(
                             t.text or "" for t in child.iter(_t("t"))))
        else:
            parts.append("".join(t.text or "" for t in child.iter(_t("t"))
                                 if not _within(t, child, (_t("txbxContent"),))))
    return "".join(parts)


# ---------------------------------------------------------------------------
# fill / replace
# ---------------------------------------------------------------------------


def _value_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (str, int, float)):
        return str(value)
    raise EditError(f"placeholder values must be strings or numbers, got {type(value).__name__}")


def _op_fill(doc, data, if_missing: str) -> dict:
    if not isinstance(data, dict):
        raise EditError("fill needs an object of {placeholder: value}")
    # Checked up front, so a bad value is reported even where no placeholder
    # uses it, and before anything has been changed.
    for key, value in data.items():
        if isinstance(value, (list, dict, tuple)):
            raise EditError(f"fill value of {key!r}: placeholder values must be "
                            "strings or numbers, got " + type(value).__name__)
    filled, unfilled = 0, []
    for container in _parts(doc):
        for p in container.iter(_t("p")):
            text = paragraph_text(p)
            if "{{" not in text:
                continue
            for m in reversed(list(_PLACEHOLDER_RE.finditer(text))):
                key = m.group(1)
                if key not in data:
                    if key not in unfilled:
                        unfilled.append(key)
                    continue
                _replace_with_runs(p, m.start(), m.end(), [(_value_text(data[key]), {})])
                filled += 1
    if unfilled and if_missing != "ignore":
        raise EditError("placeholders left without a value: " + ", ".join(unfilled)
                        + ' (add them to "fill" or set "if_missing": "ignore")')
    result = {"fill": filled}
    if unfilled:
        result["unfilled"] = unfilled
    return result


def _find_all(text: str, needle: str) -> list:
    out, i = [], 0
    while True:
        i = text.find(needle, i)
        if i == -1:
            return out
        out.append((i, i + len(needle)))
        i += len(needle)


def _op_replace(doc, props, if_missing: str) -> dict:
    if not isinstance(props, dict):
        raise EditError("replace needs an object {find, with}")
    unknown = set(props) - {"find", "with", "regex", "scope"}
    if unknown:
        raise EditError(f"unknown replace option(s) {sorted(unknown)}")
    find, with_ = props.get("find"), props.get("with", "")
    if not isinstance(find, str) or not find:
        raise EditError("replace needs a non-empty 'find' text")
    if not isinstance(with_, str):
        raise EditError("'with' must be a string")
    regex = bool(props.get("regex"))
    try:
        pattern = re.compile(find) if regex else None
    except re.error as exc:
        raise EditError(f"invalid regular expression {find!r}: {exc}") from None
    containers = [doc.element.body] if props.get("scope") == "body" else _parts(doc)
    count = 0
    for container in containers:
        for p in container.iter(_t("p")):
            text = paragraph_text(p)
            if pattern is not None:
                spans = [(m.start(), m.end(), m.expand(with_)) for m in pattern.finditer(text)]
            elif find in text:
                spans = [(s, e, with_) for s, e in _find_all(text, find)]
            else:
                continue
            for s, e, new in reversed(spans):
                _replace_with_runs(p, s, e, [(new, {})])
                count += 1
    if not count and if_missing != "ignore":
        raise EditError(f"nothing matched find={find!r}; copy the text from "
                        "'virasta docx outline' (the match is exact and case-sensitive)")
    return {"replace": count}


# ---------------------------------------------------------------------------
# set
# ---------------------------------------------------------------------------


def _style_by_name(doc, name: str):
    low = name.lower()
    for st in doc.styles.element.findall(_t("style")):
        el = st.find(_t("name"))
        if el is not None and (el.get(_t("val")) or "").lower() == low:
            return st
    return None


def _normal_id(doc) -> str:
    st = _style_by_name(doc, "Normal")
    if st is not None:
        return st.get(_t("styleId"))
    styles = doc.styles.element.findall(_t("style"))
    return styles[0].get(_t("styleId")) if styles else "Normal"


def _ensure_named_style(doc, name: str, size_pt: float | None, before: int,
                        after: int, level: int | None) -> str:
    """Style id of the named paragraph style, created with Word's defaults if absent."""
    st = _style_by_name(doc, name)
    if st is not None:
        return st.get(_t("styleId"))
    normal = _normal_id(doc)
    st = OxmlElement("w:style")
    st.set(qn("w:type"), "paragraph")
    base = name.replace(" ", "")
    used = {s.get(_t("styleId")) for s in doc.styles.element.findall(_t("style"))}
    style_id, n = base, 1
    while style_id in used:
        n += 1
        style_id = f"{base}{n}"
    st.set(qn("w:styleId"), style_id)
    st.append(_make("w:name", **{"w:val": name}))
    st.append(_make("w:basedOn", **{"w:val": normal}))
    st.append(_make("w:next", **{"w:val": normal}))
    st.append(_make("w:uiPriority", **{"w:val": "9"}))
    st.append(OxmlElement("w:qFormat"))
    pPr = _make("w:pPr")
    pPr.append(OxmlElement("w:keepNext"))
    pPr.append(OxmlElement("w:keepLines"))
    pPr.append(_make("w:spacing", **{"w:before": str(before), "w:after": str(after)}))
    if level is not None:
        pPr.append(_make("w:outlineLvl", **{"w:val": str(level - 1)}))
    st.append(pPr)
    if size_pt:
        rPr = _make("w:rPr")
        rPr.append(OxmlElement("w:b"))
        rPr.append(OxmlElement("w:bCs"))
        rPr.append(_make("w:sz", **{"w:val": str(int(round(size_pt * 2)))}))
        rPr.append(_make("w:szCs", **{"w:val": str(int(round(size_pt * 2)))}))
        st.append(rPr)
    doc.styles.element.append(st)
    return style_id


def _is_bidi(p_el) -> bool:
    pPr = p_el.find(_t("pPr"))
    return pPr is not None and pPr.find(_t("bidi")) is not None


def _apply_para_style(doc, p_el, style: str, level: int) -> None:
    pPr = p_el.get_or_add_pPr()
    ps = pPr.find(_t("pStyle"))
    if style in ("paragraph", "normal", "body", "text"):
        if ps is not None:
            pPr.remove(ps)
        return
    if style == "heading":
        style_id = _ensure_named_style(doc, f"heading {level}", _HEADING_SIZES[level],
                                       240 if level <= 2 else 200, 120, level)
    elif style == "title":
        style_id = _ensure_named_style(doc, "Title", 26.0, 0, 240, 0)
    else:
        if ps is not None:
            pPr.remove(ps)
        rtl = _is_bidi(p_el)
        if style == "quote":
            pBdr = _ensure(pPr, "w:pBdr", PPR_ORDER)
            pBdr.append(_make("w:right" if rtl else "w:left",
                              **{"w:val": "single", "w:sz": "20", "w:space": "8",
                                 "w:color": "D0D0D0"}))
            _set_indent(_ensure(pPr, "w:ind", PPR_ORDER), start=8)
        elif style == "code":
            shd = _ensure(pPr, "w:shd", PPR_ORDER)
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), "F5F5F5")
        else:
            raise EditError(f"unknown style {style!r}; use paragraph, heading (with "
                            "level), title, quote or code")
        return
    if ps is None:
        ps = _make("w:pStyle")
        pPr.insert(0, ps)
    ps.set(qn("w:val"), style_id)


def _apply_run_props(p_el, props: dict) -> None:
    style = {k: props[k] for k in _RUN_KEYS if k in props}
    if "color" in style:
        style["color"] = str(style["color"]).lstrip("#")
    for r in _runs(p_el):
        if not any((t.text or "").strip() for t in r if t.tag == _t("t")):
            continue
        rPr = r.get_or_add_rPr()
        if "size_pt" in props:
            for tag in ("w:sz", "w:szCs"):
                _set_rpr_child(rPr, tag, **{"w:val": str(int(round(props["size_pt"] * 2)))})
        if "font" in props:
            _set_run_fonts(rPr, str(props["font"]), str(props["font"]))
        _apply_run_style(rPr, style)


def _set_cell_text(doc, tbl, cell, text: str) -> None:
    if not (isinstance(cell, list) and len(cell) == 2):
        raise EditError("cell must be [row, col] (0-based)")
    grid = _logical_cell_grid(tbl)
    r, c = cell
    if not (isinstance(r, int) and isinstance(c, int)) or not 0 <= r < len(grid):
        raise EditError(f"cell row {r} is out of range (the table has {len(grid)} rows)")
    row = grid[r]
    if not 0 <= c < len(row):
        raise EditError(f"cell col {c} is out of range (row {r} has {len(row)} columns)")
    tc = row[c]
    if tc is None:
        raise EditError(f"cell [{r}, {c}] is outside the table grid")
    paras = tc.findall(_t("p"))
    if not paras:
        paras = [OxmlElement("w:p")]
        tc.append(paras[0])
    for extra in paras[1:]:
        tc.remove(extra)
    set_paragraph_text(doc, paras[0], text)


def _op_set(doc, items, props: dict, op_no: int) -> dict:
    if not isinstance(props, dict) or "block" not in props:
        raise EditError("set needs an object with 'block' (the block number) and "
                        "the properties to change")
    unknown = set(props) - set(_SET_KEYS)
    if unknown:
        raise EditError(f"unknown set option(s) {sorted(unknown)}; valid: "
                        + ", ".join(_SET_KEYS))
    item = _item(items, props["block"], "block")
    el = item["el"]
    if item["kind"] == "table":
        if "text" not in props or "cell" not in props:
            raise EditError("a table block needs 'cell' ([row, col], 0-based) and "
                            "'text'")
        _set_cell_text(doc, el, props["cell"], str(props["text"]))
        return {"set": props["block"]}
    if "cell" in props:
        raise EditError("'cell' only applies to a table block")

    pPr = el.get_or_add_pPr()
    if "style" in props:
        level = props.get("level", 1)
        if not isinstance(level, int) or not 1 <= level <= 6:
            raise EditError("level must be 1..6")
        _apply_para_style(doc, el, str(props["style"]), level)
    if "direction" in props:
        direction = props["direction"]
        if direction not in ("rtl", "ltr"):
            raise EditError("direction must be 'rtl' or 'ltr'")
        bidi = pPr.find(_t("bidi"))
        if direction == "rtl" and bidi is None:
            _ensure(pPr, "w:bidi", PPR_ORDER)
        elif direction == "ltr" and bidi is not None:
            pPr.remove(bidi)
        for r in _runs(el):
            text = "".join(t.text or "" for t in r if t.tag == _t("t"))
            if not text.strip():
                continue
            rPr = r.get_or_add_rPr()
            if direction == "rtl":
                _set_rpr_child(rPr, "w:rtl")
            else:
                rtl = rPr.find(_t("rtl"))
                if rtl is not None:
                    rPr.remove(rtl)
    if "align" in props:
        align = props["align"]
        if align not in ("left", "right", "center", "justify", "start", "end"):
            raise EditError("align must be left, right, center or justify")
        rtl = _is_bidi(el)
        if align == "start":
            align = "right" if rtl else "left"
        elif align == "end":
            align = "left" if rtl else "right"
        jc = _visual_align(align, rtl)
        if jc is None:
            existing = pPr.find(_t("jc"))
            if existing is not None:
                pPr.remove(existing)
        else:
            Paragraph(el, doc).alignment = jc
    if "line_spacing" in props:
        spacing = _ensure(pPr, "w:spacing", PPR_ORDER)
        spacing.set(qn("w:line"), str(int(round(float(props["line_spacing"]) * 240))))
        spacing.set(qn("w:lineRule"), "auto")
    for key, attr in (("space_before_pt", "w:before"), ("space_after_pt", "w:after")):
        if key in props:
            _ensure(pPr, "w:spacing", PPR_ORDER).set(
                qn(attr), str(int(round(float(props[key]) * 20))))
    if "indent_mm" in props:
        _set_indent(_ensure(pPr, "w:ind", PPR_ORDER), start=float(props["indent_mm"]))
    for key, tag in (("keep_with_next", "keepNext"), ("page_break_before", "pageBreakBefore")):
        if key in props:
            existing = pPr.find(_t(tag))
            if props[key] and existing is None:
                _ensure(pPr, "w:" + tag, PPR_ORDER)
            elif not props[key] and existing is not None:
                pPr.remove(existing)
    if "text" in props:
        set_paragraph_text(doc, el, str(props["text"]))
    _apply_run_props(el, props)
    return {"set": props["block"]}


# ---------------------------------------------------------------------------
# insert / append
# ---------------------------------------------------------------------------


def _document_defaults(doc, props: dict) -> Defaults:
    defaults = Defaults()
    fonts: Counter = Counter()
    sizes: Counter = Counter()
    for r in doc.element.body.iter(_t("r")):
        text = "".join(t.text or "" for t in r if t.tag == _t("t"))
        if not text.strip():
            continue
        rPr = r.find(_t("rPr"))
        if rPr is None:
            continue
        f = rPr.find(_t("rFonts"))
        if f is not None:
            fonts[f.get(_t("cs")) or f.get(_t("ascii"))] += len(text)
        size = rPr.find(_t("szCs"))
        if size is None:
            size = rPr.find(_t("sz"))
        if size is not None and size.get(_t("val")):
            try:
                sizes[float(size.get(_t("val"))) / 2] += len(text)
            except ValueError:
                pass
    if fonts and fonts.most_common(1)[0][0]:
        defaults.font = defaults.latin_font = fonts.most_common(1)[0][0]
    if sizes:
        defaults.size_pt = sizes.most_common(1)[0][0]
    if "font" in props:
        defaults.font = str(props["font"])
    if "latin_font" in props:
        defaults.latin_font = str(props["latin_font"])
    if "size_pt" in props:
        defaults.size_pt = float(props["size_pt"])
    if props.get("lists") in ("native", "literal"):
        defaults.list_numbering = props["lists"]
    return defaults


def _content_spec(doc, props: dict, op_no: int) -> DocumentSpec:
    if ("md" in props) == ("blocks" in props):
        raise EditError(f"operation {op_no}: insert/append needs either 'md' (Markdown "
                        "text) or 'blocks' (spec blocks)")
    if "md" in props:
        if not isinstance(props["md"], str) or not props["md"].strip():
            raise EditError("'md' must be a non-empty Markdown string")
        blocks = md.markdown_to_blocks(props["md"])
    else:
        if not isinstance(props["blocks"], list) or not props["blocks"]:
            raise EditError("'blocks' must be a non-empty array of spec blocks")
        blocks = parse_spec({"blocks": props["blocks"]}).blocks
    section = doc.sections[0]
    page = PageSpec(
        width_mm=section.page_width / _EMU_PER_MM,
        height_mm=section.page_height / _EMU_PER_MM,
        margins=Margins(top=section.top_margin / _EMU_PER_MM,
                        bottom=section.bottom_margin / _EMU_PER_MM,
                        left=section.left_margin / _EMU_PER_MM,
                        right=section.right_margin / _EMU_PER_MM),
        rtl=_section_is_rtl(section),
    )
    return DocumentSpec(blocks=blocks, page=page, defaults=_document_defaults(doc, props))


def _unique_style_id(doc, base: str) -> str:
    used = {s.get(_t("styleId")) for s in doc.styles.element.findall(_t("style"))}
    style_id, n = base, 0
    while style_id in used:
        n += 1
        style_id = f"{base}{n}"
    return style_id


def _adopt(doc, scratch, elements: list) -> None:
    """Make elements built in a scratch document valid inside *doc*.

    Style references are pointed at the style of the same name in *doc* (the
    definition is copied when *doc* lacks it), image and hyperlink
    relationships are re-created, and list numbering definitions are copied
    with fresh identifiers.
    """
    style_map: dict[str, str] = {}
    rel_map: dict[str, str] = {}
    for el in elements:
        for node in el.iter():
            if node is None or not hasattr(node, "attrib"):
                continue
            for attr, value in list(node.attrib.items()):
                if attr.startswith(_R):
                    if value not in rel_map:
                        rel_map[value] = _remap_relationship(scratch, doc, value)
                    node.set(attr, rel_map[value])
                elif node.tag in (_t("pStyle"), _t("rStyle"), _t("tblStyle")) and attr == _t("val"):
                    if value not in style_map:
                        style_map[value] = _remap_style(doc, scratch, value)
                    node.set(attr, style_map[value])
    _adopt_numbering(doc, scratch, elements)

    # Paragraph spacing came from the scratch document's Normal style; carry
    # it explicitly so the paragraphs keep their look in the target document.
    normal = _style_by_name(scratch, "Normal")
    spacing = normal.find(_t("pPr")).find(_t("spacing")) if normal is not None else None
    if spacing is not None:
        for el in elements:
            for p in (el if el.tag == _t("p") else el.iter(_t("p"))):
                pPr = p.find(_t("pPr"))
                if pPr is not None and pPr.find(_t("spacing")) is None:
                    _insert_spacing(pPr, copy.deepcopy(spacing))


def _insert_spacing(pPr, spacing) -> None:
    order = [qn(t) for t in PPR_ORDER]
    idx = order.index(spacing.tag)
    successors = set(order[idx + 1:])
    for existing in pPr:
        if existing.tag in successors:
            existing.addprevious(spacing)
            return
    pPr.append(spacing)


def _remap_relationship(scratch, doc, old_id: str) -> str:
    try:
        rel = scratch.part.rels[old_id]
    except KeyError:
        raise EditError("inserted content refers to a missing relationship") from None
    if rel.is_external:
        return doc.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
    if rel.reltype == RT.IMAGE:
        new_id, _image = doc.part.get_or_add_image(BytesIO(rel.target_part.blob))
        return new_id
    raise EditError("inserted content uses an embedded object this tool cannot move "
                    "(only pictures and links are supported)")


def _remap_style(doc, scratch, old_id: str) -> str:
    src = None
    for st in scratch.styles.element.findall(_t("style")):
        if st.get(_t("styleId")) == old_id:
            src = st
    if src is None:
        return _normal_id(doc)
    name_el = src.find(_t("name"))
    name = name_el.get(_t("val")) if name_el is not None else old_id
    target = _style_by_name(doc, name) if name else None
    if target is None:
        target = copy.deepcopy(src)
        target.set(_t("styleId"), _unique_style_id(doc, old_id))
        doc.styles.element.append(target)
    return target.get(_t("styleId"))


def _adopt_numbering(doc, scratch, elements: list) -> None:
    used = {n.get(_t("val")) for el in elements for n in el.iter(_t("numId"))}
    if not used:
        return
    src = scratch.part.numbering_part.element
    dst = doc.part.numbering_part.element
    ids = [int(a.get(_t("abstractNumId"))) for a in dst.findall(_t("abstractNum"))
           if (a.get(_t("abstractNumId")) or "").isdigit()]
    nums = [int(n.get(_t("numId"))) for n in dst.findall(_t("num"))
            if (n.get(_t("numId")) or "").isdigit()]
    next_abstract, next_num = (max(ids) + 1 if ids else 0), (max(nums) + 1 if nums else 1)
    first_num = dst.find(_t("num"))
    tail = dst.find(_t("numIdMacAtCleanup"))
    mapping: dict[str, str] = {}
    for old in sorted(used):
        num_src = next((n for n in src.findall(_t("num")) if n.get(_t("numId")) == old), None)
        if num_src is None:
            continue
        abs_src_id = num_src.find(_t("abstractNumId")).get(_t("val"))
        abs_src = next((a for a in src.findall(_t("abstractNum"))
                        if a.get(_t("abstractNumId")) == abs_src_id), None)
        new_num = copy.deepcopy(num_src)
        if abs_src is not None:
            abs_copy = copy.deepcopy(abs_src)
            abs_copy.set(_t("abstractNumId"), str(next_abstract))
            new_num.find(_t("abstractNumId")).set(_t("val"), str(next_abstract))
            if first_num is not None:
                first_num.addprevious(abs_copy)
            else:
                (tail.addprevious(abs_copy) if tail is not None else dst.append(abs_copy))
            next_abstract += 1
        new_num.set(_t("numId"), str(next_num))
        tail.addprevious(new_num) if tail is not None else dst.append(new_num)
        mapping[old] = str(next_num)
        next_num += 1
    for el in elements:
        for n in el.iter(_t("numId")):
            if n.get(_t("val")) in mapping:
                n.set(_t("val"), mapping[n.get(_t("val"))])


def _separate_tables(body) -> None:
    """Word merges adjacent tables and cannot end on one; keep paragraphs between."""
    children = list(body.iterchildren())
    for prev_el, el in zip(children, children[1:]):
        if prev_el.tag == _t("tbl") and el.tag == _t("tbl"):
            prev_el.addnext(OxmlElement("w:p"))
    content = [c for c in body.iterchildren() if c.tag != _t("sectPr")]
    if content and content[-1].tag == _t("tbl"):
        content[-1].addnext(OxmlElement("w:p"))


def _op_insert(doc, items, props: dict, action: str, op_no: int) -> dict:
    if not isinstance(props, dict):
        raise EditError(f"operation {op_no}: {action} needs an object")
    allowed = {"md", "blocks", "font", "latin_font", "size_pt", "lists"} | ({"after"} if action == "insert" else set())
    unknown = set(props) - allowed
    if unknown:
        raise EditError(f"unknown {action} option(s) {sorted(unknown)}; valid: {sorted(allowed)}")
    spec = _content_spec(doc, props, op_no)
    scratch = Document()
    ctx = _Ctx(spec)
    if ctx.native_lists:
        try:
            ctx.numbering = _NativeNumbering(scratch)
        except Exception:
            ctx.native_lists = False
    _setup_styles(scratch, spec)
    _setup_section(scratch.sections[0], spec)
    add_blocks(scratch, spec, ctx)
    elements = [copy.deepcopy(el) for el in scratch.element.body.iterchildren()
                if el.tag != _t("sectPr")]
    _adopt(doc, scratch, elements)
    body = doc.element.body
    if action == "append" or props.get("after") in (None, "end"):
        _place_at_end(body, elements)
    elif props.get("after") == "start":
        first = body[0]
        for el in elements:
            first.addprevious(el)
    else:
        anchor = _item(items, props["after"], "after block")["el"]
        for el in elements:
            anchor.addnext(el)
            anchor = el
    _separate_tables(body)
    return {action: len(elements)}


def _place_at_end(body, elements: list) -> None:
    """Put *elements* at the end of the content, before the final section properties."""
    ref = body.find(_t("sectPr"))
    for el in elements:
        if ref is not None:
            ref.addprevious(el)
        else:
            body.append(el)


# ---------------------------------------------------------------------------
# delete
# ---------------------------------------------------------------------------


def _block_indexes(spec, count: int) -> list[int]:
    if isinstance(spec, bool):
        raise EditError("delete needs a block number, a list of numbers, or {from, to}")
    if isinstance(spec, int):
        spec = [spec]
    if isinstance(spec, dict):
        if set(spec) != {"from", "to"}:
            raise EditError("a delete range needs both 'from' and 'to'")
        a, b = spec["from"], spec["to"]
        if not (isinstance(a, int) and isinstance(b, int)) or a > b:
            raise EditError("delete range must satisfy from <= to")
        spec = list(range(a, b + 1))
    if not isinstance(spec, list) or not spec or not all(isinstance(v, int) for v in spec):
        raise EditError("delete needs a block number, a list of numbers, or {from, to}")
    return sorted(set(spec))


def _op_delete(doc, items, spec) -> dict:
    indexes = _block_indexes(spec, len(items))
    for idx in indexes:
        _item(items, idx)
    for idx in reversed(indexes):
        el = items[idx]["el"]
        pPr = el.find(_t("pPr")) if el.tag == _t("p") else None
        if pPr is not None and pPr.find(_t("sectPr")) is not None:
            raise EditError(f"block {idx} holds a section break; deleting it would "
                            "merge the sections around it")
        el.getparent().remove(el)
    body = doc.element.body
    if not any(c.tag in (_t("p"), _t("tbl")) for c in body.iterchildren()):
        body.insert(0, OxmlElement("w:p"))
    return {"delete": len(indexes)}


# ---------------------------------------------------------------------------
# header / footer / meta / page
# ---------------------------------------------------------------------------


def _op_hf(doc, which: str, props, op_no: int) -> dict:
    if isinstance(props, str):
        props = {"text": props}
    if not isinstance(props, dict):
        raise EditError(f"operation {op_no}: {which} needs an object {{text, align}}")
    unknown = set(props) - {"text", "align"}
    if unknown:
        raise EditError(f"unknown {which} option(s) {sorted(unknown)}")
    text = props.get("text")
    if not isinstance(text, str):
        raise EditError(f"{which} needs a 'text' string ('' removes it)")
    align = props.get("align")
    if align and align not in ("left", "right", "center"):
        raise EditError("align must be left, right or center")
    sections = list(doc.sections)
    for section in sections:
        container = section.header if which == "header" else section.footer
        container.is_linked_to_previous = False
        paragraphs = container.paragraphs
        target = next((p for p in paragraphs if paragraph_text(p._p).strip()), None)
        if target is None:
            target = paragraphs[0] if paragraphs else container.add_paragraph()
        for p in paragraphs:
            if p._p is not target._p:
                _clear(p._p)
        set_paragraph_text(doc, target._p, text)
        if align:
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            mapping = {"left": WD_ALIGN_PARAGRAPH.LEFT,
                       "right": WD_ALIGN_PARAGRAPH.RIGHT,
                       "center": WD_ALIGN_PARAGRAPH.CENTER}
            target.alignment = mapping[align]
    return {which: len(sections)}


def _op_meta(doc, props, op_no: int) -> dict:
    if not isinstance(props, dict) or not props:
        raise EditError(f"operation {op_no}: meta needs an object such as {{title: ...}}")
    cp = doc.core_properties
    mapping = {"title": "title", "subject": "subject", "author": "author",
               "keywords": "keywords", "description": "comments",
               "creator": "last_modified_by", "category": "category"}
    unknown = set(props) - set(mapping)
    if unknown:
        raise EditError(f"unknown meta field(s) {sorted(unknown)}; valid: {sorted(mapping)}")
    for key, value in props.items():
        setattr(cp, mapping[key], "" if value is None else str(value))
    return {"meta": len(props)}


def _op_page(doc, props, op_no: int) -> dict:
    if not isinstance(props, dict) or not props:
        raise EditError(f"operation {op_no}: page needs an object (size, landscape, margin, rtl)")
    unknown = set(props) - {"size", "landscape", "margin", "rtl"}
    if unknown:
        raise EditError(f"unknown page option(s) {sorted(unknown)}; valid: size, landscape, margin, rtl")
    margins = md._margins(props["margin"], "margin") if "margin" in props else None
    sections = list(doc.sections)
    for section in sections:
        if "size" in props:
            size = md._page_size(props["size"])["size"]
            width, height = (PAGE_SIZES_MM[size] if isinstance(size, str) else size)
            section.page_width, section.page_height = Mm(width), Mm(height)
        if props.get("landscape"):
            if section.page_height > section.page_width:
                section.page_width, section.page_height = section.page_height, section.page_width
            section.orientation = WD_ORIENT.LANDSCAPE
        elif "landscape" in props:
            if section.page_width > section.page_height:
                section.page_width, section.page_height = section.page_height, section.page_width
            section.orientation = WD_ORIENT.PORTRAIT
        if margins is not None:
            if isinstance(margins, dict):
                section.top_margin = Mm(margins.get("top", section.top_margin / _EMU_PER_MM))
                section.bottom_margin = Mm(margins.get("bottom", section.bottom_margin / _EMU_PER_MM))
                section.left_margin = Mm(margins.get("left", section.left_margin / _EMU_PER_MM))
                section.right_margin = Mm(margins.get("right", section.right_margin / _EMU_PER_MM))
            else:
                for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
                    setattr(section, attr, Mm(margins))
        if "rtl" in props:
            sectPr = section._sectPr
            bidi = sectPr.find(_t("bidi"))
            if props["rtl"] and bidi is None:
                _ensure(sectPr, "w:bidi", SECTPR_ORDER)
            elif not props["rtl"] and bidi is not None:
                sectPr.remove(bidi)
    return {"page": len(sections)}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _as_ops(ops) -> list[dict]:
    if isinstance(ops, dict):
        ops = ops.get("ops", [ops])
    if not isinstance(ops, list) or not ops:
        raise EditError("a patch must be a JSON array with at least one operation, "
                        'e.g. [{"fill": {...}}, {"set": {...}}] (one operation '
                        "object, or an object with an 'ops' array, is also accepted)")
    for n, op in enumerate(ops, 1):
        if not isinstance(op, dict):
            raise EditError(f"a patch must be a JSON array of operation objects, "
                            f"but entry {n} is {type(op).__name__}")
    return ops


def apply_ops(src, out, ops, *, pdf_out=None, engine: str = "auto", browser=None) -> dict:
    """Apply *ops* to the .docx *src* and write the result to *out*.

    When *pdf_out* is given a PDF is produced from the edited document as well.
    """
    ops = _as_ops(ops)
    doc = _open_docx(src)
    unsupported: list[str] = []
    roots = _parts(doc)
    for label, tag in (("text boxes", "txbxContent"),
                       ("content controls", "sdt")):
        if any(root.find(".//" + _t(tag)) is not None for root in roots):
            unsupported.append(label)
    if unsupported:
        raise EditError(
            "this document contains " + " and ".join(unsupported) + "; "
            "'virasta docx edit' does not modify them safely. Remove or "
            "unlink them in Word (or save a plain copy without them) and "
            "try again; 'virasta docx outline' can still read the document.")
    items = scan(doc)
    results = []
    for n, op in enumerate(ops, 1):
        results.append(_apply_one(doc, items, op, n))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    result: dict = {"path": str(out), "ops": len(results), "results": results}
    if pdf_out:
        from .convert import convert_file
        info = convert_file(out, pdf_out, engine=engine, browser=browser)
        result["pdf"] = info["path"]
        result["pages"] = info.get("pages")
    return result


def _op_comment(doc, items, props) -> dict:
    """Add a Word comment to a paragraph, or remove one by id."""
    from .docx_review import add_comment, remove_comment

    if not isinstance(props, dict):
        raise EditError("comment needs an object, e.g. {\"block\": 2, "
                        "\"text\": \"Please check this\", \"author\": \"Editor\"}")
    if "remove" in props:
        unknown = set(props) - {"remove"}
        if unknown:
            raise EditError(f"comment remove: unknown key(s) {sorted(unknown)}")
        return remove_comment(doc, props["remove"])
    allowed = {"block", "text", "author", "initials", "find"}
    unknown = set(props) - allowed
    if unknown:
        raise EditError(f"unknown comment option(s) {sorted(unknown)}; valid: "
                        + ", ".join(sorted(allowed)))
    if "block" not in props:
        raise EditError("comment needs 'block' (the block number from "
                        "'virasta docx outline') and 'text'")
    if "text" not in props:
        raise EditError("comment needs a non-empty 'text'")
    item = _item(items, props["block"], "block")
    anchor = item["el"]
    if item["kind"] != "paragraph" or anchor.tag != _t("p"):
        raise EditError(f"block {props['block']} is a {item['kind']}; comments "
                        "can only be anchored to a text paragraph")
    result = add_comment(doc, anchor, text=props["text"],
                         author=props.get("author") or "",
                         initials=props.get("initials"),
                         find=props.get("find"))
    outcome = {"comment": props["block"], "id": result["id"],
               "author": result["author"], "text": result["text"]}
    if find_text := props.get("find"):
        outcome["anchor"] = find_text
    else:
        outcome["anchor"] = result.get("anchor", "")
    return outcome


def _apply_one(doc, items, op, n: int) -> dict:
    if not isinstance(op, dict):
        raise EditError(f"operation {n} must be an object")
    actions = [k for k in op if k in ACTIONS]
    if len(actions) != 1:
        raise EditError(f"operation {n} needs exactly one action key; got "
                        f"{sorted(op)}.  Actions: {', '.join(ACTIONS)}")
    unknown = set(op) - set(ACTIONS) - {"if_missing"}
    if unknown:
        raise EditError(f"operation {n}: unknown key(s) {sorted(unknown)}")
    action = actions[0]
    if_missing = op.get("if_missing", "error")
    if if_missing not in ("error", "ignore"):
        raise EditError('if_missing must be "error" or "ignore"')
    value = op[action]
    try:
        if action == "fill":
            return _op_fill(doc, value, if_missing)
        if action == "replace":
            return _op_replace(doc, value, if_missing)
        if action == "set":
            return _op_set(doc, items, value, n)
        if action in ("insert", "append"):
            return _op_insert(doc, items, value, action, n)
        if action == "delete":
            return _op_delete(doc, items, value)
        if action in ("header", "footer"):
            return _op_hf(doc, action, value, n)
        if action == "meta":
            return _op_meta(doc, value, n)
        if action == "comment":
            return _op_comment(doc, items, value)
        return _op_page(doc, value, n)
    except EditError as exc:
        raise EditError(f"operation {n} ({action}): {exc}") from None
