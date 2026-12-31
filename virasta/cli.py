"""Command line interface.

Designed for agents first: every command prints a single compact JSON object to
stdout and exits ``0`` on success, ``2`` on a user/data error (the message says
what to change) and ``1`` on an internal error.  Results go to files; stdout is
only a short summary, so a conversation spends as few tokens as possible.  No
interactive prompts, no colour, UTF-8 everywhere.

``virasta guide`` prints the reference an agent needs (about 120 lines).
"""

from __future__ import annotations

import argparse
import copy
import json
import locale
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path

from . import __version__
from . import fonts as fontlib
from . import md
from . import pdf_edit
from . import pdf_tools
from . import verify as verifylib
from . import templates as templatelib
from . import docx_edit
from . import docx_review
from . import md_writer
from .convert import ConversionError, convert_file, word_available
from .docx_reader import read_docx
from .docx_writer import build_docx
from .model import DocumentSpec, SpecError, parse_spec
from .pdf_lite import build_pdf_lite
from .pdf_writer import BrowserNotFound, RenderError, build_pdf, find_browser

from . import lint as lintlib
from . import mcp as mcp_server

_MARKDOWN_SUFFIXES = (".md", ".markdown", ".mdown", ".txt")


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

_PRETTY = os.environ.get("VIRASTA_PRETTY", "") not in ("", "0", "false", "no")


def _emit(data) -> None:
    if _PRETTY:
        text = json.dumps(data, ensure_ascii=False, indent=2)
    else:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(text + "\n")


def _read_stdin() -> str:
    """All of stdin as text, UTF-8 whatever the console encoding is.

    Windows PowerShell 5.1 pipes a native program the bytes of
    ``$OutputEncoding``; with ``[Text.Encoding]::UTF8`` they start with a byte
    order mark, which ``utf-8-sig`` drops.  Bytes that are not UTF-8 are read
    with the locale encoding.
    """
    stream = sys.stdin
    buffer = getattr(stream, "buffer", None)
    if buffer is None:  # a replaced stream without bytes, as in tests
        return stream.read()
    data = buffer.read()
    for encoding in ("utf-8-sig", locale.getpreferredencoding(False)):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _read_text(value: str, what: str) -> str:
    if value == "-":
        return _check_stdin(_read_stdin(), what)
    path = Path(value)
    if not path.exists():
        raise ValueError(f"{what}: no such file: {value}")
    return path.read_text(encoding="utf-8-sig")


def _check_stdin(text: str, what: str) -> str:
    """Refuse piped text whose non-ASCII characters were lost on the way.

    Windows PowerShell 5.1 encodes what it pipes to a program as ASCII, so
    Persian text silently turns into question marks.  Writing the content to
    a UTF-8 file is the reliable alternative, so say so instead of building a
    document full of "???".
    """
    if re.search(r"\?{3,}", text):
        raise ValueError(
            f"{what}: the text read from stdin contains '???' runs, which means its "
            "non-ASCII characters were lost in the pipe (Windows PowerShell pipes as "
            "ASCII). Run '$OutputEncoding = [Text.Encoding]::UTF8' first, or write "
            "the content to a UTF-8 file and pass the file name instead.")
    if "\ufffd" in text:
        raise ValueError(
            f"{what}: the bytes read from stdin are neither UTF-8 nor "
            f"{locale.getpreferredencoding(False)} text; write the content to a "
            "UTF-8 file and pass the file name instead.")
    return text


def _scalar(raw: str):
    """A ``key=value`` value: JSON when it parses, else the plain string."""
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _pairs(value: str) -> dict | None:
    """``key=value,key=value`` as a dict; ``None`` when *value* is not that form.

    This form survives every shell unchanged, unlike inline JSON in Windows
    PowerShell, which strips the double quotes before the program sees them.
    """
    if not value or value == "-" or value.lstrip()[:1] in ("{", "[") or Path(value).exists():
        return None
    out: dict = {}
    for part in re.split(r"[,\n]+", value):
        if not part.strip():
            continue
        key, sep, raw = part.partition("=")
        if not sep or not key.strip():
            return None
        out[key.strip()] = _scalar(raw)
    return out or None


def _load_data(value: str, what: str):
    """Placeholder values from ``key=value`` pairs, or JSON (file, stdin, inline)."""
    pairs = _pairs(value)
    return pairs if pairs is not None else _load_json(value, what)


def _load_json(value: str, what: str):
    """JSON from a file, from stdin (``-``) or from an inline ``{…}``/``[…]`` string."""
    text = value if value.lstrip()[:1] in ("{", "[") else _read_text(value, what)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        hint = ""
        if "property name" in exc.msg or "Expecting value" in exc.msg:
            hint = (" (quotes were probably removed by the shell: in Windows PowerShell "
                    "send the JSON through stdin with '-', use a file, or pass "
                    "key=value,key=value)")
        raise ValueError(f"{what}: invalid JSON at line {exc.lineno}, column "
                         f"{exc.colno}: {exc.msg}{hint}") from None


def _warn(warnings: list, new) -> None:
    for item in new or ():
        if item not in warnings:
            warnings.append(item)


class ReportedError(ValueError):
    """A verification failure whose JSON report should still be printed."""

    def __init__(self, message: str, payload: dict, error: str = "VerificationFailed"):
        super().__init__(message)
        self.payload = payload
        self.error = error


# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------


def _fill_object(obj, data: dict):
    if isinstance(obj, str):
        return md.fill_placeholders(obj, data)[0]
    if isinstance(obj, list):
        return [_fill_object(item, data) for item in obj]
    if isinstance(obj, dict):
        return {key: _fill_object(value, data) for key, value in obj.items()}
    return obj


def _load_document(source: str, data: dict | None) -> tuple[DocumentSpec, list[str], dict]:
    """``(spec, warnings, spec dict)`` from a Markdown file, a JSON spec or stdin."""
    warnings: list[str] = []
    if source == "-":
        text = _check_stdin(_read_stdin(), "input")
        base_dir = Path.cwd()
        is_json = text.lstrip()[:1] == "{"
    else:
        path = Path(source)
        if not path.exists():
            raise SpecError(f"input file not found: {source}", "input")
        suffix = path.suffix.lower()
        if suffix == ".json":
            is_json = True
        elif suffix in _MARKDOWN_SUFFIXES:
            is_json = False
        else:
            raise ValueError(f"{source.name}: expected a .md Markdown file or a .json spec")
        text = path.read_text(encoding="utf-8-sig")
        base_dir = path.parent
    if is_json:
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source}: invalid JSON at line {exc.lineno}, column "
                             f"{exc.colno}: {exc.msg}") from None
        if data:
            raw = _fill_object(raw, data)
        spec_dict = raw
        spec = parse_spec(raw, source_dir=base_dir)
    else:
        spec_dict, warnings = md.markdown_to_spec(text, source_dir=base_dir, data=data)
        spec = parse_spec(spec_dict, source_dir=base_dir)
    return spec, warnings, spec_dict


def _write_output(spec: DocumentSpec, out: Path, args) -> dict:
    suffix = out.suffix.lower()
    fmt = (args.format or "").lower() or suffix.lstrip(".")
    if fmt == "docx":
        return build_docx(spec, out, embed=not args.no_embed)
    if fmt == "pdf":
        if getattr(args, "tagged", False):
            spec.tagged = True
        engine = (getattr(args, "engine", None) or "auto").lower()
        if engine == "lite":
            return build_pdf_lite(spec, out, keep_html=args.keep_html)
        if engine == "native":
            return build_pdf(spec, out, browser=args.browser, keep_html=args.keep_html)
        if engine != "auto":
            raise ValueError("--engine must be 'auto', 'native' or 'lite'")
        try:
            return build_pdf(spec, out, browser=args.browser, keep_html=args.keep_html)
        except BrowserNotFound:
            # No Chrome/Edge here (a chat sandbox, a server): fall back to the
            # browser-free engine and say so instead of losing the PDF.
            report = build_pdf_lite(spec, out, keep_html=args.keep_html)
            report["warnings"] = [
                "no Chrome/Edge browser was found, so the PDF was made with the "
                "browser-free 'lite' engine (simplified layout: basic tables, "
                "lists and images). Install Chrome or Edge for full fidelity."
            ] + list(report.get("warnings") or [])
            return report
    raise ValueError(f"output must end with .docx or .pdf (or pass --format), got {out.name}")


