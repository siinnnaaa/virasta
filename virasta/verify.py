"""Print-readiness checks for a document (``virasta verify``).

The verifier looks at a Markdown/JSON source, a DOCX or a PDF and reports
concrete, fixable problems as compact JSON: blank pages, content that crosses
the printable margins, unembedded fonts, low-resolution or distorted images,
captions separated from their figure, orphaned headings, unresolved references
and text that did not make it into the rendered PDF.  It can also render page
thumbnails and a contact sheet so an agent (or a person) can look at the result
without opening a PDF viewer.

The checks never modify the input and never raise for layout defects; they
return a report with ``issues``.  The CLI decides the exit code (2 when there
are errors, or warnings with ``--strict``).
"""

from __future__ import annotations

import difflib
import io
import json
import re
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from . import md, pdf_tools, tagging
from .docx_reader import read_docx
from .model import (
    AlgorithmBlock,
    DocumentSpec,
    ImageBlock,
    TableBlock,
    TextBlock,
    TocBlock,
    parse_spec,
)
from .pdf_lite import build_pdf_lite
from .pdf_writer import BrowserNotFound, build_pdf
from .refs import caption_text
from .text import collapse_spaces, fold_for_match

PT_PER_MM = 72.0 / 25.4
MM_PER_PT = 25.4 / 72.0
MARGIN_TOL_MM = 2.5

RULES = {
    "blank_page": "page has no text, image or drawing",
    "nearly_blank_page": "page has almost no body content",
    "content_outside_margins": "text, table or image crosses the printable margins",
    "overlapping_text": "two text lines are drawn on top of each other",
    "font_not_embedded": "a font is not embedded in the PDF",
    "low_resolution_image": "an image is placed below 72 dpi",
    "image_stretched": "an image's displayed aspect ratio differs from its pixels",
    "orphan_caption": "a figure caption is on a page without its image",
    "caption_above_image": "a figure caption sits above its image",
    "caption_missing": "a figure/table caption is not in the rendered PDF",
    "orphan_heading": "a heading is the last line on its page",
    "image_no_alt": "an image has neither a caption nor alt text",
    "heading_level_skip": "a heading level is skipped",
    "unfilled_placeholder": "an unfilled {{placeholder}} remains",
    "empty_document": "the document has no content",
    "unresolved_reference": "an unknown @label or duplicate label",
    "unresolved_citation": "a citation has no references or missing key",
    "invalid_doi": "a reference DOI is malformed",
    "bibtex_missing_field": "a reference is missing a required BibTeX field",
    "duplicate_citation_key": "the same citation key appears twice in the .bib file",
    "uncited_reference": "a reference in the bibliography is never cited",
    "doi_unresolved": "a DOI did not resolve (online --check-doi)",
    "equation_fallback": "an equation was written as text",
    "spec_warning": "a warning from document resolution",
    "text_missing_in_pdf": "source words were not found in the extracted PDF text",
    "pdf_not_tagged": "the PDF has no tagged structure tree for screen readers",
}

#: Required BibTeX fields per entry type; each tuple is an "any of" group.
_BIB_REQUIRED: dict[str, tuple[tuple[str, ...], ...]] = {
    "article": (("author",), ("title",), ("journal", "journaltitle"),
                ("year", "date")),
    "book": (("author", "editor"), ("title",), ("publisher",), ("year", "date")),
    "booklet": (("title",),),
    "inbook": (("author", "editor"), ("title",),
               ("chapter", "pages"), ("publisher",), ("year", "date")),
    "incollection": (("author",), ("title",), ("booktitle",),
                     ("publisher",), ("year", "date")),
    "inproceedings": (("author",), ("title",), ("booktitle",), ("year", "date")),
    "conference": (("author",), ("title",), ("booktitle",), ("year", "date")),
    "manual": (("title",),),
    "mastersthesis": (("author",), ("title",), ("school",), ("year", "date")),
    "phdthesis": (("author",), ("title",), ("school",), ("year", "date")),
    "thesis": (("author",), ("title",), ("school", "institution"),
               ("year", "date")),
    "proceedings": (("title",), ("year", "date")),
    "techreport": (("author",), ("title",), ("institution",), ("year", "date")),
    "report": (("author",), ("title",), ("institution",), ("year", "date")),
    "unpublished": (("author",), ("title",), ("note",)),
}

_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_DOI_PREFIX_RE = re.compile(
    r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)

_STANDARD_FONTS = {
    "courier", "courier-bold", "courier-oblique", "courier-boldoblique",
    "helvetica", "helvetica-bold", "helvetica-oblique", "helvetica-boldoblique",
    "times-roman", "times-bold", "times-italic", "times-bolditalic",
    "symbol", "zapfdingbats",
}


# ---------------------------------------------------------------------------
# Loading and rendering the source
# ---------------------------------------------------------------------------


