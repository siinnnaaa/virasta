"""Render a DocumentSpec to HTML/CSS.

The HTML is consumed by headless Chrome, which provides:
  * correct Unicode bidi and Arabic shaping (the same engine family as Word),
  * real embedded font subsets with a correct ToUnicode map,
  * precise CSS page geometry.

The generated markup uses explicit ``dir`` attributes per block instead of
relying on heuristics, so mixed Persian/English lines always take the intended
paragraph direction.
"""

from __future__ import annotations

import base64
import html
import mimetypes
from pathlib import Path

from . import fonts as fontlib
from .model import (
    AlgorithmBlock,
    DividerBlock,
    DocumentSpec,
    EquationBlock,
    ImageBlock,
    IndexBlock,
    PageBreakBlock,
    PageSpec,
    SpacerBlock,
    TableBlock,
    TextBlock,
    TocBlock,
    block_spans_columns,
    page_number_labels,
    table_merge_maps,
)
from .images import image_align, image_size_mm
from .refs import callout_style, caption_text, localize_digits
from .text import (
    auto_column_widths_pct,
    detect_direction,
    document_direction,
    format_list_number,
    has_ltr,
    is_mixed_script,
    isolate_caption_label,
    isolate_rtl_ltr_tokens,
    latin_script_size,
    script_segments,
    segment_runs,
    to_persian_digits,
)

HEADING_SIZES_PT = {1: 20.0, 2: 16.0, 3: 13.5, 4: 12.0, 5: 11.0, 6: 10.5}
HEADING_SPACE_BEFORE_PT = {1: 16, 2: 14, 3: 12, 4: 10, 5: 8, 6: 8}


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def _spec_families(spec: DocumentSpec) -> list[str]:
    """Bundled families this document actually references."""
    names: list[str] = [spec.defaults.font, spec.defaults.latin_font]
    for block in spec.blocks:
        if isinstance(block, TextBlock):
            if block.font:
                names.append(block.font)
            for run in block.runs:
                if run.font:
                    names.append(run.font)
        elif isinstance(block, TableBlock) and block.font:
            names.append(block.font)
    for hf in (spec.header, spec.footer):
        if hf is None:
            continue
        for line in hf.resolved_lines():
            for run in line.runs:
                if run.font:
                    names.append(run.font)
    return [n for n in names if n]


def _font_face_css(families: list[str] | None = None) -> str:
    """Declare bundled families so Chrome can use them without installation.

    With *families* only those faces (plus the Vazirmatn fallback used by
    :func:`_font_stack`) are embedded, keeping HTML/PDF files small now that
    the bundle carries several multi-megabyte book faces.
    """
    weights = {"regular": 400, "medium": 500, "semibold": 600, "bold": 700}
    if families is None:
        selected = list(fontlib.BUNDLED_FONTS)
    else:
        selected = []
        for name in families:
            fam = fontlib.canonical_family(name)
            if fam in fontlib.BUNDLED_FONTS and fam not in selected:
                selected.append(fam)
        if "Vazirmatn" not in selected:
            selected.append("Vazirmatn")
    rules = []
    for family in selected:
        files = fontlib.bundled_font_files(family)
        for style, path in files.items():
            weight = weights.get(style, 400)
            data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
            rules.append(
                "@font-face{font-family:'%s';font-style:normal;font-weight:%d;"
                "font-display:block;src:url(data:font/ttf;base64,%s) format('truetype');}"
                % (family, weight, data)
            )
    return "\n".join(rules)