def _rebased(spec_dict: dict, base_dir, target: Path) -> dict:
    """Copy of *spec_dict* whose image paths work from the folder of *target*.

    A saved spec is meant to be edited and built again, possibly from another
    folder, so its relative image paths are rewritten relative to where the
    spec is written.
    """
    out = copy.deepcopy(spec_dict)
    for block in out.get("blocks", []):
        path = block.get("path") if block.get("type") == "image" else None
        if path and not os.path.isabs(path):
            full = os.path.normpath(os.path.join(str(base_dir), path))
            try:
                path = os.path.relpath(full, str(target.parent))
            except ValueError:          # another drive, on Windows
                path = full
            block["path"] = path.replace("\\", "/")
    return out


def _directory_sources(root: Path) -> list[Path]:
    """Markdown files under *root*, sorted by relative path (hidden skipped)."""
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if path.suffix.lower() not in _MARKDOWN_SUFFIXES:
            continue
        found.append(path)
    return found


def _snapshot_tree(root: Path, out_dir: Path) -> dict[str, tuple[int, int]]:
    """``relative path -> (size, mtime_ns)`` of the inputs that affect builds."""
    resolved_out = out_dir.resolve()
    snap: dict[str, tuple[int, int]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved == resolved_out or resolved_out in resolved.parents:
            continue
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        snap[rel.as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return snap


def _build_directory(source_dir: Path, out_dir: Path, args, *,
                     changed: list[str] | None = None,
                     cycle: int | None = None) -> dict:
    """Build every Markdown file under *source_dir* into *out_dir*."""
    sources = _directory_sources(source_dir)
    if not sources:
        raise ValueError(
            f"{source_dir} contains no Markdown (.md) files to build")
    formats = [args.format] if args.format else ["docx", "pdf"]
    warnings: list[str] = []
    outputs: list[str] = []
    skipped: list[dict] = []
    errors: list[dict] = []
    docs: list[dict] = []

    for src in sources:
        rel = src.relative_to(source_dir)
        rel_posix = rel.as_posix()
        entry: dict = {"src": rel_posix, "out": []}
        try:
            spec, new, _ = _load_document(str(src), None)
            _warn(warnings, [f"{rel_posix}: {item}" for item in new])
            entry["blocks"] = len(spec.blocks)
            pdf_reports: list[dict] = []
            for fmt in formats:
                out = out_dir / rel.with_suffix(f".{fmt}")
                out.parent.mkdir(parents=True, exist_ok=True)
                try:
                    report = _write_output(spec, out, args)
                except BrowserNotFound as exc:
                    skipped.append({"src": rel_posix, "out": str(out),
                                    "reason": str(exc)})
                    continue
                _warn(warnings, [f"{rel_posix}: {item}"
                                 for item in report.get("warnings") or []])
                outputs.append(str(out))
                entry["out"].append(str(out))
                if report.get("format") == "pdf":
                    pdf_reports.append(report)
            if pdf_reports:
                entry["pages"] = pdf_reports[0].get("pages")
                if pdf_reports[0].get("engine"):
                    entry["engine"] = pdf_reports[0]["engine"]
            if entry["out"]:
                docs.append(entry)
            elif skipped:
                entry["skipped"] = True
                docs.append(entry)
        except (SpecError, pdf_tools.PdfError, ConversionError, RenderError,
                ValueError, OSError) as exc:
            errors.append({"src": rel_posix, "error": type(exc).__name__,
                           "message": str(exc)})

    result: dict = {
        "source_dir": str(source_dir),
        "out_dir": str(out_dir),
        "documents": len(sources),
        "built": len([doc for doc in docs if doc.get("out")]),
        "out": outputs,
        "results": docs,
    }
    if changed is not None:
        result["changed"] = changed
    if cycle is not None:
        result["cycle"] = cycle
    if skipped:
        result["skipped"] = skipped
    if errors:
        result["errors"] = errors
    if warnings:
        result["warnings"] = warnings
    return result


def _watch_build(source_dir: Path, out_dir: Path, args, *,
                 interval: float = 2.0, max_cycles: int | None = None):
    """Yield one result per build: initially, then whenever inputs change."""
    previous: dict | None = None
    checks = 0
    cycle = 0
    while True:
        snap = _snapshot_tree(source_dir, out_dir)
        changed: list[str] | None = None
        if previous is not None:
            changed = sorted(
                {key for key in snap
                 if previous.get(key) != snap[key]}
                | {key for key in previous if key not in snap})
        if previous is None or changed:
            cycle += 1
            yield _build_directory(source_dir, out_dir, args,
                                   changed=changed, cycle=cycle)
        previous = snap
        checks += 1
        if max_cycles is not None and checks >= max_cycles:
            return
        time.sleep(max(0.01, interval))


def _cmd_build_directory(args, source_dir: Path) -> dict | None:
    if len(args.out) != 1:
        raise ValueError("building a directory needs exactly one -o OUT_DIR")
    if args.data:
        raise ValueError("--data is for a single Markdown/JSON file, not a "
                         "directory; build the file directly or run build per record")
    if args.save_spec:
        raise ValueError("--save-spec is for a single Markdown/JSON file, not a directory")
    if args.keep_html:
        raise ValueError("--keep-html is for a single file, not a directory")
    out_dir = Path(args.out[0])
    if out_dir.exists() and not out_dir.is_dir():
        raise ValueError(f"{out_dir} exists and is not a directory; pass a folder "
                         "to -o when building a directory")
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.watch:
        interval = max(0.05, float(args.interval))
        try:
            for result in _watch_build(source_dir, out_dir, args,
                                       interval=interval):
                _emit({"ok": True, **result})
                sys.stdout.flush()
        except KeyboardInterrupt:
            pass
        return None
    result = _build_directory(source_dir, out_dir, args)
    if result.get("errors"):
        first = result["errors"][0]
        message = (f"{len(result['errors'])} of {result['documents']} files failed "
                   f"to build; first: {first['src']}: {first['message']}")
        raise ReportedError(message, result, error="BuildFailed")
    if not result["out"]:
        if result.get("skipped"):
            reason = result["skipped"][0]["reason"]
            raise BrowserNotFound(
                f"{reason} You asked for --engine native, which needs Chrome or "
                "Edge. Use --engine lite (or auto) to build a simpler PDF without "
                "a browser, or --format docx.")
        raise ValueError("no outputs were produced; check the source files")
    return result


def cmd_build(args) -> dict:
    if args.spec != "-" and Path(args.spec).is_dir():
        return _cmd_build_directory(args, Path(args.spec))
    data = _load_data(args.data, "--data") if args.data else None
    records = data if isinstance(data, list) else [data or {}]
    if len(records) > 1 and not any(
            "{{" in str(o) for o in args.out):
        raise ValueError("--data with an array builds one document per record; the -o "
                         "paths must tell the records apart with a {{placeholder}}")
    warnings: list[str] = []
    outputs: list[str] = []
    reports: list[dict] = []
    skipped: list[dict] = []
    blocks = None
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("--data records must be JSON objects")
        spec, new, spec_dict = _load_document(args.spec, record or None)
        _warn(warnings, new)
        if args.save_spec:
            if len(records) > 1:
                raise ValueError("--save-spec cannot be combined with a --data array")
            target = Path(args.save_spec)
            target.parent.mkdir(parents=True, exist_ok=True)
            base_dir = Path.cwd() if args.spec == "-" else Path(args.spec).parent
            target.write_text(json.dumps(_rebased(spec_dict, base_dir, target),
                                         ensure_ascii=False, indent=2),
                              encoding="utf-8")
        blocks = len(spec.blocks)
        for raw_out in args.out:
            out = Path(md.fill_placeholders(str(raw_out), record or {})[0])
            if out.parent and not out.parent.exists():
                out.parent.mkdir(parents=True, exist_ok=True)
            try:
                report = _write_output(spec, out, args)
            except BrowserNotFound as exc:
                # No browser here (a chat agent's Python sandbox, a server):
                # the .docx outputs are still worth having, so the PDF is
                # reported as skipped instead of failing the whole command.
                skipped.append({"out": str(out), "reason": str(exc)})
                continue
            _warn(warnings, report.get("warnings"))
            outputs.append(str(out))
            reports.append(report)
    if not outputs:
        raise BrowserNotFound(
            f"{skipped[0]['reason']} You asked for --engine native, which needs "
            "Chrome or Edge. Use --engine lite (or auto) to build a simpler PDF "
            "without a browser, or build the .docx instead (that always works).")
    result: dict = {"out": outputs, "blocks": blocks}
    if len(reports) == 1:
        result["format"] = reports[0]["format"]
    pdfs = [r for r in reports if r.get("format") == "pdf"]
    if len(pdfs) == 1:
        result["pages"] = pdfs[0].get("pages")
        if pdfs[0].get("engine"):
            result["engine"] = pdfs[0]["engine"]
    if len(records) > 1:
        result["documents"] = len(records)
    if skipped:
        result["skipped"] = skipped
        _warn(warnings, ["no PDF was built: there is no Chromium browser in this "
                         "environment. Open the .docx in Word or LibreOffice and "
                         "export it as PDF, or pass --engine lite for a simpler "
                         "browser-free PDF."])
    if warnings:
        result["warnings"] = warnings
    return result


def cmd_read(args) -> dict:
    path = Path(args.input)
    if not path.exists():
        raise ValueError(f"no such file: {args.input}")
    fmt = (getattr(args, "format", None) or "").lower()
    out = Path(args.out) if args.out else None
    if not fmt:
        fmt = "md" if out is not None and out.suffix.lower() in (
            ".md", ".markdown", ".txt") else "json"
    if fmt not in ("json", "md"):
        raise ValueError("--format must be 'json' or 'md'")
    suffix = path.suffix.lower()
    warnings: list[str] = []
    if suffix == ".json":
        try:
            spec = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{args.input}: invalid JSON at line {exc.lineno}, "
                             f"column {exc.colno}: {exc.msg}") from None
        if not isinstance(spec, dict):
            raise ValueError(f"{args.input}: a spec must be a JSON object")
    elif suffix in _MARKDOWN_SUFFIXES:
        spec, warnings = md.markdown_to_spec(
            path.read_text(encoding="utf-8-sig"), source_dir=path.parent)
    else:
        try:
            spec = read_docx(args.input)
        except Exception as exc:
            raise ValueError(f"{args.input} cannot be read as a Word .docx file ({exc}); "
                             "a legacy .doc must be converted first: "
                             "virasta convert in.doc -o out.docx") from None
    if fmt == "md":
        if suffix not in (".json", ".md", ".markdown", ".mdown", ".txt"):
            md_writer.fold_docx_captions(spec)
        asset_dir = f"{out.stem}_assets" if out is not None else None
        markdown, md_warnings, assets = md_writer.spec_to_markdown(
            spec, out_dir=out.parent if out is not None else None,
            source_dir=path.parent, asset_dir=asset_dir)
        warnings.extend(md_warnings)
        report: dict = {"format": "md", "blocks": len(spec.get("blocks") or [])}
        if out is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(markdown, encoding="utf-8")
            report["path"] = str(out)
            if assets:
                report["assets"] = [str(a) for a in assets]
        else:
            report["markdown"] = markdown
        if warnings:
            report["warnings"] = warnings
        return report
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        report = {"path": str(out), "blocks": len(spec["blocks"]), "format": "spec"}
        if warnings:
            report["warnings"] = warnings
        return report
    report = {"format": "spec", "spec": spec, "blocks": len(spec["blocks"])}
    if warnings:
        report["warnings"] = warnings
    return report


def cmd_convert(args) -> dict:
    out = Path(args.out)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    return convert_file(args.input, out, engine=args.engine, browser=args.browser)


# ---------------------------------------------------------------------------
# docx: outline and in-place editing
# ---------------------------------------------------------------------------


def cmd_docx_outline(args) -> dict:
    chars = 0 if args.full else args.chars
    result = docx_edit.outline(args.input, chars=chars)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"path": args.input, "outline": str(out), "blocks": result["blocks"],
                "vars": result.get("vars", [])}
    return result