def load_source(source: str | Path) -> tuple[DocumentSpec | None, list[str], str]:
    """``(spec, warnings, kind)`` for a Markdown/JSON/DOCX/PDF path.

    ``spec`` is ``None`` for a PDF.  ``kind`` is ``md``, ``json``, ``docx`` or
    ``pdf``.
    """
    path = Path(source)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return None, [], "pdf"
    if suffix == ".docx":
        try:
            spec = parse_spec(read_docx(path))
        except Exception as exc:
            raise ValueError(f"{source} cannot be read as a Word .docx file ({exc})") from None
        return spec, list(spec.warnings), "docx"
    if suffix == ".json":
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source}: invalid JSON at line {exc.lineno}, "
                             f"column {exc.colno}: {exc.msg}") from None
        spec = parse_spec(raw, source_dir=path.parent)
        return spec, list(spec.warnings), "json"
    if suffix in (".md", ".markdown", ".mdown", ".txt"):
        text = path.read_text(encoding="utf-8-sig")
        spec_dict, warnings = md.markdown_to_spec(text, source_dir=path.parent)
        spec = parse_spec(spec_dict, source_dir=path.parent)
        return spec, list(warnings) + list(spec.warnings), "md"
    raise ValueError(f"{path.name}: expected a .md, .json, .docx or .pdf file")


def render_spec_pdf(spec: DocumentSpec, out: str | Path, *,
                    engine: str = "auto", browser: str | None = None
                    ) -> tuple[str, list[str]]:
    """Render *spec* to a PDF with the chosen engine; return ``(engine, warnings)``."""
    engine = (engine or "auto").lower()
    if engine == "lite":
        build_pdf_lite(spec, out)
        return "lite", []
    if engine == "native":
        build_pdf(spec, out, browser=browser)
        return "native", []
    if engine != "auto":
        raise ValueError("--engine must be 'auto', 'native' or 'lite'")
    try:
        build_pdf(spec, out, browser=browser)
        return "native", []
    except BrowserNotFound:
        build_pdf_lite(spec, out)
        return "lite", [
            "no Chrome/Edge browser was found, so verification used the "
            "browser-free 'lite' rendering engine."
        ]


# ---------------------------------------------------------------------------
# Small text / geometry helpers
# ---------------------------------------------------------------------------


def _norm(value: str) -> str:
    """Fold text for layout matching: no ZWNJ, no spaces, case-folded."""
    return fold_for_match(value).replace("\u200c", "").replace(" ", "")


def _folded_with_spaces(value: str) -> str:
    return fold_for_match(value).replace("\u200c", "")


def _issue(rule: str, severity: str, message: str, *, page: int | None = None,
           **extra) -> dict:
    item = {"rule": rule, "severity": severity, "message": message}
    if page is not None:
        item["page"] = page
    item.update(extra)
    return item


def _page_lines(page) -> list[dict]:
    """Logical-order text lines with bounding boxes: ``[{text, x0, y0, x1, y1}]``.

    PDF stores RTL text in visual order; rebuilding each line from glyph
    clusters (the same method as :func:`pdf_tools.extract_text`) makes
    captions such as «شکل ۱» matchable regardless of the PDF engine.
    """
    raw = page.get_text("rawdict")
    blocks = raw.get("blocks", [])
    page_chars = pdf_tools._chars_of(raw)
    if not page_chars:
        return []
    left = min(c[1] for c in page_chars)
    right = max(c[2] for c in page_chars)
    out: list[dict] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        spans = pdf_tools._block_spans(block)
        if not spans:
            continue
        for row in pdf_tools._spans_rows(spans, left, right):
            text = collapse_spaces("".join(cl["text"] for cl in row)).strip()
            if not text:
                continue
            out.append({
                "text": text,
                "x0": min(cl["x0"] for cl in row),
                "y0": min(cl["y0"] for cl in row),
                "x1": max(cl["x1"] for cl in row),
                "y1": max(cl["y1"] for cl in row),
            })
    return out


def _image_rects(page) -> list[dict]:
    """Placed images on a page: ``[{xref, rect, px_w, px_h}]``."""
    found = []
    seen: set[tuple] = set()
    for info in page.get_images(full=True):
        xref, px_w, px_h = info[0], info[2], info[3]
        try:
            rects = page.get_image_rects(xref)
        except Exception:
            rects = []
        for rect in rects:
            key = (xref, round(rect.x0, 1), round(rect.y0, 1),
                   round(rect.x1, 1), round(rect.y1, 1))
            if key in seen:
                continue
            seen.add(key)
            found.append({"xref": xref, "rect": rect, "px_w": px_w, "px_h": px_h})
    return found


# ---------------------------------------------------------------------------
# Spec checks (before looking at the PDF)
# ---------------------------------------------------------------------------


