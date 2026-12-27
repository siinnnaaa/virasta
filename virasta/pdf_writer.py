"""Build PDF files with headless Chrome/Edge.

Why a browser engine?
  * Arabic/Persian shaping and the Unicode bidi algorithm are implemented by
    the same text stack that renders web pages, and are correct for Persian.
  * Chrome writes a real ToUnicode map, so text stays selectable and
    extractable as proper Unicode (unlike many PDF generators that emit Arabic
    presentation forms).
  * CSS gives precise control over page size, margins, tables and images.

Headers, footers and page numbers cannot use CSS margin boxes in Chrome, so
they are rendered on a separate sheet (one page per output page) and
composited into the page margins with PyMuPDF.  This keeps Persian footer text
shaped and selectable as well.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

from .version import __version__
from . import tagging
from .html_render import render_chrome_html, render_html
from .model import DocumentSpec, IndexBlock, marker_anchors, TextBlock, TocBlock, load_spec, parse_spec

MM_TO_PT = 72.0 / 25.4


# ---------------------------------------------------------------------------
# Table of contents / outline helpers (shared with the lite engine)
# ---------------------------------------------------------------------------


def toc_entries(spec: DocumentSpec):
    out = []
    for block in spec.blocks:
        if isinstance(block, TocBlock):
            out.extend(block.entries)
    return out


def heading_list(spec: DocumentSpec):
    """``[(level, title, anchor), ...]`` for PDF bookmarks."""
    out = []
    for block in spec.blocks:
        if isinstance(block, TextBlock) and block.kind == "heading" and block.label:
            title = block.text or "".join(r.text for r in block.runs)
            out.append((min(max(block.level or 1, 1), 6), title, block.label))
    return out


def lite_marker_pages(doc, spec: DocumentSpec) -> dict[str, int]:
    """Map hidden marker anchors to physical pages in a MuPDF Story PDF.

    MuPDF does not keep anchor names; each tiny self-link produces one or
    more link annotations in document order, and the marker order is known
    from the spec (``marker_anchors``).  Returns ``{}`` when the counts do
    not match.
    """
    expected = marker_anchors(spec)
    if not expected:
        return {}
    groups: list[tuple[tuple, int]] = []
    for page_index, page in enumerate(doc):
        for link in page.get_links():
            if link.get("kind") not in (1, 4):
                continue
            target = link.get("page")
            rect = link.get("from")
            if target is None or rect is None:
                continue
            if target != page_index:
                continue
            if getattr(rect, "width", 99) >= 1.0 or getattr(rect, "height", 99) >= 2.5:
                continue
            to = link.get("to")
            key = (target, round(to.y, 1) if to is not None else None,
                   round(to.x, 1) if to is not None else None)
            if groups and groups[-1][0] == key:
                continue
            groups.append((key, target + 1))
    if len(groups) != len(expected):
        return {}
    return {anchor: page for anchor, (_, page) in zip(expected, groups)}


def fill_toc_pages(doc, spec: DocumentSpec, *, lite: bool = False) -> bool:
    """(Re)read the generated PDF and fill TOC and index page numbers.

    Chrome/Chrome-like printers record the anchor id as ``nameddest``; MuPDF
    Story numbers links in document order, so its targets are grouped by
    ``(page, to-point)``.  Returns True when any entry changed.
    """
    entries = toc_entries(spec)
    anchors = [e.anchor for e in entries]
    pages: dict[str, int] = {}
    if lite:
        groups: list[tuple[tuple, int]] = []
        for page_index, page in enumerate(doc):
            for link in page.get_links():
                if link.get("kind") not in (1, 4):
                    continue
                target = link.get("page")
                if target is None or target < 0:
                    continue
                # Skip the tiny self-links of page-section / index markers.
                rect = link.get("from")
                if (rect is not None and target == page_index
                        and getattr(rect, "width", 99) < 1.0
                        and getattr(rect, "height", 99) < 2.5):
                    continue
                to = link.get("to")
                key = (target,
                       round(to.y, 1) if to is not None else None,
                       round(to.x, 1) if to is not None else None)
                if groups and groups[-1][0] == key:
                    continue
                groups.append((key, target + 1))
        if entries and len(groups) == len(anchors):
            pages = {anchor: page for anchor, (_, page) in zip(anchors, groups)}
        pages.update(lite_marker_pages(doc, spec))
    else:
        for page in doc:
            for link in page.get_links():
                name = link.get("nameddest")
                target = link.get("page")
                if name and target is not None and target >= 0 and name not in pages:
                    pages[name] = target + 1
    changed = False
    for entry in entries:
        page = pages.get(entry.anchor)
        if page is not None and entry.page != page:
            entry.page = page
            changed = True
    for block in spec.blocks:
        if not isinstance(block, IndexBlock):
            continue
        for entry in block.entries:
            found = sorted({pages[anchor] for anchor in entry.anchors
                            if anchor in pages})
            if found and found != entry.pages:
                entry.pages = found
                changed = True
    return changed


def heading_pages(doc, spec: DocumentSpec, known: dict[str, int] | None = None
                  ) -> dict[str, int]:
    """Page number of every heading: from links when known, else text search."""
    pages = dict(known or {})
    headings = heading_list(spec)
    missing = [h for h in headings if h[2] not in pages]
    if not missing:
        return pages
    toc_pages: set[int] = set()
    for index, page in enumerate(doc):
        try:
            if any(l.get("kind") in (1, 4) for l in page.get_links()):
                toc_pages.add(index)
        except Exception:
            pass
    flat_pages = []
    for page in doc:
        try:
            text = page.get_text()
        except Exception:
            text = ""
        flat_pages.append(re.sub(r"[\s\u200c]+", "", text))
    start = 0
    for level, title, anchor in headings:
        if anchor in pages:
            continue
        needle = re.sub(r"[\s\u200c]+", "", title)
        if not needle:
            continue
        found = None
        for candidate in (needle, needle[:60], needle[:30]):
            if not candidate:
                continue
            for index in range(start, len(flat_pages)):
                if index in toc_pages:
                    continue
                if candidate in flat_pages[index]:
                    found = index + 1
                    break
            if found:
                break
        if found:
            pages[anchor] = found
            start = found - 1
    return pages


def apply_outline(doc, spec: DocumentSpec, known: dict[str, int] | None = None) -> None:
    """Write PDF bookmarks from the headings when requested."""
    if not (spec.bookmarks or spec.toc):
        return
    headings = heading_list(spec)
    if not headings:
        return
    pages = heading_pages(doc, spec, known)
    outline = []
    for level, title, anchor in headings:
        page = pages.get(anchor)
        if page and 1 <= page <= doc.page_count:
            outline.append([level, title, page])
    if not outline:
        return
    # PyMuPDF requires the first outline entry to be level 1 and no jumps > 1;
    # clamp the levels so a document starting at "##" still gets a bookmark.
    cleaned = []
    previous = 0
    for level, title, page in outline:
        level = max(1, min(level, previous + 1)) if previous else 1
        cleaned.append([level, title, page])
        previous = level
    try:
        doc.set_toc(cleaned)
    except Exception:
        pass


def _save_replace(doc, out_path: Path) -> None:
    tmp = out_path.with_suffix(".saved.pdf")
    doc.save(str(tmp), garbage=3, deflate=True)
    doc.close()
    for attempt in range(10):
        try:
            os.replace(tmp, out_path)
            break
        except PermissionError:
            if attempt == 9:
                raise
            import time
            time.sleep(0.3)

_CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Chromium\Application\chrome.exe",
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
]


class BrowserNotFound(RuntimeError):
    pass


class RenderError(RuntimeError):
    pass


def find_browser(explicit: str | None = None) -> str:
    """Locate a Chromium-based browser usable for headless PDF printing."""
    candidates = []
    env = explicit or os.environ.get("VIRASTA_BROWSER") or os.environ.get("VIRASTA_BROWSER")
    if env:
        candidates.append(env)
    candidates.extend(_CHROME_CANDIDATES)
    for name in ("chrome", "msedge", "chromium", "chrome.exe", "msedge.exe"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for c in candidates:
        if c and Path(c).exists():
            return str(Path(c))
    raise BrowserNotFound(
        "No Chromium browser found. Install Google Chrome or Microsoft Edge, "
        "or set the VIRASTA_BROWSER environment variable to the executable path."
    )


def _run_browser(html_path: Path, out_pdf: Path, browser: str, timeout: int = 120,
                 attempts: int = 3) -> None:
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    last_error = ""
    for attempt in range(attempts):
        workdir = Path(tempfile.mkdtemp(prefix="virasta-chrome-"))
        log_path = workdir / "chrome.log"
        returncode = None
        timed_out = False
        try:
            args = [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-background-networking",
                "--disable-component-update",
                "--disable-sync",
                "--disable-default-apps",
                "--disable-popup-blocking",
                "--mute-audio",
                "--no-pdf-header-footer",
                "--run-all-compositor-stages-before-draw",
                "--virtual-time-budget=20000",
                f"--user-data-dir={workdir}",
                f"--print-to-pdf={out_pdf}",
                html_path.as_uri(),
            ]
            if attempt > 0 and os.name != "nt":
                # GitHub's Ubuntu runners restrict unprivileged user namespaces
                # (AppArmor), so the zygote sandbox can abort Chrome (exit -6,
                # "ZygoteHostImpl::Init").  A retry without the sandbox still
                # prints the local file; the first attempt keeps it enabled.
                args[1:1] = ["--no-sandbox", "--disable-dev-shm-usage"]
            kwargs = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            # Chrome's child processes can keep inherited pipes open after the
            # parent exits; logging to a file avoids a false timeout.
            with open(log_path, "wb") as log:
                try:
                    proc = subprocess.run(args, stdout=log, stderr=log,
                                          timeout=timeout, **kwargs)
                    returncode = proc.returncode
                except subprocess.TimeoutExpired:
                    timed_out = True
        finally:
            try:
                last_error = log_path.read_text(encoding="utf-8",
                                                errors="replace")[-1500:]
            except OSError:
                pass
            shutil.rmtree(workdir, ignore_errors=True)

        if out_pdf.exists() and out_pdf.stat().st_size >= 500:
            return
        try:
            out_pdf.unlink()
        except OSError:
            pass
        if attempt + 1 < attempts:
            import time
            time.sleep(0.4 * (attempt + 1))

    reason = "timed out" if timed_out else f"exit {returncode}"
    raise RenderError(f"browser did not produce a PDF ({reason}). {last_error}")


def html_to_pdf(html: str, out_pdf: str | Path, *, browser: str | None = None,
                timeout: int = 240) -> Path:
    """Render a standalone HTML string to PDF."""
    out_pdf = Path(out_pdf).resolve()
    exe = find_browser(browser)
    with tempfile.TemporaryDirectory(prefix="virasta-html-") as tmp:
        html_path = Path(tmp) / "document.html"
        html_path.write_text(html, encoding="utf-8")
        _run_browser(html_path, out_pdf, exe, timeout=timeout)
    return out_pdf


# ---------------------------------------------------------------------------
# Header / footer compositing
# ---------------------------------------------------------------------------


def _composite_chrome(out_pdf: Path, spec: DocumentSpec, page_count: int,
                      browser: str | None,
                      section_pages: list[int] | None = None) -> bool:
    html = render_chrome_html(spec, page_count, section_pages=section_pages)
    if not html:
        return False
    with tempfile.TemporaryDirectory(prefix="virasta-strip-") as tmp:
        strip_pdf = Path(tmp) / "chrome.pdf"
        html_to_pdf(html, strip_pdf, browser=browser)
        strip_doc = pymupdf.open(str(strip_pdf))
        if strip_doc.page_count < page_count:
            page_count = strip_doc.page_count
        doc = pymupdf.open(str(out_pdf))
        width_pt = spec.page.width_mm * MM_TO_PT
        height_pt = spec.page.height_mm * MM_TO_PT
        top_band = pymupdf.Rect(0, 0, width_pt, spec.page.margins.top * MM_TO_PT)
        bottom_band = pymupdf.Rect(0, height_pt - spec.page.margins.bottom * MM_TO_PT,
                                   width_pt, height_pt)
        has_header = bool(spec.header) or bool(
            spec.page_numbers and spec.page_numbers.enabled
            and spec.page_numbers.position == "header")
        has_footer = bool(spec.footer) or bool(
            spec.page_numbers and spec.page_numbers.enabled
            and spec.page_numbers.position == "footer")

        for i in range(min(page_count, doc.page_count)):
            page = doc[i]
            if has_header and top_band.height > 0:
                page.show_pdf_page(top_band, strip_doc, i, overlay=True, clip=top_band)
            if has_footer and bottom_band.height > 0:
                page.show_pdf_page(bottom_band, strip_doc, i, overlay=True, clip=bottom_band)
        tmp_out = out_pdf.with_suffix(".composited.pdf")
        doc.save(str(tmp_out), garbage=3, deflate=True)
        doc.close()
        strip_doc.close()
    for attempt in range(10):
        try:
            os.replace(tmp_out, out_pdf)
            break
        except PermissionError:
            if attempt == 9:
                raise
            import time
            time.sleep(0.3)
    return True


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _coerce_spec(spec) -> DocumentSpec:
    if isinstance(spec, DocumentSpec):
        return spec
    if isinstance(spec, (str, Path)):
        return load_spec(spec)
    return parse_spec(spec)


def _font_warnings(spec: DocumentSpec) -> list[str]:
    from . import fonts as fontlib
    used: set[str] = {fontlib.canonical_family(spec.defaults.font)}
    for block in spec.blocks:
        from .model import TextBlock, TableBlock
        if isinstance(block, TextBlock):
            if block.font:
                used.add(fontlib.canonical_family(block.font))
            for r in block.runs:
                if r.font:
                    used.add(fontlib.canonical_family(r.font))
        elif isinstance(block, TableBlock) and block.font:
            used.add(fontlib.canonical_family(block.font))
    warnings = []
    # These are the built-in fallbacks of a CSS stack (`Consolas`, `Courier
    # New`, `monospace` for code), not a hard requirement: no warning when the
    # first name of the stack is missing on the machine.
    mono_fallbacks = {"Consolas", "Cascadia Mono", "Courier New"}
    for fam in sorted(used):
        if fam in mono_fallbacks:
            continue
        if not fontlib.is_installed(fam):
            warnings.append(
                f"font '{fam}' is not installed; the PDF will fall back to a "
                f"different typeface for that font")
    return warnings


def build_pdf(spec, out_path: str | Path, *, browser: str | None = None,
              keep_html: str | Path | None = None,
              metadata: bool = True) -> dict:
    """Build a PDF from a document spec and return a report dict."""
    spec = _coerce_spec(spec)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    warnings = _font_warnings(spec)
    warnings.extend(spec.warnings)
    exe = find_browser(browser)
    html = ""
    pages_map: dict[str, int] = {}
    # A TOC needs page numbers, which only exist after a first print: render,
    # read the anchor links back, fill the numbers and render again (at most a
    # few times, until the numbers are stable).
    for _attempt in range(4):
        html = render_html(spec)
        html_to_pdf(html, out_path, browser=exe)
        doc = pymupdf.open(str(out_path))
        if doc.page_count == 0:
            doc.close()
            raise RenderError("the rendered PDF has no pages")
        named: dict[str, int] = {}
        for page in doc:
            for link in page.get_links():
                name = link.get("nameddest")
                target = link.get("page")
                if name and target is not None and target >= 0 and name not in named:
                    named[name] = target + 1
        pages_map = named
        changed = fill_toc_pages(doc, spec, lite=False)
        doc.close()
        if not changed:
            break
    if keep_html:
        Path(keep_html).write_text(html, encoding="utf-8")

    doc = pymupdf.open(str(out_path))
    page_count = doc.page_count
    doc.close()
    if page_count == 0:
        raise RenderError("the rendered PDF has no pages")
    section_pages = None
    if spec.page_sections:
        starts: list[int] = []
        for index in range(len(spec.page_sections)):
            page = pages_map.get(f"__vsec-{index + 1}")
            if page is None:
                break
            starts.append(page)
        if len(starts) == len(spec.page_sections):
            section_pages = starts

    composited = _composite_chrome(out_path, spec, page_count, exe,
                                   section_pages=section_pages)

    doc = pymupdf.open(str(out_path))
    tagged = tagging.is_tagged(doc)
    if metadata:
        meta = {
            "title": spec.meta.get("title", ""),
            "author": spec.meta.get("author", ""),
            "subject": spec.meta.get("subject", ""),
            "keywords": spec.meta.get("keywords", ""),
            "creator": spec.meta.get("creator") or f"virasta {__version__}",
            "producer": f"virasta {__version__} (Chrome print engine)",
        }
        doc.set_metadata(meta)
    apply_outline(doc, spec, pages_map)
    _save_replace(doc, out_path)

    return {
        "path": str(out_path),
        "format": "pdf",
        "pages": page_count,
        "blocks": len(spec.blocks),
        "engine": "native",
        "tagged": tagged,
        "chrome_composited": composited,
        "browser": exe,
        "warnings": warnings,
        "size_bytes": out_path.stat().st_size,
    }