def cmd_docx_edit(args) -> dict:
    ops: list[dict] = []
    if args.fill:
        ops.append({"fill": _load_data(args.fill, "--fill"), "if_missing": args.if_missing})
    if args.find or args.with_ is not None:
        if args.find is None or args.with_ is None:
            raise ValueError("--find and --with go together")
        ops.append({"replace": {"find": args.find, "with": args.with_, "regex": args.regex,
                                "scope": args.scope}, "if_missing": args.if_missing})
    if args.ops:
        loaded = _load_json(args.ops, "--ops")
        ops.extend(loaded.get("ops", [loaded]) if isinstance(loaded, dict) else loaded)
    if not ops:
        raise ValueError("docx edit needs --ops, --fill or --find/--with "
                         "(see 'virasta guide docx')")
    return docx_edit.apply_ops(args.input, args.out, ops, pdf_out=args.pdf,
                               engine=args.engine, browser=args.browser)


def cmd_docx_comments(args) -> dict:
    result = docx_review.list_comments(args.input)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        return {"path": result["path"], "count": result["count"],
                "comments": result["comments"], "out": str(out)}
    return result


def _docx_review_changes(args, accept: bool) -> dict:
    fn = docx_review.accept_changes if accept else docx_review.reject_changes
    result = fn(args.input, args.out)
    if args.pdf:
        from .convert import convert_file
        info = convert_file(args.out, args.pdf, engine=args.engine,
                            browser=args.browser)
        result["pdf"] = info["path"]
        result["pages"] = info.get("pages")
    return result


def cmd_docx_accept(args) -> dict:
    return _docx_review_changes(args, True)


def cmd_docx_reject(args) -> dict:
    return _docx_review_changes(args, False)


def cmd_docx_compare(args) -> dict:
    result = docx_review.compare(args.before, args.after, chars=0 if args.full else args.chars)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        summary = {k: v for k, v in result.items()
                   if k not in ("added", "removed", "changed", "moved")}
        summary["out"] = str(out)
        return summary
    return result


# ---------------------------------------------------------------------------
# new (starter templates)
# ---------------------------------------------------------------------------


def cmd_new(args) -> dict:
    if getattr(args, "list", False):
        return templatelib.list_templates()
    if not args.template:
        raise ValueError("new needs a template name (see 'virasta new --list'), "
                         "e.g. 'virasta new report -o my-report'")
    if not args.out:
        raise ValueError("new needs -o DIR for the project folder, "
                         "e.g. 'virasta new report -o my-report'")
    return templatelib.create_project(args.template, args.out, force=args.force)


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


def cmd_fonts(args) -> dict:
    return fontlib.available_fonts(persian_only=args.persian_only,
                                   refresh=args.refresh)


