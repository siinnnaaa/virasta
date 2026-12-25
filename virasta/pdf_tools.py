"""PDF tools: inspect, extract, merge, split, rotate, stamp, number, search.

All manipulation is done with PyMuPDF.  Text that is written by this module is
shaped correctly for Persian through MuPDF's HTML layout engine; text that is
extracted from a PDF is rebuilt from glyph positions into logical order (see
:func:`virasta.text.visual_to_logical`) and then normalised.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import tempfile
from pathlib import Path

import pymupdf

from .model import parse_spec
from .html_render import WATERMARK_POSITIONS, render_watermark_html
from .pdf_writer import _composite_chrome, find_browser, html_to_pdf
from .text import (
    collapse_spaces,
    detect_direction,
    has_rtl,
    fold_for_match,
    repair_extracted_text,
    strip_bidi_controls,
    to_latin_digits,
    to_persian_digits,
    visual_clusters,
    visual_lines,
)

MM_TO_PT = 72.0 / 25.4


class PdfError(RuntimeError):
    pass


def _open(path):
    try:
        return pymupdf.open(str(path))
    except Exception as exc:
        raise PdfError(f"cannot open PDF {path}: {exc}") from exc


def parse_pages(spec: str | int | list[int] | None, page_count: int) -> list[int]:
    """Parse a page selection into 0-based indexes.

    Accepts ``"1-3,5,8-"``, a single number, a list of 1-based numbers, or
    ``None`` for all pages.
    """
    if spec is None or spec == "" or spec == "all":
        return list(range(page_count))
    if isinstance(spec, int):
        spec = [spec]
    if isinstance(spec, list):
        out = []
        for v in spec:
            idx = int(v) - 1
            if not 0 <= idx < page_count:
                raise PdfError(f"page {v} is out of range (1..{page_count})")
            out.append(idx)
        return out
    out: list[int] = []
    for part in str(spec).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, _, b = part.partition("-")
            start = int(a) if a.strip() else 1
            end = int(b) if b.strip() else page_count
            if start < 1 or end > page_count or start > end:
                raise PdfError(f"invalid page range {part!r} (document has {page_count} pages)")
            out.extend(range(start - 1, end))
        else:
            n = int(part)
            if not 1 <= n <= page_count:
                raise PdfError(f"page {n} is out of range (1..{page_count})")
            out.append(n - 1)
    return out


def info(path: str | Path) -> dict:
    doc = _open(path)
    # A password-protected file cannot be walked until it is unlocked, but
    # the page count is still known and worth reporting.
    locked = bool(doc.is_encrypted and doc.needs_pass)
    fonts = set()
    first = None
    if not locked:
        for page in doc:
            for f in page.get_fonts(full=True):
                fonts.add(f[3])
        first = doc[0] if doc.page_count else None
    data = {
        "path": str(path),
        "pages": doc.page_count,
        "page_size_mm": ([round(first.rect.width / MM_TO_PT, 1),
                          round(first.rect.height / MM_TO_PT, 1)]
                         if first is not None else None),
        "metadata": {} if locked else {k: v for k, v in doc.metadata.items() if v},
        "fonts": sorted(fonts),
        "encrypted": doc.is_encrypted,
    }
    if locked:
        data["locked"] = True
        data["note"] = "The document is password-protected; run 'pdf decrypt' first."
    doc.close()
    return data


_BULLET_ONLY_RE = re.compile(r"^[•◦▪–]$")
_MARKER_PREFIX_RE = re.compile(r"^([•◦▪–]|[0-9۰-۹]{1,4}\.)\s*")
# A list number that the renderer put at the far end of a left-to-right item
# inside a right-to-left list, as in "Third step …  .۳" (Chrome and Word both
# do this).  Latin digits are accepted only in the ".3" form, because "3." is
# how an ordinary English sentence ends ("… see chapter 3.").
_MARKER_SUFFIX_RE = re.compile(
    r"^(.*?)\s*([۰-۹]{1,4}\.|\.[۰-۹]{1,4}|\.[0-9]{1,4})\s*$")


def _tidy_extracted_line(line: str) -> str:
    """Put list markers in the right place and give them breathing room."""
    line = _harmonize_digits(line)
    line = _MARKER_PREFIX_RE.sub(lambda m: m.group(1) + " ", line)
    match = _MARKER_SUFFIX_RE.match(line)
    if match and detect_direction(match.group(1), default="ltr") == "ltr":
        marker = match.group(2)
        if marker.startswith("."):
            marker = marker[1:] + "."
        line = f"{marker} {match.group(1)}"
    return line


_DIGIT_RUN_RE = re.compile(r"[0-9۰-۹]+")


def _harmonize_digits(text: str) -> str:
    """Give a run of digits one script when it came back mixed, as in "۱۲3".

    Legacy Persian fonts such as B Nazanin draw "3" and "۳" with the very
    same glyph, so a PDF exported from Word cannot tell which one was typed,
    and single digits of a run decode as Latin.  The majority of the run
    decides; a genuinely mixed run is practically never typed.
    """
    def fix(match: re.Match) -> str:
        run = match.group(0)
        latin = sum(ch.isascii() for ch in run)
        persian = len(run) - latin
        if not latin or not persian or latin == persian:
            return run
        if persian > latin:
            return to_persian_digits(to_latin_digits(run))
        return to_latin_digits(run)
    return _DIGIT_RUN_RE.sub(fix, text)


def _chars_of(raw) -> list[tuple[str, float, float]]:
    return [
        (c["c"], c["bbox"][0], c["bbox"][2])
        for blk in raw.get("blocks", [])
        for ln in blk.get("lines", [])
        for span in ln.get("spans", [])
        for c in span.get("chars", [])
    ]


def _span_chars(span) -> list[tuple]:
    """Characters of one MuPDF span (text object) as ``(char, x0, y0, x1, y1)``.

    Spans, not lines, are the unit of raw order: Word writes every change of
    font into a new span, and a combining mark may sit in a span of its own
    after the span that holds its base letter.
    """
    return [
        (c["c"], c["bbox"][0], c["bbox"][1], c["bbox"][2], c["bbox"][3])
        for c in span.get("chars", [])
    ]


def _block_spans(blk) -> list[tuple]:
    """``(characters, direction)`` of every text object (span) in a block."""
    spans = [(_span_chars(span), ln.get("dir"))
             for ln in blk.get("lines", []) for span in ln.get("spans", [])]
    return [(chars, direction) for chars, direction in spans
            if any(c[0] for c in chars)]


def _is_upright(direction) -> bool:
    """True for text that runs left to right along the page's x axis."""
    if not direction:
        return True
    return abs(direction[1]) < 0.02 and direction[0] > 0


