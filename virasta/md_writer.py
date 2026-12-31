"""Document spec (or a Word file read into a spec) -> Markdown.

Markdown is the cheapest and most editable source format for an AI agent, so
this is the inverse of :mod:`virasta.md`: it writes front matter, headings,
inline formatting, lists, tables, captions, images (extracting embedded DOCX
images next to the Markdown file), equations, callouts and the fenced
``chart`` / ``algorithm`` / ``invoice`` blocks.  Constructs Markdown cannot
express (per-run colour or font, merged table cells, rich headers, ...) are
listed in ``warnings`` instead of being dropped silently.
"""

from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

from .model import CALLOUT_VARIANTS, PAGE_SIZES_MM

# ---------------------------------------------------------------------------
# Front matter
# ---------------------------------------------------------------------------


def _json_inline(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ": "))


def _fm_value(key: str, value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return f"{value:g}" if isinstance(value, float) else str(value)
    if isinstance(value, str):
        low = value.strip().lower()
        needs_quote = (
            "\n" in value or "\r" in value
            or value[:1] in "[{\"'"
            or value.strip() != value
            or low in ("true", "false", "yes", "no", "on", "off", "null",
                       "none", "~", "")
            or re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value.strip()) is not None
        )
        if needs_quote:
            return json.dumps(value, ensure_ascii=False)
        return value
    return _json_inline(value)