def cmd_doctor(args) -> dict:
    report: dict = {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "fonts": {
            "default": fontlib.default_family(),
            "preferred": fontlib.PREFERRED_DEFAULT,
            "installed": fontlib.is_installed(fontlib.PREFERRED_DEFAULT),
            "fallback": fontlib.FALLBACK_DEFAULT,
            "bundled_dir": str(fontlib.FONT_DIR),
        },
        "word": word_available(),
    }
    try:
        report["browser"] = find_browser(args.browser)
        report["browser_ok"] = True
    except BrowserNotFound as exc:
        report["browser"] = None
        report["browser_ok"] = False
        report["browser_error"] = str(exc)
    for name, module in (("pymupdf", "pymupdf"), ("python_docx", "docx"),
                         ("fonttools", "fontTools"), ("pillow", "PIL")):
        try:
            report[name] = __import__(module).__version__
        except Exception:
            report[name] = None
    return report


# ---------------------------------------------------------------------------
# PDF subcommands
# ---------------------------------------------------------------------------


def cmd_pdf_info(args) -> dict:
    return pdf_tools.info(args.input)


def cmd_pdf_extract(args) -> dict:
    out = pdf_tools.extract_text(args.input, pages=args.pages,
                                 repair=not args.no_repair,
                                 layout=args.layout)
    result = {"path": args.input, "pages": out["pages"]}
    if args.out:
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(out["text"], encoding="utf-8")
        result["text_path"] = str(target)
        result["chars"] = len(out["text"])
    else:
        result["text"] = out["text"]
    return result


def cmd_pdf_merge(args) -> dict:
    return pdf_tools.merge(args.inputs, args.out)


def cmd_pdf_extract_pages(args) -> dict:
    return pdf_tools.extract_pages(args.input, args.pages, args.out)


def cmd_pdf_delete(args) -> dict:
    return pdf_tools.delete_pages(args.input, args.pages, args.out)


def cmd_pdf_reorder(args) -> dict:
    order = [int(x) for x in args.order.split(",")]
    return pdf_tools.reorder_pages(args.input, order, args.out)


def cmd_pdf_rotate(args) -> dict:
    return pdf_tools.rotate(args.input, args.angle, args.out, pages=args.pages)


def _with_line_breaks(text: str) -> str:
    r"""A literal ``\n`` in an argument is a line break (a real one already is)."""
    return text.replace("\\r\\n", "\n").replace("\\n", "\n")


def cmd_pdf_stamp(args) -> dict:
    return pdf_tools.stamp_text(
        args.input, args.out, _with_line_breaks(args.text), page=args.page,
        x_mm=args.x_mm, y_mm=args.y_mm, width_mm=args.width_mm,
        height_mm=args.height_mm, font=args.font, size_pt=args.size_pt,
        color=args.color, align=args.align, direction=args.direction,
        opacity=args.opacity)


def cmd_pdf_numbers(args) -> dict:
    return pdf_tools.add_page_numbers(
        args.input, args.out, format=args.format, digits=args.digits,
        position=args.position, align=args.align, size_pt=args.size_pt,
        color=args.color, font=args.font,
        show_on_first_page=not args.skip_first, browser=args.browser)


def cmd_pdf_search(args) -> dict:
    return pdf_tools.search(args.input, args.text, pages=args.pages,
                            limit=args.limit, context=args.context)


def cmd_pdf_metadata(args) -> dict:
    fields = {k: getattr(args, k) for k in
              ("title", "author", "subject", "keywords", "creator")
              if getattr(args, k) is not None}
    return pdf_tools.set_metadata(args.input, args.out, **fields)


def cmd_pdf_split(args) -> dict:
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    doc_info = pdf_tools.info(args.input)
    total = doc_info["pages"]
    every = args.every or 1
    written = []
    for start in range(1, total + 1, every):
        end = min(start + every - 1, total)
        name = outdir / f"{Path(args.input).stem}_{start}-{end}.pdf"
        pdf_tools.extract_pages(args.input, f"{start}-{end}", name)
        written.append(str(name))
    return {"path": str(outdir), "files": written, "count": len(written)}


def _float_list(value: str) -> list[float]:
    try:
        return [float(v.strip()) for v in value.split(",") if v.strip()]
    except ValueError:
        raise ValueError(f"expected comma-separated numbers, got {value!r}") from None


def cmd_pdf_crop(args) -> dict:
    margins = None
    if args.margins_mm is not None:
        nums = _float_list(args.margins_mm)
        if len(nums) == 1:
            margins = nums[0]
        elif len(nums) == 4:
            top, right, bottom, left = nums
            margins = {"top": top, "right": right,
                       "bottom": bottom, "left": left}
        else:
            raise ValueError("--margins-mm needs one value or top,right,bottom,left")
    box = _float_list(args.box_mm) if args.box_mm else None
    return pdf_tools.crop(args.input, args.out, pages=args.pages,
                          margins_mm=margins, box_mm=box)


def cmd_pdf_encrypt(args) -> dict:
    return pdf_tools.encrypt(
        args.input, args.out, user_password=args.user_password,
        owner_password=args.owner_password, permissions=args.permissions,
        algorithm=args.algorithm)


def cmd_pdf_decrypt(args) -> dict:
    return pdf_tools.decrypt(args.input, args.out, password=args.password)


def cmd_pdf_toc(args) -> dict:
    if not args.set_file:
        return pdf_tools.get_toc(args.input)
    out = args.out
    if not out:
        raise ValueError("--set requires -o/--out")
    raw = _load_json(args.set_file, "--set")
    if isinstance(raw, dict) and "toc" in raw:
        raw = raw["toc"]
    return pdf_tools.set_toc(args.input, out, raw)


def cmd_pdf_redact(args) -> dict:
    rect = _float_list(args.rect_mm) if args.rect_mm else None
    return pdf_tools.redact(args.input, args.out, text=args.text,
                            pages=args.pages, rect_mm=rect, fill=args.fill)


def cmd_pdf_highlight(args) -> dict:
    return pdf_tools.highlight(args.input, args.out, text=args.text,
                               pages=args.pages, color=args.color,
                               opacity=args.opacity)


def cmd_pdf_render(args) -> dict:
    return pdf_tools.render(args.input, args.out, pages=args.pages, dpi=args.dpi,
                            zoom=args.zoom, fmt=args.fmt, quality=args.quality)


def cmd_pdf_forms(args) -> dict:
    result = pdf_tools.list_forms(args.input)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        return {"path": result["path"], "count": result["count"],
                "names": result["names"], "fields": result["fields"],
                "out": str(out)}
    return result


def cmd_pdf_fill(args) -> dict:
    data = _load_data(args.data, "--data")
    if not isinstance(data, dict):
        raise ValueError("--data for pdf fill must be an object of field name -> value")
    return pdf_tools.fill_form(args.input, args.out, data, flatten=args.flatten)


def cmd_pdf_watermark(args) -> dict:
    return pdf_tools.watermark(
        args.input, args.out, text=args.text, image=args.image,
        pages=args.pages, position=args.position, angle=args.angle,
        size_pt=args.size_pt, color=args.color, opacity=args.opacity,
        width_mm=args.width_mm, height_mm=args.height_mm,
        font=args.font, browser=args.browser)


def cmd_pdf_edit(args) -> dict:
    ops = _load_json(args.ops, "--ops")
    return pdf_edit.apply_pdf_ops(args.input, args.out, ops,
                                  browser=args.browser)


# ---------------------------------------------------------------------------
# lint / stats
# ---------------------------------------------------------------------------