def _spans_rows(spans: list[tuple], left: float | None,
                right: float | None) -> list[list[dict]]:
    """Logical-order glyph clusters of the printed lines in one MuPDF block.

    A block is MuPDF's idea of a paragraph.  Its text objects are merged by
    baseline first (see :func:`virasta.text.visual_lines`), which repairs the
    line breaks Word introduces at every change of font or script.  Blocks are
    never merged with each other, so the columns of a multi-column page stay
    apart.
    """
    if not spans:
        return []
    if all(_is_upright(direction) for _, direction in spans):
        return visual_lines([chars for chars, _ in spans], left=left, right=right)
    # Rotated or mirrored text has no meaningful left-to-right order here;
    # fall back to the per-object reconstruction.
    return [visual_clusters([(c[0], c[1], c[3]) for c in chars], left=left,
                            right=right)
            for chars, _ in spans]


def _block_rows(blk, left: float | None, right: float | None) -> list[list[dict]]:
    return _spans_rows(_block_spans(blk), left, right)


def _merge_loose_markers(blocks: list[list[tuple]]) -> None:
    """Join a bullet that MuPDF reported as a block of its own to its item.

    Word draws the bullet of a list item as a separate text object at the
    margin, and when the item is wider than the bullet's block MuPDF keeps
    the two apart.  A bullet that sits on the baseline of exactly one other
    line is moved into that block, so both are rebuilt as one line.

    ``blocks`` holds the span lists of one page and is modified in place.
    """
    for spans in list(blocks):
        marks = [c for chars, _ in spans for c in chars if c[0].strip()]
        text = "".join(c[0] for c in marks)
        if not marks or not all(ch in "•◦▪‣●○◆◇■□" for ch in text):
            continue
        my = sum((c[2] + c[4]) / 2 for c in marks) / len(marks)
        height = max(c[4] - c[2] for c in marks)
        mx0 = min(c[1] for c in marks)
        mx1 = max(c[3] for c in marks)
        best: tuple[float, list[tuple]] | None = None
        for other in blocks:
            if other is spans:
                continue
            for chars, _ in other:
                for c in chars:
                    if not c[0].strip() or c[0] in "•◦▪‣":
                        continue
                    if abs((c[2] + c[4]) / 2 - my) > 0.6 * max(height, c[4] - c[2]):
                        continue
                    gap = max(c[1] - mx1, mx0 - c[3])
                    if best is None or gap < best[0]:
                        best = (gap, other)
        if best is not None and best[0] <= 3 * max(height, 1.0):
            best[1].extend(spans)
            spans.clear()


def _block_lines(blk, left: float | None, right: float | None) -> list[str]:
    return [collapse_spaces("".join(cl["text"] for cl in row))
            for row in _block_rows(blk, left, right)]


def _cell_text(page, rect) -> str:
    """Extract one table cell as a single logical-order line."""
    clip = pymupdf.Rect(rect)
    raw = page.get_text("rawdict", clip=clip)
    lines: list[str] = []
    for blk in raw.get("blocks", []):
        lines.extend(text for text in _block_lines(blk, clip.x0, clip.x1)
                     if text.strip())
    return _harmonize_digits(" ".join(text.strip() for text in lines))


def _table_regions(page) -> list[dict]:
    """Detect ruled tables and render each as tab-separated rows."""
    try:
        # PyMuPDF prints an informational hint on first use; the CLI must emit
        # a single JSON object, so keep the library talkative-free.
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            # "lines_strict" ignores the doubled border strokes Word draws;
            # with the plain "lines" strategy a three-column Word table comes
            # back as nine columns.  Fall back to it only when nothing is
            # found, in case a document's borders are mistaken for artifacts.
            finder = page.find_tables(strategy="lines_strict")
            tables = list(getattr(finder, "tables", []))
            if not tables:
                tables = list(page.find_tables(strategy="lines").tables)
    except Exception:
        return []
    regions = []
    for table in tables:
        rows: list[str] = []
        try:
            for row in table.rows:
                cells = [_cell_text(page, cell) if cell is not None else ""
                         for cell in row.cells]
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    rows.append("\t".join(cells))
        except Exception:
            continue
        if rows:
            regions.append({"bbox": pymupdf.Rect(table.bbox),
                            "text": "\n".join(rows)})
    return regions


def _page_logical_text(page) -> str:
    """Extract one page in logical order, line by line.

    PyMuPDF returns PDF text in visual order.  Rebuilding the runs from the
    glyph boxes is what makes mixed Persian/English text extract the way it
    was written instead of mirror-image word salad.  Printed lines are put
    back together from the text objects of each block, so a PDF written by
    Word (one object per script run) yields whole lines, not fragments.

    Ruled tables are detected separately and emitted as tab-separated rows,
    because PDFs carry no cell boundaries of their own and flattened cells
    would otherwise read as one glued line.
    """
    raw = page.get_text("rawdict")
    blocks = raw["blocks"]
    page_chars = _chars_of(raw)
    if not page_chars:
        return ""
    left = min(c[1] for c in page_chars)
    right = max(c[2] for c in page_chars)

    tables = _table_regions(page)
    emitted: set[int] = set()
    lines: list[str] = []

    def table_for_block(blk) -> int | None:
        bbox = pymupdf.Rect(blk.get("bbox", (0, 0, 0, 0)))
        center = pymupdf.Point((bbox.x0 + bbox.x1) / 2,
                               (bbox.y0 + bbox.y1) / 2)
        for idx, table in enumerate(tables):
            if center in table["bbox"]:
                return idx
        return None

    block_spans: list[list[tuple]] = []
    block_table: list[int | None] = []
    for blk in blocks:
        table_idx = table_for_block(blk) if tables else None
        block_table.append(table_idx)
        block_spans.append([] if table_idx is not None else _block_spans(blk))
    _merge_loose_markers(block_spans)

    for table_idx, spans in zip(block_table, block_spans):
        if table_idx is not None:
            if table_idx not in emitted:
                emitted.add(table_idx)
                lines.extend(tables[table_idx]["text"].split("\n"))
            continue
        for row in _spans_rows(spans, left, right):
            line = collapse_spaces("".join(cl["text"] for cl in row)).strip()
            if not line:
                continue
            if _BULLET_ONLY_RE.match(line) and lines:
                # A bullet MuPDF reported as an object of its own, above the
                # text it belongs to: put it in front of that line.
                lines[-1] = line + " " + lines[-1]
                continue
            lines.append(_tidy_extracted_line(line))
    return "\n".join(lines)