def _front_matter(spec: dict, warnings: list[str]) -> list[str]:
    lines: list[str] = []
    page = spec.get("page") or {}
    defaults = spec.get("defaults") or {}
    meta = spec.get("meta") or {}

    def add(key: str, value: Any) -> None:
        if value is None:
            return
        lines.append(f"{key}: {_fm_value(key, value)}")

    spec_extra: dict[str, Any] = {}

    def extra(key: str, value: Any) -> None:
        if isinstance(value, dict) and isinstance(spec_extra.get(key), dict):
            spec_extra[key] = {**spec_extra[key], **value}
        else:
            spec_extra[key] = value

    # page geometry
    if "rtl" in page:
        add("rtl", bool(page["rtl"]))
    width, height = page.get("width_mm"), page.get("height_mm")
    if width and height:
        landscape = width > height
        pw, ph = (height, width) if landscape else (width, height)
        size = None
        for name, dims in PAGE_SIZES_MM.items():
            if abs(dims[0] - pw) < 0.6 and abs(dims[1] - ph) < 0.6:
                size = name.upper() if len(name) <= 2 else name.title()
                break
        if size:
            add("size", size)
            if landscape:
                add("landscape", True)
        else:
            # Non-standard dimensions are written as-is (width x height).
            add("size", f"{width:g}x{height:g}")
    elif page.get("size"):
        size = page["size"]
        if isinstance(size, (list, tuple)) and len(size) == 2:
            add("size", f"{float(size[0]):g}x{float(size[1]):g}")
        elif isinstance(size, str):
            add("size", size.upper() if len(size) <= 2 else size.title())
        if page.get("orientation") == "landscape":
            add("landscape", True)
    margins = page.get("margins_mm")
    if isinstance(margins, dict):
        vals = [margins.get(k) for k in ("top", "right", "bottom", "left")]
        if all(v is not None for v in vals):
            add("margin", ",".join(f"{float(v):g}" for v in vals))
    elif margins is not None:
        add("margin", margins)
    for key in ("columns", "column_gap_mm"):
        if page.get(key) is not None and not (
                key == "columns" and page.get(key) == 1):
            add(key, page[key])

    # defaults
    for src, dst in (("font", "font"), ("latin_font", "latin_font"),
                     ("size_pt", "font_size"), ("color", "color"),
                     ("line_spacing", "line_spacing"), ("align", "align"),
                     ("latin_size_ratio", "latin_size_ratio")):
        if src in defaults:
            value = defaults[src]
            if src == "latin_size_ratio" and value == 0.9:
                continue
            if src == "align" and value == "auto":
                continue
            add(dst, value)
    if defaults.get("list_numbering") not in (None, "literal"):
        add("lists", defaults["list_numbering"])

    # metadata
    for key in ("title", "subject", "author", "description", "creator"):
        if meta.get(key):
            add(key, meta[key])
    keywords = meta.get("keywords")
    if isinstance(keywords, list):
        add("keywords", "، ".join(str(k) for k in keywords if str(k).strip()))
    elif keywords:
        add("keywords", keywords)
    if meta.get("language"):
        add("lang", meta["language"])
    if meta.get("abstract"):
        add("abstract", meta["abstract"])
    for key in ("authors", "affiliations", "date", "institution"):
        if meta.get(key):
            add(key, meta[key])

    statements = spec.get("statements") or {}
    for key, value in statements.items():
        if value:
            add(key, value)
    for key in ("glossary", "abbreviations"):
        if spec.get(key):
            add(key, spec[key])
    for key in ("style", "cover", "table_caption", "chapter_numbering",
                "toc", "toc_levels", "heading_numbers", "heading_number_depth",
                "bookmarks", "list_of_figures", "list_of_tables",
                "front_matter_roman", "index", "equations", "tagged",
                "citation_style", "csl", "sections", "word_toc"):
        value = spec.get(key)
        if value in (None, False, [], {}):
            continue
        if key == "table_caption" and value == "below":
            continue
        if key == "tagged" and value is True:
            continue
        if key == "equations" and value == "omml":
            continue
        add(key, value)

    labels = spec.get("labels") or {}
    for key, value in labels.items():
        if key in ("figure", "table", "equation"):
            add(f"{key}_label", value)
        elif key == "references":
            add("references_title", value)
        elif key == "toc":
            add("toc_title", value)
        elif key in ("list_of_figures", "list_of_tables"):
            add(key, value)
        else:
            extra("labels", {key: value})

    # header / footer / page numbers
    page_numbers = spec.get("page_numbers")
    if isinstance(page_numbers, dict) and page_numbers.get("enabled", True):
        fmt = page_numbers.get("format") or "{page} / {total}"
        position = page_numbers.get("position", "footer")
        extra_pn = {k: v for k, v in page_numbers.items()
                    if k not in ("enabled", "format", "position")}
        if extra_pn:
            extra("page_numbers", {**page_numbers, "enabled": True,
                                   "format": fmt, "position": position})
        elif position == "header":
            add("header", fmt)
        else:
            add("page_numbers", fmt)
    for name in ("header", "footer"):
        hf = spec.get(name)
        if not isinstance(hf, dict):
            continue
        text = hf.get("text") or ""
        rich = {k: v for k, v in hf.items() if k != "text"}
        is_pn_header = (
            name == "header" and isinstance(page_numbers, dict)
            and page_numbers.get("enabled", True)
            and page_numbers.get("position", "footer") == "header"
            and text == (page_numbers.get("format") or "{page} / {total}"))
        if is_pn_header:
            if rich:
                extra(name, hf)
            continue
        if rich or "\n" in text:
            extra(name, hf)
        elif text:
            add(name, text)

    if spec_extra:
        lines.append(f"spec: {_json_inline(spec_extra)}")
    if spec.get("references"):
        warnings.append("the inline references dictionary is not representable "
                        "in front matter; add a refs.bib file and use [@key]")
    return lines


# ---------------------------------------------------------------------------
# Inline text
# ---------------------------------------------------------------------------

_INLINE_SPECIAL = set("\\`*_[]<>~$@{}!")


def _escape_inline(text: str, *, table: bool = False) -> str:
    out: list[str] = []
    for ch in text:
        if ch in _INLINE_SPECIAL:
            out.append("\\" + ch)
        elif ch == "|" and table:
            out.append("\\|")
        elif ch == "\n":
            out.append("<br>")
        else:
            out.append(ch)
    return "".join(out)