def _read_prose(source: str) -> str:
    if source == "-":
        return _check_stdin(_read_stdin(), "input")
    path = Path(source)
    if not path.exists():
        raise FileNotFoundError(f"no such file: {source}")
    if path.suffix.lower() not in ".md .markdown .mdown .txt .text".split():
        raise ValueError(f"{source}: expected a Markdown or .txt file (got {path.suffix or 'no suffix'})")
    return path.read_text(encoding="utf-8-sig")


def _rule_set(raw: str | None, what: str) -> set[str] | None:
    if not raw:
        return None
    names = {part.strip().lower() for part in raw.split(",") if part.strip()}
    unknown = names - set(lintlib.RULES)
    if unknown:
        raise ValueError(f"{what}: unknown rule {unknown.pop()!r}; valid rules: "
                         + ", ".join(lintlib.RULES))
    return names


def cmd_lint(args) -> dict:
    text = _read_prose(args.input)
    select = _rule_set(args.select, "--select")
    ignore = _rule_set(args.ignore, "--ignore")
    issues = lintlib.lint_text(text, select=select, ignore=ignore)
    report: dict = {"path": args.input}
    if args.fix:
        if args.in_place and args.out:
            raise ValueError("--fix: pass either -o OUT or --in-place, not both")
        if not args.in_place and not args.out:
            raise ValueError("--fix needs -o OUT for the corrected file, "
                             "or --in-place to overwrite the input")
        fixed, count = lintlib.fix_text(text, issues)
        destination = Path(args.input) if args.in_place else Path(args.out)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(fixed, encoding="utf-8", newline="\n")
        issues = lintlib.lint_text(fixed, select=select, ignore=ignore)
        report["fixed"] = count
        report["out"] = str(destination)
    report["issues"] = len(issues)
    by_rule: dict[str, int] = {}
    for item in issues:
        by_rule[item["rule"]] = by_rule.get(item["rule"], 0) + 1
    if by_rule:
        report["by_rule"] = by_rule
    report["items"] = lintlib.public_issues(issues[:args.max])
    if len(issues) > args.max:
        report["truncated"] = True
    if args.strict and issues:
        raise ValueError(f"{len(issues)} lint issues remain "
                         f"({', '.join(sorted(by_rule))}); run 'virasta lint "
                         f"{args.input} --fix -o OUT' to correct them")
    return report


def cmd_stats(args) -> dict:
    text = _read_prose(args.input)
    return {"path": args.input, **lintlib.stats_text(text)}


# ---------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------


def _verify_rules(raw: str | None) -> set[str] | None:
    if not raw:
        return None
    names = {part.strip().lower() for part in raw.split(",") if part.strip()}
    unknown = names - set(verifylib.RULES)
    if unknown:
        raise ValueError(f"--ignore: unknown rule {unknown.pop()!r}; rules: "
                         + ", ".join(sorted(verifylib.RULES)))
    return names


