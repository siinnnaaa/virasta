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
import shutil
import subprocess
import tempfile
from pathlib import Path

import pymupdf

from .version import __version__
from .html_render import render_chrome_html, render_html
from .model import DocumentSpec, load_spec, parse_spec

MM_TO_PT = 72.0 / 25.4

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
                      browser: str | None) -> bool:
    html = render_chrome_html(spec, page_count)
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

    html = render_html(spec)
    if keep_html:
        Path(keep_html).write_text(html, encoding="utf-8")

    warnings = _font_warnings(spec)
    exe = find_browser(browser)
    html_to_pdf(html, out_path, browser=exe)

    doc = pymupdf.open(str(out_path))
    page_count = doc.page_count
    doc.close()
    if page_count == 0:
        raise RenderError("the rendered PDF has no pages")

    composited = _composite_chrome(out_path, spec, page_count, exe)

    doc = pymupdf.open(str(out_path))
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
    doc.saveIncr()
    doc.close()

    return {
        "path": str(out_path),
        "format": "pdf",
        "pages": page_count,
        "blocks": len(spec.blocks),
        "engine": "native",
        "chrome_composited": composited,
        "browser": exe,
        "warnings": warnings,
        "size_bytes": out_path.stat().st_size,
    }