_ALLOWED_TABLE_TAG_RE = re.compile(r"(</?(?:sup|sub|br)\s*/?>)")


def _escape_table_cell(text: str) -> str:
    """Escape a table cell but keep <sup>/<sub>/<br> markup the parser knows."""
    parts = _ALLOWED_TABLE_TAG_RE.split(text)
    out = []
    for i, part in enumerate(parts):
        if i % 2:
            out.append(part)
        else:
            out.append(_escape_inline(part, table=True))
    return "".join(out)


def _wrap(text: str, open_mark: str, close_mark: str) -> str:
    """Wrap *text* in emphasis markers, keeping outer whitespace outside."""
    m = re.match(r"^(\s*)(.*?)(\s*)$", text, re.DOTALL)
    if not m or not m.group(2):
        return text
    return m.group(1) + open_mark + m.group(2) + close_mark + m.group(3)


def _code_span(text: str) -> str:
    ticks = "`"
    while ticks in text:
        ticks += "`"
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def _inline_runs(runs: list[dict], warnings: list[str], *,
                 table: bool = False) -> str:
    parts: list[str] = []
    dropped: set[str] = set()
    for run in runs:
        text = run.get("text", "")
        if run.get("footnote"):
            foot = run["footnote"]
            parts.append(f"[^{_escape_inline(str(foot))}]")
            if text:
                pass
            continue
        if run.get("link"):
            inner = _escape_inline(text, table=table)
            url = str(run["link"]).replace(")", "%29").replace(" ", "%20")
            return_text = f"[{inner}]({url})"
            parts.append(return_text)
            continue
        if run.get("code"):
            parts.append(_code_span(text) if not table else
                         _escape_inline(text, table=True))
            continue
        piece = _escape_inline(text, table=table)
        if run.get("bold"):
            piece = _wrap(piece, "**", "**")
        if run.get("italic"):
            piece = _wrap(piece, "*", "*")
        if run.get("strike"):
            piece = _wrap(piece, "~~", "~~")
        if run.get("underline"):
            piece = _wrap(piece, "<u>", "</u>")
        if run.get("superscript"):
            piece = f"<sup>{_escape_inline(text, table=table)}</sup>"
        if run.get("subscript"):
            piece = f"<sub>{_escape_inline(text, table=table)}</sub>"
        for flag in ("color", "size_pt", "font"):
            if run.get(flag) is not None:
                dropped.add(flag)
        parts.append(piece)
    if dropped:
        label = {"color": "colour", "size_pt": "font size", "font": "font"}
        warnings.append("per-run " + "/".join(label[f] for f in sorted(dropped))
                        + " was not kept in Markdown (use front matter or the "
                        "JSON spec for it)")
    return "".join(parts)


def _block_inline(block: dict, warnings: list[str]) -> str:
    runs = block.get("runs")
    if runs:
        text = _inline_runs(runs, warnings)
    else:
        text = _escape_inline(block.get("text", ""))
    return text


_BLOCK_START_RE = re.compile(
    r"^(?:#{1,6}(?:\s|$)|[-*+]\s|\d+[.)]\s|>|```|~~~|\$\$|!\[|\[\^[^\]]+\]:|---+\s*$)")


def _guard_start(text: str) -> str:
    """Escape a leading Markdown block marker so a paragraph stays a paragraph."""
    if not text:
        return text
    if _BLOCK_START_RE.match(text) or text.lstrip().startswith("<!--"):
        stripped = text.lstrip()
        offset = len(text) - len(stripped)
        return text[:offset] + "\\" + stripped
    return text


def _paragraph_lines(text: str) -> str:
    lines = text.split("\n")
    if len(lines) == 1:
        return _guard_start(lines[0])
    guarded = [_guard_start(lines[0])] + lines[1:]
    return "  \n".join(guarded)


# ---------------------------------------------------------------------------
# Block writers
# ---------------------------------------------------------------------------