def cmd_verify(args) -> dict:
    ignore = _verify_rules(args.ignore)
    source = args.input
    with tempfile.TemporaryDirectory(prefix="virasta-verify-") as tmp:
        tmp_pdf = Path(tmp) / "document.pdf"
        if source == "-":
            spec, warnings, _ = _load_document("-", None)
            report = verifylib.verify_source(
                spec, dest_pdf=tmp_pdf, engine=args.engine,
                browser=args.browser, kind="md", spec_warnings=warnings,
                check_doi=args.check_doi)
            pdf_path = tmp_pdf
        else:
            report = verifylib.verify_source(
                source, dest_pdf=tmp_pdf, engine=args.engine,
                browser=args.browser, check_doi=args.check_doi)
            path = Path(source)
            if not path.exists():
                raise FileNotFoundError(f"no such file: {source}")
            pdf_path = path if path.suffix.lower() == ".pdf" else tmp_pdf
        report = verifylib.filter_report(report, ignore)
        if args.thumbnails:
            rendered = pdf_tools.render(pdf_path, args.thumbnails,
                                        dpi=int(round(args.dpi)))
            report["thumbnails"] = {"dir": str(args.thumbnails),
                                    "count": rendered["count"]}
        if args.sheet:
            sheet = verifylib.contact_sheet(pdf_path, args.sheet,
                                            dpi=args.dpi)
            report["contact_sheet"] = sheet["contact_sheet"]

    full = dict(report)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(full, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        summary = {k: v for k, v in report.items() if k != "items"}
        summary["report"] = str(out)
    else:
        summary = dict(report)
        items = summary.get("items", [])
        if len(items) > args.max:
            summary["items"] = items[:args.max]
            summary["truncated"] = True
    failed = report["errors"] > 0 or (args.strict and report["issues"] > 0)
    if failed:
        rules = ", ".join(sorted(report.get("by_rule", {})))
        kind = "error(s)" if report["errors"] else "issue(s)"
        message = (f"verify found {report['issues']} {kind}"
                   + (f" ({rules})" if rules else "")
                   + ". Fix the items in 'items' and run verify again.")
        raise ReportedError(message, summary)
    return summary


# ---------------------------------------------------------------------------
# guide / skill
# ---------------------------------------------------------------------------


def _guide_text() -> str:
    return (Path(__file__).with_name("AGENT_GUIDE.md")).read_text(encoding="utf-8")


def _spec_text() -> str:
    return (Path(__file__).with_name("SPEC_REFERENCE.md")).read_text(encoding="utf-8")


def _section(text: str, topic: str) -> str:
    """The ``## topic`` section of a markdown text."""
    lines = text.split("\n")
    start = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and (line[3:].split(" ")[0].rstrip(":").lower() == topic):
            start = i
        elif start is not None and line.startswith("## "):
            return "\n".join(lines[start:i]).rstrip() + "\n"
    if start is None:
        raise ValueError(f"no guide topic {topic!r}; topics: "
                         + ", ".join(_topics(text)))
    return "\n".join(lines[start:]).rstrip() + "\n"


def _topics(text: str) -> list[str]:
    return [line[3:].split(" ")[0].rstrip(":").lower() for line in text.split("\n")
            if line.startswith("## ")]


def _brief_text() -> str:
    return (Path(__file__).with_name("BRIEF.md")).read_text(encoding="utf-8")


def cmd_guide(args) -> None:
    if args.brief:
        sys.stdout.write(_brief_text())
        return
    text = _guide_text()
    if args.topic == "spec":
        text = _spec_text()
    elif args.topic:
        text = _section(text, args.topic)
    sys.stdout.write(text)


SKILL_DIRS = (
    ("opencode", Path.home() / ".config" / "opencode" / "skills" / "virasta"),
    ("claude", Path.home() / ".claude" / "skills" / "virasta"),
    ("agents", Path.home() / ".agents" / "skills" / "virasta"),
    ("codex", Path.home() / ".codex" / "skills" / "virasta"),
    ("cursor", Path.home() / ".cursor" / "skills" / "virasta"),
    ("gemini", Path.home() / ".gemini" / "skills" / "virasta"),
)
DEFAULT_SKILL_FORMATS = ("opencode", "claude", "agents")
SKILL_REFERENCE_TOPICS = ("md", "docx", "pdf", "convert", "verify", "new", "mcp")


def _skill_text() -> str:
    return (Path(__file__).with_name("SKILL.md")).read_text(encoding="utf-8")


def _skill_references() -> dict[str, str]:
    guide = _guide_text()
    refs = {f"{topic}.md": _section(guide, topic)
            for topic in SKILL_REFERENCE_TOPICS}
    refs["spec.md"] = _spec_text()
    return refs


def _skill_targets(formats: str | None) -> list[Path]:
    """Resolve ``--format`` names (comma-separated) into install folders."""
    if not formats:
        wanted = DEFAULT_SKILL_FORMATS
    else:
        wanted = tuple(dict.fromkeys(
            part.strip().lower() for part in formats.split(",") if part.strip()))
    known = {name for name, _ in SKILL_DIRS}
    unknown = [name for name in wanted if name not in known]
    if unknown:
        raise ValueError(f"unknown skill format {unknown[0]!r}; "
                         f"choose from {', '.join(sorted(known))}")
    by_name = dict(SKILL_DIRS)
    return [by_name[name] for name in wanted]


def cmd_skill(args) -> dict:
    text = _skill_text()
    if not args.install and not args.dir and not args.format:
        sys.stdout.write(text)
        return None
    refs = _skill_references()
    targets = ([Path(args.dir)] if args.dir
               else _skill_targets(args.format))
    written = []
    for target in targets:
        target.mkdir(parents=True, exist_ok=True)
        (target / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
        written.append(str(target / "SKILL.md"))
        ref_dir = target / "references"
        ref_dir.mkdir(parents=True, exist_ok=True)
        for name, content in refs.items():
            (ref_dir / name).write_text(content, encoding="utf-8", newline="\n")
            written.append(str(ref_dir / name))
    return {"installed": written}


_TASK_HINTS = {
    "lab-report": {
        "en": "Write a lab report with numbered headings, a TOC, aim/theory/"
              "method/results/conclusion sections, a table caption, a figure "
              "caption, $$ equations, `@fig1` cross references and `[@key]` "
              "citations from refs.bib.",
        "fa": "یک گزارش‌کار آزمایشگاه با عنوان‌های شماره‌دار، فهرست مطالب، "
              "بخش‌های هدف/تئوری/روش/نتایج/نتیجه‌گیری، کپشن جدول و شکل، "
              "معادلهٔ $$...$$، ارجاع @fig1 و استناد [@key] از refs.bib بنویس.",
    },
    "article": {
        "en": "Write a structured academic article (abstract, introduction, "
              "method, results, discussion, conclusion, references) with "
              "numbered sections, figure/table captions, equations and "
              "`citation_style: numeric`.",
        "fa": "یک مقالهٔ علمی ساختارمند (چکیده، مقدمه، روش، نتایج، بحث، "
              "نتیجه‌گیری، مراجع) با بخش‌های شماره‌دار، کپشن شکل/جدول، "
              "فرمول و استناد عددی بنویس.",
    },
    "letter": {
        "en": "Write a formal letter with date, addressee, subject, salutation, "
              "short body and sign-off; keep it to one page.",
        "fa": "یک نامهٔ رسمی با تاریخ، گیرنده، موضوع، سلام، متن کوتاه و امضا "
              "در یک صفحه بنویس.",
    },
    "cv": {
        "en": "Write a concise CV with contact details, education, experience, "
              "skills and publications; use bullets, no images.",
        "fa": "یک رزومهٔ کوتاه با اطلاعات تماس، تحصیلات، سابقه، مهارت‌ها و "
              "مقالات؛ از لیست نشانه‌ای استفاده کن و عکس نگذار.",
    },
}


def _prompt_text(lang: str = "en", task: str | None = None) -> str:
    name = "CHAT_PROMPT.fa.md" if lang == "fa" else "CHAT_PROMPT.md"
    text = Path(__file__).with_name(name).read_text(encoding="utf-8")
    if task:
        hint = _TASK_HINTS[task][lang]
        header = "## Task-specific requirements" if lang == "en" else "## الزامات خاص این کار"
        text = text.rstrip() + f"\n\n{header}\n{hint}\n"
    return text


def cmd_prompt(args) -> None:
    sys.stdout.write(_prompt_text(args.lang, getattr(args, "task", None)))


def cmd_mcp(args) -> None:
    mcp_server.serve()


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="virasta",
        description="Create and edit Word (.docx) and PDF files with correct "
                    "Persian, mixed Persian/English text, and embedded fonts. "
                    "Start with 'virasta guide'.")
    p.add_argument("--version", action="version", version=f"virasta {__version__}")
    p.add_argument("--pretty", action="store_true",
                   help="indent the JSON output (default: one line)")
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="build .docx/.pdf from Markdown, JSON or a directory")
    b.add_argument("spec", help=".md file, .json spec, a directory of .md files, or - for stdin")
    b.add_argument("-o", "--out", required=True, nargs="+", action="extend",
                   help="output .docx and/or .pdf file(s), or one OUT_DIR for a directory")
    b.add_argument("--data", default=None,
                   help="JSON file or inline object of {{placeholder}} values; "
                        "an array builds one document per record")
    b.add_argument("--save-spec", default=None,
                   help="also write the resolved JSON spec to this file")
    b.add_argument("--format", choices=["docx", "pdf"], default=None)
    b.add_argument("--no-embed", action="store_true",
                   help="do not embed fonts in the DOCX")
    b.add_argument("--tagged", action="store_true",
                   help="force tagged PDF output (on by default; lite tags pages)")
    b.add_argument("--browser", default=None, help="path to Chrome/Edge")
    b.add_argument("--engine", choices=["auto", "native", "lite"], default="auto",
                   help="PDF engine: auto (Chrome/Edge when found, else lite), "
                        "native (Chrome/Edge), lite (browser-free, basic layout)")
    b.add_argument("--keep-html", default=None,
                   help="save the intermediate HTML (PDF output)")
    b.add_argument("--watch", action="store_true",
                   help="with a directory input: rebuild whenever files change")
    b.add_argument("--interval", type=float, default=2.0,
                   help="seconds between --watch checks (default 2)")
    b.set_defaults(func=cmd_build)

    r = sub.add_parser("read-docx", aliases=["read"],
                       help="extract a JSON spec or Markdown from a .docx/.json/.md")
    r.add_argument("input")
    r.add_argument("-o", "--out", default=None,
                   help="output file (.json spec, or .md Markdown)")
    r.add_argument("--format", choices=["json", "md"], default=None,
                   help="output format (default: md for .md output, else json spec)")
    r.set_defaults(func=cmd_read)

    c = sub.add_parser("convert", help="convert DOCX <-> PDF")
    c.add_argument("input")
    c.add_argument("-o", "--out", required=True)
    c.add_argument("--engine", choices=["auto", "word", "native", "lite"],
                   default="auto")
    c.add_argument("--browser", default=None)
    c.set_defaults(func=cmd_convert)

    dx = sub.add_parser("docx", help="inspect and edit a Word file in place")
    dsub = dx.add_subparsers(dest="docx_command", required=True)

    do = dsub.add_parser("outline", help="numbered blocks with their text")
    do.add_argument("input")
    do.add_argument("--chars", type=int, default=100,
                    help="characters of text per block (0 = everything)")
    do.add_argument("--full", action="store_true", help="same as --chars 0")
    do.add_argument("-o", "--out", default=None, help="write the outline JSON here")
    do.set_defaults(func=cmd_docx_outline)

    de = dsub.add_parser("edit", help="apply fill/replace/set/insert/... operations")
    de.add_argument("input")
    de.add_argument("-o", "--out", required=True)
    de.add_argument("--ops", default=None,
                    help="JSON array of operations: file, inline JSON or - (stdin)")
    de.add_argument("--fill", default=None,
                    help="shortcut for a fill op: JSON file or inline object")
    de.add_argument("--find", default=None, help="shortcut for a replace op")
    de.add_argument("--with", dest="with_", default=None,
                    help="replacement text for --find")
    de.add_argument("--regex", action="store_true")
    de.add_argument("--scope", choices=["all", "body"], default="all")
    de.add_argument("--if-missing", choices=["error", "ignore"], default="error")
    de.add_argument("--pdf", default=None,
                    help="also produce this PDF from the edited document")
    de.add_argument("--engine", choices=["auto", "word", "native", "lite"],
                    default="auto")
    de.add_argument("--browser", default=None)
    de.set_defaults(func=cmd_docx_edit)

    dc = dsub.add_parser("comments", help="list comments and the text they anchor")
    dc.add_argument("input")
    dc.add_argument("-o", "--out", default=None, help="write the full JSON here")
    dc.set_defaults(func=cmd_docx_comments)

    for name, help_text, fn in (
        ("accept", "resolve tracked changes by keeping them", cmd_docx_accept),
        ("reject", "resolve tracked changes by undoing them", cmd_docx_reject),
    ):
        dr = dsub.add_parser(name, help=help_text)
        dr.add_argument("input")
        dr.add_argument("-o", "--out", required=True)
        dr.add_argument("--pdf", default=None, help="also produce this PDF")
        dr.add_argument("--engine", choices=["auto", "word", "native", "lite"],
                        default="auto")
        dr.add_argument("--browser", default=None)
        dr.set_defaults(func=fn)

    dk = dsub.add_parser("compare", help="semantic diff of two .docx files")
    dk.add_argument("before")
    dk.add_argument("after")
    dk.add_argument("-o", "--out", default=None, help="write the full diff JSON here")
    dk.add_argument("--chars", type=int, default=80,
                    help="characters of text per entry (default 80)")
    dk.add_argument("--full", action="store_true", help="same as --chars 0")
    dk.set_defaults(func=cmd_docx_compare)

    nw = sub.add_parser("new", help="create a starter project from a template")
    nw.add_argument("template", nargs="?", help="thesis, article, letter, cv, report or invoice")
    nw.add_argument("-o", "--out", default=None, help="folder to create the project in")
    nw.add_argument("--force", action="store_true",
                    help="overwrite existing files in the folder")
    nw.add_argument("--list", action="store_true", help="list templates and their files")
    nw.set_defaults(func=cmd_new)

    f = sub.add_parser("fonts", help="list usable fonts")
    f.add_argument("--persian-only", action="store_true")
    f.add_argument("--refresh", action="store_true")
    f.set_defaults(func=cmd_fonts)

    d = sub.add_parser("doctor", help="check the environment")
    d.add_argument("--browser", default=None)
    d.set_defaults(func=cmd_doctor)

    li = sub.add_parser("lint", help="copy-edit Persian Markdown/.txt prose")
    li.add_argument("input", help="Markdown or .txt file, or '-' for stdin")
    li.add_argument("--fix", action="store_true",
                    help="write corrected prose (requires -o OUT or --in-place)")
    li.add_argument("-o", dest="out", default=None, help="output file for --fix")
    li.add_argument("--in-place", action="store_true", help="overwrite input with --fix")
    li.add_argument("--select", default=None, help="comma-separated rules to check")
    li.add_argument("--ignore", default=None, help="comma-separated rules to skip")
    li.add_argument("--max", type=int, default=100, help="maximum items to print (default 100)")
    li.add_argument("--strict", action="store_true",
                    help="exit 2 when any issues remain")
    li.set_defaults(func=cmd_lint)

    st = sub.add_parser("stats", help="word/figure/table/citation counts of a Markdown or .txt file")
    st.add_argument("input", help="Markdown or .txt file, or '-' for stdin")
    st.set_defaults(func=cmd_stats)

    vf = sub.add_parser("verify", help="check print-readiness (blank pages, margins, fonts, images, captions, text)")
    vf.add_argument("input", help=".md, .json, .docx, .pdf, or '-' for stdin Markdown/JSON")
    vf.add_argument("-o", "--out", default=None, help="write the full JSON report to this file")
    vf.add_argument("--engine", choices=["auto", "native", "lite"], default="auto",
                    help="PDF renderer used for Markdown/JSON/DOCX (default: auto)")
    vf.add_argument("--browser", default=None, help="path to Chrome/Edge")
    vf.add_argument("--ignore", default=None, help="comma-separated rules to skip")
    vf.add_argument("--strict", action="store_true",
                    help="exit 2 on warnings as well as errors")
    vf.add_argument("--check-doi", action="store_true",
                    help="also resolve each reference DOI online (HEAD doi.org)")
    vf.add_argument("--max", type=int, default=100,
                    help="maximum items to print (default 100)")
    vf.add_argument("--thumbnails", default=None,
                    help="render page PNGs into this folder")
    vf.add_argument("--sheet", default=None,
                    help="write a contact-sheet PNG of all pages here")
    vf.add_argument("--dpi", type=float, default=60.0,
                    help="DPI for --thumbnails/--sheet (default 60)")
    vf.set_defaults(func=cmd_verify)

    g = sub.add_parser("guide", help="print the reference for agents")
    g.add_argument("topic", nargs="?", default=None,
                   help="md, docx, pdf, spec or another section name")
    g.add_argument("--brief", action="store_true",
                   help="print a ~35-line cheat sheet instead of the full manual")
    g.set_defaults(func=cmd_guide)

    s = sub.add_parser("skill", help="print or install the agent skill file")
    s.add_argument("--install", action="store_true",
                   help="write SKILL.md and references/ into the global agent skill folders")
    s.add_argument("--dir", default=None,
                   help="install into this folder instead (e.g. .opencode/skills/virasta)")
    s.add_argument("--format", default=None,
                   help="comma-separated skill targets: "
                        "opencode,claude,agents,codex,cursor,gemini")
    s.set_defaults(func=cmd_skill)

    pr = sub.add_parser("prompt",
                        help="print a copy-paste prompt for a chat model with a Python sandbox")
    pr.add_argument("--lang", choices=("en", "fa"), default="en",
                    help="prompt language (default: en)")
    pr.add_argument("--task", choices=tuple(_TASK_HINTS), default=None,
                    help="append task-specific requirements (lab-report, article, letter, cv)")
    pr.set_defaults(func=cmd_prompt)

    mc = sub.add_parser("mcp", help="serve virasta tools over MCP stdio")
    mc.set_defaults(func=cmd_mcp)

    pdf = sub.add_parser("pdf", help="PDF operations")
    psub = pdf.add_subparsers(dest="pdf_command", required=True)

    def pdf_cmd(name, func, help_, *, many: bool = False):
        parser = psub.add_parser(name, help=help_)
        parser.add_argument("inputs" if many else "input", nargs="+" if many else None)
        parser.set_defaults(func=func)
        return parser

    pdf_cmd("info", cmd_pdf_info, "page count, size, metadata, fonts")

    e = pdf_cmd("extract", cmd_pdf_extract, "extract text in logical order")
    e.add_argument("--pages", default=None, help='e.g. "1-3,5"')
    e.add_argument("-o", "--out", default=None, help="write text to this file")
    e.add_argument("--no-repair", action="store_true")
    e.add_argument("--layout", action="store_true")

    m = pdf_cmd("merge", cmd_pdf_merge, "concatenate PDFs", many=True)
    m.add_argument("-o", "--out", required=True)

    for name, func, help_ in (
            ("pages", cmd_pdf_extract_pages, "keep selected pages in a new PDF"),
            ("delete", cmd_pdf_delete, "remove pages")):
        parser = pdf_cmd(name, func, help_)
        parser.add_argument("--pages", required=True)
        parser.add_argument("-o", "--out", required=True)

    ro = pdf_cmd("reorder", cmd_pdf_reorder, "reorder pages")
    ro.add_argument("--order", required=True, help='"3,1,2"')
    ro.add_argument("-o", "--out", required=True)

    rt = pdf_cmd("rotate", cmd_pdf_rotate, "rotate pages")
    rt.add_argument("--angle", type=int, required=True)
    rt.add_argument("--pages", default=None)
    rt.add_argument("-o", "--out", required=True)

    st = pdf_cmd("stamp", cmd_pdf_stamp, "write text onto page(s)")
    st.add_argument("-o", "--out", required=True)
    st.add_argument("--text", required=True, help="may contain \\n line breaks")
    st.add_argument("--page", default="1", help='page number or range, e.g. "1-3"')
    st.add_argument("--x-mm", type=float, default=None)
    st.add_argument("--y-mm", type=float, default=None)
    st.add_argument("--width-mm", type=float, default=None)
    st.add_argument("--height-mm", type=float, default=None,
                    help="box height; default: as tall as the text needs")
    st.add_argument("--font", default=None)
    st.add_argument("--size-pt", type=float, default=12.0)
    st.add_argument("--color", default="000000")
    st.add_argument("--align", default="right")
    st.add_argument("--direction", choices=["auto", "rtl", "ltr"], default="auto")
    st.add_argument("--opacity", type=float, default=1.0)

    pn = pdf_cmd("numbers", cmd_pdf_numbers, "add page numbers")
    pn.add_argument("-o", "--out", required=True)
    pn.add_argument("--format", default="{page} / {total}")
    pn.add_argument("--digits", choices=["fa", "en"], default="fa")
    pn.add_argument("--position", choices=["footer", "header"], default="footer")
    pn.add_argument("--align", default="center")
    pn.add_argument("--size-pt", type=float, default=9.0)
    pn.add_argument("--color", default="666666")
    pn.add_argument("--font", default=None)
    pn.add_argument("--skip-first", action="store_true")
    pn.add_argument("--browser", default=None)

    se = pdf_cmd("search", cmd_pdf_search, "find text; returns page and bbox_mm per hit")
    se.add_argument("--text", required=True)
    se.add_argument("--pages", default=None)
    se.add_argument("--limit", type=int, default=50)
    se.add_argument("--context", type=int, default=0,
                    help="characters of surrounding text to report per hit")

    md_ = pdf_cmd("metadata", cmd_pdf_metadata, "edit document metadata")
    md_.add_argument("-o", "--out", required=True)
    for name in ("title", "author", "subject", "keywords", "creator"):
        md_.add_argument(f"--{name}", default=None)

    sp = pdf_cmd("split", cmd_pdf_split, "one file per page or N-page chunk")
    sp.add_argument("-o", "--out-dir", required=True)
    sp.add_argument("--every", type=int, default=1)

    cr = pdf_cmd("crop", cmd_pdf_crop, "crop page margins")
    cr.add_argument("-o", "--out", required=True)
    cr.add_argument("--pages", default=None)
    cr.add_argument("--margins-mm", default=None,
                    help="one value, or top,right,bottom,left")
    cr.add_argument("--box-mm", default=None, help="x0,y0,x1,y1")

    en = pdf_cmd("encrypt", cmd_pdf_encrypt, "password-protect a PDF")
    en.add_argument("-o", "--out", required=True)
    en.add_argument("--user-password", default="")
    en.add_argument("--owner-password", default=None)
    en.add_argument("--permissions", default=None,
                    help="comma list: print,copy,modify,annotate,form,"
                         "accessibility,assemble,print_high_quality")
    en.add_argument("--algorithm", default="aes256",
                    choices=["aes256", "aes128", "rc4_128", "rc4_40"])

    dc = pdf_cmd("decrypt", cmd_pdf_decrypt, "remove PDF password protection")
    dc.add_argument("-o", "--out", required=True)
    dc.add_argument("--password", default="")

    tc = pdf_cmd("toc", cmd_pdf_toc, "read or write the PDF outline/TOC")
    tc.add_argument("-o", "--out", default=None,
                    help="output PDF (required with --set)")
    tc.add_argument("--set", dest="set_file", default=None,
                    help="JSON array of [level, title, page] entries")

    rd = pdf_cmd("redact", cmd_pdf_redact, "permanently remove text or a box")
    rd.add_argument("-o", "--out", required=True)
    rd.add_argument("--text", default=None)
    rd.add_argument("--pages", default=None)
    rd.add_argument("--rect-mm", default=None, help="x0,y0,x1,y1")
    rd.add_argument("--fill", default="ffffff",
                    help="colour left behind, or 'none' for text redaction")

    hl = pdf_cmd("highlight", cmd_pdf_highlight, "highlight every occurrence of text")
    hl.add_argument("-o", "--out", required=True)
    hl.add_argument("--text", required=True)
    hl.add_argument("--pages", default=None)
    hl.add_argument("--color", default="FFF176")
    hl.add_argument("--opacity", type=float, default=1.0)

    rn = pdf_cmd("render", cmd_pdf_render, "rasterise pages to PNG/JPG to look at them")
    rn.add_argument("-o", "--out", required=True, help="folder, or a file for one page")
    rn.add_argument("--pages", default=None)
    rn.add_argument("--dpi", type=float, default=96.0)
    rn.add_argument("--zoom", type=float, default=None, help="scale factor; overrides --dpi")
    rn.add_argument("--fmt", default="png",
                    choices=["png", "jpg", "ppm", "pgm", "pbm", "pam"])
    rn.add_argument("--quality", type=int, default=95, help="JPEG quality")

    fm = pdf_cmd("forms", cmd_pdf_forms,
                 "list interactive form fields (write them to a file with -o)")
    fm.add_argument("-o", "--out", default=None, help="write the full JSON here")

    fl = pdf_cmd("fill", cmd_pdf_fill, "fill PDF form fields")
    fl.add_argument("-o", "--out", required=True)
    fl.add_argument("--data", required=True,
                    help="JSON object, JSON file, or key=value pairs")
    fl.add_argument("--flatten", action="store_true",
                    help="bake the filled fields into the page (no longer editable)")

    wm = pdf_cmd("watermark", cmd_pdf_watermark,
                 "add a translucent text or image watermark")
    wm.add_argument("-o", "--out", required=True)
    wm.add_argument("--text", default=None, help="watermark text")
    wm.add_argument("--image", default=None, help="watermark image file")
    wm.add_argument("--pages", default=None, help='e.g. "1-3,5" (default: all)')
    wm.add_argument("--position", choices=list(pdf_tools.WATERMARK_POSITIONS),
                    default="diagonal",
                    help="center, diagonal (default) or tile")
    wm.add_argument("--angle", type=float, default=-45.0,
                    help="clockwise degrees; -45 rises to the right")
    wm.add_argument("--size-pt", type=float, default=None,
                    help="text size (default 48, or 20 for tile)")
    wm.add_argument("--color", default="808080")
    wm.add_argument("--opacity", type=float, default=0.15,
                    help="0 < opacity <= 1")
    wm.add_argument("--width-mm", type=float, default=None,
                    help="image width (default: half the page width)")
    wm.add_argument("--height-mm", type=float, default=None)
    wm.add_argument("--font", default=None)
    wm.add_argument("--browser", default=None)

    pe = pdf_cmd("edit", cmd_pdf_edit,
                 "apply a JSON array of PDF operations in one command")
    pe.add_argument("-o", "--out", required=True)
    pe.add_argument("--ops", required=True,
                    help="JSON array of {op, ...} objects (file, inline or '-')")
    pe.add_argument("--browser", default=None,
                    help="browser for numbers/watermark ops")

    return p


def main(argv: list[str] | None = None) -> int:
    global _PRETTY
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    _PRETTY = _PRETTY or getattr(args, "pretty", False)
    try:
        result = args.func(args)
        if result is not None:
            _emit({"ok": True, **result})
        return 0
    except ReportedError as exc:
        _emit({"ok": False, **exc.payload, "error": exc.error,
               "message": str(exc)})
        return 2
    except (SpecError, pdf_tools.PdfError, ConversionError, RenderError,
            BrowserNotFound, FileNotFoundError, ValueError) as exc:
        _emit({"ok": False, "error": type(exc).__name__, "message": str(exc)})
        return 2
    except Exception as exc:  # pragma: no cover - unexpected
        _emit({"ok": False, "error": type(exc).__name__, "message": str(exc),
               "traceback": traceback.format_exc().splitlines()[-6:]})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