def extract_text(path: str | Path, *, pages=None, repair: bool = True,
                 layout: bool = False) -> dict:
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    out = []
    for i in indexes:
        page = doc[i]
        if repair:
            text = repair_extracted_text(_page_logical_text(page))
        else:
            text = page.get_text("text", sort=layout)
        text = strip_bidi_controls(text)
        out.append({"page": i + 1, "text": text})
    doc.close()
    return {
        "path": str(path),
        "pages": len(out),
        "text": "\n".join(p["text"] for p in out),
        "per_page": out,
        "note": ("Text is rebuilt from glyph positions.  Unusual ligatures or "
                 "decorative layouts may still need the original document."),
    }


def extract_page_text(path: str | Path, pages=None) -> list[str]:
    return [p["text"] for p in extract_text(path, pages=pages)["per_page"]]


def merge(inputs: list[str | Path], out: str | Path) -> dict:
    out_doc = pymupdf.open()
    total = 0
    for p in inputs:
        doc = _open(p)
        out_doc.insert_pdf(doc)
        total += doc.page_count
        doc.close()
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out_doc.save(str(out), garbage=3, deflate=True)
    out_doc.close()
    return {"path": str(out), "pages": total, "sources": len(inputs)}


def extract_pages(path: str | Path, pages, out: str | Path) -> dict:
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    new = pymupdf.open()
    for i in indexes:
        new.insert_pdf(doc, from_page=i, to_page=i)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    new.save(str(out), garbage=3, deflate=True)
    new.close()
    doc.close()
    return {"path": str(out), "pages": len(indexes)}


def delete_pages(path: str | Path, pages, out: str | Path) -> dict:
    doc = _open(path)
    indexes = set(parse_pages(pages, doc.page_count))
    keep = [i for i in range(doc.page_count) if i not in indexes]
    if not keep:
        raise PdfError("cannot delete every page")
    new = pymupdf.open()
    for i in keep:
        new.insert_pdf(doc, from_page=i, to_page=i)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    new.save(str(out), garbage=3, deflate=True)
    new.close()
    doc.close()
    return {"path": str(out), "pages": len(keep), "deleted": len(indexes)}


def reorder_pages(path: str | Path, order: list[int], out: str | Path) -> dict:
    doc = _open(path)
    n = doc.page_count
    indexes = []
    for v in order:
        idx = int(v) - 1
        if not 0 <= idx < n:
            raise PdfError(f"page {v} is out of range (1..{n})")
        indexes.append(idx)
    new = pymupdf.open()
    for i in indexes:
        new.insert_pdf(doc, from_page=i, to_page=i)
    out = Path(out)
    new.save(str(out), garbage=3, deflate=True)
    new.close()
    doc.close()
    return {"path": str(out), "pages": len(indexes)}


def rotate(path: str | Path, angle: int, out: str | Path, pages=None) -> dict:
    if angle % 90:
        raise PdfError("rotation must be a multiple of 90 degrees")
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    for i in indexes:
        page = doc[i]
        page.set_rotation((page.rotation + angle) % 360)
    out = Path(out)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "rotated": len(indexes), "angle": angle}


def set_metadata(path: str | Path, out: str | Path, **fields) -> dict:
    doc = _open(path)
    meta = doc.metadata or {}
    for k in ("title", "author", "subject", "keywords", "creator", "producer"):
        if k in fields and fields[k] is not None:
            meta[k] = fields[k]
    doc.set_metadata(meta)
    out = Path(out)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "metadata": meta}


def crop(path: str | Path, out: str | Path, *, pages=None,
         margins_mm=None, box_mm=None) -> dict:
    """Crop pages to a smaller visible box.

    ``margins_mm`` is a number or a ``{top,bottom,left,right}`` object to trim
    from the current page edge; ``box_mm`` is an explicit ``[x0, y0, x1, y1]``
    box measured from the top-left corner.
    """
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    for i in indexes:
        page = doc[i]
        rect = page.rect
        if box_mm is not None:
            if len(box_mm) != 4:
                raise PdfError("box_mm must be [x0, y0, x1, y1]")
            x0, y0, x1, y1 = [float(v) * MM_TO_PT for v in box_mm]
            clip = pymupdf.Rect(x0, y0, x1, y1)
        else:
            m = margins_mm if margins_mm is not None else 10
            if isinstance(m, (int, float)):
                top = bottom = left = right = float(m)
            else:
                top = float(m.get("top", 0))
                bottom = float(m.get("bottom", 0))
                left = float(m.get("left", 0))
                right = float(m.get("right", 0))
            clip = pymupdf.Rect(
                rect.x0 + left * MM_TO_PT, rect.y0 + top * MM_TO_PT,
                rect.x1 - right * MM_TO_PT, rect.y1 - bottom * MM_TO_PT)
        if clip.width <= 1 or clip.height <= 1:
            raise PdfError("crop box is empty; margins are too large")
        page.set_cropbox(clip)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "cropped": len(indexes)}


_PERMISSION_FLAGS = {
    "print": pymupdf.PDF_PERM_PRINT,
    "modify": pymupdf.PDF_PERM_MODIFY,
    "copy": pymupdf.PDF_PERM_COPY,
    "annotate": pymupdf.PDF_PERM_ANNOTATE,
    "form": pymupdf.PDF_PERM_FORM,
    "accessibility": pymupdf.PDF_PERM_ACCESSIBILITY,
    "assemble": pymupdf.PDF_PERM_ASSEMBLE,
    "print_high_quality": pymupdf.PDF_PERM_PRINT_HQ,
}


def parse_permissions(names) -> int:
    """Turn ``"print,copy"`` (or a list of names) into a PyMuPDF bitmask."""
    if names is None:
        return 0
    if isinstance(names, int):
        return names
    if isinstance(names, str):
        names = [n.strip().lower() for n in names.split(",") if n.strip()]
    mask = 0
    for name in names:
        flag = _PERMISSION_FLAGS.get(name.replace("-", "_").lower())
        if flag is None:
            raise PdfError(
                "unknown permission %r; use %s"
                % (name, ", ".join(sorted(_PERMISSION_FLAGS))))
        mask |= flag
    return mask


def encrypt(path: str | Path, out: str | Path, *, user_password: str = "",
            owner_password: str | None = None, permissions=None,
            algorithm: str = "aes256") -> dict:
    """Write a password-protected copy of *path*."""
    doc = _open(path)
    algorithms = {
        "aes256": pymupdf.PDF_ENCRYPT_AES_256,
        "aes128": pymupdf.PDF_ENCRYPT_AES_128,
        "rc4_128": pymupdf.PDF_ENCRYPT_RC4_128,
        "rc4_40": pymupdf.PDF_ENCRYPT_RC4_40,
    }
    key = algorithm.lower().replace("-", "").replace("_", "")
    if key not in algorithms and algorithm.lower() not in algorithms:
        raise PdfError("unknown encryption algorithm %r; use %s"
                       % (algorithm, ", ".join(sorted(algorithms))))
    encryption = algorithms.get(key, algorithms.get(algorithm.lower()))
    if owner_password is None:
        owner_password = user_password
    perm = parse_permissions(permissions)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), encryption=encryption, owner_pw=owner_password,
             user_pw=user_password, permissions=perm,
             garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "algorithm": algorithm, "encrypted": True,
            "permissions": perm}