def _spec_texts(spec: DocumentSpec) -> list[str]:
    """Visible text strings the writers emit for *spec*."""
    texts: list[str] = []
    for block in spec.blocks:
        if isinstance(block, TextBlock):
            texts.append(block.text or "".join(r.text for r in block.runs))
        elif isinstance(block, TableBlock):
            for row in block.rows:
                texts.extend(row)
            if block.caption:
                label, body = caption_text(spec, "table", block.number, block.caption)
                texts.append(f"{label} {body}")
        elif isinstance(block, ImageBlock):
            if block.caption:
                label, body = caption_text(spec, "figure", block.number, block.caption)
                texts.append(f"{label} {body}")
        elif isinstance(block, AlgorithmBlock):
            label, body = caption_text(spec, "algorithm", block.number, block.caption)
            texts.append(f"{label} {body}".strip())
            texts.extend(block.lines)
        elif isinstance(block, TocBlock):
            if block.title:
                texts.append(block.title)
            for entry in block.entries:
                texts.append(entry.title)
    # Metadata (author, subject, description, ...) lives in document properties
    # and is not visible page text; cover titles/authors/abstract are already
    # resolved into ordinary blocks before this check runs.  Counting metadata
    # here reported visible-looking text as "missing from the PDF".
    for value in spec.footnotes.values():
        texts.append(value)
    for hf in (spec.header, spec.footer):
        if hf is not None:
            if hf.text:
                texts.append(hf.text)
            for line in hf.lines:
                if line.text:
                    texts.append(line.text)
    return [t for t in texts if t and t.strip()]


def _spec_warning_issue(message: str) -> dict:
    low = message.lower()
    if "duplicate label" in low or "unknown reference" in low:
        return _issue("unresolved_reference", "error", message)
    if "duplicate citation key" in low:
        return _issue("duplicate_citation_key", "warning", message)
    if "citation" in low:
        return _issue("unresolved_citation", "error", message)
    if "equation" in low:
        return _issue("equation_fallback", "warning", message)
    return _issue("spec_warning", "warning", message)


def normalize_doi(value: str | None) -> str:
    """Return the bare DOI (``10.NNNN/suffix``) or ``""`` when malformed."""
    text = (value or "").strip()
    text = _DOI_PREFIX_RE.sub("", text)
    return text if _DOI_RE.match(text) else ""


def _doi_resolves(doi: str) -> bool | None:
    """HEAD ``https://doi.org/<doi>`` without following the redirect.

    Returns ``True`` when the handle redirects (or answers 2xx), ``False`` on
    HTTP 404 and ``None`` when the network or the server could not decide.
    """
    import urllib.error
    import urllib.parse
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    url = "https://doi.org/" + urllib.parse.quote(doi, safe="/:;()._-")
    request = urllib.request.Request(
        url, method="HEAD", headers={"User-Agent": "virasta/1.0"})
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(request, timeout=8) as response:
            return 200 <= getattr(response, "status", 200) < 400
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400:
            return True
        if exc.code == 404:
            return False
        return None
    except Exception:
        return None


def _reference_issues(spec: DocumentSpec, *, check_doi: bool = False,
                      doi_resolver=None) -> list[dict]:
    issues: list[dict] = []
    cited = set(spec.cited_keys)
    for key in sorted(spec.references):
        entry = spec.references[key]
        etype = (entry.get("type") or "").strip().lower()
        groups = _BIB_REQUIRED.get(etype)
        if groups:
            missing = []
            for group in groups:
                if not any((entry.get(field) or "").strip() for field in group):
                    missing.append(" or ".join(group))
            if missing:
                issues.append(_issue(
                    "bibtex_missing_field", "warning",
                    f"reference '{key}' ({etype}) is missing required field(s): "
                    + ", ".join(missing)))
        if "doi" in entry:
            raw = (entry.get("doi") or "").strip()
            doi = normalize_doi(raw)
            if not doi:
                issues.append(_issue(
                    "invalid_doi", "warning",
                    f"reference '{key}' has an invalid DOI {raw!r}; expected "
                    "10.NNNN/suffix (optionally https://doi.org/...)"))
            elif check_doi:
                resolver = doi_resolver or _doi_resolves
                try:
                    resolved = resolver(doi)
                except Exception:
                    resolved = None
                if resolved is False:
                    issues.append(_issue(
                        "doi_unresolved", "warning",
                        f"reference '{key}' DOI {doi!r} did not resolve online; "
                        "check the DOI or the network"))
        if key not in cited:
            issues.append(_issue(
                "uncited_reference", "warning",
                f"reference '{key}' is in the bibliography but never cited "
                f"with [@{key}] in the text"))
    return issues