class _Direction:
    def __init__(self, spec: DocumentSpec):
        self.spec = spec
        self.rtl_doc = document_direction(spec) == "rtl"
        d = spec.defaults.direction
        if d in ("rtl", "ltr"):
            self.default = d
        else:
            self.default = "rtl" if spec.page.rtl else "ltr"

    def of(self, text: str, explicit: str = "auto") -> str:
        if explicit in ("rtl", "ltr"):
            return explicit
        base = document_direction(self.spec)
        if base == "rtl":
            return "rtl"
        return detect_direction(text, default=base)

    def align(self, align: str, direction: str, *, body: bool = True) -> str:
        """Resolve logical alignment to a visual one.

        ``auto`` means justified on body text (both edges, last line on the
        start edge); structural blocks (headings, titles, code, list markers
        and table cells) pass ``body=False`` and resolve to the start edge.
        An explicit ``defaults.align`` still overrides both.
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


def _font_stack(family: str) -> str:
    fam = fontlib.canonical_family(family)
    base = "'Vazirmatn'"
    extras = ["'Segoe UI'", "Tahoma", "Arial", "sans-serif"]
    if fam.lower() in ("vazirmatn",):
        return ", ".join([base] + extras)
    quoted = "'" + fam.replace("'", "") + "'"
    return ", ".join([quoted, base] + extras)


def _style_for_block(block: TextBlock, ctx: _Direction, section_font: str) -> list[str]:
    styles: list[str] = []
    size = block.size_pt
    if block.is_heading:
        size = size or HEADING_SIZES_PT.get(block.level or 1, 12.0)
        styles.append(f"font-size:{size:.1f}pt")
        styles.append("font-weight:700")
        styles.append("line-height:1.2")
        styles.append(f"margin:{HEADING_SPACE_BEFORE_PT.get(block.level or 1, 10)}pt 0 6pt 0")
        styles.append("break-after:avoid")
    elif block.kind == "title":
        styles.append(f"font-size:{(size or 26):.1f}pt")
        styles.append("font-weight:700")
        styles.append("line-height:1.2")
        styles.append("margin:0 0 12pt 0")
        styles.append("break-after:avoid")
    else:
        styles.append(f"font-size:{(size or ctx.spec.defaults.size_pt):.1f}pt")
        styles.append(f"line-height:{(block.line_spacing or ctx.spec.defaults.line_spacing):.3f}")
        before = block.space_before_pt
        after = block.space_after_pt
        before = 0 if before is None else before
        after = 4 if after is None else after
        styles.append(f"margin:{before:g}pt 0 {after:g}pt 0")

    styles.append(f"font-family:{_font_stack(block.font or section_font)}")
    color = block.color or (None if block.is_heading else ctx.spec.defaults.color)
    if block.is_heading and color is None:
        color = ctx.spec.defaults.color
    if color:
        styles.append(f"color:#{color}")
    if block.bold and not block.is_heading:
        styles.append("font-weight:700")
    if block.italic:
        styles.append("font-style:italic")
    if block.underline:
        styles.append("text-decoration:underline")
    if block.background:
        styles.append(f"background:#{block.background}")
        styles.append("padding:3pt 5pt")
    if block.border:
        styles.append("border:0.5pt solid #bfbfbf")
        styles.append("padding:3pt 5pt")
    if block.kind == "quote":
        styles.append("border-inline-start:2.5pt solid #d0d0d0")
        styles.append("padding-inline-start:8pt")
        styles.append("font-style:italic")
        styles.append("color:#444444")
    if block.kind == "callout":
        _, bg, border = callout_style(block.variant, rtl=ctx.rtl_doc)
        styles.append(f"background-color:#{block.background or bg}")
        styles.append(f"border-inline-start:3pt solid #{border}")
        styles.append("padding:5pt 8pt")
        styles.append("break-inside:avoid")
        styles.append(f"color:#{block.color or ctx.spec.defaults.color}")
    if block.kind == "code":
        styles.append("font-family:'Cascadia Mono','Consolas',monospace")
        styles.append("background:#f5f5f5")
        styles.append("padding:6pt 8pt")
        styles.append("white-space:pre-wrap")
        styles.append("font-size:9.5pt")
        styles.append("line-height:1.35")
    if block.keep_with_next:
        styles.append("break-after:avoid")
    if block.page_break_before:
        styles.append("break-before:page")
    if block.indent_left_mm:
        styles.append(f"margin-inline-start:{block.indent_left_mm}mm")
    if block.indent_right_mm:
        styles.append(f"margin-inline-end:{block.indent_right_mm}mm")
    if block.indent_first_mm:
        styles.append(f"text-indent:{block.indent_first_mm}mm")
    return styles


def block_font_size_pt(block: TextBlock, spec: DocumentSpec) -> float:
    """Nominal size of *block* before any mixed-script Latin adjustment."""
    if block.size_pt:
        return block.size_pt
    if block.is_heading:
        return HEADING_SIZES_PT.get(block.level or 1, 12.0)
    if block.kind == "title":
        return 26.0
    if block.kind == "code":
        return 9.5
    return spec.defaults.size_pt


def _runs_html(block: TextBlock, ctx: _Direction, direction: str,
               preserve_newlines: bool = False) -> str:
    """Render inline runs, splitting each run at bidi boundaries.

    RTL segments use the complex-script (Persian) family, LTR segments use the
    Latin family, mirroring how Word selects fonts per character.

    ``preserve_newlines`` is for ``<pre>`` blocks: there a newline already
    breaks the line, so turning it into ``<br>`` as well would double every
    line break (Word, where the run text keeps its newlines, does not).
    """
    spec = ctx.spec
    out: list[str] = []
    default_cs = block.font or spec.defaults.font
    default_latin = spec.defaults.latin_font or default_cs
    full_text = block.text or "".join(r.text for r in block.runs)
    mixed = (ctx.rtl_doc and block.kind != "code"
             and is_mixed_script(full_text))
    base_size = block_font_size_pt(block, spec)
    for run in block.runs:
        styles: list[str] = []
        if run.bold and not block.bold:
            styles.append("font-weight:700")
        if run.italic and not block.italic:
            styles.append("font-style:italic")
        deco = []
        if run.strike:
            deco.append("line-through")
        if run.underline:
            deco.append("underline")
        if deco:
            styles.append("text-decoration:" + " ".join(deco))
        if run.color:
            styles.append(f"color:#{run.color}")
        if run.size_pt:
            styles.append(f"font-size:{run.size_pt:g}pt")
        if run.code:
            styles.append("font-family:'Cascadia Mono','Consolas',monospace")
            styles.append("background:#f0f0f0")
            styles.append("padding:0 2pt")
        if run.superscript:
            styles.append("vertical-align:super;font-size:70%")
        if run.subscript:
            styles.append("vertical-align:sub;font-size:70%")
        if run.image:
            data = Path(run.image).read_bytes()
            b64 = base64.b64encode(data).decode("ascii")
            dims = []
            if run.height_mm:
                dims.append(f"height:{run.height_mm:g}mm")
            if run.width_mm:
                dims.append("width:auto")
            img = (f'<img src="data:{_sniff_mime(data)};base64,{b64}" '
                   f'style="{";".join(dims)};vertical-align:middle">')
            if run.link:
                out.append(f'<a href="{html.escape(run.link, quote=True)}">{img}</a>')
            else:
                out.append(img)
            continue

        cs_stack = _font_stack(run.font or default_cs)
        latin_stack = _font_stack(run.font or default_latin)
        run_text = (isolate_rtl_ltr_tokens(run.text)
                    if (ctx.rtl_doc and direction == "rtl"
                        and not run.preserve_digits) else run.text)
        for script_chunk, script_kind in script_segments(run_text):
            if not script_chunk:
                continue
            for seg in segment_runs(script_chunk, base=direction):
                if not seg.text:
                    continue
                seg_styles = list(styles)
                if not run.code:
                    seg_styles.append(
                        "font-family:" + (cs_stack if seg.rtl else latin_stack))
                if script_kind == "superscript":
                    seg_styles.append("vertical-align:super;font-size:70%")
                elif script_kind == "subscript":
                    seg_styles.append("vertical-align:sub;font-size:70%")
                if (mixed and not seg.rtl and has_ltr(seg.text) and not run.code
                        and script_kind == "normal"
                        and not run.superscript and not run.subscript):
                    nominal = run.size_pt or base_size
                    latin_size = latin_script_size(nominal,
                                                   spec.defaults.latin_size_ratio)
                    seg_styles.append(f"font-size:{latin_size:g}pt")
                text = esc(seg.text)
                if not preserve_newlines:
                    text = text.replace(chr(10), "<br>")
                style_attr = f' style="{";".join(seg_styles)}"' if seg_styles else ""
                if run.link:
                    href = html.escape(run.link, quote=True)
                    out.append(f'<a href="{href}"{style_attr}>{text}</a>')
                elif style_attr:
                    out.append(f"<span{style_attr}>{text}</span>")
                else:
                    out.append(text)
    return "".join(out)


def _plain_segments_html(text: str, direction: str, cs_family: str,
                         latin_family: str, extra: str = "",
                         rtl_doc: bool = False,
                         base_size_pt: float | None = None,
                         latin_ratio: float = 1.0) -> str:
    parts: list[str] = []
    raw_text = text
    mixed = (rtl_doc and base_size_pt is not None
             and is_mixed_script(raw_text))
    if rtl_doc and direction == "rtl":
        text = isolate_rtl_ltr_tokens(text)
    for chunk, kind in script_segments(text):
        if not chunk:
            continue
        inner: list[str] = []
        for seg in segment_runs(chunk, base=direction):
            if not seg.text:
                continue
            fam = cs_family if seg.rtl else latin_family
            styles = f"font-family:{fam}"
            if extra:
                styles += ";" + extra
            if (mixed and not seg.rtl and has_ltr(seg.text)
                    and base_size_pt is not None):
                small = latin_script_size(base_size_pt, latin_ratio)
                styles += f";font-size:{small:g}pt"
            body = esc(seg.text).replace(chr(10), "<br>")
            inner.append(f'<span style="{styles}">{body}</span>')
        markup = "".join(inner)
        if kind == "superscript":
            markup = ('<span style="font-size:70%;vertical-align:super">'
                      + markup + "</span>")
        elif kind == "subscript":
            markup = ('<span style="font-size:70%;vertical-align:sub">'
                      + markup + "</span>")
        parts.append(markup)
    return "".join(parts)


def _text_block_html(block: TextBlock, ctx: _Direction, section_font: str) -> str:
    text = block.text or "".join(r.text for r in block.runs)
    direction = ctx.of(text, block.direction)
    body_text = not (block.is_heading or block.kind in ("title", "code"))
    align = ctx.align(block.align, direction, body=body_text)
    styles = _style_for_block(block, ctx, section_font)
    styles.append(f"text-align:{'justify' if align == 'justify' else align}")
    if align == "justify":
        styles.append("text-align-last:start")
    style_attr = f' style="{";".join(styles)}"'
    body = _runs_html(block, ctx, direction,
                      preserve_newlines=block.kind == "code")

    if block.is_heading:
        level = min(max(block.level or 1, 1), 6)
        id_attr = (f' id="{html.escape(block.label, quote=True)}"'
                   if block.label else "")
        return f'<h{level}{id_attr} dir="{direction}"{style_attr}>{body}</h{level}>'
    if block.kind == "title":
        id_attr = (f' id="{html.escape(block.label, quote=True)}"'
                   if block.label else "")
        return f'<h1{id_attr} dir="{direction}"{style_attr}>{body}</h1>'
    if block.kind == "code":
        return f'<pre dir="{direction}"{style_attr}>{body}</pre>'
    if block.kind == "quote":
        return f'<blockquote dir="{direction}"{style_attr}>{body}</blockquote>'
    if block.kind == "callout":
        title_text = callout_style(block.variant, rtl=ctx.rtl_doc,
                                   title=block.title)[0]
        return (f'<div dir="{direction}"{style_attr}>'
                f'<b>{esc(title_text)}</b><br>{body}</div>')
    return f'<p dir="{direction}"{style_attr}>{body}</p>'


class _ListNumbers:
    """Sequential list numbering in document order.

    Mirrors the DOCX writer: a new list starts at an item flagged
    ``list_first`` (the first item of a ``bullets``/``numbers`` block) or
    after a non-list block, so items read back from a DOCX — one paragraph
    each — keep counting instead of all showing "1.".
    """

    def __init__(self):
        self.counters: dict[int, int] = {}
        self.in_list = False
        self.group: tuple[str, str] | None = None

    def number(self, block: TextBlock) -> int:
        if (block.list_first or not self.in_list
                or self.group != (block.list_kind, block.list_format)):
            self.counters = {}
            self.group = (block.list_kind, block.list_format)
        self.in_list = True
        if block.list_kind == "bullet":
            return 0
        level = block.list_level
        self.counters[level] = self.counters.get(level, block.list_start - 1) + 1
        for deeper in [k for k in self.counters if k > level]:
            del self.counters[deeper]
        return self.counters[level]

    def break_(self) -> None:
        self.in_list = False


def _list_marker_html(block: TextBlock, direction: str, spec: DocumentSpec,
                      number: int) -> str:
    if block.list_kind == "bullet":
        marks = ["•", "◦", "▪", "–"]
        return marks[min(block.list_level, len(marks) - 1)]
    # Same digit policy as the DOCX writer: an explicit normalize.digits
    # wins, otherwise Persian digits in RTL lists.
    digits_mode = spec.normalization.digits
    if digits_mode == "en":
        use_fa = False
    elif digits_mode == "fa":
        use_fa = True
    else:
        use_fa = direction == "rtl"
    raw = format_list_number(number, block.list_format)
    return (to_persian_digits(raw) if use_fa else raw) + "."


def _list_item_html(block: TextBlock, ctx: _Direction, section_font: str,
                    number: int) -> str:
    direction = ctx.of(block.text or "".join(r.text for r in block.runs), block.direction)
    align = ctx.align(block.align, direction, body=False)
    marker = _list_marker_html(block, direction, ctx.spec, number)
    styles = _style_for_block(block, ctx, section_font)
    styles = [s for s in styles if not s.startswith("margin:")]
    styles.append("margin:0 0 2pt 0")
    styles.append("padding-inline-start:1.3em")
    styles.append("text-indent:-1.3em")
    styles.append("margin-inline-start:%gpt" % (7 * block.list_level))
    styles.append("text-align:" + align)
    style_attr = f' style="{";".join(styles)}"'
    body = _runs_html(block, ctx, direction)
    marker_html = f'<span style="display:inline-block;width:1.3em;text-indent:0">{esc(marker)}</span>'
    return f'<div dir="{direction}"{style_attr}>{marker_html}{body}</div>'


def _table_html(block: TableBlock, ctx: _Direction, section_font: str) -> str:
    sample = " ".join(" ".join(row) for row in block.rows[:3])
    direction = ctx.of(sample, block.direction)
    widths = block.widths_pct or auto_column_widths_pct(block.rows)
    size = block.size_pt or ctx.spec.defaults.size_pt
    caption_above = getattr(ctx.spec, "table_caption", "below") == "above"
    caption_html = ""
    if block.caption:
        label, body = caption_text(ctx.spec, "table", block.number, block.caption)
        cap_size = max(7.0, ctx.spec.defaults.size_pt - 1.5)
        cap_dir = ctx.of(f"{label} {body}")
        if ctx.rtl_doc and cap_dir == "rtl":
            label = isolate_caption_label(label)
            body = isolate_rtl_ltr_tokens(body)
        id_attr = (f' id="{html.escape(block.label, quote=True)}"'
                   if block.label else "")
        label_html = f"<b>{esc(label)}</b>" if label else ""
        sep = ": " if label and body else ""
        cap_margin = ("margin:8pt 0 2pt 0;break-after:avoid" if caption_above
                      else "margin:2pt 0 8pt 0;break-before:avoid")
        caption_html = (f'<div{id_attr} dir="{cap_dir}" style="text-align:center;'
                        f'font-size:{cap_size:.1f}pt;color:#444;{cap_margin}">'
                        f'{label_html}{sep}{esc(body)}</div>')

    parts = []
    if caption_above:
        parts.append(caption_html)
    table_margin = "6pt 0 10pt 0" if caption_above else "6pt 0 2pt 0"
    parts.append('<table dir="%s" style="width:100%%;border-collapse:collapse;'
                 'margin:%s;table-layout:fixed;font-size:%.1fpt;'
                 'font-family:%s">' % (direction, table_margin, size,
                                       _font_stack(block.font or section_font)))
    parts.append("<colgroup>")
    for w in widths:
        parts.append(f'<col style="width:{w:.2f}%">')
    parts.append("</colgroup>")

    border = "0.5pt solid #bfbfbf" if block.borders else "none"
    tops_merge, covered_merge = table_merge_maps(block)
    for r_idx, row in enumerate(block.rows):
        is_header = block.header and r_idx == 0
        tag = "th" if is_header else "td"
        parts.append('<tr style="break-inside:avoid">')
        for c_idx, value in enumerate(row):
            if (r_idx, c_idx) in covered_merge:
                continue
            rs, cs = tops_merge.get((r_idx, c_idx), (1, 1))
            span_attrs = ((f' colspan="{cs}"' if cs > 1 else "")
                          + (f' rowspan="{rs}"' if rs > 1 else ""))
            col_align = (block.col_aligns[c_idx]
                         if block.col_aligns and c_idx < len(block.col_aligns)
                         else None)
            if is_header:
                align = "center"
            elif col_align and col_align != "auto":
                align = ctx.align(col_align, direction, body=False)
            elif ctx.spec.defaults.align in ("left", "right", "center", "justify"):
                align = ctx.spec.defaults.align
            else:
                align = "center"
            cell_styles = [f"border:{border}", "padding:%gpt" % block.cell_padding_pt,
                           "vertical-align:middle", f"text-align:{align}"]
            if is_header:
                cell_styles.append("background:#" + (block.header_bg or "f2f2f2"))
                if block.header_bold:
                    cell_styles.append("font-weight:700")
            cell_body = _plain_segments_html(
                value, direction,
                _font_stack(block.font or section_font),
                _font_stack(ctx.spec.defaults.latin_font or section_font),
                rtl_doc=ctx.rtl_doc, base_size_pt=size,
                latin_ratio=ctx.spec.defaults.latin_size_ratio)
            parts.append(
                f'<{tag}{span_attrs} dir="{direction}" '
                f'style="{";".join(cell_styles)}">{cell_body}</{tag}>'
            )
        parts.append("</tr>")
    parts.append("</table>")
    if not caption_above:
        parts.append(caption_html)
    return "".join(parts).replace("%%", "%")


def _inline_breaks(text: str) -> str:
    return esc(text).replace("\n", "<br>")


def _image_html(block: ImageBlock, spec: DocumentSpec | None = None) -> str:
    if block.data is not None:
        mime = _sniff_mime(block.data)
        b64 = base64.b64encode(block.data).decode("ascii")
        src = f"data:{mime};base64,{b64}"
    else:
        mime = mimetypes.guess_type(block.path)[0] or "image/png"
        b64 = base64.b64encode(Path(block.path).read_bytes()).decode("ascii")
        src = f"data:{mime};base64,{b64}"
    page = spec.page if spec is not None else PageSpec()
    rtl_doc = spec is not None and document_direction(spec) == "rtl"
    width, height = image_size_mm(block, page,
                                  reserve_mm=14.0 if block.caption else 4.0)
    style = (f"width:{width:g}mm;height:{height:g}mm;"
             "max-width:100%;display:block")
    align = image_align(block.align, rtl_doc)
    margin = {"center": "6pt auto", "right": "6pt 0 6pt auto",
              "left": "6pt auto 6pt 0"}.get(align, "6pt auto")
    id_attr = (f' id="{html.escape(block.label, quote=True)}"'
               if block.label else "")
    alt_text = block.alt or block.caption or ""
    alt_attr = f' alt="{html.escape(alt_text, quote=True)}"'
    caption_html = ""
    if block.caption:
        if spec is not None:
            label, body = caption_text(spec, "figure", block.number, block.caption)
            if rtl_doc:
                label = isolate_caption_label(label)
                body = isolate_rtl_ltr_tokens(body)
            size = max(7.0, spec.defaults.size_pt - 1.5)
            label_html = f"<b>{esc(label)}</b>" if label else ""
            sep = ": " if label and body else ""
            caption_html = (
                f'<figcaption style="text-align:center;font-size:{size:.1f}pt;'
                f'color:#444;margin-top:3pt">{label_html}{sep}{esc(body)}'
                f'</figcaption>')
        else:
            caption_html = (f'<figcaption style="text-align:center;font-size:9pt;'
                            f'color:#666;margin-top:2pt">{esc(block.caption)}'
                            f'</figcaption>')
    return (f'<figure{id_attr} style="margin:6pt 0 10pt 0;text-align:center;'
            f'break-inside:avoid;page-break-inside:avoid">'
            f'<img src="{src}"{alt_attr} style="{style};margin:{margin}">'
            f'{caption_html}</figure>')


def _algorithm_html(block: AlgorithmBlock, ctx: _Direction,
                    spec: DocumentSpec) -> str:
    lines_text = "\n".join(block.lines)
    direction = (block.direction if block.direction in ("rtl", "ltr")
                 else detect_direction(lines_text, default="ltr"))
    label, caption = caption_text(spec, "algorithm", block.number,
                                  block.caption)
    cap_dir = ctx.of(f"{label} {caption or ''}")
    if ctx.rtl_doc and cap_dir == "rtl":
        label = isolate_caption_label(label)
        caption = isolate_rtl_ltr_tokens(caption)
    size = max(7.0, spec.defaults.size_pt - 1.5)
    header = ""
    if label or caption:
        label_html = f"<b>{esc(label)}</b>" if label else ""
        sep = ": " if label and caption else ""
        header = (f'<div dir="{cap_dir}" style="font-size:{size:.1f}pt;'
                  f'font-weight:700;color:#0f172a;margin:0 0 3pt 0;'
                  f'text-align:{"right" if cap_dir == "rtl" else "left"}">'
                  f'{label_html}{sep}{esc(caption)}</div>')
    id_attr = (f' id="{html.escape(block.label, quote=True)}"'
               if block.label else "")
    body = esc(lines_text).replace("\n", "<br>")
    return (f'<div{id_attr} class="algorithm" style="margin:8pt 0 10pt 0;'
            f'break-inside:avoid;page-break-inside:avoid">{header}'
            f'<div dir="{direction}" style="border:0.75pt solid #cbd5e1;'
            f'background:#f8fafc;border-radius:4pt;padding:6pt 8pt;'
            f'font-family:\'Cascadia Mono\',\'Consolas\',monospace;'
            f'font-size:9.5pt;line-height:1.4;white-space:pre-wrap;'
            f'text-align:{"right" if direction == "rtl" else "left"}">'
            f'{body}</div></div>')


def _equation_html(block: EquationBlock, spec: DocumentSpec) -> str:
    if not block.path:
        return (f'<p dir="ltr" style="text-align:center;font-family:monospace">'
                f'{esc(block.latex)}</p>')
    b64 = base64.b64encode(Path(block.path).read_bytes()).decode("ascii")
    dims = []
    if block.width_mm:
        dims.append(f"width:{block.width_mm:g}mm")
        dims.append("height:auto")
    elif block.height_mm:
        dims.append(f"height:{block.height_mm:g}mm")
    number = ""
    if block.number is not None:
        number = localize_digits(spec, f"({block.number})")
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    number_cell = (f'<td style="width:12%;text-align:center;vertical-align:middle;'
                   f'font-size:{spec.defaults.size_pt:g}pt;direction:ltr">'
                   f'{esc(number)}</td>')
    img_cell = (f'<td style="width:76%;text-align:center;vertical-align:middle">'
                f'<img src="data:image/png;base64,{b64}" '
                f'style="{";".join(dims)};max-width:100%;vertical-align:middle"></td>')
    empty_cell = '<td style="width:12%"></td>'
    # Logical order: spacer, equation, number.  An RTL table draws the last
    # cell on the left, so the number sits on the end side in both languages.
    cells = empty_cell + img_cell + number_cell
    return (f'<table dir="{"rtl" if rtl else "ltr"}" '
            f'style="width:100%;border-collapse:collapse;margin:6pt 0;'
            f'break-inside:avoid"><tr>{cells}</tr></table>')


def _toc_html(block: TocBlock, ctx: _Direction, spec: DocumentSpec) -> str:
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    direction = "rtl" if rtl else "ltr"
    title_size = max(spec.defaults.size_pt + 3, 15.0)
    title = (f'<div dir="{direction}" style="font-size:{title_size:.1f}pt;'
             f'font-weight:700;margin:14pt 0 8pt 0;break-after:avoid">'
             f'{esc(block.title)}</div>')
    if not block.entries:
        return title
    rows = []
    for entry in block.entries:
        indent = 5.0 * max(entry.level - 1, 0) if block.kind == "toc" else 0.0
        pad = f"padding-inline-start:{indent:g}mm" if indent else ""
        link = (f'<a href="#{html.escape(entry.anchor, quote=True)}" '
                f'style="color:inherit;text-decoration:none">{esc(entry.title)}</a>'
                if entry.anchor else esc(entry.title))
        page = "" if entry.page is None else localize_digits(spec, str(entry.page))
        rows.append(
            f'<tr style="break-inside:avoid">'
            f'<td style="{pad};padding:1.5pt 0;text-align:{"right" if rtl else "left"}">{link}</td>'
            f'<td style="width:10%;padding:1.5pt 0;text-align:{"left" if rtl else "right"};'
            f'direction:ltr">{page}</td></tr>')
    return (title + f'<table dir="{direction}" style="width:100%;border-collapse:collapse;'
            f'font-size:{max(spec.defaults.size_pt - 0.5, 8.0):g}pt;margin:0 0 8pt 0">'
            + "".join(rows) + "</table>")


def _index_html(block: IndexBlock, ctx: _Direction, spec: DocumentSpec) -> str:
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    direction = "rtl" if rtl else "ltr"
    title_size = max(spec.defaults.size_pt + 3, 15.0)
    title = (f'<div dir="{direction}" style="font-size:{title_size:.1f}pt;'
             f'font-weight:700;margin:14pt 0 8pt 0;break-after:avoid">'
             f'{esc(block.title)}</div>')
    if not block.entries:
        return title
    sep = "، " if rtl else ", "
    rows = []
    for entry in block.entries:
        pages = sep.join(localize_digits(spec, str(page))
                         for page in (entry.pages or []))
        rows.append(
            f'<tr style="break-inside:avoid">'
            f'<td style="padding:1.5pt 0;text-align:{("right" if rtl else "left")}">'
            f'{esc(entry.term)}</td>'
            f'<td style="width:22%;padding:1.5pt 0;'
            f'text-align:{("left" if rtl else "right")};direction:ltr">{esc(pages)}</td>'
            "</tr>")
    return (title + f'<table dir="{direction}" style="width:100%;'
            f'border-collapse:collapse;'
            f'font-size:{max(spec.defaults.size_pt - 0.5, 8.0):g}pt;'
            f'margin:0 0 8pt 0">' + "".join(rows) + "</table>")


def _sniff_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data.startswith(b"GIF8"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.lstrip().startswith(b"<svg"):
        return "image/svg+xml"
    return "application/octet-stream"


def _cover_css(spec: DocumentSpec) -> str:
    page = spec.page
    m = page.margins
    columns_css = ""
    if page.columns > 1:
        columns_css = (
            f".cols {{ column-count:{page.columns}; "
            f"column-gap:{page.column_gap_mm:g}mm; }}\n"
            ".cols table, .cols figure, .cols blockquote, .cols pre "
            "{ break-inside:avoid; }\n")
    return f"""