def decrypt(path: str | Path, out: str | Path, *,
            password: str = "") -> dict:
    """Remove password protection from *path* (password required)."""
    doc = _open(path)
    if doc.is_encrypted:
        if not doc.authenticate(password):
            doc.close()
            raise PdfError("password did not open the document")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), encryption=pymupdf.PDF_ENCRYPT_NONE,
             garbage=3, deflate=True)
    doc.close()
    check = pymupdf.open(str(out))
    encrypted = check.is_encrypted
    check.close()
    return {"path": str(out), "encrypted": encrypted}


def get_toc(path: str | Path) -> dict:
    doc = _open(path)
    entries = doc.get_toc(simple=True)
    doc.close()
    return {"path": str(path), "count": len(entries), "toc": entries}


def set_toc(path: str | Path, out: str | Path, entries) -> dict:
    """Replace the outline/TOC with ``[[level, title, page], ...]`` entries."""
    if not isinstance(entries, list):
        raise PdfError("TOC must be an array of [level, title, page] entries")
    toc = []
    for i, entry in enumerate(entries):
        if (not isinstance(entry, (list, tuple)) or len(entry) < 3):
            raise PdfError(f"TOC entry {i} must be [level, title, page]")
        try:
            level = int(entry[0])
            page = int(entry[2])
        except (TypeError, ValueError):
            raise PdfError(f"TOC entry {i} has a non-numeric level or page")
        if level < 1:
            raise PdfError(f"TOC entry {i} level must be >= 1")
        toc.append([level, str(entry[1]), page])
    doc = _open(path)
    try:
        doc.set_toc(toc)
    except Exception as exc:
        doc.close()
        raise PdfError(f"cannot set TOC: {exc}") from exc
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "count": len(toc)}


# ---------------------------------------------------------------------------
# Finding text
# ---------------------------------------------------------------------------

# Characters that may stand between two words on a page: spaces, the zero
# width non-joiner (which Word drops and Chrome keeps) and friends.
_SEP_CLASS = r"[\s\u200b\u200c\u200d\u2060]"
_SEP_RUN_RE = re.compile(_SEP_CLASS + "+")


def _needle_regex(needle: str, optional_sep: bool) -> re.Pattern:
    """Regex for *needle* over the folded text of a page.

    A space in the needle matches any run of separators on the page, so a
    phrase is found whether the PDF has ``نیم‌فاصله`` or ``نیم فاصله``.
    """
    folded = fold_for_match(needle).replace("\u200c", " ")
    words = [re.escape(word) for word in _SEP_RUN_RE.split(folded.strip()) if word]
    if not words:
        raise PdfError("search text is empty")
    return re.compile((_SEP_CLASS + ("*" if optional_sep else "+")).join(words))


def _match_text(row: list[dict], first: int, last: int) -> str:
    return _harmonize_digits(collapse_spaces(
        "".join(cl["text"] for cl in row[first:last + 1]))).strip()


def _row_context(row: list[dict], first: int, last: int, width: int) -> str:
    """The line around a match, with the match in brackets."""
    a, b, before, after = first, last + 1, "", ""
    while a > 0 and len(before) < width:
        a -= 1
        before = _match_text(row, a, first - 1)
    while b < len(row) and len(after) < width:
        b += 1
        after = _match_text(row, last + 1, b)
    return (f"{'…' if a > 0 else ''}{before}[{_match_text(row, first, last)}]"
            f"{after}{'…' if b < len(row) else ''}")


def _merge_duplicates(rects: list) -> list:
    """One rectangle per match; MuPDF reports one quad per line fragment."""
    out: list = []
    for rect in sorted(rects, key=lambda r: (round(r.y0, 1), r.x0)):
        rect = +rect
        again = True
        while again:
            again = False
            for k, other in enumerate(out):
                inter = rect & other
                if not inter.is_empty and inter.get_area() > 0.5 * min(
                        rect.get_area(), other.get_area()):
                    out.pop(k)
                    rect = rect | other
                    again = True
                    break
        out.append(rect)
    return out


def _find_rects(page, needle: str, *, context: int = 0) -> list[dict]:
    """Every occurrence of *needle* on *page*.

    The page is read in logical order with the same line reconstruction as
    ``pdf extract``, so Persian phrases are found although the PDF stores
    their letters right-to-left, split over several text objects.  Digits
    match in either script and the search ignores letter case.  Each hit is
    ``{"rect": Rect, "text": matched text, "context": line around it}``.
    """
    raw = page.get_text("rawdict")
    block_spans = [_block_spans(blk) for blk in raw.get("blocks", [])
                   if blk.get("type", 0) == 0]
    _merge_loose_markers(block_spans)
    chars = [c for spans in block_spans for span, _ in spans for c in span]
    if not chars:
        return []
    left = min(c[1] for c in chars)
    right = max(c[3] for c in chars)

    def locate(optional_sep: bool) -> list[dict]:
        pattern = _needle_regex(needle, optional_sep)
        found: list[dict] = []
        for spans in block_spans:
            for row in _spans_rows(spans, left, right):
                folded: list[str] = []
                owner: list[int] = []
                for index, cl in enumerate(row):
                    part = fold_for_match(cl["text"])
                    folded.append(part)
                    owner.extend([index] * len(part))
                hay = "".join(folded)
                if not hay:
                    continue
                for m in pattern.finditer(hay):
                    first, last = owner[m.start()], owner[m.end() - 1]
                    rect = pymupdf.Rect(row[first]["x0"], row[first]["y0"],
                                        row[first]["x1"], row[first]["y1"])
                    for cl in row[first:last + 1]:
                        rect = rect | pymupdf.Rect(cl["x0"], cl["y0"],
                                                   cl["x1"], cl["y1"])
                    hit = {"rect": rect, "text": _match_text(row, first, last)}
                    if context:
                        hit["context"] = _row_context(row, first, last, context)
                    found.append(hit)
        return found

    found = locate(False)
    if not found:
        # A space in the needle may also stand for nothing at all: Word glues
        # the two halves of a ZWNJ word together.
        found = locate(True)
    if not found:
        # Left-to-right text is what MuPDF's own search is good at.
        found = [{"rect": rect, "text": needle}
                 for rect in _merge_duplicates(page.search_for(needle))]
    return found


