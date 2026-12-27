"""Chain several PDF operations in one command (``virasta pdf edit``).

The ops are a JSON array of objects, each with an ``"op"`` name and the
parameters of the matching ``pdf <op>`` command.  They run in order on a
temporary copy of the input; the output file is written only when every op
succeeded (atomic).  Page ranges always refer to the document as it is at
that step, so a ``delete`` or ``pages`` op changes the numbering of the ops
after it.

Example::

    [
      {"op": "redact", "text": "Sara Smith", "fill": "none"},
      {"op": "watermark", "text": "DRAFT", "opacity": 0.15},
      {"op": "numbers", "format": "{page} / {total}", "digits": "en"}
    ]
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from . import pdf_tools
from .pdf_tools import PdfError

#: Parameters accepted by every op (name -> allowed keys).
OP_KEYS: dict[str, set[str]] = {
    "redact": {"text", "pages", "rect_mm", "fill"},
    "highlight": {"text", "pages", "color", "opacity"},
    "stamp": {"text", "page", "x_mm", "y_mm", "width_mm", "height_mm",
              "font", "size_pt", "color", "align", "direction", "opacity"},
    "watermark": {"text", "image", "pages", "position", "angle", "size_pt",
                  "color", "opacity", "width_mm", "height_mm", "font",
                  "browser"},
    "numbers": {"format", "digits", "position", "align", "size_pt", "color",
                "font", "show_on_first_page", "skip_first", "browser"},
    "rotate": {"angle", "pages"},
    "crop": {"pages", "margins_mm", "box_mm"},
    "delete": {"pages"},
    "reorder": {"order"},
    "pages": {"pages"},
    "metadata": {"title", "author", "subject", "keywords", "creator"},
    "toc": {"toc"},
    "fill": {"data", "flatten"},
    "encrypt": {"user_password", "owner_password", "permissions",
                "algorithm"},
    "decrypt": {"password"},
}

#: Commands that only read or produce several files and make no sense in a chain.
_NOT_CHAINABLE = ("info", "extract", "search", "render", "forms", "merge",
                  "split")


def _err(index: int, name: str, message: str) -> PdfError:
    return PdfError(f"op {index} ({name}): {message}")


def _number(value: Any, index: int, name: str, field: str,
            *, allow_none: bool = True) -> float | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _err(index, name, f"'{field}' must be a number, got {value!r}")
    return float(value)


def _number4(value: Any, index: int, name: str, field: str) -> list[float]:
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",")]
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise _err(index, name,
                   f"'{field}' must be [x0, y0, x1, y1] (four numbers), got {value!r}")
    try:
        return [float(v) for v in value]
    except (TypeError, ValueError):
        raise _err(index, name,
                   f"'{field}' must be [x0, y0, x1, y1] (four numbers), got {value!r}") from None


def _text_param(value: Any, index: int, name: str, field: str,
                *, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise _err(index, name, f"'{field}' is required")
        return None
    if not isinstance(value, str):
        raise _err(index, name, f"'{field}' must be a string, got {value!r}")
    if required and not value.strip():
        raise _err(index, name, f"'{field}' must not be empty")
    return value


def _bool_param(value: Any, index: int, name: str, field: str,
                default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise _err(index, name, f"'{field}' must be true or false, got {value!r}")
    return value


def _line_breaks(text: str) -> str:
    return text.replace("\\r\\n", "\n").replace("\\n", "\n")


def _validate_op(index: int, raw: Any) -> dict[str, Any]:
    """Return a normalised op dict; raise PdfError with the op index on error."""
    if not isinstance(raw, dict):
        raise _err(index, "?", "each op must be an object with an 'op' key")
    name = raw.get("op")
    if not isinstance(name, str) or not name:
        raise _err(index, "?", "missing 'op' name; valid ops: "
                   + ", ".join(sorted(OP_KEYS)))
    name = name.strip().lower()
    if name not in OP_KEYS:
        if name in _NOT_CHAINABLE:
            raise _err(index, name,
                       f"'{name}' cannot be chained; use 'virasta pdf {name}' directly")
        raise _err(index, name, "unknown op; valid ops: "
                   + ", ".join(sorted(OP_KEYS)))
    allowed = OP_KEYS[name]
    unknown = sorted(k for k in raw if k != "op" and k not in allowed)
    if unknown:
        raise _err(index, name,
                   f"unknown parameter(s) {', '.join(repr(k) for k in unknown)}; "
                   f"valid parameters: {', '.join(sorted(allowed)) or '(none)'}")
    p = {k: raw[k] for k in raw if k != "op"}

    if name == "redact":
        if not p.get("text") and p.get("rect_mm") is None:
            raise _err(index, name, "redact needs 'text' or 'rect_mm'")
        if p.get("text") is not None:
            _text_param(p["text"], index, name, "text", required=True)
        if p.get("rect_mm") is not None:
            p["rect_mm"] = _number4(p["rect_mm"], index, name, "rect_mm")
        if "fill" in p:
            _text_param(p["fill"], index, name, "fill")
    elif name == "highlight":
        p["text"] = _text_param(p.get("text"), index, name, "text", required=True)
        if "opacity" in p:
            p["opacity"] = _number(p["opacity"], index, name, "opacity",
                                   allow_none=False)
    elif name == "stamp":
        p["text"] = _line_breaks(
            _text_param(p.get("text"), index, name, "text", required=True))
        p.setdefault("page", "1")
        p.setdefault("size_pt", 12.0)
        p.setdefault("color", "000000")
        p.setdefault("align", "right")
        p.setdefault("direction", "auto")
        p.setdefault("opacity", 1.0)
        for field in ("x_mm", "y_mm", "width_mm", "height_mm", "size_pt",
                      "opacity"):
            if field in p and p[field] is not None:
                p[field] = _number(p[field], index, name, field, allow_none=False)
        _text_param(p.get("font"), index, name, "font")
        if p["direction"] not in ("auto", "rtl", "ltr"):
            raise _err(index, name, "'direction' must be auto, rtl or ltr")
    elif name == "watermark":
        has_text = bool(p.get("text"))
        has_image = bool(p.get("image"))
        if has_text == has_image:
            raise _err(index, name, "watermark needs exactly one of 'text' or 'image'")
        if p.get("text") is not None:
            _text_param(p["text"], index, name, "text")
        if p.get("image") is not None:
            _text_param(p["image"], index, name, "image")
        p.setdefault("position", "diagonal")
        if p["position"] not in ("diagonal", "center", "tile"):
            raise _err(index, name, "'position' must be diagonal, center or tile")
        p.setdefault("angle", -45.0)
        p.setdefault("color", "808080")
        p.setdefault("opacity", 0.15)
        for field in ("angle", "opacity"):
            p[field] = _number(p[field], index, name, field, allow_none=False)
        for field in ("size_pt", "width_mm", "height_mm"):
            if p.get(field) is not None:
                p[field] = _number(p[field], index, name, field)
        _text_param(p.get("font"), index, name, "font")
        _text_param(p.get("browser"), index, name, "browser")
    elif name == "numbers":
        p.setdefault("format", "{page} / {total}")
        p.setdefault("digits", "fa")
        p.setdefault("position", "footer")
        p.setdefault("align", "center")
        p.setdefault("size_pt", 9.0)
        p.setdefault("color", "666666")
        if "show_on_first_page" in p and "skip_first" in p:
            raise _err(index, name,
                       "use either 'show_on_first_page' or 'skip_first', not both")
        skip = _bool_param(p.pop("skip_first", None), index, name,
                           "skip_first", False)
        show = _bool_param(p.get("show_on_first_page"), index, name,
                           "show_on_first_page", not skip)
        p["show_on_first_page"] = show
        if p["digits"] not in ("fa", "en"):
            raise _err(index, name, "'digits' must be fa or en")
        if p["position"] not in ("footer", "header"):
            raise _err(index, name, "'position' must be footer or header")
        p["size_pt"] = _number(p["size_pt"], index, name, "size_pt",
                               allow_none=False)
        for field in ("format", "color", "align"):
            _text_param(p.get(field), index, name, field, required=True)
        _text_param(p.get("font"), index, name, "font")
        _text_param(p.get("browser"), index, name, "browser")
    elif name == "rotate":
        if "angle" not in p:
            raise _err(index, name, "'angle' is required (multiple of 90)")
        p["angle"] = int(_number(p["angle"], index, name, "angle",
                                 allow_none=False))
    elif name == "crop":
        if p.get("margins_mm") is not None:
            m = p["margins_mm"]
            if isinstance(m, (int, float)) and not isinstance(m, bool):
                p["margins_mm"] = float(m)
            elif isinstance(m, dict):
                bad = sorted(k for k in m if k not in ("top", "right",
                                                       "bottom", "left"))
                if bad:
                    raise _err(index, name,
                               f"unknown margins_mm key(s): {', '.join(bad)}")
                p["margins_mm"] = {
                    k: _number(v, index, name, f"margins_mm.{k}",
                               allow_none=False)
                    for k, v in m.items()}
            else:
                raise _err(index, name,
                           "'margins_mm' must be a number or an object with "
                           "top/right/bottom/left")
        if p.get("box_mm") is not None:
            p["box_mm"] = _number4(p["box_mm"], index, name, "box_mm")
    elif name in ("delete", "pages"):
        if p.get("pages") is None:
            raise _err(index, name, "'pages' is required, e.g. \"1-3,5\"")
    elif name == "reorder":
        order = p.get("order")
        if order is None:
            raise _err(index, name, "'order' is required, e.g. [3, 1, 2]")
        if isinstance(order, str):
            order = [part.strip() for part in order.split(",") if part.strip()]
        if not isinstance(order, (list, tuple)) or not order:
            raise _err(index, name, "'order' must be a non-empty array of page numbers")
        try:
            p["order"] = [int(v) for v in order]
        except (TypeError, ValueError):
            raise _err(index, name, "'order' must contain only page numbers") from None
    elif name == "metadata":
        if not p:
            raise _err(index, name,
                       "metadata needs at least one of title, author, subject, "
                       "keywords, creator")
        for key, value in p.items():
            if not isinstance(value, str):
                raise _err(index, name, f"'{key}' must be a string")
    elif name == "toc":
        entries = p.get("toc")
        if isinstance(entries, dict) and "toc" in entries:
            entries = entries["toc"]
        if not isinstance(entries, list):
            raise _err(index, name, "'toc' must be an array of [level, title, page]")
        p["toc"] = entries
    elif name == "fill":
        if not isinstance(p.get("data"), dict):
            raise _err(index, name, "'data' is required and must be an object of field -> value")
        p["flatten"] = _bool_param(p.get("flatten"), index, name, "flatten", False)
    elif name == "encrypt":
        p.setdefault("user_password", "")
        p.setdefault("algorithm", "aes256")
        for field in ("user_password", "owner_password", "algorithm"):
            _text_param(p.get(field), index, name, field)
        if p.get("permissions") is not None and not isinstance(
                p["permissions"], (str, list)):
            raise _err(index, name,
                       "'permissions' must be a comma string or an array of names")
    elif name == "decrypt":
        p.setdefault("password", "")
        _text_param(p.get("password"), index, name, "password")
    return {"op": name, **p}


def validate_ops(ops: Any) -> list[dict[str, Any]]:
    """Validate every op up front and return the normalised list."""
    if isinstance(ops, dict) and "ops" in ops:
        ops = ops["ops"]
    if not isinstance(ops, list) or not ops:
        raise PdfError("ops must be a non-empty JSON array of {'op': name, ...} objects")
    prepared = [_validate_op(i, raw) for i, raw in enumerate(ops, 1)]
    for i, op in enumerate(prepared, 1):
        if op["op"] == "encrypt" and i != len(prepared):
            raise _err(i, "encrypt",
                       "encrypt must be the last op (later ops cannot edit an "
                       "encrypted file)")
    return prepared


def _run_op(op: dict[str, Any], src: Path, dst: Path,
            browser: str | None) -> dict:
    """Run one normalised op from *src* to *dst* and return its report."""
    name = op["op"]
    p = {k: v for k, v in op.items() if k != "op"}
    if name == "redact":
        return pdf_tools.redact(src, dst, text=p.get("text"),
                                pages=p.get("pages"), rect_mm=p.get("rect_mm"),
                                fill=p.get("fill", "ffffff"))
    if name == "highlight":
        return pdf_tools.highlight(src, dst, text=p["text"], pages=p.get("pages"),
                                   color=p.get("color", "FFF176"),
                                   opacity=p.get("opacity", 1.0))
    if name == "stamp":
        return pdf_tools.stamp_text(
            src, dst, p["text"], page=p.get("page", "1"),
            x_mm=p.get("x_mm"), y_mm=p.get("y_mm"),
            width_mm=p.get("width_mm"), height_mm=p.get("height_mm"),
            font=p.get("font"), size_pt=p.get("size_pt", 12.0),
            color=p.get("color", "000000"), align=p.get("align", "right"),
            direction=p.get("direction", "auto"),
            opacity=p.get("opacity", 1.0))
    if name == "watermark":
        return pdf_tools.watermark(
            src, dst, text=p.get("text"), image=p.get("image"),
            pages=p.get("pages"), position=p.get("position", "diagonal"),
            angle=p.get("angle", -45.0), size_pt=p.get("size_pt"),
            color=p.get("color", "808080"), opacity=p.get("opacity", 0.15),
            width_mm=p.get("width_mm"), height_mm=p.get("height_mm"),
            font=p.get("font"), browser=p.get("browser", browser))
    if name == "numbers":
        return pdf_tools.add_page_numbers(
            src, dst, format=p.get("format", "{page} / {total}"),
            digits=p.get("digits", "fa"), position=p.get("position", "footer"),
            align=p.get("align", "center"), size_pt=p.get("size_pt", 9.0),
            color=p.get("color", "666666"), font=p.get("font"),
            show_on_first_page=p.get("show_on_first_page", True),
            browser=p.get("browser", browser))
    if name == "rotate":
        return pdf_tools.rotate(src, p["angle"], dst, pages=p.get("pages"))
    if name == "crop":
        return pdf_tools.crop(src, dst, pages=p.get("pages"),
                              margins_mm=p.get("margins_mm"),
                              box_mm=p.get("box_mm"))
    if name == "delete":
        return pdf_tools.delete_pages(src, p["pages"], dst)
    if name == "reorder":
        return pdf_tools.reorder_pages(src, p["order"], dst)
    if name == "pages":
        return pdf_tools.extract_pages(src, p["pages"], dst)
    if name == "metadata":
        return pdf_tools.set_metadata(src, dst, **p)
    if name == "toc":
        return pdf_tools.set_toc(src, dst, p["toc"])
    if name == "fill":
        return pdf_tools.fill_form(src, dst, p["data"],
                                   flatten=p.get("flatten", False))
    if name == "encrypt":
        return pdf_tools.encrypt(
            src, dst, user_password=p.get("user_password", ""),
            owner_password=p.get("owner_password"),
            permissions=p.get("permissions"),
            algorithm=p.get("algorithm", "aes256"))
    if name == "decrypt":  # pragma: no cover - guarded by validate_ops
        return pdf_tools.decrypt(src, dst, password=p.get("password", ""))
    raise PdfError(f"unknown op {name!r}")  # pragma: no cover


def apply_pdf_ops(path: str | Path, out: str | Path, ops: Any, *,
                  browser: str | None = None) -> dict:
    """Apply *ops* in order to *path* and write the result to *out*.

    Nothing is written to *out* unless every op succeeds.  The input file is
    left untouched (even when *out* is the same path).
    """
    prepared = validate_ops(ops)
    source = Path(path)
    target = Path(out)
    if not source.exists():
        raise PdfError(f"input file not found: {source}")
    warnings: list[str] = []
    results: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="virasta-pdfedit-") as tmp:
        folder = Path(tmp)
        current = folder / "step-000.pdf"
        shutil.copyfile(source, current)
        for index, op in enumerate(prepared, 1):
            name = op["op"]
            nxt = folder / f"step-{index:03d}.pdf"
            try:
                report = _run_op(op, current, nxt, browser)
            except PdfError as exc:
                raise _err(index, name, str(exc)) from None
            except Exception as exc:
                raise _err(index, name, str(exc)) from None
            if not nxt.exists():
                raise _err(index, name, "the op produced no output file")
            entry = {"op": name}
            for key, value in report.items():
                if key != "path":
                    entry[key] = value
            for warning in report.get("warnings") or []:
                if warning not in warnings:
                    warnings.append(warning)
            results.append(entry)
            current = nxt
        final_pages = pdf_tools.info(current)["pages"]
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        try:
            shutil.copyfile(current, tmp_out)
            os.replace(tmp_out, target)
        finally:
            if tmp_out.exists():
                try:
                    tmp_out.unlink()
                except OSError:
                    pass
    result = {
        "path": str(target),
        "ops": len(prepared),
        "pages": final_pages,
        "results": results,
    }
    if warnings:
        result["warnings"] = warnings
    return result