def _rest_table_cell(cell: str) -> str:
    return str(cell).replace("\r\n", "\n").replace("\r", "\n")


def _table_markdown(block: dict, warnings: list[str]) -> str:
    rows = block.get("rows") or []
    if not rows:
        return ""
    if block.get("merges"):
        warnings.append("merged table cells were flattened in Markdown "
                        "(the grid values are kept, the spans are not)")
    if block.get("header") is False:
        warnings.append("a table without a header row got a Markdown header "
                        "row (Markdown tables always have one)")
    if block.get("borders") is False or block.get("header_bg") not in (
            None, "F2F2F2") or block.get("cell_padding_pt") not in (None, 4.0):
        warnings.append("table borders/shading/padding are not kept in Markdown")
    width = max(len(r) for r in rows)
    grid = [[_rest_table_cell(c) for c in (list(r) + [""] * (width - len(r)))]
            for r in rows]
    widths = block.get("widths_pct")
    if widths and len(widths) == width and sum(widths) > 0:
        total = sum(widths)
        dashes = [max(3, round(float(w) * 24 / total)) for w in widths]
    else:
        dashes = [3] * width
    col_aligns = block.get("col_aligns")
    if col_aligns is None and block.get("align") not in (None, "auto"):
        col_aligns = [block["align"]] * width
    delims = []
    for i, n in enumerate(dashes):
        base = "-" * n
        align = (col_aligns[i] if col_aligns and i < len(col_aligns) else None)
        if align == "center":
            cell = ":" + base + ":"
        elif align == "left":
            cell = ":" + base
        elif align == "right":
            cell = base + ":"
        else:
            cell = base
        delims.append(cell)

    def row_line(cells: list[str]) -> str:
        return "| " + " | ".join(_escape_table_cell(c) for c in cells) + " |"

    lines = [row_line(grid[0]), "| " + " | ".join(delims) + " |"]
    lines.extend(row_line(row) for row in grid[1:])
    caption = block.get("caption")
    if caption:
        attrs = _caption_attrs(block)
        lines.append(f": {caption}{(' {' + attrs + '}') if attrs else ''}")
    return "\n".join(lines)


def _caption_attrs(block: dict) -> str:
    attrs = []
    if block.get("label"):
        attrs.append(f"#{block['label']}")
    if block.get("numbered") is False:
        attrs.append("numbered=false")
    return " ".join(attrs)


def _image_markdown(block: dict, *, out_dir: Path | None, source_dir: Path | None,
                    asset_dir: str, assets: list[str], warnings: list[str],
                    counter: list[int]) -> str:
    caption = str(block.get("caption") or "")
    caption = caption.replace("]", ")").replace("\n", " ")
    path = None
    raw_path = block.get("path")
    data = block.get("data")
    if raw_path:
        p = Path(raw_path)
        if not p.is_absolute() and source_dir is not None:
            p = (source_dir / p).resolve()
        if p.exists() and out_dir is not None:
            try:
                path = os.path.relpath(p, out_dir).replace("\\", "/")
            except ValueError:
                path = p.as_posix()
        elif p.exists():
            path = p.as_posix()
        else:
            path = str(raw_path).replace("\\", "/")
            warnings.append(f"image file not found on export: {raw_path}")
    elif data and out_dir is not None:
        try:
            blob = base64.b64decode(data)
        except Exception:
            blob = b""
        if blob:
            counter[0] += 1
            ext = _image_ext(blob)
            folder = out_dir / asset_dir
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"image-{counter[0]}.{ext}"
            target.write_bytes(blob)
            path = f"{asset_dir}/{target.name}"
            assets.append(str(target))
        else:
            warnings.append("an embedded image could not be decoded and was skipped")
            return ""
    elif data and out_dir is None:
        warnings.append("embedded images need -o out.md so they can be written "
                        "to an assets folder; image placeholders were skipped")
        return ""
    if not path:
        warnings.append("an image had neither a path nor data and was skipped")
        return ""
    attrs: list[str] = []
    if block.get("width_mm"):
        attrs.append(f"width={float(block['width_mm']):g}mm")
    if block.get("height_mm"):
        attrs.append(f"height={float(block['height_mm']):g}mm")
    if block.get("align") not in (None, "center", "auto"):
        attrs.append(f"align={block['align']}")
    if block.get("label"):
        attrs.append(f"#{block['label']}")
    alt = block.get("alt")
    if alt and alt != caption:
        attrs.append('alt="' + str(alt).replace('"', "'").replace("\n", " ") + '"')
    if block.get("numbered") is False:
        attrs.append("numbered=false")
    attr_text = ("{" + " ".join(attrs) + "}") if attrs else ""
    return f"![{caption}]({path}){attr_text}"