def spec_issues(spec: DocumentSpec, spec_warnings: list[str] | None = None, *,
                check_doi: bool = False, doi_resolver=None) -> list[dict]:
    issues: list[dict] = []
    seen_messages: set[str] = set()
    for message in list(spec_warnings or []) + list(spec.warnings):
        if message in seen_messages:
            continue
        seen_messages.add(message)
        issues.append(_spec_warning_issue(message))
    if spec.references:
        issues.extend(_reference_issues(spec, check_doi=check_doi,
                                        doi_resolver=doi_resolver))

    content_blocks = [b for b in spec.blocks
                      if not isinstance(b, (TocBlock,))]
    if not content_blocks:
        issues.append(_issue("empty_document", "error",
                             "the document has no content blocks"))

    prev_level = 0
    placeholder_re = re.compile(r"\{\{[^{}\n]+\}\}")
    for index, block in enumerate(spec.blocks):
        text = ""
        if isinstance(block, TextBlock):
            text = block.text or "".join(r.text for r in block.runs)
            if block.kind == "heading":
                level = max(1, min(6, int(block.level or 1)))
                if prev_level and level > prev_level + 1:
                    issues.append(_issue(
                        "heading_level_skip", "warning",
                        f"heading level jumps from {prev_level} to {level}: "
                        f"{text[:60]!r}", block=index))
                prev_level = level
        elif isinstance(block, TableBlock):
            text = " ".join(cell for row in block.rows for cell in row)
        elif isinstance(block, AlgorithmBlock):
            text = " ".join(block.lines)
        if text:
            match = placeholder_re.search(text)
            if match:
                issues.append(_issue(
                    "unfilled_placeholder", "warning",
                    f"unfilled placeholder {match.group(0)} remains: "
                    "pass --data with its value", block=index))
        if isinstance(block, ImageBlock) and not (block.caption or "").strip() \
                and not (block.alt or "").strip():
            issues.append(_issue(
                "image_no_alt", "warning",
                "image has no caption and no alt text for screen readers",
                block=index))
    return issues


# ---------------------------------------------------------------------------
# PDF checks
# ---------------------------------------------------------------------------


