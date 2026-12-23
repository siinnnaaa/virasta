"""Convert between DOCX and PDF.

Engines for DOCX -> PDF:

``word``
    Microsoft Word via COM.  Highest fidelity: Word's own layout, embedded
    fonts, headers/footers and field updates (page numbers).  Requires Word.

``native``
    Read the DOCX into a spec and render it with the built-in Chrome PDF
    pipeline.  Works without Office; best for documents produced by this tool.

``lite``
    Read the DOCX into a spec and render it with PyMuPDF's HTML engine:
    no browser and no Word needed, simpler layout (see ``pdf_lite``).

``auto`` picks Word when it is available, otherwise native.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from .docx_reader import read_docx
from .docx_writer import build_docx
from .model import parse_spec
from .pdf_lite import build_pdf_lite
from .pdf_writer import build_pdf


class ConversionError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Word automation
# ---------------------------------------------------------------------------


def word_available() -> bool:
    if os.name != "nt":
        return False
    try:
        import win32com.client  # noqa: F401
    except Exception:
        return False
    try:
        import winreg
        winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application").Close()
        return True
    except OSError:
        return False


def _with_retry(fn, tries: int = 40, delay: float = 0.5):
    import pywintypes
    last = None
    for _ in range(tries):
        try:
            return fn()
        except pywintypes.com_error as exc:
            last = exc
            if exc.hresult != -2147418111:  # call rejected (busy)
                raise
            time.sleep(delay)
    raise last


def word_save_as(src: str | Path, dst: str | Path, file_format: int,
                 timeout: int = 180) -> Path:
    """Let Microsoft Word re-save *src* in the given ``WdSaveFormat``.

    ``16`` is ``.docx`` (``wdFormatXMLDocument``), ``17`` is PDF.  Word is the
    only engine here that can read the legacy binary ``.doc`` format.
    """
    import pythoncom
    import win32com.client

    src = Path(src).resolve()
    dst = Path(dst).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    pythoncom.CoInitialize()
    app = None
    doc = None
    try:
        app = win32com.client.DispatchEx("Word.Application")
        app.Visible = False
        app.DisplayAlerts = 0
        app.AutomationSecurity = 1
        doc = _with_retry(lambda: app.Documents.Open(
            str(src), ReadOnly=True, AddToRecentFiles=False, Visible=False))
        # Refresh TOC / PAGEREF fields before exporting so the PDF shows real
        # page numbers (the DOCX itself also carries w:updateFields for Word).
        try:
            _with_retry(lambda: doc.Repaginate())
            _with_retry(lambda: doc.Fields.Update())
        except Exception:
            pass
        _with_retry(lambda: doc.SaveAs2(str(dst), FileFormat=file_format))
        _with_retry(lambda: doc.Close(False))
        doc = None
        app.Quit()
        app = None
    except Exception as exc:
        raise ConversionError(f"Word conversion failed: {exc}") from exc
    finally:
        try:
            if doc is not None:
                doc.Close(False)
        except Exception:
            pass
        try:
            if app is not None:
                app.Quit()
        except Exception:
            pass
        pythoncom.CoUninitialize()
    if not dst.exists() or dst.stat().st_size < 500:
        raise ConversionError("Word did not produce the output file")
    return dst


def docx_to_pdf_word(src: str | Path, dst: str | Path, timeout: int = 180) -> Path:
    return word_save_as(src, dst, 17, timeout)


# ---------------------------------------------------------------------------
# Native conversion
# ---------------------------------------------------------------------------


def docx_to_pdf_native(src: str | Path, dst: str | Path,
                       browser: str | None = None) -> Path:
    spec = parse_spec(read_docx(src))
    build_pdf(spec, dst, browser=browser)
    return Path(dst)


def docx_to_pdf_lite(src: str | Path, dst: str | Path) -> Path:
    spec = parse_spec(read_docx(src))
    build_pdf_lite(spec, dst)
    return Path(dst)


def _pages_of_pdf(path: str | Path) -> int:
    import pymupdf
    doc = pymupdf.open(str(path))
    n = doc.page_count
    doc.close()
    return n


def convert_file(src: str | Path, dst: str | Path, *,
                 engine: str = "auto", browser: str | None = None) -> dict:
    """Convert *src* to *dst*; format is inferred from the extensions."""
    src = Path(src)
    dst = Path(dst)
    if not src.exists():
        raise ConversionError(f"no such file: {src}")
    s_ext = src.suffix.lower()
    d_ext = dst.suffix.lower()

    if s_ext == d_ext:
        if s_ext == ".docx":
            spec = parse_spec(read_docx(src))
            build_docx(spec, dst)
            return {"path": str(dst), "format": "docx", "engine": "native",
                    "pages": None}
        if s_ext == ".pdf":
            import shutil
            shutil.copyfile(src, dst)
            return {"path": str(dst), "format": "pdf", "engine": "copy",
                    "pages": _pages_of_pdf(dst)}

    if s_ext == ".docx" and d_ext == ".pdf":
        engine = engine.lower()
        if engine not in ("auto", "word", "native", "lite"):
            raise ConversionError("engine must be 'auto', 'word', 'native' or 'lite'")
        if engine == "auto":
            engine = "word" if word_available() else "native"
        if engine == "word":
            if not word_available():
                raise ConversionError("Microsoft Word is not available")
            docx_to_pdf_word(src, dst)
        elif engine == "lite":
            docx_to_pdf_lite(src, dst)
        else:
            docx_to_pdf_native(src, dst, browser=browser)
        return {"path": str(dst), "format": "pdf", "engine": engine,
                "pages": _pages_of_pdf(dst)}

    if s_ext == ".doc" and d_ext in (".docx", ".pdf"):
        # The legacy binary format can only be opened by Word itself.
        if not word_available():
            raise ConversionError("legacy .doc files need Microsoft Word, which is "
                                  "not available; save the file as .docx first")
        word_save_as(src, dst, 16 if d_ext == ".docx" else 17)
        if d_ext == ".pdf":
            return {"path": str(dst), "format": "pdf", "engine": "word",
                    "pages": _pages_of_pdf(dst)}
        return {"path": str(dst), "format": "docx", "engine": "word"}

    if s_ext == ".pdf" and d_ext == ".docx":
        raise ConversionError(
            "PDF -> DOCX is not supported losslessly. Extract the text with "
            "'virasta pdf extract' and rebuild a DOCX from Markdown instead.")

    raise ConversionError(f"unsupported conversion: {s_ext} -> {d_ext}")


def spec_to_any(spec, dst: str | Path, *, browser: str | None = None) -> dict:
    dst = Path(dst)
    if dst.suffix.lower() == ".docx":
        return build_docx(spec, dst)
    if dst.suffix.lower() == ".pdf":
        return build_pdf(spec, dst, browser=browser)
    raise ConversionError("output must end with .docx or .pdf")
