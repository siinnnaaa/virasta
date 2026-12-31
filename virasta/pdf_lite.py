"""Browser-free PDF engine built on PyMuPDF's Story (HTML/CSS subset).

The default PDF engine (:mod:`virasta.pdf_writer`) prints through headless
Chrome/Edge, which gives full CSS layout, exact pagination and a clean
``ToUnicode`` map.  That needs a browser, which a chat agent's Python sandbox
or a server may not have.  This module renders the same :class:`DocumentSpec`
with MuPDF's own HTML layout engine instead: no browser, no subprocess, just
PyMuPDF (already a dependency).

What it keeps: page size and margins, direction and alignment of every block,
Persian shaping and bidi, embedded fonts (bundled families — Vazirmatn, Sahel,
Samim — and installed ones), headings/titles, paragraphs with inline runs,
bullets and numbered lists, tables (header row, widths, borders), images with
captions, page breaks, spacers, rules, and headers/footers/page numbers drawn
in the page margins.

What is simpler than the Chrome engine:

* MuPDF's CSS support is a subset: layout is basic (no flexbox, no exact
  line-breaking parity with Chrome; a table row can split across pages).
* Code blocks keep their spaces by turning them into non-breaking spaces.
* MuPDF writes the shaped glyphs' codes into ``ToUnicode``; extracting Persian
  text from a lite PDF may fold some letters imperfectly (search in the lite
  PDF can miss a word).  The Chrome engine does not have this issue.

Ordinary documents (letters, reports, the Markdown samples) come out close;
complex designs should use Chrome/Edge when available.
"""

from __future__ import annotations

import html
from functools import lru_cache
from pathlib import Path

import pymupdf

from . import fonts as fontlib
from . import tagging
from .html_render import (
    HEADING_SIZES_PT,
    HEADING_SPACE_BEFORE_PT,
    _Direction,
    _ListNumbers,
    _list_marker_html,
    block_font_size_pt,
)
from .images import image_align, image_size_mm
from .text import (auto_column_widths_pct, has_ltr, is_mixed_script,
                   isolate_caption_label, isolate_rtl_ltr_tokens,
                   latin_script_size, script_segments)
from .model import (
    AlgorithmBlock,
    DividerBlock,
    DocumentSpec,
    EquationBlock,
    ImageBlock,
    IndexBlock,
    PageBreakBlock,
    SpacerBlock,
    TableBlock,
    TextBlock,
    TocBlock,
    load_spec,
    page_number_labels,
    parse_spec,
    table_merge_maps,
)
from .pdf_writer import (RenderError, _font_warnings, apply_outline,
                         fill_toc_pages, lite_marker_pages)
from .refs import callout_style, caption_text, localize_digits
from .text import segment_runs, to_persian_digits
from .version import __version__

MM_TO_PT = 72.0 / 25.4

_STYLE_WEIGHT = {
    "regular": (400, "normal"),
    "bold": (700, "normal"),
    "italic": (400, "italic"),
    "bolditalic": (700, "italic"),
}

_CODE_STACK = "'Consolas', 'Courier New', monospace"


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


# ---------------------------------------------------------------------------
# Fonts and images for the Archive
# ---------------------------------------------------------------------------


def _collect_families(spec: DocumentSpec) -> list[str]:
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
        if isinstance(block, TextBlock) and (
                block.kind == "code"
                or any(run.code for run in block.runs)):
            # Only keep Consolas when the machine has it; otherwise MuPDF
            # uses the next name of _CODE_STACK ('Courier New', monospace).
            if fontlib.is_installed("Consolas"):
                names.append("Consolas")
    for hf in (spec.header, spec.footer):
        if hf is None:
            continue
        for line in hf.resolved_lines():
            for run in line.runs:
                if run.font:
                    names.append(run.font)
    out: list[str] = []
    for name in names:
        if not name:
            continue
        fam = fontlib.canonical_family(name)
        if fam not in out:
            out.append(fam)
    return out


class _FontSet:
    """An Archive holding every used font (and image) plus its @font-face CSS."""

    def __init__(self) -> None:
        self.archive = pymupdf.Archive()
        self.rules: list[str] = []
        self._entries: dict[str, str] = {}
        self._counter = 0
        # Always available as the glyph fallback (em dash, etc.).
        self.add_family("Vazirmatn")

    def add_file(self, path: str) -> str:
        key = str(Path(path).resolve())
        entry = self._entries.get(key)
        if entry is None:
            self._counter += 1
            entry = f"font{self._counter}.ttf"
            self.archive.add(str(Path(path)), entry)
            self._entries[key] = entry
        return entry

    def add_family(self, name: str) -> None:
        fam = fontlib.canonical_family(name)
        files = fontlib.resolve_font_files(fam)
        if not files:
            return
        quoted = fam.replace("'", "")
        for style, (weight, fstyle) in _STYLE_WEIGHT.items():
            path = files.get(style)
            if not path:
                continue
            entry = self.add_file(path)
            self.rules.append(
                "@font-face{font-family:'%s';font-style:%s;font-weight:%d;"
                "src:url(%s);}" % (quoted, fstyle, weight, entry)
            )

    def add_image(self, data: bytes, name: str) -> None:
        self.archive.add((data, name))


def _css_family(family: str) -> str:
    fam = fontlib.canonical_family(family)
    quoted = "'" + fam.replace("'", "") + "'"
    if fam == "Vazirmatn":
        return f"{quoted}, sans-serif"
    return f"{quoted}, 'Vazirmatn', sans-serif"


@lru_cache(maxsize=None)
def _family_coverage(family: str) -> frozenset[int]:
    """Code points the regular/bold faces of *family* can draw."""
    fam = fontlib.canonical_family(family)
    files = fontlib.resolve_font_files(fam)
    covered: set[int] = set()
    try:
        from fontTools.ttLib import TTFont
    except Exception:  # pragma: no cover
        return frozenset()
    for style in ("regular", "bold"):
        path = files.get(style)
        if not path:
            continue
        try:
            font = TTFont(path, lazy=True)
            covered.update((font.getBestCmap() or {}).keys())
            font.close()
        except Exception:
            continue
    return frozenset(covered)