def _pdf_issues(doc, pdf_path: str | Path, spec: DocumentSpec | None, *,
                engine: str | None = None) -> list[dict]:
    issues: list[dict] = []
    if not tagging.is_tagged(doc):
        issues.append(_issue(
            "pdf_not_tagged", "warning",
            "PDF has no tagged structure tree (MarkInfo /Marked true + "
            "StructTreeRoot); use the Chrome engine or keep tagged output on "
            "for screen readers"))
    page_count = doc.page_count
    margins = spec.page.margins if spec is not None else None
    tol = MARGIN_TOL_MM * PT_PER_MM
    margins_known = margins is not None

    font_issues: dict[str, dict] = {}
    text_chars_by_page: list[str] = []
    image_pages: set[int] = set()
    all_page_lines: list[list[dict]] = []

    for pno, page in enumerate(doc, start=1):
        width, height = page.rect.width, page.rect.height
        left = (margins.left if margins_known else 5.0) * PT_PER_MM
        right = (margins.right if margins_known else 5.0) * PT_PER_MM
        top = (margins.top if margins_known else 5.0) * PT_PER_MM
        bottom = (margins.bottom if margins_known else 5.0) * PT_PER_MM
        body_top = top - tol if margins_known else 0.0
        body_bottom = height - bottom + tol if margins_known else height

        lines = _page_lines(page)
        all_page_lines.append(lines)
        images = _image_rects(page)
        if images:
            image_pages.add(pno)
        drawings = []
        try:
            drawings = page.get_drawings()
        except Exception:
            pass

        # -- blank / nearly blank page -------------------------------------
        all_text = "".join("".join(ln["text"].split()) for ln in lines)
        text_chars_by_page.append(all_text)
        body_lines = [ln for ln in lines
                      if ln["y1"] > body_top and ln["y0"] < body_bottom]
        body_text = "".join("".join(ln["text"].split()) for ln in body_lines)
        if not all_text and not images and not drawings:
            issues.append(_issue("blank_page", "error",
                                 "page is completely blank", page=pno))
        elif not images and len(body_text) < 3 and pno < page_count:
            issues.append(_issue("nearly_blank_page", "warning",
                                 "page has almost no body content", page=pno))

        # -- content crossing the printable margins ------------------------
        overflows: list[str] = []
        worst_mm = 0.0
        sample = ""

        def check_box(x0, y0, x1, y1, label: str, vertical: bool):
            nonlocal worst_mm, sample
            amount = 0.0
            side = ""
            if x0 < left - tol:
                amount, side = (left - x0), "left"
            elif x1 > width - right + tol:
                amount, side = (x1 - (width - right)), "right"
            if vertical and margins_known:
                if y0 < top - tol and images:
                    if (top - y0) > amount:
                        amount, side = (top - y0), "top"
                if y1 > height - bottom + tol and images:
                    if (y1 - (height - bottom)) > amount:
                        amount, side = (y1 - (height - bottom)), "bottom"
            if amount > 0:
                mm = amount * MM_PER_PT
                if mm > worst_mm:
                    worst_mm = mm
                    sample = label[:40]
                overflows.append(side)

        for ln in lines:
            check_box(ln["x0"], ln["y0"], ln["x1"], ln["y1"], ln["text"], False)
            if ln["x0"] < -1 or ln["x1"] > width + 1 \
                    or ln["y0"] < -1 or ln["y1"] > height + 1:
                mm = max(-ln["x0"], -ln["y0"], ln["x1"] - width,
                         ln["y1"] - height) * MM_PER_PT
                if mm > worst_mm:
                    worst_mm = mm
                    sample = ln["text"][:40]
                overflows.append("page edge")
        for img in images:
            r = img["rect"]
            check_box(r.x0, r.y0, r.x1, r.y1, "image", True)
        for drawing in drawings:
            r = drawing.get("rect")
            if r is None:
                continue
            # Thin hairlines and full-page backgrounds are not reliable
            # overflow evidence; filled rectangles and table rules are.
            if (r.width < 0.5 and r.height < 0.5):
                continue
            check_box(r.x0, r.y0, r.x1, r.y1, "table/line", False)
        if overflows:
            sides = "/".join(sorted(set(overflows)))
            issues.append(_issue(
                "content_outside_margins", "error",
                f"content extends {worst_mm:.1f} mm past the {sides} margin"
                + (f" (near {sample!r})" if sample else ""),
                page=pno, overflow_mm=round(worst_mm, 1)))

        # -- overlapping text (two lines drawn over each other) -------------
        # The lite engine's text layer merges adjacent wrapped lines into
        # overlapping boxes, so this check is only reliable for Chrome PDFs.
        if (engine or "native") != "lite":
            issues.extend(_overlap_issues(page, pno))

        # -- fonts ----------------------------------------------------------
        try:
            fonts = page.get_fonts(full=True)
        except Exception:
            fonts = []
        for font in fonts:
            ext, basefont = font[1], font[3]
            name = basefont or font[4] or "unknown"
            # Type3 fonts (which Chrome emits for some glyphs) are drawn by
            # procedures inside the PDF itself, so they are always embedded.
            if font[2] == "Type3":
                continue
            if ext and ext.lower() != "n/a":
                continue
            plain = re.sub(r"^[A-Z]{6}\+", "", name).lower()
            standard = plain in _STANDARD_FONTS
            severity = "warning" if standard else "error"
            prev = font_issues.get(name)
            if prev and prev["severity"] == "error":
                continue
            font_issues[name] = _issue(
                "font_not_embedded", severity,
                f"font {name!r} is not embedded in the PDF",
                page=pno)

        # -- images: resolution and distortion ------------------------------
        for img in images:
            r = img["rect"]
            if r.width <= 0.5 or r.height <= 0.5:
                continue
            dpi_x = img["px_w"] / (r.width / 72.0) if r.width else 0
            dpi_y = img["px_h"] / (r.height / 72.0) if r.height else 0
            if min(dpi_x, dpi_y) < 72:
                issues.append(_issue(
                    "low_resolution_image", "warning",
                    f"image is placed at about {min(dpi_x, dpi_y):.0f} dpi "
                    f"({img['px_w']}x{img['px_h']} px in "
                    f"{r.width * MM_PER_PT:.0f}x{r.height * MM_PER_PT:.0f} mm)",
                    page=pno))
            if dpi_x > 0 and dpi_y > 0:
                ratio = max(dpi_x / dpi_y, dpi_y / dpi_x)
                if ratio > 1.05:
                    issues.append(_issue(
                        "image_stretched", "warning",
                        f"image aspect ratio differs by {(ratio - 1) * 100:.0f}% "
                        "from its pixel dimensions", page=pno))

    issues.extend(font_issues.values())

    if spec is not None:
        issues.extend(_layout_issues(doc, spec, image_pages,
                                     text_chars_by_page, all_page_lines, engine))
        issues.extend(_coverage_issues(
            doc, spec, relaxed=(engine or "native") == "lite"))
    return issues


