"""Model Context Protocol (stdio) server exposing virasta as tools.

Speaks newline-delimited JSON-RPC 2.0 over stdin/stdout, the standard MCP
stdio transport.  Every tool delegates to the CLI (`python -m virasta ...`),
so the JSON contract, exit codes and warnings are identical to the CLI.

Start it from an MCP client with ``virasta mcp`` (or add a server entry with
``command: virasta``, ``args: ["mcp"]``).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from .version import __version__

PROTOCOL_VERSION = "2024-11-05"

_TWO_STR = {"type": "array", "items": {"type": "string"}}


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


TOOLS = [
    {"name": "guide",
     "description": "Print the virasta agent manual or one section (or the ~35-line brief).",
     "inputSchema": _obj({
         "topic": {"type": "string", "description": "md, docx, pdf, convert, verify or spec"},
         "brief": {"type": "boolean", "description": "print the short cheat sheet"},
     })},
    {"name": "build",
     "description": "Build .docx and/or .pdf from Markdown or a JSON spec. "
                    "Use --engine lite when no browser is available.",
     "inputSchema": _obj({
         "content": {"type": "string", "description": "Markdown or JSON spec text"},
         "format": {"type": "string", "enum": ["md", "json"], "default": "md"},
         "out": _TWO_STR,
         "engine": {"type": "string", "enum": ["auto", "native", "lite"]},
         "tagged": {"type": "boolean", "description": "force tagged PDF output"},
         "data": {"type": "object", "description": "values for {{placeholders}}"},
     }, ["content", "out"])},
    {"name": "docx_outline",
     "description": "Numbered blocks of a .docx file (for docx_edit block numbers).",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "chars": {"type": "integer", "default": 100},
     }, ["input"])},
    {"name": "read_docx",
     "description": "Extract a JSON spec or Markdown (inverse of build) from a "
                    ".docx, .json spec or .md file; Markdown output extracts "
                    "embedded images next to the output .md.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string",
                 "description": "output .md/.markdown (Markdown) or .json (spec)"},
         "format": {"type": "string", "enum": ["json", "md"]},
     }, ["input"])},
    {"name": "docx_edit",
     "description": "Apply fill/replace/set/insert/append/delete/... ops to a .docx in place.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string"},
         "ops": {"type": ["array", "object"], "description": "patch array or single op"},
         "ops_file": {"type": "string"},
         "find": {"type": "string"},
         "with": {"type": "string"},
         "pdf": {"type": "string", "description": "also render the edited DOCX to PDF"},
         "engine": {"type": "string", "enum": ["auto", "word", "native", "lite"]},
     }, ["input", "out"])},
    {"name": "pdf_info",
     "description": "Page count, size, metadata and fonts of a PDF.",
     "inputSchema": _obj({"input": {"type": "string"}}, ["input"])},
    {"name": "pdf_extract",
     "description": "Extract logical-order text from a PDF (Persian aware).",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "pages": {"type": "string"},
         "out": {"type": "string"},
     }, ["input"])},
    {"name": "pdf_search",
     "description": "Search a PDF with bbox_mm, limit and context.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "text": {"type": "string"},
         "pages": {"type": "string"},
         "limit": {"type": "integer"},
         "context": {"type": "integer"},
     }, ["input", "text"])},
    {"name": "doctor",
     "description": "Check the environment (fonts, Word, browser, PyMuPDF).",
     "inputSchema": _obj({})},
    {"name": "fonts",
     "description": "List bundled and installed fonts.",
     "inputSchema": _obj({})},
    {"name": "verify",
     "description": "Check print-readiness of .md/.json/.docx/.pdf (blank pages, "
                    "margins, fonts, images, captions, missing text); exit is "
                    "isError when errors are found.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "engine": {"type": "string", "enum": ["auto", "native", "lite"]},
         "ignore": {"type": "string", "description": "comma-separated rules to skip"},
         "strict": {"type": "boolean", "description": "treat warnings as errors"},
         "check_doi": {"type": "boolean",
                       "description": "resolve reference DOIs online"},
         "thumbnails": {"type": "string"},
         "sheet": {"type": "string"},
         "dpi": {"type": "number"},
     }, ["input"])},
    {"name": "new_project",
     "description": "Create a starter project from a template (thesis, article, "
                    "letter, cv, report, invoice, proforma, memo, proposal, "
                    "minutes, sop) or list templates.",
     "inputSchema": _obj({
         "template": {"type": "string"},
         "out": {"type": "string"},
         "force": {"type": "boolean"},
         "list": {"type": "boolean"},
     })},
    {"name": "docx_comments",
     "description": "List comments in a .docx and the block/text they anchor.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string"},
     }, ["input"])},
    {"name": "docx_accept",
     "description": "Accept tracked changes in a .docx (writes a new file).",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string"},
         "pdf": {"type": "string"},
         "engine": {"type": "string", "enum": ["auto", "word", "native", "lite"]},
     }, ["input", "out"])},
    {"name": "docx_reject",
     "description": "Reject tracked changes in a .docx (writes a new file).",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string"},
         "pdf": {"type": "string"},
         "engine": {"type": "string", "enum": ["auto", "word", "native", "lite"]},
     }, ["input", "out"])},
    {"name": "docx_compare",
     "description": "Semantic diff of two .docx files (added, removed, changed, "
                    "moved, retitled headings, table cells).",
     "inputSchema": _obj({
         "before": {"type": "string"},
         "after": {"type": "string"},
         "chars": {"type": "integer"},
         "full": {"type": "boolean"},
         "out": {"type": "string"},
     }, ["before", "after"])},
    {"name": "pdf_forms",
     "description": "List interactive form fields in a PDF (type, value, choices, rect_mm).",
     "inputSchema": _obj({"input": {"type": "string"}}, ["input"])},
    {"name": "pdf_fill",
     "description": "Fill PDF form fields from a data object; optionally flatten.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string"},
         "data": {"type": "object", "description": "field name -> value"},
         "flatten": {"type": "boolean"},
     }, ["input", "out", "data"])},
    {"name": "pdf_edit",
     "description": "Apply a JSON array of PDF ops in order (redact, highlight, "
                    "stamp, watermark, numbers, rotate, crop, delete, reorder, "
                    "pages, metadata, toc, fill, encrypt, decrypt) and write one "
                    "output atomically.",
     "inputSchema": _obj({
         "input": {"type": "string"},
         "out": {"type": "string"},
         "ops": {"type": ["array", "object"],
                 "description": "array of {op: name, ...params}"},
         "ops_file": {"type": "string"},
         "browser": {"type": "string"},
     }, ["input", "out"])},
]

_TOOL_NAMES = {t["name"] for t in TOOLS}


def _run_cli(argv: list[str], cwd: str, stdin: str | None = None) -> dict:
    proc = subprocess.run(
        [sys.executable, "-m", "virasta", *argv],
        cwd=cwd, input=stdin, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    )
    result = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                result = json.loads(line)
                break
            except json.JSONDecodeError:
                continue
    if result is None:
        raise RuntimeError(
            f"virasta {' '.join(argv[:2])} produced no JSON line "
            f"(exit {proc.returncode}): {proc.stderr.strip()[-400:]}")
    return result


def _write_temp(content: str, suffix: str, cwd: str) -> Path:
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n",
                                     prefix=".virasta-mcp-", suffix=suffix,
                                     dir=cwd, delete=False) as fh:
        fh.write(content)
        return Path(fh.name)


def _call_tool(name: str, arguments: dict, cwd: str) -> tuple[str, bool]:
    """Return ``(text_content, is_error)``."""
    args = arguments or {}
    if name not in _TOOL_NAMES:
        return f"unknown tool {name!r}; available: {', '.join(sorted(_TOOL_NAMES))}", True
    if name == "guide":
        from .cli import _brief_text, _guide_text, _section, _spec_text
        topic = args.get("topic")
        if args.get("brief"):
            text = _brief_text()
        elif topic == "spec":
            text = _spec_text()
        elif topic:
            text = _section(_guide_text(), str(topic))
        else:
            text = _guide_text()
        return text, False

    temporary: list[Path] = []
    stdin_payload: str | None = None
    try:
        if name == "build":
            content = args.get("content")
            outs = args.get("out") or args.get("outputs")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("'content' is required (Markdown or a JSON spec)")
            if not isinstance(outs, list) or not outs or not all(
                    isinstance(o, str) and o for o in outs):
                raise ValueError("'out' is required (an array of .docx/.pdf paths)")
            fmt = str(args.get("format", "md")).lower()
            if fmt not in ("md", "json"):
                raise ValueError("'format' must be 'md' or 'json'")
            src = _write_temp(content, ".json" if fmt == "json" else ".md", cwd)
            temporary.append(src)
            argv = ["build", src.name]
            for out in outs:
                argv += ["-o", out]
            if args.get("engine"):
                argv += ["--engine", str(args["engine"])]
            if args.get("tagged"):
                argv += ["--tagged"]
            if isinstance(args.get("data"), dict):
                data_file = _write_temp(json.dumps(args["data"], ensure_ascii=False),
                                        ".json", cwd)
                temporary.append(data_file)
                argv += ["--data", data_file.name]
        elif name == "docx_outline":
            if not args.get("input"):
                raise ValueError("'input' is required (a .docx path)")
            argv = ["docx", "outline", str(args["input"]),
                    "--chars", str(int(args.get("chars", 100)))]
        elif name == "read_docx":
            if not args.get("input"):
                raise ValueError("'input' is required (a .docx, .json or .md path)")
            argv = ["read", str(args["input"])]
            if args.get("out"):
                argv += ["-o", str(args["out"])]
            if args.get("format"):
                argv += ["--format", str(args["format"])]
        elif name == "docx_edit":
            if not args.get("input") or not args.get("out"):
                raise ValueError("'input' and 'out' are required")
            argv = ["docx", "edit", str(args["input"]), "-o", str(args["out"])]
            if args.get("ops") is not None and not args.get("ops_file"):
                ops_file = _write_temp(
                    json.dumps(args["ops"], ensure_ascii=False), ".json", cwd)
                temporary.append(ops_file)
                argv += ["--ops", ops_file.name]
            elif args.get("ops_file"):
                argv += ["--ops", str(args["ops_file"])]
            if args.get("find") is not None:
                argv += ["--find", str(args["find"]), "--with", str(args.get("with", ""))]
            if args.get("pdf"):
                argv += ["--pdf", str(args["pdf"])]
            if args.get("engine"):
                argv += ["--engine", str(args["engine"])]
        elif name == "pdf_info":
            if not args.get("input"):
                raise ValueError("'input' is required (a .pdf path)")
            argv = ["pdf", "info", str(args["input"])]
        elif name == "pdf_extract":
            if not args.get("input"):
                raise ValueError("'input' is required (a .pdf path)")
            argv = ["pdf", "extract", str(args["input"])]
            if args.get("pages"):
                argv += ["--pages", str(args["pages"])]
            if args.get("out"):
                argv += ["-o", str(args["out"])]
        elif name == "pdf_search":
            if not args.get("input") or not args.get("text"):
                raise ValueError("'input' and 'text' are required")
            argv = ["pdf", "search", str(args["input"]), "--text", str(args["text"])]
            if args.get("pages"):
                argv += ["--pages", str(args["pages"])]
            if args.get("limit") is not None:
                argv += ["--limit", str(int(args["limit"]))]
            if args.get("context") is not None:
                argv += ["--context", str(int(args["context"]))]
        elif name == "verify":
            if not args.get("input"):
                raise ValueError("'input' is required")
            argv = ["verify", str(args["input"])]
            if args.get("engine"):
                argv += ["--engine", str(args["engine"])]
            if args.get("ignore"):
                argv += ["--ignore", str(args["ignore"])]
            if args.get("strict"):
                argv += ["--strict"]
            if args.get("check_doi"):
                argv += ["--check-doi"]
            if args.get("thumbnails"):
                argv += ["--thumbnails", str(args["thumbnails"])]
            if args.get("sheet"):
                argv += ["--sheet", str(args["sheet"])]
            if args.get("dpi") is not None:
                argv += ["--dpi", str(float(args["dpi"]))]
        elif name == "new_project":
            argv = ["new"]
            if args.get("list"):
                argv += ["--list"]
            else:
                if not args.get("template") or not args.get("out"):
                    raise ValueError("'template' and 'out' are required "
                                     "(or pass list=true)")
                argv += [str(args["template"]), "-o", str(args["out"])]
                if args.get("force"):
                    argv += ["--force"]
        elif name == "docx_comments":
            if not args.get("input"):
                raise ValueError("'input' is required")
            argv = ["docx", "comments", str(args["input"])]
            if args.get("out"):
                argv += ["-o", str(args["out"])]
        elif name in ("docx_accept", "docx_reject"):
            if not args.get("input") or not args.get("out"):
                raise ValueError("'input' and 'out' are required")
            argv = ["docx", name.split("_", 1)[1], str(args["input"]),
                    "-o", str(args["out"])]
            if args.get("pdf"):
                argv += ["--pdf", str(args["pdf"])]
            if args.get("engine"):
                argv += ["--engine", str(args["engine"])]
        elif name == "docx_compare":
            if not args.get("before") or not args.get("after"):
                raise ValueError("'before' and 'after' are required")
            argv = ["docx", "compare", str(args["before"]), str(args["after"])]
            if args.get("chars") is not None:
                argv += ["--chars", str(int(args["chars"]))]
            if args.get("full"):
                argv += ["--full"]
            if args.get("out"):
                argv += ["-o", str(args["out"])]
        elif name == "pdf_forms":
            if not args.get("input"):
                raise ValueError("'input' is required")
            argv = ["pdf", "forms", str(args["input"])]
        elif name == "pdf_fill":
            if not args.get("input") or not args.get("out"):
                raise ValueError("'input' and 'out' are required")
            data = args.get("data")
            if not isinstance(data, dict):
                raise ValueError("'data' must be an object of field name -> value")
            argv = ["pdf", "fill", str(args["input"]), "-o", str(args["out"]),
                    "--data", "-"]
            if args.get("flatten"):
                argv += ["--flatten"]
            stdin_payload = json.dumps(data, ensure_ascii=False)
        elif name == "pdf_edit":
            if not args.get("input") or not args.get("out"):
                raise ValueError("'input' and 'out' are required")
            argv = ["pdf", "edit", str(args["input"]), "-o", str(args["out"])]
            if args.get("ops") is not None and not args.get("ops_file"):
                ops_file = _write_temp(
                    json.dumps(args["ops"], ensure_ascii=False), ".json", cwd)
                temporary.append(ops_file)
                argv += ["--ops", ops_file.name]
            elif args.get("ops_file"):
                argv += ["--ops", str(args["ops_file"])]
            else:
                raise ValueError("'ops' or 'ops_file' is required")
            if args.get("browser"):
                argv += ["--browser", str(args["browser"])]
        elif name in ("doctor", "fonts"):
            argv = [name]
        else:  # pragma: no cover - guarded by _TOOL_NAMES
            raise ValueError(f"unsupported tool {name!r}")

        result = _run_cli(argv, cwd, stdin_payload)
        return json.dumps(result, ensure_ascii=False), not result.get("ok", True)
    except (ValueError, RuntimeError, OSError) as exc:
        return str(exc), True
    finally:
        for path in temporary:
            try:
                path.unlink()
            except OSError:
                pass


def handle(message: dict, cwd: str | Path | None = None) -> dict | None:
    """Handle one MCP JSON-RPC message; returns a response or None."""
    root = str(Path(cwd) if cwd else Path.cwd())
    method = message.get("method")
    msg_id = message.get("id")

    def ok(result):
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code, text):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}

    if method == "notifications/initialized" or method == "initialized":
        return None
    if method == "initialize":
        params = message.get("params") or {}
        version = params.get("protocolVersion") or PROTOCOL_VERSION
        return ok({
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "virasta", "version": __version__},
        })
    if msg_id is None:
        return None
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str):
            return err(-32602, "tools/call requires 'name'")
        if not isinstance(arguments, dict):
            return err(-32602, "'arguments' must be an object")
        text, is_error = _call_tool(name, arguments, root)
        return ok({"content": [{"type": "text", "text": text}],
                   "isError": is_error})
    return err(-32601, f"method not found: {method}")


def serve(cwd: str | Path | None = None) -> None:
    """Read newline-delimited JSON-RPC messages from stdin and answer on stdout."""
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    root = str(Path(cwd) if cwd else Path.cwd())
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": f"parse error: {exc.msg}"}}
        else:
            if not isinstance(message, dict):
                response = {"jsonrpc": "2.0", "id": None,
                            "error": {"code": -32600, "message": "invalid request"}}
            else:
                response = handle(message, cwd=root)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