def _image_ext(blob: bytes) -> str:
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if blob.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if blob.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if blob.startswith(b"BM"):
        return "bmp"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return "webp"
    if blob.startswith(b"\x01\x00\x00\x00") or blob.startswith(b"\xd7\xcd\xc6\x9a"):
        return "emf"
    return "bin"


def _json_fence(kind: str, payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    fence = "```"
    while fence in body:
        fence += "`"
    return f"{fence}{kind}\n{body}\n{fence}"


def _fence_text(text: str) -> str:
    fence = "```"
    while fence in text.splitlines():
        fence += "`"
    return f"{fence}\n{text}\n{fence}"


def _callout_markdown(block: dict, warnings: list[str]) -> str:
    variant = str(block.get("variant") or "note").lower()
    if variant not in CALLOUT_VARIANTS:
        variant = "note"
    title = str(block.get("title") or "").replace("\n", " ")
    body = _block_inline(block, warnings)
    lines = [f"> [!{variant.upper()}]" + (f" {title}" if title else "")]
    for line in body.split("\n"):
        lines.append(f"> {line}" if line else ">")
    return "\n".join(lines)


def spec_to_markdown(spec: dict, *, out_dir: str | os.PathLike | None = None,
                     source_dir: str | os.PathLike | None = None,
                     asset_dir: str | None = None
                     ) -> tuple[str, list[str], list[str]]:
    """Convert a spec dict to Markdown.

    Returns ``(markdown, warnings, written_assets)``.  Embedded image data is
    written below *out_dir* / *asset_dir* (default ``<nothing>``: only paths
    are referenced).  Without *out_dir* embedded images cannot be extracted
    and a warning is reported.
    """
    warnings: list[str] = []
    assets: list[str] = []
    out_path = Path(out_dir) if out_dir is not None else None
    src_path = Path(source_dir) if source_dir is not None else None
    if out_path is not None and asset_dir is None:
        asset_dir = "assets"
    asset_dir = asset_dir or "assets"

    spec = dict(spec or {})
    blocks = list(spec.get("blocks") or [])
    meta = dict(spec.get("meta") or {})

    # The Markdown title option creates the centred title block itself.
    first_title = ""
    if blocks and blocks[0].get("type") == "title":
        tb = blocks[0]
        first_title = "".join(r.get("text", "") for r in tb.get("runs", [])) \
            if tb.get("runs") else tb.get("text", "")
        if not meta.get("title"):
            meta = {**meta, "title": first_title}
            blocks = blocks[1:]
        elif meta.get("title") == first_title:
            blocks = blocks[1:]
    spec_for_front = {**spec, "meta": meta}
    front = _front_matter(spec_for_front, warnings)

    body: list[str] = []
    footnotes = spec.get("footnotes") or {}
    emitted_footnotes: set[str] = set()
    list_kind: str | None = None
    list_counters: dict[int, int] = {}
    list_chunks: list[str] = []
    image_counter = [0]

    def item_inline(item: Any) -> str:
        if isinstance(item, dict):
            if item.get("runs"):
                return _inline_runs(item["runs"], warnings)
            return _escape_inline(str(item.get("text", "")))
        return _escape_inline(str(item))

    for index, block in enumerate(blocks):
        if isinstance(block, str):
            block = {"type": "paragraph", "text": block}
        kind = block.get("type", "paragraph")
        is_list = kind in ("bullets", "numbers") or (
            kind == "paragraph" and bool(block.get("list")))
        if not is_list:
            list_kind = None
            list_counters = {}
            if list_chunks:
                body.append("\n".join(list_chunks))
                list_chunks.clear()

        if kind == "title":
            text = _block_inline(block, warnings)
            warnings.append("an extra title block (different from the meta "
                            "title) was written as a level-1 heading")
            body.append(f"# {text}")
        elif kind == "heading":
            level = max(1, min(6, int(block.get("level") or 1)))
            text = _block_inline(block, warnings)
            attrs = []
            if block.get("label"):
                attrs.append(f"#{block['label']}")
            if block.get("unnumbered"):
                attrs.append(".unnumbered")
            attr_text = (" {" + " ".join(attrs) + "}") if attrs else ""
            body.append(f"{'#' * level} {text}{attr_text}")
        elif kind == "quote":
            text = _block_inline(block, warnings)
            body.append("\n".join(
                (f"> {line}" if line else ">") for line in text.split("\n")))
        elif kind == "callout":
            body.append(_callout_markdown(block, warnings))
        elif kind == "code":
            body.append(_fence_text(block.get("text", "")))
        elif kind == "paragraph" and block.get("list"):
            lst = block["list"]
            lkind = lst.get("kind", "bullet")
            level = max(0, int(lst.get("level") or 0))
            if list_kind != lkind:
                list_counters = {}
            list_kind = lkind
            indent = "  " * level
            if lkind == "bullet":
                marker = "-"
            else:
                if "start" in lst and lst["start"] is not None:
                    list_counters[level] = int(lst["start"]) - 1
                list_counters[level] = list_counters.get(level, 0) + 1
                marker = f"{list_counters[level]}."
                fmt = lst.get("format", "decimal")
                if fmt not in (None, "decimal"):
                    warnings.append("list numbering format was written as "
                                    f"decimal ({fmt} is not representable in "
                                    "Markdown)")
            list_chunks.append(
                f"{indent}{marker} {_block_inline(block, warnings)}")
        elif kind in ("bullets", "numbers"):
            level = max(0, int(block.get("level") or 0))
            indent = "  " * level
            items = block.get("items") or []
            number = int(block.get("start") or 1)
            fmt = block.get("format", "decimal")
            if kind == "numbers" and fmt not in (None, "decimal"):
                warnings.append("list numbering format was written as decimal "
                                f"({fmt} is not representable in Markdown)")
            for item in items:
                if kind == "bullets":
                    marker = "-"
                else:
                    marker = f"{number}."
                    number += 1
                list_chunks.append(f"{indent}{marker} {item_inline(item)}")
        elif kind == "paragraph":
            body.append(_paragraph_lines(_block_inline(block, warnings)))
        elif kind == "table":
            text = _table_markdown(block, warnings)
            if text:
                body.append(text)
        elif kind == "image":
            text = _image_markdown(
                block, out_dir=out_path, source_dir=src_path,
                asset_dir=asset_dir, assets=assets, warnings=warnings,
                counter=image_counter)
            if text:
                body.append(text)
        elif kind == "equation":
            latex = str(block.get("latex") or "").strip()
            attrs = []
            if block.get("label"):
                attrs.append(f"#{block['label']}")
            if block.get("numbered") is False:
                attrs.append("numbered=false")
            attr_text = (" {" + " ".join(attrs) + "}") if attrs else ""
            if "\n" in latex:
                body.append(f"$$\n{latex}\n$${attr_text}")
            else:
                body.append(f"$$ {latex} $$ {attr_text}".rstrip())
            if block.get("path") or block.get("width_mm") or block.get("height_mm"):
                warnings.append("equation image path/width/height are not kept "
                                "in Markdown (the LaTeX source is kept)")
        elif kind == "algorithm":
            payload = {k: v for k, v in block.items() if k not in ("type",)}
            body.append(_json_fence("algorithm", payload))
        elif kind == "chart":
            payload = {k: v for k, v in block.items() if k not in ("type",)}
            body.append(_json_fence("chart", payload))
        elif kind == "invoice":
            payload = {k: v for k, v in block.items() if k not in ("type",)}
            body.append(_json_fence("invoice", payload))
        elif kind == "page_break":
            body.append("<!-- pagebreak -->")
        elif kind == "section":
            body.append(f"<!-- section: {block.get('name', '')} -->")
        elif kind == "divider":
            body.append("---")
        elif kind == "spacer":
            warnings.append("spacer blocks are not representable in Markdown "
                            "and were skipped")
        elif kind in ("toc", "index"):
            warnings.append("generated TOC/index blocks are rebuilt from front "
                            "matter and were skipped")
        else:
            warnings.append(f"block type {kind!r} is not representable in "
                            "Markdown and was skipped")

    if list_chunks:
        body.append("\n".join(list_chunks))
        list_chunks.clear()

    if footnotes:
        body.append("")
        for key, text in footnotes.items():
            body.append(f"[^{key}]: {text}")
            emitted_footnotes.add(key)

    parts: list[str] = []
    if front:
        parts.append("---\n" + "\n".join(front) + "\n---")
    if body:
        parts.append("\n\n".join(body))
    warnings = list(dict.fromkeys(warnings))
    return "\n\n".join(parts).rstrip() + "\n", warnings, assets


_CAPTION_LABEL_RE = re.compile(
    r"^\s*(?:شکل|جدول|Figure|Table|الگوریتم|Algorithm|معادله|Equation)"
    r"\s+[0-9۰-۹A-Za-z\-–.]+\s*[:：]\s*$")


def fold_docx_captions(spec: dict) -> None:
    """Attach generated caption paragraphs to the preceding image/table.

    ``read_docx`` returns a caption as an ordinary paragraph; Markdown has a
    real caption slot for images and tables, so folding it back avoids both a
    duplicate caption and a lost caption on rebuild.
    """
    blocks = list(spec.get("blocks") or [])
    out: list[dict] = []
    i = 0
    while i < len(blocks):
        block = blocks[i]
        nxt = blocks[i + 1] if i + 1 < len(blocks) else None
        if (block.get("type") in ("image", "table") and nxt is not None
                and nxt.get("type") == "paragraph" and not nxt.get("list")):
            runs = nxt.get("runs") or []
            first = runs[0] if runs else {}
            label_text = first.get("text", "") if isinstance(first, dict) else ""
            if (_CAPTION_LABEL_RE.match(label_text)
                    and first.get("bold")
                    and block.get("type") in ("image", "table")):
                body = "".join(
                    str(r.get("text", "")) if isinstance(r, dict) else str(r)
                    for r in runs[1:]).strip()
                if body and not block.get("caption"):
                    block = {**block, "caption": body}
                    out.append(block)
                    i += 2
                    continue
        out.append(block)
        i += 1
    spec["blocks"] = out


def docx_to_markdown(path: str | os.PathLike, *,
                     out: str | os.PathLike | None = None,
                     asset_dir: str | None = None
                     ) -> tuple[str, list[str], list[str]]:
    """Read a .docx and return ``(markdown, warnings, written_assets)``."""
    from .docx_reader import read_docx

    source = Path(path)
    spec = read_docx(source)
    fold_docx_captions(spec)
    out_path = Path(out) if out is not None else None
    return spec_to_markdown(
        spec,
        out_dir=out_path.parent if out_path is not None else None,
        source_dir=source.parent,
        asset_dir=asset_dir)