def _overlap_issues(page, page_number: int) -> list[dict]:
    """Warn when two text spans occupy substantially the same box.

    Spans (not merged logical lines) are compared: PyMuPDF merges two lines
    drawn at almost the same baseline into one block, and comparing spans
    still sees that their glyph boxes sit on top of each other.
    """
    spans: list[dict] = []
    try:
        raw = page.get_text("rawdict")
    except Exception:
        return []
    for block in raw.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                chars = span.get("chars") or []
                text = "".join(ch.get("c", "") for ch in chars).strip()
                bbox = span.get("bbox")
                if not text or not bbox:
                    continue
                text = text.replace("\u202a", "").replace("\u202b", "")
                text = text.replace("\u202c", "").replace("\u202d", "")
                text = text.replace("\u202e", "").strip()
                if not text:
                    continue
                origin = span.get("origin") or (bbox[0], bbox[3])
                spans.append({"text": text, "x0": bbox[0], "y0": bbox[1],
                              "x1": bbox[2], "y1": bbox[3],
                              "baseline": origin[1],
                              "size": float(span.get("size") or 1.0)})
    issues: list[dict] = []
    for i, a in enumerate(spans):
        wa = a["x1"] - a["x0"]
        ha = a["y1"] - a["y0"]
        if wa <= 0.5 or ha <= 0.5:
            continue
        for b in spans[i + 1:]:
            wb = b["x1"] - b["x0"]
            hb = b["y1"] - b["y0"]
            if wb <= 0.5 or hb <= 0.5:
                continue
            # Shaped RTL lines contain overlapping sub-spans (ligatures,
            # diacritics) that share the baseline; superscripts/subscripts
            # are deliberately smaller and offset, not colliding text.
            if abs(a["baseline"] - b["baseline"]) < 1.0:
                continue
            if min(a["size"], b["size"]) <= 0.8 * max(a["size"], b["size"]):
                continue
            ox = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
            oy = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
            if ox > 0.35 * min(wa, wb) and oy > 0.35 * min(ha, hb):
                issues.append(_issue(
                    "overlapping_text", "warning",
                    f"text {a['text'][:30]!r} overlaps {b['text'][:30]!r}",
                    page=page_number))
                if len(issues) >= 3:
                    return issues
    return issues