@page {{ size: {page.width_mm:g}mm {page.height_mm:g}mm; margin: {m.top:g}mm {m.right:g}mm {m.bottom:g}mm {m.left:g}mm; }}
html, body {{ margin:0; padding:0; }}
body {{ font-size:{spec.defaults.size_pt:g}pt; line-height:{spec.defaults.line_spacing:g};
        color:#{spec.defaults.color};
        font-family:{_font_stack(spec.defaults.font)};
        -webkit-print-color-adjust:exact; print-color-adjust:exact; }}
p, h1, h2, h3, h4, h5, h6, blockquote, pre {{ margin-block-start:0; }}
a {{ color:#0563c1; }}
table {{ border-spacing:0; }}
img {{ max-width:100%; }}
hr {{ border:0; border-top:0.75pt solid #cccccc; margin:8pt 0; }}
.pb {{ break-after:page; height:0; }}
.secmark {{ display:inline-block; width:1px; height:1px; overflow:hidden;
            color:transparent; font-size:1px; line-height:1px;
            text-decoration:none; }}
{columns_css}"""


def render_html(spec: DocumentSpec) -> str:
    """Return a complete standalone HTML document for *spec*."""
    ctx = _Direction(spec)
    section_font = spec.defaults.font
    doc_dir = ctx.default

    body: list[str] = []
    blocks = spec.blocks
    numbers = _ListNumbers()
    columns_mode = spec.page.columns > 1
    cover_end = -1
    if columns_mode and spec.cover:
        for idx, b in enumerate(blocks):
            if isinstance(b, PageBreakBlock):
                cover_end = idx
                break
    in_cols = False

    def emit(fragment: str, span: bool) -> None:
        nonlocal in_cols
        if not columns_mode:
            body.append(fragment)
            return
        if span:
            if in_cols:
                body.append("</div>")
                in_cols = False
            body.append(fragment)
        else:
            if not in_cols:
                body.append('<div class="cols">')
                in_cols = True
            body.append(fragment)

    section_at = {sec["start"]: idx for idx, sec in enumerate(spec.page_sections)}
    i = 0
    while i < len(blocks):
        block = blocks[i]
        span = i <= cover_end or block_spans_columns(block, spec)
        sec_idx = section_at.get(i)
        if sec_idx is not None:
            if i > 0 and not isinstance(blocks[i - 1], PageBreakBlock):
                emit('<div class="pb"></div>', True)
            emit(f'<a id="__vsec-{sec_idx + 1}" '
                 f'href="#__vsec-{sec_idx + 1}" class="secmark">&#8203;</a>',
                 True)
        idx_anchor = getattr(block, "index_anchor", None)
        if idx_anchor and not idx_anchor.startswith("__vsec-"):
            emit(f'<a id="{html.escape(idx_anchor, quote=True)}" '
                 f'href="#{html.escape(idx_anchor, quote=True)}" '
                 'class="secmark">&#8203;</a>', span)
        if isinstance(block, TextBlock) and block.list_kind:
            emit(_list_item_html(block, ctx, section_font,
                                 numbers.number(block)), span)
            i += 1
            continue
        numbers.break_()
        if isinstance(block, TextBlock):
            fragment = _text_block_html(block, ctx, section_font)
        elif isinstance(block, TableBlock):
            fragment = _table_html(block, ctx, section_font)
        elif isinstance(block, ImageBlock):
            fragment = _image_html(block, spec)
        elif isinstance(block, EquationBlock):
            fragment = _equation_html(block, spec)
        elif isinstance(block, AlgorithmBlock):
            fragment = _algorithm_html(block, ctx, spec)
        elif isinstance(block, TocBlock):
            fragment = _toc_html(block, ctx, spec)
        elif isinstance(block, IndexBlock):
            fragment = _index_html(block, ctx, spec)
        elif isinstance(block, PageBreakBlock):
            fragment = '<div class="pb"></div>'
        elif isinstance(block, SpacerBlock):
            fragment = f'<div style="height:{block.height_pt:g}pt"></div>'
        elif isinstance(block, DividerBlock):
            fragment = f'<hr style="border-top:{block.width_pt:g}pt solid #{block.color}">'
        else:
            fragment = ""
        emit(fragment, span)
        i += 1
    if in_cols:
        body.append("</div>")

    title = esc(spec.meta.get("title", ""))
    lang = spec.meta.get("language") or ("fa-IR" if spec.page.rtl else "en-US")
    return (
        f"<!doctype html><html lang=\"{html.escape(lang, quote=True)}\"><head>"
        "<meta charset='utf-8'>"
        f"<title>{title}</title><style>{_font_face_css(_spec_families(spec))}\n{_cover_css(spec)}</style>"
        f"</head><body dir='{doc_dir}'>"
        + "\n".join(body)
        + "</body></html>"
    )


# ---------------------------------------------------------------------------
# Header / footer / page number overlay sheets
# ---------------------------------------------------------------------------


def render_chrome_html(spec: DocumentSpec, page_count: int,
                       section_pages: list[int] | None = None) -> str | None:
    """Build a one-page-per-document-page sheet with header/footer content.

    Chrome cannot print CSS margin boxes, so the header/footer are rendered as
    normal absolutely positioned elements on their own pages and then
    composited into the page margins with PyMuPDF.  *section_pages* are the
    1-based physical pages where each ``spec.page_sections`` entry starts.
    """
    hdr = spec.header
    ftr = spec.footer
    pn = spec.page_numbers
    if not (hdr or ftr or (pn and pn.enabled)):
        return None
    labels = (page_number_labels(spec, section_pages, page_count)
              if spec.page_sections and section_pages else None)

    w = spec.page.width_mm
    h = spec.page.height_mm
    pt_to_mm = 0.3527777778

    header_lines = hdr.resolved_lines() if hdr else []
    footer_lines = ftr.resolved_lines() if ftr else []
    pn_header = bool(pn and pn.enabled and pn.position == "header")
    pn_footer = bool(pn and pn.enabled and pn.position == "footer")

    # Top edge (in mm) of each strip element.  Header text and page numbers
    # can share a band; without this stacking they would print on top of each
    # other in the composited margins.  The rendered line box is taller than
    # the nominal point size (line-height + font metrics), hence 1.4× + a
    # small safety margin.
    def text_band(pt: float) -> float:
        return pt * pt_to_mm * 1.4 + 0.8

    def line_size(line, parent) -> float:
        return line.size_pt or parent.size_pt

    header_tops: list[float] = []
    header_top = None
    header_bottom = None
    if hdr and header_lines:
        header_top = hdr.distance_mm
        cursor = header_top
        for line in header_lines:
            header_tops.append(cursor)
            cursor += text_band(line_size(line, hdr))
        header_bottom = cursor

    footer_tops: list[float] = []
    footer_top = None
    if ftr and footer_lines:
        bands = [text_band(line_size(line, ftr)) for line in footer_lines]
        total = sum(bands)
        footer_top = h - ftr.distance_mm - total
        cursor = footer_top
        for band in bands:
            footer_tops.append(cursor)
            cursor += band

    pn_top = None
    if pn and pn.enabled:
        pn_top = (pn.distance_mm if pn_header
                  else h - pn.distance_mm - pn.size_pt * pt_to_mm)
    if pn_top is not None:
        if pn_header and header_bottom is not None:
            pn_top = max(pn_top, header_bottom + 1.0)
        elif pn_footer and footer_top is not None:
            # Same flow as the DOCX writer: the page number is the last
            # footer paragraph, so it keeps its place and the footer text
            # moves up to make room.
            footer_bottom = footer_top + sum(text_band(line_size(line, ftr))
                                             for line in footer_lines)
            if footer_bottom > pn_top - 1.0:
                shift = footer_bottom - (pn_top - 1.0)
                footer_tops = [t - shift for t in footer_tops]
                footer_top -= shift

    pages: list[str] = []
    for n in range(1, page_count + 1):
        content = []
        if header_lines and (n > 1 or hdr.show_on_first_page):
            for line, top in zip(header_lines, header_tops):
                content.append(_hf_inner(
                    spec, line.text, line.align or hdr.align,
                    line_size(line, hdr), line.color or hdr.color, top, w,
                    direction_hint=line.direction, runs=line.runs))
        if footer_lines and (n > 1 or ftr.show_on_first_page):
            for line, top in zip(footer_lines, footer_tops):
                content.append(_hf_inner(
                    spec, line.text, line.align or ftr.align,
                    line_size(line, ftr), line.color or ftr.color, top, w,
                    direction_hint=line.direction, runs=line.runs))
        if pn and pn.enabled and (n > 1 or pn.show_on_first_page):
            page_token, total_token = (labels[n - 1] if labels
                                       else (str(n), str(page_count)))
            text = pn.format.replace("{page}", page_token).replace("{total}", total_token)
            if pn.digits == "fa":
                text = to_persian_digits(text)
            content.append(_hf_inner(spec, text, pn.align, pn.size_pt, pn.color,
                                     pn_top, w, direction_hint=pn.direction))
        if n < page_count:
            content.append('<div style="break-after:page"></div>')
        pages.append(f'<div style="position:relative;width:{w:g}mm;height:{h:g}mm">'
                     + "".join(content) + "</div>")

    css = f"""
@page {{ size: {w:g}mm {h:g}mm; margin: 0; }}
html, body {{ margin:0; padding:0; }}
body {{ font-family:{_font_stack(spec.defaults.font)}; }}
div.sheet {{ break-after:page; }}
"""
    lang = spec.meta.get("language") or ("fa-IR" if spec.page.rtl else "en-US")
    return (f"<!doctype html><html lang=\"{html.escape(lang, quote=True)}\"><head>"
            "<meta charset='utf-8'><style>"
            + _font_face_css(_spec_families(spec)) + css + "</style></head><body>"
            + "\n".join(pages) + "</body></html>")


def _hf_runs_html(runs, direction: str, spec: DocumentSpec) -> str:
    out: list[str] = []
    for run in runs:
        styles: list[str] = []
        if run.bold:
            styles.append("font-weight:700")
        if run.italic:
            styles.append("font-style:italic")
        deco = []
        if run.strike:
            deco.append("line-through")
        if run.underline:
            deco.append("underline")
        if deco:
            styles.append("text-decoration:" + " ".join(deco))
        if run.color:
            styles.append(f"color:#{run.color}")
        if run.size_pt:
            styles.append(f"font-size:{run.size_pt:g}pt")
        cs_stack = _font_stack(run.font or spec.defaults.font)
        latin_stack = _font_stack(run.font or spec.defaults.latin_font
                                  or spec.defaults.font)
        run_text = (isolate_rtl_ltr_tokens(run.text)
                    if (spec.page.rtl or spec.defaults.direction == "rtl")
                    and direction == "rtl" else run.text)
        for seg in segment_runs(run_text, base=direction):
            if not seg.text:
                continue
            seg_styles = list(styles)
            seg_styles.append("font-family:" + (cs_stack if seg.rtl else latin_stack))
            out.append(f'<span style="{";".join(seg_styles)}">{esc(seg.text)}</span>')
    return "".join(out)


def _hf_inner(spec: DocumentSpec, text: str, align: str, size_pt: float,
              color: str, top_mm: float | None, width_mm: float,
              direction_hint: str = "auto", runs=None) -> str:
    if not text and not runs:
        return ""
    if not text and runs:
        text = "".join(r.text for r in runs)
    if not text or top_mm is None:
        return ""
    ctx = _Direction(spec)
    direction = ctx.of(text, direction_hint)
    align_v = ctx.align(align, direction, body=False)
    if runs:
        body = _hf_runs_html(runs, direction, spec)
    else:
        body = _plain_segments_html(
            text, direction,
            _font_stack(spec.defaults.font),
            _font_stack(spec.defaults.latin_font or spec.defaults.font),
            rtl_doc=spec.page.rtl or spec.defaults.direction == "rtl",
            base_size_pt=size_pt,
            latin_ratio=spec.defaults.latin_size_ratio)
    return (f'<div dir="{direction}" style="position:absolute;top:{top_mm:g}mm;left:0;'
            f'width:{width_mm:g}mm;text-align:{align_v};font-size:{size_pt:g}pt;'
            f'color:#{color};line-height:1.2;white-space:nowrap;overflow:hidden;'
            f'font-family:{_font_stack(spec.defaults.font)}">'
            + body
            + "</div>")


# ---------------------------------------------------------------------------
# Watermark sheets
# ---------------------------------------------------------------------------

WATERMARK_POSITIONS = ("center", "diagonal", "tile")


def render_watermark_html(width_mm: float, height_mm: float, *, text: str | None = None,
                          image: bytes | None = None, position: str = "diagonal",
                          angle: float = -45.0, size_pt: float = 48.0,
                          color: str = "808080", width: float | None = None,
                          height: float | None = None, font: str | None = None) -> str:
    """Build a transparent page-sized sheet carrying a text or image watermark.

    The browser lays the watermark out exactly like the body of a document
    (correct Persian shaping and bidi), and :func:`virasta.pdf_tools.watermark`
    composites the sheet with a constant alpha so the result is vector text.
    """
    if position not in WATERMARK_POSITIONS:
        raise ValueError(f"position must be one of {WATERMARK_POSITIONS}")
    if not text and not image:
        raise ValueError("watermark needs text or image")
    if text:
        body = (f'<span style="font-size:{size_pt:g}pt;color:#{color};'
                f'white-space:nowrap;font-family:{_font_stack(font or "Vazirmatn")}">'
                f'{esc(text)}</span>')
    else:
        dims = []
        if width:
            dims.append(f"width:{width:g}mm")
        if height:
            dims.append(f"height:{height:g}mm")
        if not dims:
            dims.append(f"width:{width_mm * 0.5:g}mm")
        src = f"data:{_sniff_mime(image)};base64," + \
            base64.b64encode(image).decode("ascii")
        body = f'<img src="{src}" style="{";".join(dims)};object-fit:contain">'

    rotate = f"transform:rotate({angle:g}deg)"
    if position == "tile":
        cell = "margin:6mm" if text else "margin:4mm"
        content = "".join(f'<div style="{cell};{rotate}">{body}</div>'
                          for _ in range(80))
        layout = ("position:absolute;inset:0;display:flex;flex-wrap:wrap;"
                  "align-content:space-around;justify-content:space-around;"
                  "overflow:hidden")
    else:
        content = f'<div style="{rotate}">{body}</div>'
        layout = ("position:absolute;inset:0;display:flex;align-items:center;"
                  "justify-content:center;overflow:hidden")
    return ("<!doctype html><html><head><meta charset='utf-8'><style>"
            + _font_face_css([font or "Vazirmatn"])
            + f"@page{{size:{width_mm:g}mm {height_mm:g}mm;margin:0;}}"
              "html,body{margin:0;padding:0;background:transparent}"
              "</style></head><body>"
            f'<div dir="auto" style="{layout}">{content}</div>'
            "</body></html>")