def _fallback_pieces(text: str, stack: str, covered: frozenset[int]) -> list[tuple[str, str]]:
    """Split *text* where the chosen family lacks a glyph Vazirmatn has.

    MuPDF does not fall back along the CSS font-family list (and its built-in
    fallback cannot draw every symbol: B Nazanin has no em dash), so such
    characters get a span of their own in the bundled Vazirmatn.
    """
    if not covered or not text:
        return [(text, stack)]
    fb_covered = _family_coverage("Vazirmatn")
    fb_stack = _css_family("Vazirmatn")
    pieces: list[tuple[str, str]] = []
    buf: list[str] = []
    in_fb = False
    for ch in text:
        code = ord(ch)
        needs = code not in covered and code in fb_covered and not ch.isspace()
        if buf and needs != in_fb:
            pieces.append(("".join(buf), fb_stack if in_fb else stack))
            buf = []
        in_fb = needs
        buf.append(ch)
    if buf:
        pieces.append(("".join(buf), fb_stack if in_fb else stack))
    return pieces


def _sniff_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"\xff\xd8"):
        return ".jpg"
    if data.startswith(b"GIF8"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.lstrip().startswith(b"<svg") or b"<svg" in data[:400]:
        return ".svg"
    return ".png"


# ---------------------------------------------------------------------------
# Inline runs
# ---------------------------------------------------------------------------


def _runs_html(block: TextBlock, ctx: _Direction, direction: str,
               preserve_newlines: bool = False,
               image_names: dict[str, str] | None = None) -> str:
    spec = ctx.spec
    out: list[str] = []
    default_cs = block.font or spec.defaults.font
    default_latin = spec.defaults.latin_font or default_cs
    full_text = block.text or "".join(r.text for r in block.runs)
    mixed = (ctx.rtl_doc and block.kind != "code"
             and is_mixed_script(full_text))
    base_size = block_font_size_pt(block, spec)
    for run in block.runs:
        if run.image:
            entry = (image_names or {}).get(run.image)
            if entry:
                dims = f"height:{run.height_mm:g}mm" if run.height_mm else ""
                out.append(f'<img src="{entry}" style="{dims};vertical-align:middle">')
            else:
                out.append(_esc(run.image))
            continue
        styles: list[str] = []
        if run.bold and not block.bold:
            styles.append("font-weight:bold")
        if run.italic and not block.italic:
            styles.append("font-style:italic")
        deco: list[str] = []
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
            styles.append(f"font-family:{_CODE_STACK}")
            styles.append("background-color:#f0f0f0")
        if run.superscript:
            styles.append("vertical-align:super;font-size:70%")
        if run.subscript:
            styles.append("vertical-align:sub;font-size:70%")
        cs_name = run.font or default_cs
        latin_name = run.font or default_latin
        run_text = (isolate_rtl_ltr_tokens(run.text)
                    if (ctx.rtl_doc and direction == "rtl" and not run.code
                        and not run.preserve_digits) else run.text)
        chunks = [(run_text, "normal")] if run.code else script_segments(run_text)
        for script_chunk, script_kind in chunks:
            if not script_chunk:
                continue
            for seg in segment_runs(script_chunk, base=direction):
                if not seg.text:
                    continue
                small_style = None
                if (mixed and not seg.rtl and has_ltr(seg.text) and not run.code
                        and script_kind == "normal"
                        and not run.superscript and not run.subscript):
                    nominal = run.size_pt or base_size
                    small_style = ("font-size:%gpt" % latin_script_size(
                        nominal, spec.defaults.latin_size_ratio))
                if run.code:
                    pieces = [(seg.text, _CODE_STACK)]
                else:
                    name = cs_name if seg.rtl else latin_name
                    pieces = _fallback_pieces(seg.text, _css_family(name),
                                              _family_coverage(name))
                for piece, stack in pieces:
                    seg_styles = list(styles)
                    if not run.code:
                        seg_styles.append("font-family:" + stack)
                    if script_kind == "superscript":
                        seg_styles.append("vertical-align:super;font-size:70%")
                    elif script_kind == "subscript":
                        seg_styles.append("vertical-align:sub;font-size:70%")
                    if small_style:
                        seg_styles.append(small_style)
                    text = _esc(piece)
                    if not preserve_newlines:
                        text = text.replace("\n", "<br>")
                    style_attr = f' style="{";".join(seg_styles)}"' if seg_styles else ""
                    if run.link:
                        href = html.escape(run.link, quote=True)
                        out.append(f'<a href="{href}"{style_attr}>{text}</a>')
                    elif style_attr:
                        out.append(f"<span{style_attr}>{text}</span>")
                    else:
                        out.append(text)
    return "".join(out)


def _plain_segments_html(text: str, direction: str, cs_name: str,
                         latin_name: str, rtl_doc: bool = False,
                         base_size_pt: float | None = None,
                         latin_ratio: float = 1.0) -> str:
    parts: list[str] = []
    mixed = (rtl_doc and base_size_pt is not None
             and is_mixed_script(text))
    if rtl_doc and direction == "rtl":
        text = isolate_rtl_ltr_tokens(text)
    for chunk, kind in script_segments(text):
        if not chunk:
            continue
        inner: list[str] = []
        for seg in segment_runs(chunk, base=direction):
            if not seg.text:
                continue
            name = cs_name if seg.rtl else latin_name
            small = (mixed and not seg.rtl and has_ltr(seg.text)
                     and base_size_pt is not None)
            small_style = ("font-size:%gpt" % latin_script_size(
                base_size_pt, latin_ratio)) if small else ""
            for piece, stack in _fallback_pieces(seg.text, _css_family(name),
                                                 _family_coverage(name)):
                body = _esc(piece).replace("\n", "<br>")
                style = f"font-family:{stack}" + (f";{small_style}" if small_style else "")
                inner.append(f'<span style="{style}">{body}</span>')
        markup = "".join(inner)
        if kind == "superscript":
            markup = ('<span style="font-size:70%;vertical-align:super">'
                      + markup + "</span>")
        elif kind == "subscript":
            markup = ('<span style="font-size:70%;vertical-align:sub">'
                      + markup + "</span>")
        parts.append(markup)
    return "".join(parts)


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


def _paragraph_styles(block: TextBlock, ctx: _Direction, section_font: str) -> list[str]:
    spec = ctx.spec
    styles: list[str] = []
    if block.is_heading:
        size = block.size_pt or HEADING_SIZES_PT.get(block.level or 1, 12.0)
        styles.append(f"font-size:{size:.1f}pt")
        styles.append("font-weight:bold")
        styles.append("line-height:1.2")
        styles.append("margin:%gpt 0 6pt 0" %
                      HEADING_SPACE_BEFORE_PT.get(block.level or 1, 10.0))
    elif block.kind == "title":
        styles.append(f"font-size:{(block.size_pt or 26):.1f}pt")
        styles.append("font-weight:bold")
        styles.append("line-height:1.2")
        styles.append("margin:0 0 12pt 0")
    else:
        size = block.size_pt or spec.defaults.size_pt
        styles.append(f"font-size:{size:.1f}pt")
        styles.append(
            f"line-height:{(block.line_spacing or spec.defaults.line_spacing):.3f}")
        before = 0 if block.space_before_pt is None else block.space_before_pt
        after = 4 if block.space_after_pt is None else block.space_after_pt
        styles.append(f"margin:{before:g}pt 0 {after:g}pt 0")
    styles.append(f"font-family:{_css_family(block.font or section_font)}")
    color = block.color or (None if block.is_heading else spec.defaults.color)
    if block.is_heading and color is None:
        color = spec.defaults.color
    if color:
        styles.append(f"color:#{color}")
    if block.bold and not block.is_heading:
        styles.append("font-weight:bold")
    if block.italic:
        styles.append("font-style:italic")
    if block.underline:
        styles.append("text-decoration:underline")
    if block.background:
        styles.append(f"background-color:#{block.background}")
        styles.append("padding:3pt 5pt")
    if block.border:
        styles.append("border:0.5pt solid #bfbfbf")
        styles.append("padding:3pt 5pt")
    if block.kind == "quote":
        text = block.text or "".join(r.text for r in block.runs)
        side = "right" if ctx.of(text, block.direction) == "rtl" else "left"
        styles.append(f"border-{side}:2.5pt solid #d0d0d0")
        styles.append(f"padding-{side}:8pt")
        styles.append("font-style:italic")
        styles.append("color:#444444")
    if block.kind == "callout":
        _, bg, border = callout_style(block.variant, rtl=ctx.rtl_doc)
        text = block.text or "".join(r.text for r in block.runs)
        side = "right" if ctx.of(text, block.direction) == "rtl" else "left"
        styles.append(f"background-color:#{block.background or bg}")
        styles.append(f"border-{side}:3pt solid #{border}")
        styles.append("padding:5pt")
        styles.append(f"color:#{block.color or spec.defaults.color}")
    return styles


def _code_html(block: TextBlock, ctx: _Direction, section_font: str) -> str:
    """<pre> replacement: MuPDF collapses runs of spaces in <pre>, so the
    lines are joined with <br> and their spaces become &nbsp;."""
    text = block.text or "".join(r.text for r in block.runs)
    direction = ctx.of(text, block.direction)
    align = ctx.align(block.align, direction, body=False)
    styles = [
        f"font-family:{_CODE_STACK}",
        "font-size:9.5pt",
        "line-height:1.35",
        "background-color:#f5f5f5",
        "padding:6pt",
        "margin:0 0 6pt 0",
        f"text-align:{align}",
    ]
    if block.color:
        styles.append(f"color:#{block.color}")
    if block.page_break_before:
        styles.append("page-break-before:always")
    lines: list[str] = []
    for line in text.split("\n"):
        lead = len(line) - len(line.lstrip(" "))
        body = _esc(line[lead:]).replace(" ", "&nbsp;")
        lines.append("&nbsp;" * lead + (body or "&nbsp;"))
    return (f'<div dir="{direction}" style="{";".join(styles)}">'
            + "<br>".join(lines) + "</div>")


def _text_block_html(block: TextBlock, ctx: _Direction, section_font: str,
                     image_names: dict[str, str] | None = None) -> str:
    text = block.text or "".join(r.text for r in block.runs)
    direction = ctx.of(text, block.direction)
    body_text = not (block.is_heading or block.kind in ("title", "code"))
    align = ctx.align(block.align, direction, body=body_text)
    styles = _paragraph_styles(block, ctx, section_font)
    styles.append(f"text-align:{align}")
    if block.page_break_before:
        styles.append("page-break-before:always")
    if block.kind == "code":
        return _code_html(block, ctx, section_font)

    def _indent(side: str, mm: float) -> None:
        if not mm:
            return
        physical = side
        if direction == "rtl":
            physical = "right" if side == "left" else "left"
        styles.append(f"margin-{physical}:{mm:g}mm")

    _indent("left", block.indent_left_mm)
    _indent("right", block.indent_right_mm)
    if block.indent_first_mm:
        styles.append(f"text-indent:{block.indent_first_mm:g}mm")
    style_attr = f' style="{";".join(styles)}"'
    body = _runs_html(block, ctx, direction, image_names=image_names)
    if block.is_heading or block.kind == "title":
        level = min(max(block.level or 1, 1), 6) if block.is_heading else 1
        id_attr = (f' id="{_esc(block.label)}"' if block.label else "")
        return f'<h{level}{id_attr} dir="{direction}"{style_attr}>{body}</h{level}>'
    if block.kind == "quote":
        return f'<blockquote dir="{direction}"{style_attr}>{body}</blockquote>'
    if block.kind == "callout":
        title_text = callout_style(block.variant, rtl=ctx.rtl_doc,
                                   title=block.title)[0]
        return (f'<div dir="{direction}"{style_attr}>'
                f'<b>{_esc(title_text)}</b><br>{body}</div>')
    return f'<p dir="{direction}"{style_attr}>{body}</p>'


def _list_item_html(block: TextBlock, ctx: _Direction, section_font: str,
                    number: int, image_names: dict[str, str] | None = None) -> str:
    direction = ctx.of(block.text or "".join(r.text for r in block.runs),
                       block.direction)
    align = ctx.align(block.align, direction, body=False)
    marker = _list_marker_html(block, direction, ctx.spec, number)
    styles = _paragraph_styles(block, ctx, section_font)
    styles = [s for s in styles if not s.startswith("margin:")]
    indent = 7 * block.list_level
    # No negative text-indent here: MuPDF clips the first line at the box edge
    # when it is combined with padding (verified with Story).  The marker sits
    # inline and wrapped lines return to the item's start edge.
    if direction == "rtl":
        styles.append(f"margin:0 {indent:g}pt 2pt 0")
    else:
        styles.append(f"margin:0 0 2pt {indent:g}pt")
    styles.append(f"text-align:{align}")
    body = _runs_html(block, ctx, direction, image_names=image_names)
    return (f'<div dir="{direction}" style="{";".join(styles)}">'
            f'{_esc(marker)} {body}</div>')


def _table_html(block: TableBlock, ctx: _Direction, section_font: str,
                spec: DocumentSpec | None = None) -> str:
    sample = " ".join(" ".join(row) for row in block.rows[:3])
    direction = ctx.of(sample, block.direction)
    rtl = direction == "rtl"
    widths = block.widths_pct or auto_column_widths_pct(block.rows)
    size = block.size_pt or ctx.spec.defaults.size_pt
    cs_family = _css_family(block.font or section_font)
    cs_name = block.font or section_font
    latin_name = block.font or ctx.spec.defaults.latin_font or section_font
    caption_above = getattr(ctx.spec, "table_caption", "below") == "above"
    caption_html = ""
    if block.caption:
        label, body = caption_text(ctx.spec, "table", block.number, block.caption)
        cap_size = max(7.0, ctx.spec.defaults.size_pt - 1.5)
        cap_dir = ctx.of(f"{label} {body}")
        if ctx.rtl_doc and cap_dir == "rtl":
            label = isolate_caption_label(label)
            body = isolate_rtl_ltr_tokens(body)
        id_attr = (f' id="{_esc(block.label)}"' if block.label else "")
        label_html = (f'<b><span style="font-family:{cs_family}">'
                      f'{_esc(label)}</span></b>') if label else ""
        sep = ": " if label and body else ""
        cap_margin = ("margin:8pt 0 2pt 0" if caption_above
                      else "margin:2pt 0 8pt 0")
        caption_html = (f'<div{id_attr} dir="{cap_dir}" style="text-align:center;'
                        f'font-size:{cap_size:.1f}pt;color:#444444;'
                        f'{cap_margin};font-family:{cs_family}">'
                        f'{label_html}{sep}{_esc(body)}</div>')

    # MuPDF lays tables out left-to-right only, so for an RTL table the cells
    # (and widths) are reversed here; each cell still carries dir="rtl".
    cols = list(widths)[::-1] if rtl else list(widths)
    table_margin = "6pt 0 10pt 0" if caption_above else "6pt 0 2pt 0"
    parts = []
    if caption_above:
        parts.append(caption_html)
    parts.append(
        f"<table style=\"width:100%;border-collapse:collapse;margin:{table_margin};"
        f"font-size:{size:.1f}pt;font-family:{cs_family};page-break-inside:avoid\">"
    )
    parts.append("<colgroup>")
    for w in cols:
        parts.append(f'<col style="width:{w:.2f}%">')
    parts.append("</colgroup>")
    border = "0.5pt solid #bfbfbf" if block.borders else "none"
    tops_merge, covered_merge = table_merge_maps(block)
    for r_idx, row in enumerate(block.rows):
        is_header = block.header and r_idx == 0
        tag = "th" if is_header else "td"
        parts.append("<tr>")
        visible = [c for c in range(len(row)) if (r_idx, c) not in covered_merge]
        if rtl:
            visible.reverse()
        for logical_c in visible:
            value = row[logical_c]
            rs, cs = tops_merge.get((r_idx, logical_c), (1, 1))
            span_attrs = ((f' colspan="{cs}"' if cs > 1 else "")
                          + (f' rowspan="{rs}"' if rs > 1 else ""))
            col_align = (block.col_aligns[logical_c]
                         if block.col_aligns and logical_c < len(block.col_aligns)
                         else None)
            if is_header:
                align = "center"
            elif col_align and col_align != "auto":
                align = ctx.align(col_align, direction, body=False)
            elif ctx.spec.defaults.align in ("left", "right", "center", "justify"):
                align = ctx.spec.defaults.align
            else:
                align = "center"
            cell_styles = [f"border:{border}",
                           f"padding:{block.cell_padding_pt:g}pt",
                           "vertical-align:middle",
                           f"text-align:{align}"]
            if is_header:
                cell_styles.append("background-color:#" + (block.header_bg or "f2f2f2"))
                if block.header_bold:
                    cell_styles.append("font-weight:bold")
            body = _plain_segments_html(value, direction, cs_name, latin_name,
                                        rtl_doc=ctx.rtl_doc, base_size_pt=size,
                                        latin_ratio=ctx.spec.defaults.latin_size_ratio)
            if not body:
                body = "&nbsp;"
            parts.append(
                f'<{tag}{span_attrs} dir="{direction}" '
                f'style="{";".join(cell_styles)}">{body}</{tag}>'
            )
        parts.append("</tr>")
    parts.append("</table>")
    if not caption_above:
        parts.append(caption_html)
    return "".join(parts)


def _image_html(block: ImageBlock, entry: str, ctx: _Direction) -> str:
    spec = ctx.spec
    width, height = image_size_mm(block, spec.page,
                                  reserve_mm=14.0 if block.caption else 4.0)
    align = image_align(block.align, ctx.rtl_doc)
    alt_text = block.alt or block.caption or ""
    img = (f'<img src="{entry}" alt="{_esc(alt_text)}" '
           f'style="width:{width:g}mm;height:{height:g}mm;display:inline-block">')
    id_attr = f' id="{_esc(block.label)}"' if block.label else ""
    parts = [f'<div{id_attr} style="text-align:{align};margin:6pt 0 2pt 0;'
             'break-inside:avoid;page-break-inside:avoid">', img]
    if block.caption:
        label, body = caption_text(spec, "figure", block.number, block.caption)
        cap_dir = ctx.of(f"{label} {body}")
        if ctx.rtl_doc and cap_dir == "rtl":
            label = isolate_caption_label(label)
            body = isolate_rtl_ltr_tokens(body)
        size = max(7.0, spec.defaults.size_pt - 1.5)
        cs_family = _css_family(spec.defaults.font)
        label_html = f"<b>{_esc(label)}</b>" if label else ""
        sep = ": " if label and body else ""
        parts.append(
            f'<div dir="{cap_dir}" style="text-align:center;'
            f'font-size:{size:.1f}pt;color:#444444;margin:3pt 0 0 0;'
            f'font-family:{cs_family}">{label_html}{sep}{_esc(body)}</div>')
    parts.append("</div>")
    return "".join(parts)


def _algorithm_html(block: AlgorithmBlock, ctx: _Direction) -> str:
    spec = ctx.spec
    lines = "\n".join(block.lines)
    direction = (block.direction if block.direction in ("rtl", "ltr")
                 else ("rtl" if spec.page.rtl and any(
                     "\u0600" <= ch <= "\u06ff" for ch in lines) else "ltr"))
    label, caption = caption_text(spec, "algorithm", block.number,
                                  block.caption)
    cap_dir = ctx.of(f"{label} {caption or ''}")
    if ctx.rtl_doc and cap_dir == "rtl":
        label = isolate_caption_label(label)
        caption = isolate_rtl_ltr_tokens(caption)
    size = max(7.0, spec.defaults.size_pt - 1.5)
    header = ""
    if label or caption:
        label_html = f"<b>{_esc(label)}</b>" if label else ""
        sep = ": " if label and caption else ""
        header = (f'<div dir="{cap_dir}" style="font-size:{size:.1f}pt;'
                  f'font-weight:bold;color:#0f172a;margin:0 0 3pt 0;'
                  f'text-align:{"right" if cap_dir == "rtl" else "left"}">'
                  f'{label_html}{sep}{_esc(caption)}</div>')
    id_attr = f' id="{_esc(block.label)}"' if block.label else ""
    has_rtl = any("\u0600" <= ch <= "\u06ff" for ch in lines)
    font_stack = _css_family(spec.defaults.font) if has_rtl else _CODE_STACK
    line_parts = []
    total = len(block.lines)
    # Each line is a sibling <p>, not divs nested inside a bordered wrapper:
    # MuPDF's Story drops all following content when a nested bordered box
    # ends exactly at the page bottom (seen with an equation text fallback
    # right above the algorithm in the Persian ml-paper template).
    header = header.replace("<div ", "<p ", 1).replace("</div>", "</p>", 1)
    if header:
        header = header.replace(
            "margin:0 0 3pt 0;", "margin:8pt 0 3pt 0;", 1)
        if id_attr:
            header = header.replace("<p ", f"<p{id_attr} ", 1)
            id_attr = ""
    for idx, line in enumerate(block.lines):
        lead = len(line) - len(line.lstrip(" "))
        body = _esc(line[lead:])
        top = "border-top:0.75pt solid #cbd5e1;" if idx == 0 else ""
        bottom = "border-bottom:0.75pt solid #cbd5e1;" if idx == total - 1 else ""
        margin = "margin:0;" if header or idx > 0 else "margin:8pt 0 0 0;"
        style = ("background-color:#f8fafc;"
                 "border-left:0.75pt solid #cbd5e1;"
                 "border-right:0.75pt solid #cbd5e1;"
                 + top + bottom + "padding:1pt 6pt;" + margin)
        line_id = id_attr if idx == 0 and id_attr else ""
        line_parts.append(
            f'<p{line_id} dir="{direction}" style="{style}'
            f'font-family:{font_stack};font-size:9.5pt;line-height:1.4;'
            f'text-align:{"right" if direction == "rtl" else "left"}">'
            f'{"&nbsp;" * lead}{body or "&nbsp;"}</p>')
    if line_parts:
        line_parts[-1] = line_parts[-1].replace("margin:0;", "margin:0 0 10pt 0;")
    return header + "".join(line_parts)


def _equation_html(block: EquationBlock, entry: str | None, ctx: _Direction) -> str:
    spec = ctx.spec
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    number = localize_digits(spec, f"({block.number})") if block.number is not None else ""
    widths = [12, 76, 12]
    cols = list(widths)[::-1] if rtl else list(widths)
    parts = ['<table style="width:100%;border-collapse:collapse;margin:6pt 0">',
             "<colgroup>"]
    for w in cols:
        parts.append(f'<col style="width:{w}%">')
    parts.append("</colgroup><tr>")
    spacer_td = '<td style="width:12%"></td>'
    img_td = ('<td style="text-align:center;vertical-align:middle">'
              + (f'<img src="{entry}" style="'
                 + (f"width:{block.width_mm:g}mm;" if block.width_mm else "")
                 + 'max-width:100%">' if entry else _esc(block.latex))
              + "</td>")
    num_td = (f'<td dir="ltr" style="text-align:center;vertical-align:middle;'
              f'font-size:{spec.defaults.size_pt:g}pt;'
              f'font-family:{_css_family(spec.defaults.font)}">'
              f'{_esc(number)}</td>') if block.number is not None else spacer_td
    # MuPDF lays a table out left-to-right only, so RTL reverses the cells.
    row_cells = [num_td, img_td, spacer_td] if rtl else [spacer_td, img_td, num_td]
    parts.append("".join(row_cells))
    parts.append("</tr></table>")
    return "".join(parts)


def _toc_html(block: TocBlock, ctx: _Direction, spec: DocumentSpec) -> str:
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    direction = "rtl" if rtl else "ltr"
    cs_family = _css_family(spec.defaults.font)
    title_size = max(spec.defaults.size_pt + 3, 15.0)
    title = (f'<div dir="{direction}" style="font-size:{title_size:.1f}pt;'
             f'font-weight:bold;margin:14pt 0 8pt 0;font-family:{cs_family}">'
             f'{_esc(block.title)}</div>')
    if not block.entries:
        return title
    size = max(spec.defaults.size_pt - 0.5, 8.0)
    widths = [90, 10]
    cols = list(widths)[::-1] if rtl else list(widths)
    parts = [title, f'<table style="width:100%;border-collapse:collapse;'
             f'font-size:{size:g}pt;font-family:{cs_family};margin:0 0 8pt 0">',
             "<colgroup>"]
    for w in cols:
        parts.append(f'<col style="width:{w}%">')
    parts.append("</colgroup>")
    for entry in block.entries:
        indent = 5.0 * max(entry.level - 1, 0) if block.kind == "toc" else 0.0
        link = (f'<a href="#{_esc(entry.anchor)}" style="color:inherit;'
                f'text-decoration:none">{_esc(entry.title)}</a>'
                if entry.anchor else _esc(entry.title))
        page = "" if entry.page is None else _esc(localize_digits(spec, str(entry.page)))
        title_td = (f'<td dir="{direction}" style="padding:1.5pt 0;'
                    f'text-align:{"right" if rtl else "left"}'
                    + (f';padding-{"right" if rtl else "left"}:{indent:g}mm' if indent else "")
                    + f'">{link}</td>')
        page_td = (f'<td dir="ltr" style="padding:1.5pt 0;'
                   f'text-align:{"left" if rtl else "right"}">{page}</td>')
        # MuPDF lays a table out left-to-right only: reverse for RTL so the
        # title stays on the right and the page number on the left.
        cells = [page_td, title_td] if rtl else [title_td, page_td]
        parts.append("<tr>" + "".join(cells) + "</tr>")
    parts.append("</table>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Header / footer / page numbers
# ---------------------------------------------------------------------------


def _index_html(block: IndexBlock, ctx: _Direction, spec: DocumentSpec) -> str:
    rtl = spec.page.rtl or spec.defaults.direction == "rtl"
    direction = "rtl" if rtl else "ltr"
    cs_family = _css_family(spec.defaults.font)
    title_size = max(spec.defaults.size_pt + 3, 15.0)
    title = (f'<div dir="{direction}" style="font-size:{title_size:.1f}pt;'
             f'font-weight:bold;margin:14pt 0 8pt 0;font-family:{cs_family}">'
             f'{_esc(block.title)}</div>')
    if not block.entries:
        return title
    size = max(spec.defaults.size_pt - 0.5, 8.0)
    sep = "، " if rtl else ", "
    widths = [78, 22]
    cols = list(widths)[::-1] if rtl else list(widths)
    parts = [title, f'<table style="width:100%;border-collapse:collapse;'
             f'font-size:{size:g}pt;font-family:{cs_family};margin:0 0 8pt 0">',
             "<colgroup>"]
    for w in cols:
        parts.append(f'<col style="width:{w}%">')
    parts.append("</colgroup>")
    for entry in block.entries:
        pages = sep.join(_esc(localize_digits(spec, str(page)))
                         for page in (entry.pages or []))
        term_td = (f'<td dir="{direction}" style="padding:1.5pt 0;'
                   f'text-align:{"right" if rtl else "left"}">'
                   f'{_esc(entry.term)}</td>')
        pages_td = (f'<td dir="ltr" style="padding:1.5pt 0;'
                    f'text-align:{"left" if rtl else "right"}">'
                    f'{pages}</td>')
        cells = [pages_td, term_td] if rtl else [term_td, pages_td]
        parts.append("<tr>" + "".join(cells) + "</tr>")
    parts.append("</table>")
    return "".join(parts)


def _hf_runs_html(runs, direction: str, spec: DocumentSpec) -> str:
    out: list[str] = []
    for run in runs:
        styles: list[str] = []
        if run.bold:
            styles.append("font-weight:bold")
        if run.italic:
            styles.append("font-style:italic")
        deco: list[str] = []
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
        cs_name = run.font or spec.defaults.font
        latin_name = run.font or spec.defaults.latin_font or spec.defaults.font
        for seg in segment_runs(run.text, base=direction):
            if not seg.text:
                continue
            name = cs_name if seg.rtl else latin_name
            for piece, stack in _fallback_pieces(seg.text, _css_family(name),
                                                 _family_coverage(name)):
                seg_styles = list(styles)
                seg_styles.append("font-family:" + stack)
                out.append(f'<span style="{";".join(seg_styles)}">{_esc(piece)}</span>')
    return "".join(out)


def _hf_box_html(spec: DocumentSpec, text: str, align: str, size_pt: float,
                 color: str, direction_hint: str = "auto", runs=None) -> str:
    if not text and not runs:
        return ""
    if not text and runs:
        text = "".join(r.text for r in runs)
    if not text:
        return ""
    ctx = _Direction(spec)
    direction = ctx.of(text, direction_hint)
    align_v = ctx.align(align, direction, body=False)
    if runs:
        body = _hf_runs_html(runs, direction, spec)
    else:
        body = _plain_segments_html(
            text, direction, spec.defaults.font,
            spec.defaults.latin_font or spec.defaults.font,
            rtl_doc=spec.page.rtl or spec.defaults.direction == "rtl",
            base_size_pt=size_pt,
            latin_ratio=spec.defaults.latin_size_ratio)
    return (f'<div dir="{direction}" style="text-align:{align_v};'
            f'font-family:{_css_family(spec.defaults.font)};font-size:{size_pt:g}pt;'
            f'color:#{color};line-height:1.2">{body}</div>')


def _hf_plan(spec: DocumentSpec):
    """Positions (in mm from the page top) of header/footer/page-number lines.

    Mirrors ``html_render.render_chrome_html`` so both engines put the
    running text in the same place.
    """
    hdr = spec.header
    ftr = spec.footer
    pn = spec.page_numbers
    h = spec.page.height_mm
    pt_to_mm = 0.3527777778

    header_lines = hdr.resolved_lines() if hdr else []
    footer_lines = ftr.resolved_lines() if ftr else []
    pn_header = bool(pn and pn.enabled and pn.position == "header")
    pn_footer = bool(pn and pn.enabled and pn.position == "footer")

    def text_band(pt: float) -> float:
        return pt * pt_to_mm * 1.4 + 0.8

    def line_size(line, parent) -> float:
        return line.size_pt or parent.size_pt

    header_tops: list[float] = []
    header_bottom = None
    if hdr and header_lines:
        cursor = hdr.distance_mm
        for line in header_lines:
            header_tops.append(cursor)
            cursor += text_band(line_size(line, hdr))
        header_bottom = cursor

    footer_tops: list[float] = []
    footer_top = None
    if ftr and footer_lines:
        bands = [text_band(line_size(line, ftr)) for line in footer_lines]
        footer_top = h - ftr.distance_mm - sum(bands)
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
            footer_bottom = footer_top + sum(
                text_band(line_size(line, ftr)) for line in footer_lines)
            if footer_bottom > pn_top - 1.0:
                shift = footer_bottom - (pn_top - 1.0)
                footer_tops = [t - shift for t in footer_tops]
                footer_top -= shift
    return (hdr, ftr, pn, header_lines, footer_lines, header_tops,
            footer_tops, pn_top, pn_header, pn_footer)


def _draw_header_footer(doc: pymupdf.Document, spec: DocumentSpec,
                        fonts: _FontSet, page_count: int,
                        section_pages: list[int] | None = None) -> None:
    (hdr, ftr, pn, header_lines, footer_lines, header_tops,
     footer_tops, pn_top, pn_header, pn_footer) = _hf_plan(spec)
    if not (hdr or ftr or (pn and pn.enabled)):
        return
    labels = (page_number_labels(spec, section_pages, page_count)
              if spec.page_sections and section_pages else None)
    w = spec.page.width_mm
    css = "\n".join(fonts.rules) + "\n* {margin:0;padding:0;}"

    def put(page, box_html: str, top_mm: float, size_pt: float) -> None:
        if not box_html or top_mm is None:
            return
        height_mm = size_pt * 0.3527777778 * 1.4 + 0.8
        x0 = 0.0
        x1 = w * MM_TO_PT
        y0 = top_mm * MM_TO_PT
        y1 = (top_mm + height_mm) * MM_TO_PT + 2.0
        try:
            page.insert_htmlbox(pymupdf.Rect(x0, y0, x1, y1), box_html,
                                css=css, archive=fonts.archive, scale_low=0.6)
        except Exception:
            # A header/footer must never stop the document from being built.
            pass

    for index in range(min(page_count, doc.page_count)):
        n = index + 1
        page = doc[index]
        if header_lines and (n > 1 or hdr.show_on_first_page):
            for line, top in zip(header_lines, header_tops):
                box = _hf_box_html(spec, line.text, line.align or hdr.align,
                                   line.size_pt or hdr.size_pt,
                                   line.color or hdr.color,
                                   direction_hint=line.direction, runs=line.runs)
                put(page, box, top, line.size_pt or hdr.size_pt)
        if footer_lines and (n > 1 or ftr.show_on_first_page):
            for line, top in zip(footer_lines, footer_tops):
                box = _hf_box_html(spec, line.text, line.align or ftr.align,
                                   line.size_pt or ftr.size_pt,
                                   line.color or ftr.color,
                                   direction_hint=line.direction, runs=line.runs)
                put(page, box, top, line.size_pt or ftr.size_pt)
        if pn and pn.enabled and (n > 1 or pn.show_on_first_page):
            page_token, total_token = (labels[n - 1] if labels
                                       else (str(n), str(page_count)))
            text = pn.format.replace("{page}", page_token).replace("{total}", total_token)
            if pn.digits == "fa":
                text = to_persian_digits(text)
            box = _hf_box_html(spec, text, pn.align, pn.size_pt, pn.color,
                               direction_hint=pn.direction)
            put(page, box, pn_top, pn.size_pt)


# ---------------------------------------------------------------------------
# HTML document
# ---------------------------------------------------------------------------


def render_lite_html(spec: DocumentSpec) -> tuple[str, _FontSet]:
    """Return the HTML passed to MuPDF's Story and the archive with its assets."""
    fonts = _FontSet()
    for family in _collect_families(spec):
        fonts.add_family(family)

    images: dict[int, str] = {}
    counter = 0
    for index, block in enumerate(spec.blocks):
        if isinstance(block, ImageBlock):
            if block.data is not None:
                data = block.data
            else:
                data = Path(block.path).read_bytes()
            counter += 1
            name = f"img{counter}{_sniff_ext(data)}"
            fonts.add_image(data, name)
            images[index] = name

    inline_images: dict[str, str] = {}
    for block in spec.blocks:
        if isinstance(block, TextBlock):
            for run in block.runs:
                if run.image and run.image not in inline_images:
                    data = Path(run.image).read_bytes()
                    counter += 1
                    name = f"img{counter}{_sniff_ext(data)}"
                    fonts.add_image(data, name)
                    inline_images[run.image] = name

    ctx = _Direction(spec)
    section_font = spec.defaults.font
    doc_dir = ctx.default
    body: list[str] = []
    numbers = _ListNumbers()
    section_at = {sec["start"]: idx for idx, sec in enumerate(spec.page_sections)}
    for index, block in enumerate(spec.blocks):
        sec_idx = section_at.get(index)
        if sec_idx is not None:
            if index > 0 and not isinstance(spec.blocks[index - 1], PageBreakBlock):
                body.append('<div style="page-break-before:always"></div>')
            body.append(
                f'<a id="__vsec-{sec_idx + 1}" href="#__vsec-{sec_idx + 1}" '
                'style="font-size:1pt;line-height:1pt;color:#ffffff;'
                'text-decoration:none">&#8203;</a>')
        idx_anchor = getattr(block, "index_anchor", None)
        if idx_anchor and not idx_anchor.startswith("__vsec-"):
            body.append(
                f'<a id="{_esc(idx_anchor)}" href="#{_esc(idx_anchor)}" '
                'style="font-size:1pt;line-height:1pt;color:#ffffff;'
                'text-decoration:none">&#8203;</a>')
        if isinstance(block, TextBlock) and block.list_kind:
            body.append(_list_item_html(block, ctx, section_font,
                                        numbers.number(block), inline_images))
            continue
        numbers.break_()
        if isinstance(block, TextBlock):
            body.append(_text_block_html(block, ctx, section_font, inline_images))
        elif isinstance(block, TableBlock):
            body.append(_table_html(block, ctx, section_font))
        elif isinstance(block, ImageBlock):
            body.append(_image_html(block, images[index], ctx))
        elif isinstance(block, EquationBlock):
            eq_name = inline_images.get(block.path or "")
            if eq_name is None and block.path:
                try:
                    data = Path(block.path).read_bytes()
                    counter += 1
                    eq_name = f"img{counter}{_sniff_ext(data)}"
                    fonts.add_image(data, eq_name)
                    inline_images[block.path] = eq_name
                except OSError:
                    eq_name = None
            body.append(_equation_html(block, eq_name, ctx))
        elif isinstance(block, AlgorithmBlock):
            body.append(_algorithm_html(block, ctx))
        elif isinstance(block, TocBlock):
            body.append(_toc_html(block, ctx, spec))
        elif isinstance(block, IndexBlock):
            body.append(_index_html(block, ctx, spec))
        elif isinstance(block, PageBreakBlock):
            body.append('<div style="page-break-before:always"></div>')
        elif isinstance(block, SpacerBlock):
            body.append(f'<div style="height:{block.height_pt:g}pt"></div>')
        elif isinstance(block, DividerBlock):
            body.append(
                f'<hr style="border:0;border-top:{block.width_pt:g}pt solid '
                f'#{block.color};margin:8pt 0">')

    defaults = spec.defaults
    # Do NOT put `direction` in the body CSS: MuPDF then forces that base
    # direction on every block and ignores the per-block dir attributes.
    css = "\n".join(fonts.rules) + f"""
html, body {{ margin:0; padding:0; }}
body {{ font-size:{defaults.size_pt:g}pt;
        line-height:{defaults.line_spacing:g}; color:#{defaults.color};
        font-family:{_css_family(defaults.font)}; }}
p, h1, h2, h3, h4, h5, h6, blockquote {{ margin-top:0; }}
a {{ color:#0563c1; }}
table {{ border-spacing:0; }}
"""
    document = (
        f"<!doctype html><html dir=\"{doc_dir}\"><head><meta charset='utf-8'><style>"
        + css + f"</style></head><body dir=\"{doc_dir}\">"
        + "\n".join(body) + "</body></html>"
    )
    return document, fonts


def _coerce_spec(spec) -> DocumentSpec:
    if isinstance(spec, DocumentSpec):
        return spec
    if isinstance(spec, (str, Path)):
        return load_spec(spec)
    return parse_spec(spec)


def build_pdf_lite(spec, out_path: str | Path, *,
                   keep_html: str | Path | None = None,
                   metadata: bool = True) -> dict:
    """Build a PDF from a document spec without a browser (see module doc)."""
    spec = _coerce_spec(spec)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    page = spec.page
    margins = page.margins
    page_rect = pymupdf.Rect(0, 0, page.width_mm * MM_TO_PT, page.height_mm * MM_TO_PT)
    content = pymupdf.Rect(
        margins.left * MM_TO_PT,
        margins.top * MM_TO_PT,
        page_rect.width - margins.right * MM_TO_PT,
        page_rect.height - margins.bottom * MM_TO_PT,
    )
    if content.is_empty:
        raise RenderError("the page margins leave no room for content")
    matrix = pymupdf.Matrix(1, 0, 0, 1, 0, 0)

    def rectfn(_rect_num: int, _filled):
        return page_rect, content, matrix

    document = ""
    fonts = None
    doc = None
    for _attempt in range(4):
        if doc is not None:
            doc.close()
        document, fonts = render_lite_html(spec)
        story = pymupdf.Story(html=document, archive=fonts.archive)
        doc = story.write_with_links(rectfn)
        if doc.page_count == 0:
            doc.close()
            raise RenderError("the rendered PDF has no pages")
        changed = fill_toc_pages(doc, spec, lite=True)
        if not changed:
            break
    # MuPDF Story can leave an empty trailing page when the last block fills
    # the page exactly; drop it before drawing headers/footers.
    while doc.page_count > 1:
        last = doc[doc.page_count - 1]
        if (last.get_text().strip() or last.get_images(full=True)
                or last.get_drawings()):
            break
        doc.delete_page(doc.page_count - 1)

    if keep_html:
        Path(keep_html).write_text(document, encoding="utf-8")

    page_count = doc.page_count
    section_pages = None
    if spec.page_sections:
        markers = lite_marker_pages(doc, spec)
        starts = [markers.get(f"__vsec-{i + 1}")
                  for i in range(len(spec.page_sections))]
        if all(start is not None for start in starts):
            section_pages = [int(start) for start in starts]
    _draw_header_footer(doc, spec, fonts, page_count, section_pages=section_pages)
    tagged = False
    tag_warning = None
    if spec.tagged:
        try:
            tagged = tagging.tag_pdf(doc, spec)
        except Exception as exc:
            tag_warning = f"PDF tagging failed: {exc}"

    if metadata:
        doc.set_metadata({
            "title": spec.meta.get("title", ""),
            "author": spec.meta.get("author", ""),
            "subject": spec.meta.get("subject", ""),
            "keywords": spec.meta.get("keywords", ""),
            "creator": spec.meta.get("creator") or f"virasta {__version__}",
            "producer": f"virasta {__version__} (lite engine, MuPDF Story)",
        })
    known = {entry.anchor: entry.page for block in spec.blocks
             if isinstance(block, TocBlock) for entry in block.entries
             if entry.page is not None}
    apply_outline(doc, spec, known)
    doc.save(str(out_path), garbage=3, deflate=True)
    doc.close()

    warnings = _font_warnings(spec) + list(spec.warnings)
    if spec.page.columns > 1:
        warnings.append(
            "the lite PDF engine lays out a single column; use Chrome/Edge "
            "(--engine native) for the two-column layout")
    if tag_warning:
        warnings.append(tag_warning)
    return {
        "path": str(out_path),
        "format": "pdf",
        "pages": page_count,
        "blocks": len(spec.blocks),
        "engine": "lite",
        "tagged": tagged,
        "warnings": warnings,
        "size_bytes": out_path.stat().st_size,
    }