def _layout_issues(doc, spec: DocumentSpec, image_pages: set[int],
                   text_chars_by_page: list[str],
                   per_page: list[list[dict]],
                   engine: str | None = None) -> list[dict]:
    """Caption placement/missing checks and orphan headings."""
    issues: list[dict] = []
    page_count = doc.page_count
    margins = spec.page.margins
    top = margins.top * PT_PER_MM
    bottom = margins.bottom * PT_PER_MM
    # The MuPDF lite engine maps a few shaped glyphs to unrelated Unicode
    # code points in the text layer, so a caption label can arrive with a
    # stray character inside it ("جدول ң ۲").  For lite, accept a line whose
    # first characters contain every token of the label.
    relaxed = (engine or "native") == "lite"

    def find_caption(label: str, body: str) -> list[tuple[int, dict]]:
        label_norm = _norm(label)
        if not label_norm:
            return []
        parts = [_norm(p) for p in label.split() if _norm(p)]
        hits = []
        for index, lines in enumerate(per_page):
            for line in lines:
                norm = _norm(line["text"])
                if norm.startswith(label_norm):
                    hits.append((index + 1, line))
                elif relaxed and parts:
                    # MuPDF may return the lite caption line in visual
                    # (reversed) word order with shaped glyphs, so look for
                    # the label tokens anywhere in the line.
                    if all(part in norm for part in parts):
                        hits.append((index + 1, line))
        return hits

    def caption_present_in_text(label: str, body: str) -> bool:
        needle = _norm(f"{label} {body}")
        if not needle:
            return True
        joined = "".join(_norm(t) for t in text_chars_by_page)
        if needle[:max(8, len(needle) // 2)] in joined:
            return True
        if relaxed:
            parts = [_norm(p) for p in f"{label} {body}".split() if _norm(p)]
            return bool(parts) and all(part in joined for part in parts)
        return False

    for block in spec.blocks:
        if isinstance(block, ImageBlock) and block.caption and block.number:
            label, body = caption_text(spec, "figure", block.number, block.caption)
            hits = find_caption(label, body)
            if not hits:
                if not caption_present_in_text(label, body):
                    issues.append(_issue(
                        "caption_missing", "warning",
                        f"figure caption {label!r} was not found in the PDF text"))
                continue
            good = False
            above = False
            orphan_pages = []
            for pno, line in hits:
                page = doc[pno - 1]
                images = _image_rects(page)
                if not images:
                    orphan_pages.append(pno)
                    continue
                for img in images:
                    r = img["rect"]
                    if line["y0"] >= r.y1 - 3 * PT_PER_MM:
                        good = True
                    elif line["y1"] <= r.y0 + 1:
                        above = True
            if not good:
                if orphan_pages and not above:
                    issues.append(_issue(
                        "orphan_caption", "warning",
                        f"caption {label!r} is on page {orphan_pages[0]} "
                        "without its image (the image is on another page)",
                        page=orphan_pages[0]))
                elif above:
                    issues.append(_issue(
                        "caption_above_image", "warning",
                        f"caption {label!r} appears above its image; figures "
                        "should have the caption below", page=hits[0][0]))
        elif isinstance(block, TableBlock) and block.caption and block.number:
            label, body = caption_text(spec, "table", block.number, block.caption)
            if not find_caption(label, body) and not caption_present_in_text(label, body):
                issues.append(_issue(
                    "caption_missing", "warning",
                    f"table caption {label!r} was not found in the PDF text"))
        elif isinstance(block, AlgorithmBlock) and block.number:
            label, body = caption_text(spec, "algorithm", block.number,
                                       block.caption)
            if not find_caption(label, body) and not caption_present_in_text(label, body):
                issues.append(_issue(
                    "caption_missing", "warning",
                    f"algorithm caption {label!r} was not found in the PDF text"))

    # Orphan headings: a heading that is the last body line of a non-final page.
    body_limit = lambda page: page.rect.height - bottom + 0.5 * PT_PER_MM  # noqa: E731
    for block in spec.blocks:
        if not (isinstance(block, TextBlock) and block.kind == "heading"):
            continue
        title = (block.text or "".join(r.text for r in block.runs)).strip()
        title_norm = _norm(title)
        if not title_norm:
            continue
        for index, lines in enumerate(per_page):
            if index == page_count - 1:
                break
            page = doc[index]
            limit = body_limit(page)
            body_lines = [ln for ln in lines
                          if ln["y0"] > top - 2.5 * PT_PER_MM
                          and ln["y1"] <= limit]
            if not body_lines:
                continue
            match = None
            for line in body_lines:
                norm = _norm(line["text"])
                if norm == title_norm or title_norm in norm and \
                        len(norm) <= len(title_norm) + 8:
                    match = line
                    break
            if match is None:
                continue
            last = max(ln["y1"] for ln in body_lines)
            if match["y1"] >= last - 1.0:
                issues.append(_issue(
                    "orphan_heading", "warning",
                    f"heading {title[:50]!r} is the last line on page "
                    f"{index + 1}; keep it with the following text",
                    page=index + 1))
            break
    return issues


_WORD_RE = re.compile(r"[A-Za-z\u0600-\u06FF][A-Za-z0-9\u0600-\u06FF\u200c]{2,}")


def _coverage_issues(doc, spec: DocumentSpec, *, relaxed: bool = False
                     ) -> list[dict]:
    """Source words that do not appear in the extracted PDF text.

    The lite engine's text layer maps a few shaped Persian glyphs to
    unrelated code points, so for lite a word also counts as found when a
    PDF word is close enough (>= 72% character similarity): dropped content
    still shows up, while glyph corruption alone does not trigger a warning.
    """
    source = "\n".join(_spec_texts(spec))
    tokens = []
    seen = set()
    for match in _WORD_RE.finditer(_folded_with_spaces(source)):
        token = match.group(0).replace("\u200c", "")
        if len(token) < 3 or token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    if len(tokens) < 8:
        return []
    pdf_text = ""
    for page in doc:
        try:
            page_text = pdf_tools._page_logical_text(page)
        except Exception:
            page_text = page.get_text("text")
        pdf_text += "\n" + page_text
    haystack = _folded_with_spaces(pdf_text).replace("\u200c", "").replace(" ", "")
    pdf_words: list[str] = []
    if relaxed:
        pdf_words = [m.group(0).replace("\u200c", "").casefold()
                     for m in _WORD_RE.finditer(_folded_with_spaces(pdf_text))]
    missing = []
    for token in tokens:
        key = token.casefold()
        if key in haystack:
            continue
        if relaxed and pdf_words:
            for word in pdf_words:
                if abs(len(word) - len(key)) > max(2, len(key) // 3):
                    continue
                if difflib.SequenceMatcher(None, key, word).ratio() >= 0.72:
                    break
            else:
                missing.append(token)
            continue
        missing.append(token)
    coverage = 1.0 - (len(missing) / len(tokens))
    if coverage >= 0.85:
        return []
    sample = ", ".join(repr(t) for t in missing[:6])
    return [_issue(
        "text_missing_in_pdf", "warning",
        f"only {coverage * 100:.0f}% of source words were found in the PDF "
        f"text ({len(missing)} missing, e.g. {sample})",
        coverage=round(coverage, 3))]


# ---------------------------------------------------------------------------
# Thumbnails and contact sheet
# ---------------------------------------------------------------------------


def contact_sheet(pdf_path: str | Path, out_path: str | Path, *,
                  dpi: int = 60, columns: int = 4) -> dict:
    """Render every page as small cells of a single contact-sheet PNG."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    dpi = max(1, int(round(dpi)))
    doc = pymupdf.open(str(pdf_path))
    try:
        pages = []
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            image = Image.open(io.BytesIO(pix.tobytes("png")))
            pages.append(image.convert("RGB"))
    finally:
        doc.close()
    if not pages:
        raise ValueError(f"{pdf_path} has no pages")
    cell_w = max(im.width for im in pages)
    cell_h = max(im.height for im in pages)
    label_h = 18
    cols = max(1, min(columns, len(pages)))
    rows = (len(pages) + cols - 1) // cols
    gap = 12
    sheet = Image.new(
        "RGB",
        (cols * cell_w + (cols + 1) * gap,
         rows * (cell_h + label_h) + (rows + 1) * gap),
        (238, 240, 243))
    draw = ImageDraw.Draw(sheet)
    for index, image in enumerate(pages):
        row, col = divmod(index, cols)
        x = gap + col * (cell_w + gap)
        y = gap + row * (cell_h + label_h + gap)
        sheet.paste(image, (x, y))
        draw.rectangle((x, y, x + cell_w - 1, y + cell_h - 1),
                       outline=(180, 184, 190))
        draw.text((x + 4, y + cell_h + 3), f"Page {index + 1}",
                  fill=(70, 74, 80))
    sheet.save(str(out))
    return {"contact_sheet": str(out), "pages": len(pages),
            "size": [sheet.width, sheet.height]}


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def verify_pdf(pdf_path: str | Path, *, spec: DocumentSpec | None = None,
               spec_warnings: list[str] | None = None,
               engine: str | None = None, check_doi: bool = False,
               doi_resolver=None) -> dict:
    """Inspect *pdf_path* (and *spec*, when known) and return a report."""
    issues = (spec_issues(spec, spec_warnings, check_doi=check_doi,
                          doi_resolver=doi_resolver) if spec is not None else [])
    doc = pymupdf.open(str(pdf_path))
    try:
        if doc.is_encrypted and doc.needs_pass:
            raise ValueError(f"{pdf_path} is password-protected; run "
                             "'virasta pdf decrypt' first")
        pages = doc.page_count
        issues.extend(_pdf_issues(doc, pdf_path, spec, engine=engine))
    finally:
        doc.close()
    report, items = _report(issues, pages=pages, engine=engine)
    report["items"] = items
    return report


def _report(issues: list[dict], *, pages: int,
            engine: str | None = None) -> tuple[dict, list[dict]]:
    errors = sum(1 for item in issues if item["severity"] == "error")
    warnings = len(issues) - errors
    report: dict = {
        "pages": pages,
        "issues": len(issues),
        "errors": errors,
        "warnings": warnings,
    }
    if engine:
        report["engine"] = engine
    if issues:
        by_rule: dict[str, int] = {}
        for item in issues:
            by_rule[item["rule"]] = by_rule.get(item["rule"], 0) + 1
        report["by_rule"] = by_rule
    return report, issues


def filter_report(report: dict, ignore: set[str] | None) -> dict:
    """Return a copy of *report* without issues whose rule is in *ignore*."""
    if not ignore:
        return report
    out = dict(report)
    items = [item for item in report.get("items", []) if item["rule"] not in ignore]
    errors = sum(1 for item in items if item["severity"] == "error")
    out["issues"] = len(items)
    out["errors"] = errors
    out["warnings"] = len(items) - errors
    out["items"] = items
    out.pop("by_rule", None)
    if items:
        by_rule: dict[str, int] = {}
        for item in items:
            by_rule[item["rule"]] = by_rule.get(item["rule"], 0) + 1
        out["by_rule"] = by_rule
    return out


def verify_source(source: str | Path | DocumentSpec, *, dest_pdf: str | Path,
                  engine: str = "auto", browser: str | None = None,
                  kind: str | None = None,
                  spec_warnings: list[str] | None = None,
                  check_doi: bool = False, doi_resolver=None) -> dict:
    """Verify a source document, rendering it to *dest_pdf* when needed.

    Returns the full report (including ``items``).  ``kind`` is set by the CLI
    when it already loaded a spec from stdin.
    """
    warnings: list[str] = []
    if isinstance(source, DocumentSpec):
        spec = source
        src_kind = kind or "md"
    else:
        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"no such file: {source}")
        spec, loaded_warnings, src_kind = load_source(path)
        spec_warnings = list(loaded_warnings) + list(spec_warnings or [])

    rendered_engine = None
    if src_kind == "pdf":
        pdf_path = Path(source)
        spec = None
    else:
        assert spec is not None
        pdf_path = Path(dest_pdf)
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        rendered_engine, render_warnings = render_spec_pdf(
            spec, pdf_path, engine=engine, browser=browser)
        warnings.extend(render_warnings)

    report = verify_pdf(
        pdf_path, spec=spec, spec_warnings=spec_warnings,
        engine=rendered_engine or ("pdf" if src_kind == "pdf" else None),
        check_doi=check_doi, doi_resolver=doi_resolver)
    report["source"] = "<spec>" if isinstance(source, DocumentSpec) else str(source)
    if warnings:
        report["warnings"] = warnings
    return report