def search(path: str | Path, text: str, pages=None, limit: int = 50,
           context: int = 0) -> dict:
    """Find *text* and report where it is, in millimetres from the top-left."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise PdfError("limit must be a positive integer")
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    hits: list[dict] = []
    truncated = False
    for i in indexes:
        page = doc[i]
        for hit in _find_rects(page, text, context=context):
            if len(hits) == limit:
                # Only a match beyond the limit means that something was cut.
                truncated = True
                break
            item = {"page": i + 1,
                    "bbox_mm": [round(v / MM_TO_PT, 1) for v in hit["rect"]],
                    "text": hit["text"]}
            if context:
                item["context"] = hit["context"]
            hits.append(item)
        if truncated:
            break
    doc.close()
    result: dict = {"path": str(path), "count": len(hits), "hits": hits}
    if truncated:
        result["truncated"] = True
    return result


def _color_tuple(value) -> tuple | bool:
    """``(r, g, b)`` in 0..1 for PyMuPDF, or ``False`` for "no fill"."""
    if value is None or str(value).strip().lower() in ("", "none", "transparent"):
        return False
    hexpart = _hex_color(value)
    return tuple(int(hexpart[k:k + 2], 16) / 255 for k in (0, 2, 4))


def redact(path: str | Path, out: str | Path, *, text: str | None = None,
           pages=None, rect_mm=None, fill="ffffff") -> dict:
    """Permanently remove text (by content) or everything in a box.

    Removing text by content only touches the characters found; images and
    line art are left alone.  A box (``rect_mm``) removes everything drawn
    inside it, as a true black-out box should.  ``fill`` is the colour of the
    box left behind, or ``"none"``.
    """
    if not text and rect_mm is None:
        raise PdfError("redact needs text or rect_mm")
    fill_color = _color_tuple(fill)
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    hits = 0
    for i in indexes:
        page = doc[i]
        if rect_mm is not None:
            if len(rect_mm) != 4:
                raise PdfError("rect_mm must be [x0, y0, x1, y1]")
            x0, y0, x1, y1 = [float(v) * MM_TO_PT for v in rect_mm]
            rects = [pymupdf.Rect(x0, y0, x1, y1)]
        else:
            rects = []
            for hit in _find_rects(page, text):
                rect = +hit["rect"]
                # Back off a little on each side: Word reports wide glyph
                # boxes for bold text, and a neighbour must not be hit.
                dx = min(0.8, rect.width / 4)
                rects.append(pymupdf.Rect(rect.x0 + dx, rect.y0, rect.x1 - dx, rect.y1))
        for rect in rects:
            page.add_redact_annot(rect, fill=fill_color)
        if rects:
            if rect_mm is None:
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                                      graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            else:
                page.apply_redactions()
            hits += len(rects)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "redacted": hits}


def highlight(path: str | Path, out: str | Path, *, text: str, pages=None,
              color: str = "FFF176", opacity: float = 1.0) -> dict:
    """Mark every occurrence of *text* with a highlighter annotation."""
    stroke = _color_tuple(color)
    if stroke is False:
        raise PdfError("highlight needs a colour")
    opacity = float(opacity)
    if not 0 < opacity <= 1:
        raise PdfError("opacity must be greater than 0 and at most 1")
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    count = touched = 0
    for i in indexes:
        page = doc[i]
        rects = [hit["rect"] for hit in _find_rects(page, text)]
        if not rects:
            continue
        annot = page.add_highlight_annot([rect.quad for rect in rects])
        annot.set_colors(stroke=stroke)
        annot.set_opacity(opacity)
        annot.update()
        count += len(rects)
        touched += 1
    if not count:
        doc.close()
        raise PdfError(f"nothing matched {text!r}; see 'virasta pdf search'")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    return {"path": str(out), "count": count, "pages": touched}


# ---------------------------------------------------------------------------
# Rendering pages to images
# ---------------------------------------------------------------------------

IMAGE_FORMATS = ("png", "jpg", "ppm", "pgm", "pbm", "pam")


def render(path: str | Path, out: str | Path, *, pages=None, dpi: float = 96.0,
           zoom: float | None = None, fmt: str = "png",
           quality: int = 95) -> dict:
    """Rasterise pages so they can be looked at (one image file per page).

    ``out`` is a directory, or an image file name when exactly one page is
    selected.  Files in a directory are named ``<stem>_p<N>.<fmt>``.
    """
    fmt = fmt.lower().lstrip(".")
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in IMAGE_FORMATS:
        raise PdfError("format must be one of " + ", ".join(IMAGE_FORMATS))
    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    out = Path(out)
    suffix = out.suffix.lower().lstrip(".")
    if suffix == "jpeg":
        suffix = "jpg"
    to_file = suffix in IMAGE_FORMATS
    if to_file and len(indexes) != 1:
        doc.close()
        raise PdfError(f"{len(indexes)} pages were selected but {out.name} is a single "
                       "file; pass a directory, or one page with --pages")
    if not to_file:
        out.mkdir(parents=True, exist_ok=True)
    elif not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    if to_file:
        fmt = suffix
    # PyMuPDF's set_dpi() only accepts integers, and so does get_pixmap().
    dpi = int(round(dpi)) if dpi else 72
    matrix = pymupdf.Matrix(zoom, zoom) if zoom else None
    effective_dpi = int(round(72.0 * zoom)) if zoom else dpi
    width = len(str(doc.page_count))
    files: list[str] = []
    size: list[int] = []
    for i in indexes:
        # Only one of the two: PyMuPDF lets dpi win over matrix when both are given.
        pix = doc[i].get_pixmap(matrix=matrix) if zoom else doc[i].get_pixmap(dpi=dpi)
        if to_file:
            target = out
        else:
            target = out / f"{Path(path).stem}_p{i + 1:0{width}d}.{fmt}"
        pix.set_dpi(effective_dpi, effective_dpi)
        pix.save(str(target), jpg_quality=quality)
        size = [pix.width, pix.height]
        files.append(str(target))
    doc.close()
    return {"path": str(out), "files": files, "count": len(files), "px": size}


# ---------------------------------------------------------------------------
# Writing text into an existing PDF
# ---------------------------------------------------------------------------


def _font_css_and_archive(font: str | None):
    from . import fonts as fontlib
    family = fontlib.canonical_family(font)
    files = fontlib.resolve_font_files(family)
    reg = files.get("regular")
    bold = files.get("bold")
    if not reg:
        files = fontlib.bundled_font_files("Vazirmatn")
        reg = files.get("regular")
        bold = files.get("bold")
        family = "Vazirmatn"
    if not reg:
        raise PdfError("no usable font found for stamping text")
    folder = os.path.dirname(reg)
    css = ("@font-face{font-family:WPDF;src:url(%s);}"
           % os.path.basename(reg))
    if bold:
        css += ("@font-face{font-family:WPDF;font-weight:bold;src:url(%s);}"
                % os.path.basename(bold))
    css += ("*{font-family:WPDF;margin:0;padding:0;}"
            "body{font-size:12pt;}")
    return css, pymupdf.Archive(folder), family


def stamp_text(path: str | Path, out: str | Path, text: str, *,
               page: int | str = 1, x_mm: float | None = None,
               y_mm: float | None = None, width_mm: float | None = None,
               height_mm: float | None = None, font: str | None = None,
               size_pt: float = 12.0, color: str = "000000",
               align: str = "right", direction: str = "auto",
               opacity: float = 1.0) -> dict:
    """Write text on top of page(s), shaped correctly for Persian.

    ``text`` may contain line breaks.  Without ``height_mm`` the box hugs the
    text and as many lines are used as the width allows; with it, the box has
    that height and a single line sits centred in it.  Text that does not fit
    a fixed box is scaled down, which is reported in ``warnings``.
    """
    doc = _open(path)
    indexes = parse_pages(page, doc.page_count)
    if direction == "auto":
        direction = detect_direction(text, default="ltr")
    if font is None and not has_rtl(text):
        # Text without a Persian letter gets the bundled Vazirmatn, which has
        # real Latin digits (legacy fonts like B Nazanin draw "1" like "۱").
        font = "Vazirmatn"
    css_base, archive, family = _font_css_and_archive(font)
    html = (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace("\r\n", "\n").replace("\n", "<br>"))
    page_obj = doc[indexes[0]]
    pw = page_obj.rect.width / MM_TO_PT
    if x_mm is None:
        x_mm = 15
    if width_mm is None:
        width_mm = pw - x_mm - 15
    if y_mm is None:
        y_mm = 10
    text_color = color.lstrip("#")
    # MuPDF's Story engine resolves text-align against the block direction, so
    # in an RTL block "left" lands on the physical right.  Translate the
    # caller's *visual* alignment into what Story expects.
    css_align = align
    if direction == "rtl" and align == "left":
        css_align = "right"
    elif direction == "rtl" and align == "right":
        css_align = "left"

    def stylesheet(line_height: str) -> str:
        return css_base + (
            f"*{{direction:{'rtl' if direction == 'rtl' else 'ltr'};"
            f"text-align:{css_align};color:#{text_color};font-size:{size_pt:g}pt;"
            f"line-height:{line_height};}}")

    leading = f"{size_pt * 1.35:g}pt"
    if height_mm is None:
        # Measure once on a scratch page of the same size: what the text does
        # not use of a full-height box is its own height.
        scratch = pymupdf.open()
        probe_page = scratch.new_page(width=page_obj.rect.width,
                                      height=page_obj.rect.height)
        probe = pymupdf.Rect(x_mm * MM_TO_PT, 0, (x_mm + width_mm) * MM_TO_PT,
                             page_obj.rect.height - 1)
        spare, _scale = probe_page.insert_htmlbox(probe, html, css=stylesheet(leading),
                                                  archive=archive)
        scratch.close()
        height_mm = max(size_pt / 72.0 * 25.4 * 1.2,
                        (page_obj.rect.height - 1 - spare) / MM_TO_PT + 1.0)
        line_height = leading
    else:
        line_height = leading if "\n" in text else f"{height_mm:g}mm"
    rect = pymupdf.Rect(x_mm * MM_TO_PT, y_mm * MM_TO_PT,
                        (x_mm + width_mm) * MM_TO_PT,
                        (y_mm + height_mm) * MM_TO_PT)
    css = stylesheet(line_height)
    warnings: list[str] = []
    for i in indexes:
        _spare, scale = doc[i].insert_htmlbox(rect, html, css=css, archive=archive,
                                              overlay=True, opacity=opacity)
        if scale < 0.999:
            warnings.append(f"page {i + 1}: text was scaled to {scale:.0%} to fit "
                            f"its box; give the stamp more width or height")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()
    result = {"path": str(out), "pages_touched": len(indexes), "font": family,
              "height_mm": round(height_mm, 1)}
    if warnings:
        result["warnings"] = warnings
    return result


def add_page_numbers(path: str | Path, out: str | Path, *,
                     format: str = "{page} / {total}", digits: str = "fa",
                     position: str = "footer", align: str = "center",
                     size_pt: float = 9.0, color: str = "666666",
                     font: str | None = None, show_on_first_page: bool = True,
                     browser: str | None = None) -> dict:
    doc = _open(path)
    count = doc.page_count
    first = doc[0]
    width_mm = first.rect.width / MM_TO_PT
    height_mm = first.rect.height / MM_TO_PT
    doc.close()

    spec_dict = {
        "page": {"width_mm": width_mm, "height_mm": height_mm,
                 "margins_mm": {"top": 20, "bottom": 20, "left": 15, "right": 15}},
        "defaults": {"font": font or "Vazirmatn"},
        "page_numbers": {"enabled": True, "format": format, "digits": digits,
                         "position": position, "align": align,
                         "size_pt": size_pt, "color": color,
                         "show_on_first_page": show_on_first_page},
        "blocks": [{"type": "paragraph", "text": ""}],
    }
    spec = parse_spec(spec_dict)
    exe = find_browser(browser)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copyfile(path, out)
    _composite_chrome(out, spec, count, exe)
    return {"path": str(out), "pages": count}


# ---------------------------------------------------------------------------
# Watermarks
# ---------------------------------------------------------------------------

_HEX_COLOR_RE = re.compile(r"^(?:#|0x)?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def _hex_color(value, default: str = "808080") -> str:
    if value is None:
        return default
    match = _HEX_COLOR_RE.match(str(value).strip())
    if not match:
        raise PdfError(f"invalid colour {value!r}; use '#RRGGBB'")
    hexpart = match.group(1)
    if len(hexpart) == 3:
        hexpart = "".join(c * 2 for c in hexpart)
    return hexpart.lower()


def _set_form_opacity(doc, xref: int, opacity: float) -> None:
    """Give an embedded Form XObject a constant alpha.

    ``show_pdf_page`` places the sheet as a Form XObject.  Wrapping its
    content stream in ``q /WMGS gs … Q`` with an ``ExtGState`` that carries
    ``/ca`` makes everything it draws translucent, without rasterising it.
    """
    gs = f"<< /Type /ExtGState /ca {opacity:g} /CA {opacity:g} >>"
    res_type, res_value = doc.xref_get_key(xref, "Resources")
    if res_type == "xref":
        doc.xref_set_key(int(res_value.split()[0]), "ExtGState/WMGS", gs)
    else:
        doc.xref_set_key(xref, "Resources/ExtGState/WMGS", gs)
    stream = doc.xref_stream(xref)
    doc.update_stream(xref, b"q /WMGS gs\n" + stream + b"\nQ")


def watermark(path: str | Path, out: str | Path, *, text: str | None = None,
              image=None, pages=None, position: str = "diagonal",
              angle: float = -45.0, size_pt: float | None = None,
              color: str = "808080", opacity: float = 0.15,
              width_mm: float | None = None, height_mm: float | None = None,
              font: str | None = None, browser: str | None = None) -> dict:
    """Put a translucent text or image watermark on the selected pages.

    The watermark is laid out by the browser engine on a transparent sheet
    the size of the page, so Persian text is shaped and stays selectable, and
    it is composited with a constant alpha so the page content shows through.
    """
    if bool(text) == bool(image):
        raise PdfError("watermark needs exactly one of text or image")
    if position not in WATERMARK_POSITIONS:
        raise PdfError(f"position must be one of {', '.join(WATERMARK_POSITIONS)}")
    opacity = float(opacity)
    if not 0 < opacity <= 1:
        raise PdfError("opacity must be greater than 0 and at most 1")
    if image is not None and not isinstance(image, (bytes, bytearray)):
        image = Path(image)
        if not image.exists():
            raise PdfError(f"no such image: {image}")
        image = image.read_bytes()
    text_color = _hex_color(color)
    size = float(size_pt) if size_pt else (20.0 if position == "tile" else 48.0)
    if size <= 0:
        raise PdfError("size_pt must be positive")

    doc = _open(path)
    indexes = parse_pages(pages, doc.page_count)
    # One sheet per distinct page size keeps every watermark proportional.
    groups: dict[tuple[float, float], list[int]] = {}
    for i in indexes:
        rect = doc[i].rect
        key = (round(rect.width / MM_TO_PT, 1), round(rect.height / MM_TO_PT, 1))
        groups.setdefault(key, []).append(i)

    exe = find_browser(browser)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    touched = 0
    with tempfile.TemporaryDirectory(prefix="virasta-wm-") as tmp:
        for n, (key, members) in enumerate(groups.items()):
            html = render_watermark_html(
                key[0], key[1], text=text, image=image, position=position,
                angle=angle, size_pt=size, color=text_color,
                width=width_mm, height=height_mm, font=font)
            sheet_path = Path(tmp) / f"sheet{n}.pdf"
            html_to_pdf(html, sheet_path, browser=exe)
            # Open from memory: the target document keeps a reference to
            # every sheet it embeds until it is saved, which on Windows
            # would keep the file locked when the temporary folder goes.
            sheet = pymupdf.open(stream=sheet_path.read_bytes(), filetype="pdf")
            alpha_done: set[int] = set()
            try:
                for i in members:
                    page = doc[i]
                    if page.rotation:
                        # ``page.rect`` is the visual size, but drawing
                        # happens in unrotated space: place the sheet on the
                        # unrotated page and turn it with the page so it
                        # reads upright on screen.
                        target = page.rect * page.derotation_matrix
                        xref = page.show_pdf_page(target, sheet, 0,
                                                  overlay=True,
                                                  rotate=page.rotation)
                    else:
                        xref = page.show_pdf_page(page.rect, sheet, 0,
                                                  overlay=True)
                    if opacity < 1 and xref not in alpha_done:
                        # The form is shared by every page that shows it.
                        alpha_done.add(xref)
                        _set_form_opacity(doc, xref, opacity)
                    touched += 1
            finally:
                sheet.close()
        doc.save(str(out), garbage=3, deflate=True)
        doc.close()
    return {"path": str(out), "pages_touched": touched,
            "kind": "text" if text else "image",
            "position": position, "opacity": opacity}


# ---------------------------------------------------------------------------
# PDF forms
# ---------------------------------------------------------------------------

_WIDGET_KINDS = {
    pymupdf.PDF_WIDGET_TYPE_BUTTON: "button",
    pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "choice",
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: "choice",
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "signature",
    pymupdf.PDF_WIDGET_TYPE_TEXT: "text",
    pymupdf.PDF_WIDGET_TYPE_UNKNOWN: "unknown",
}


def _rect_mm(rect) -> list[float]:
    return [round(rect.x0 * 25.4 / 72.0, 1),
            round(rect.y0 * 25.4 / 72.0, 1),
            round(rect.x1 * 25.4 / 72.0, 1),
            round(rect.y1 * 25.4 / 72.0, 1)]


def _button_states(widget) -> list[str]:
    try:
        states = widget.button_states()
    except Exception:
        return []
    normal = (states or {}).get("normal") or []
    return [str(state) for state in normal]


def _on_state(widget) -> str | None:
    try:
        state = widget.on_state()
    except Exception:
        state = None
    if state and state != "Off":
        return str(state)
    for state in _button_states(widget):
        if state != "Off":
            return state
    return None


def _widget_info(widget, page_no: int) -> dict:
    kind = _WIDGET_KINDS.get(int(widget.field_type or 0), "unknown")
    title = getattr(widget, "field_label", None) or None
    info: dict = {
        "name": widget.field_name or "",
        "type": kind,
        "page": page_no,
        "rect_mm": _rect_mm(widget.rect),
    }
    if title:
        info["label"] = title
    flags = int(widget.field_flags or 0)
    if flags & pymupdf.PDF_FIELD_IS_REQUIRED:
        info["required"] = True
    if flags & pymupdf.PDF_FIELD_IS_READ_ONLY:
        info["read_only"] = True
    if flags & pymupdf.PDF_FIELD_IS_NO_EXPORT:
        info["no_export"] = True
    if kind == "text":
        info["value"] = widget.field_value or ""
        if flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE:
            info["multiline"] = True
        if flags & pymupdf.PDF_TX_FIELD_IS_PASSWORD:
            info["password"] = True
        maxlen = int(getattr(widget, "text_maxlen", 0) or 0)
        if maxlen > 0:
            info["max_length"] = maxlen
    elif kind == "checkbox":
        states = _button_states(widget)
        on_state = _on_state(widget) or "Yes"
        value = widget.field_value
        checked = value not in (None, "", "Off")
        if not states:
            states = ["Off", on_state]
        info["value"] = checked
        info["on_state"] = on_state
        info["states"] = states
    elif kind == "radio":
        states = _button_states(widget)
        on_state = _on_state(widget)
        value = widget.field_value
        checked = value not in (None, "", "Off")
        info["value"] = (on_state or value) if checked else ""
        info["on_state"] = on_state
        info["states"] = states
    elif kind == "choice":
        choices = list(widget.choice_values or [])
        info["value"] = widget.field_value or ""
        info["choices"] = [str(choice) for choice in choices]
        info["editable"] = bool(flags & pymupdf.PDF_CH_FIELD_IS_EDIT)
        if widget.field_type == pymupdf.PDF_WIDGET_TYPE_LISTBOX:
            info["listbox"] = True
    elif kind == "button":
        info["caption"] = widget.field_value or ""
    return info


def list_forms(path: str | Path) -> dict:
    """List the interactive form fields (widgets) of a PDF."""
    doc = _open(path)
    if doc.needs_pass:
        doc.close()
        raise PdfError(f"{path} is password-protected; run 'virasta pdf decrypt' first")
    fields: list[dict] = []
    try:
        for pno, page in enumerate(doc, 1):
            for widget in page.widgets() or []:
                fields.append(_widget_info(widget, pno))
        is_form = bool(doc.is_form_pdf)
    finally:
        doc.close()
    names = sorted({field["name"] for field in fields if field.get("name")})
    return {
        "path": str(path),
        "is_form": is_form,
        "count": len(fields),
        "names": names,
        "fields": fields,
    }


def _parse_checkbox_value(widget, value, name: str) -> str:
    if isinstance(value, bool):
        wanted = value
    elif isinstance(value, (int, float)) and value in (0, 1):
        wanted = bool(value)
    elif isinstance(value, str):
        states = _button_states(widget)
        if value in states:
            return value
        low = value.strip().lower()
        if low in ("true", "yes", "on", "1", "checked", "x"):
            wanted = True
        elif low in ("false", "no", "off", "0", "", "unchecked"):
            wanted = False
        else:
            on_state = _on_state(widget) or "Yes"
            listed = ", ".join(states or ["Off", on_state])
            raise PdfError(
                f"field {name!r} is a checkbox: give true/false, or one of "
                f"its states ({listed})")
    else:
        raise PdfError(f"field {name!r} is a checkbox: give true or false")
    if wanted:
        return _on_state(widget) or "Yes"
    return "Off"


def fill_form(path: str | Path, out: str | Path, data: dict, *,
              flatten: bool = False) -> dict:
    """Fill PDF form fields from *data* and write the result to *out*.

    Keys are field names; values depend on the field type: text takes a
    string, checkboxes take true/false (or a state name), radio groups take a
    state name and choices take one of their options.  With *flatten* the
    widgets are baked into page content so the values can no longer be edited.
    """
    if not isinstance(data, dict):
        raise PdfError("form data must be a JSON object of field name -> value")
    doc = _open(path)
    if doc.needs_pass:
        doc.close()
        raise PdfError(f"{path} is password-protected; run 'virasta pdf decrypt' first")

    grouped: dict[str, list[tuple[int, object]]] = {}
    try:
        for pno, page in enumerate(doc, 1):
            for widget in page.widgets() or []:
                grouped.setdefault(widget.field_name or "", []).append((pno, widget))
        available = sorted(name for name in grouped if name)
        missing = sorted(key for key in data if key not in grouped)
        if missing:
            raise PdfError(
                "unknown form field(s): " + ", ".join(repr(k) for k in missing)
                + ("; available fields: " + ", ".join(repr(n) for n in available)
                   if available else "; this PDF has no form fields"))

        filled: list[dict] = []
        for name, value in data.items():
            entries = grouped[name]
            kinds = {_WIDGET_KINDS.get(int(w.field_type or 0), "unknown")
                     for _, w in entries}
            if len(kinds) != 1:
                raise PdfError(f"field {name!r} has mixed widget types: {sorted(kinds)}")
            kind = kinds.pop()
            if kind in ("button", "signature", "unknown"):
                raise PdfError(
                    f"field {name!r} is a {kind} and cannot be filled; "
                    "fillable fields are text, checkbox, radio and choice")
            for pno, widget in entries:
                if kind == "text":
                    if isinstance(value, (dict, list)):
                        raise PdfError(f"field {name!r} is a text field: give a string")
                    text = "" if value is None else (
                        "true" if value is True else
                        "false" if value is False else str(value))
                    maxlen = int(getattr(widget, "text_maxlen", 0) or 0)
                    if maxlen > 0 and len(text) > maxlen:
                        raise PdfError(f"field {name!r} allows at most {maxlen} characters")
                    widget.field_value = text
                    widget.update()
                elif kind == "checkbox":
                    widget.field_value = _parse_checkbox_value(widget, value, name)
                    widget.update()
                elif kind == "radio":
                    if isinstance(value, bool):
                        selected = (_on_state(widget) or "") if value else ""
                    else:
                        selected = "" if value is None else str(value)
                    if selected in ("", "Off"):
                        widget.field_value = "Off"
                    else:
                        states = _button_states(widget)
                        allowed = [s for s in states if s != "Off"]
                        if selected not in states and selected not in allowed:
                            raise PdfError(
                                f"field {name!r} is a radio group: give one of "
                                + ", ".join(repr(s) for s in allowed))
                        widget.field_value = selected if selected in states else "Off"
                    widget.update()
                elif kind == "choice":
                    if isinstance(value, (dict, list)):
                        raise PdfError(
                            f"field {name!r} is a choice field: give one option")
                    text = "" if value is None else str(value)
                    choices = [str(c) for c in (widget.choice_values or [])]
                    if choices and text and text not in choices:
                        editable = bool(int(widget.field_flags or 0)
                                        & pymupdf.PDF_CH_FIELD_IS_EDIT)
                        if not editable:
                            raise PdfError(
                                f"field {name!r}: {text!r} is not an option; "
                                "choices: " + ", ".join(repr(c) for c in choices))
                    widget.field_value = text
                    widget.update()
            filled.append({
                "name": name,
                "type": kind,
                "page": entries[0][0],
                "value": (bool(value) if kind == "checkbox" and
                          not isinstance(value, str) else
                          _widget_info(entries[0][1], entries[0][0]).get("value")),
            })

        if flatten:
            doc.bake(annots=False, widgets=True)
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        same = out_path.resolve() == Path(path).resolve()
        if same:
            tmp = out_path.with_name(out_path.name + ".virasta-tmp")
            doc.save(str(tmp), garbage=3, deflate=True)
            doc.close()
            import os
            os.replace(tmp, out_path)
        else:
            doc.save(str(out_path), garbage=3, deflate=True)
            doc.close()
    except Exception:
        if not doc.is_closed:
            doc.close()
        raise
    result = {
        "path": str(out_path),
        "filled": len(filled),
        "fields": filled,
        "flattened": bool(flatten),
    }
    if flatten:
        result["remaining"] = 0
    else:
        check = _open(out_path)
        try:
            result["remaining"] = sum(
                1 for page in check for _widget in (page.widgets() or []))
        finally:
            check.close()
    return result
