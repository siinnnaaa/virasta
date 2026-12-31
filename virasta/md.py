"""Markdown -> document spec.

Writing Markdown is the cheapest way for a language model (or a person) to
describe a document: it is what models emit natively, and it costs a fraction
of the tokens of the equivalent JSON spec.  This module converts that text into
the JSON spec the DOCX writer and the PDF renderer already understand.

Dialect
-------
* ``---`` front matter at the very top holds flat ``key: value`` options
  (page, fonts, header/footer, title).  Everything has a default, so a file
  without front matter is valid.
* ATX headings (``#`` … ``######``), paragraphs, hard line breaks (two
  trailing spaces or a trailing backslash).
* Bulleted (``- * +``) and numbered (``1.`` / ``1)`` / ``۱.``) lists, nested by
  indentation.
* Pipe tables with a ``---`` separator row; its dash counts set column widths
  when they differ.
* Fenced code blocks, block quotes, ``---`` rules and page breaks.
* Inline: ``**bold**``, ``*italic*``, ``_italic_``, ``~~strike~~`, ``code``,
  ``[text](url)`` and the HTML tags ``<u>``, ``<sub>``, ``<sup>``, ``<br>``.
* ``![caption](path){width=80mm}`` on a line of its own inserts an image.
* ``{{name}}`` placeholders are filled from the ``data`` mapping (templates).

The right-to-left flag of the page is detected from the content when the front
matter does not set ``rtl``.
"""

from __future__ import annotations

import html as _html
import json
import os
import re
from pathlib import Path
from typing import Any

from .model import CALLOUT_VARIANTS, PAGE_SIZES_MM, SpecError, parse_spec
from .text import (rtl_ratio, to_latin_digits, to_subscript,
                   to_superscript)

# ---------------------------------------------------------------------------
# Line grammar
# ---------------------------------------------------------------------------

_RE_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+|$)(.*?)[ \t]*$")
_RE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_RE_HR = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_RE_QUOTE = re.compile(r"^ {0,3}>(?:[ \t]?)(.*)$")
_RE_CALLOUT = re.compile(r"^ {0,3}>[ \t]*\[!([A-Za-z]+)\](?:[ \t]+(.*))?$")
_RE_LIST = re.compile(r"^([ \t]*)([-*+]|[0-9]{1,9}[.)]|[۰-۹]{1,9}[.)])[ \t]+(.*)$")
_RE_IMAGE = re.compile(
    r"^[ \t]*!\[([^\]]*)\]\(([^)\s]+)((?:[ \t]+\"[^\"]*\")?)\)(\{[^}]*\})?[ \t]*$")
_RE_COMMENT_LINE = re.compile(r"^ {0,3}<!--.*-->[ \t]*$")
_RE_PAGEBREAK = re.compile(
    r"^[ \t]*(?:<!--\s*page[\s_-]*break\s*-->|\\pagebreak|\\newpage|"
    r"<div[^>]*page-break-(?:after|before)[ \t]*:[ \t]*always[^>]*>[ \t]*</div>)"
    r"[ \t]*$", re.IGNORECASE)
_RE_SECTION = re.compile(
    r"^[ \t]*<!--\s*section\s*:\s*([A-Za-z0-9_.-]+)\s*-->[ \t]*$",
    re.IGNORECASE)
_RE_DELIM_CELL = re.compile(r"^:?-+:?$")
_RE_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.\-]*)\s*\}\}")
_RE_INDEX_INLINE = re.compile(r"\{\{\s*index\s*:\s*([^{}]+?)\s*\}\}", re.IGNORECASE)
_RE_BLOCK_INDEX = re.compile(r"blocks\[(\d+)\]")
_RE_HEADING_LABEL = re.compile(r"\s*\{#([A-Za-z_][A-Za-z0-9_\-.:]*)\}\s*$")
_RE_CAPTION = re.compile(r"^[ \t]*:[ \t]+(.+?)[ \t]*$")
_RE_REF_INLINE = re.compile(r"@([A-Za-z_][A-Za-z0-9_\-]*(?:\.[A-Za-z0-9_\-]+)*:?)")
_RE_CITE_INLINE = re.compile(r"\[@([^\]]+)\]")
_RE_FOOTNOTE_INLINE = re.compile(r"\[\^([^\]]+)\]")
_RE_FOOTNOTE_DEF = re.compile(r"^ {0,3}\[\^([^\]]+)\]:[ \t]*(.*)$")
_RE_ATTR = re.compile(
    r"(?:#([A-Za-z_][A-Za-z0-9_\-.:]*)|([A-Za-z_]+)\s*=\s*(?:\"([^\"]*)\"|([^\s}]+))|"
    r"([A-Za-z_]+))")


def _parse_attrs(text: str) -> dict[str, Any]:
    """Parse ``width=80mm height=4cm #fig1 numbered=false`` style attributes."""
    out: dict[str, Any] = {}
    for match in _RE_ATTR.finditer(text or ""):
        if match.group(1):
            out["label"] = match.group(1)
            continue
        name = (match.group(2) or match.group(5) or "").lower()
        if not name:
            continue
        raw = match.group(3) if match.group(3) is not None else (
            match.group(4) if match.group(4) is not None else None)
        if raw is None:
            if name in ("no-number", "unnumbered", "no_number"):
                out["numbered"] = False
            continue
        if name in ("numbered", "number", "numbered_"):
            low = str(raw).strip().lower()
            out["numbered"] = low not in ("false", "no", "off", "0")
        elif name == "label":
            out["label"] = raw.strip()
        else:
            out[name] = raw.strip()
    return out


def _is_blank(line: str) -> bool:
    return not line.strip()


def _split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line)]


def _is_delimiter_row(line: str) -> bool:
    if "-" not in line or "|" not in line:
        return False
    return all(_RE_DELIM_CELL.match(cell.replace(" ", "")) for cell in _split_row(line))


def _opens_table(lines: list[str], i: int) -> bool:
    return ("|" in lines[i] and i + 1 < len(lines)
            and _is_delimiter_row(lines[i + 1]))


def _starts_block(line: str) -> bool:
    """True when a non-blank line opens a block, which ends a running paragraph."""
    return bool(_RE_HEADING.match(line) or _RE_FENCE.match(line)
                or _RE_HR.match(line) or _RE_QUOTE.match(line)
                or _RE_LIST.match(line) or _RE_IMAGE.match(line)
                or _RE_PAGEBREAK.match(line) or line.lstrip().startswith("<!--")
                or _RE_FOOTNOTE_DEF.match(line)
                or line.lstrip().startswith("$$"))


def _join(lines: list[str]) -> str:
    """Join paragraph lines with a space, or a line break after a hard-break mark."""
    out = ""
    separator = ""
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        hard = raw.endswith("  ") or line.endswith("\\")
        if line.endswith("\\") and not line.endswith("\\\\"):
            line = line[:-1]
        out += separator + line
        separator = "\n" if hard else " "
    return out


# ---------------------------------------------------------------------------
# Inline formatting
# ---------------------------------------------------------------------------

_PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_RE_TICKS = re.compile(r"`+")
_RE_LINK = re.compile(r"\[((?:\\.|[^\\\[\]])*)\]\(([^()]*)\)")
_RE_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.\-]*:[^<>\s]*)>")
_RE_TAG = re.compile(r"<\s*(/?)\s*([A-Za-z][A-Za-z0-9]*)\b[^>]*>")
_RE_ANY_TAG = re.compile(r"</?[A-Za-z][^>]*>")
_RE_INLINE_IMG = re.compile(r"!\[[^\]]*\]\([^()]*\)")

_TAG_FLAGS = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic",
              "u": "underline", "ins": "underline", "s": "strike",
              "del": "strike", "strike": "strike", "sub": "subscript",
              "sup": "superscript", "code": "code"}
_DELIMS = ("**", "__", "~~", "*", "_")
_DELIM_FLAGS = {"**": "bold", "__": "bold", "~~": "strike",
                "*": "italic", "_": "italic"}


def _closer(text: str, start: int, delim: str) -> int:
    """Position of the delimiter that closes an emphasis opened before *start*."""
    k = start
    while True:
        k = text.find(delim, k)
        if k == -1:
            return -1
        before = text[k - 1] if k else ""
        after = text[k + len(delim): k + len(delim) + 1]
        # A closer must touch the text it ends, and an underscore never sits
        # inside a word (snake_case stays literal).
        if before and not before.isspace() and not (
                delim == "_" and before.isalnum() and after.isalnum()):
            return k
        k += len(delim)


def _scan(text: str, state: dict, runs: list) -> None:
    buf: list[str] = []

    def flush() -> None:
        if buf:
            chunk = _html.unescape("".join(buf))
            if chunk:
                runs.append((chunk, state))
            buf.clear()

    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        prev = text[i - 1] if i else ""
        if ch == "\\" and nxt and nxt in _PUNCT:
            buf.append(nxt)
            i += 2
            continue
        if ch == "{" and nxt == "{":
            m = _RE_INDEX_INLINE.match(text, i)
            if m:
                term = m.group(1).strip()
                if term:
                    flush()
                    runs.append((term, {**state, "index": term}))
                    i = m.end()
                    continue
        if ch == "`":
            ticks = _RE_TICKS.match(text, i).group(0)
            j = text.find(ticks, i + len(ticks))
            if j != -1:
                code = text[i + len(ticks):j]
                if (len(code) > 2 and code[0] == " " and code[-1] == " "
                        and code.strip()):
                    code = code[1:-1]
                flush()
                runs.append((_html.unescape(code), {**state, "code": True}))
                i = j + len(ticks)
                continue
        if ch == "<":
            m = _RE_AUTOLINK.match(text, i)
            if m:
                flush()
                url = m.group(1)
                runs.append((url, {**state, "link": url}))
                i = m.end()
                continue
            m = _RE_TAG.match(text, i)
            if m:
                closing, name = m.group(1) == "/", m.group(2).lower()
                if name == "br":
                    flush()
                    runs.append(("\n", state))
                    i = m.end()
                    continue
                flag = _TAG_FLAGS.get(name)
                if flag:
                    flush()
                    if closing:
                        state = {k: v for k, v in state.items() if k != flag}
                    else:
                        state = {**state, flag: True}
                    i = m.end()
                    continue
            m = _RE_ANY_TAG.match(text, i)
            if m:
                flush()
                i = m.end()
                continue
        if ch == "!":
            m = _RE_INLINE_IMG.match(text, i)
            if m:
                buf.append(m.group(0))
                i = m.end()
                continue
        if ch == "@" and not (prev and (prev.isalnum() or prev in "._-/")):
            m = _RE_REF_INLINE.match(text, i)
            if m:
                flush()
                runs.append(("", {**state, "ref": m.group(1)}))
                i = m.end()
                continue
        if ch == "$" and not text.startswith("$$", i):
            j = text.find("$", i + 1)
            if j > i + 1:
                body = text[i + 1:j]
                if (body and not body[0].isspace() and not body[-1].isspace()
                        and not (i > 0 and text[i - 1] == "\\")):
                    flush()
                    runs.append(("", {**state, "math": body}))
                    i = j + 1
                    continue
        if ch == "[":
            m = _RE_FOOTNOTE_INLINE.match(text, i)
            if m:
                flush()
                runs.append(("", {**state, "footnote": m.group(1).strip()}))
                i = m.end()
                continue
            m = _RE_CITE_INLINE.match(text, i)
            if m:
                flush()
                runs.append(("", {**state, "cite": m.group(1).strip()}))
                i = m.end()
                continue
            m = _RE_LINK.match(text, i)
            if m:
                flush()
                _scan(m.group(1), {**state, "link": m.group(2).strip()}, runs)
                i = m.end()
                continue
        matched = False
        for delim in _DELIMS:
            if not text.startswith(delim, i):
                continue
            after = text[i + len(delim): i + len(delim) + 1]
            if not after or after.isspace():
                continue
            if delim == "_" and prev.isalnum():
                continue
            j = _closer(text, i + len(delim), delim)
            if j <= i + len(delim):    # unclosed, or an empty span (a stray "**")
                continue
            flush()
            _scan(text[i + len(delim):j], {**state, _DELIM_FLAGS[delim]: True},
                  runs)
            i = j + len(delim)
            matched = True
            break
        if matched:
            continue
        buf.append(ch)
        i += 1
    flush()


def inline_runs(text: str) -> list[dict]:
    """Turn inline Markdown into run dicts, merging neighbours of one style."""
    pieces: list = []
    _scan(text, {}, pieces)
    merged: list[tuple[str, dict]] = []
    for chunk, style in pieces:
        special = any(k in style for k in ("ref", "cite", "math", "footnote",
                                            "index"))
        if merged and merged[-1][1] == style and not special:
            merged[-1] = (merged[-1][0] + chunk, style)
        else:
            merged.append((chunk, style))
    out = []
    for chunk, style in merged:
        run: dict = {"text": re.sub(r"[ \t]{2,}", " ", chunk)}
        run.update(style)
        out.append(run)
    return out


def _inline_plain(text: str) -> str:
    """Plain text for fields that cannot store rich runs (tables/captions).

    ``<sup>``/``<sub>`` markup becomes Unicode superscripts/subscripts so a
    cell such as ``10<sup>6</sup>`` keeps its exponent instead of collapsing
    to ``106``; the HTML and DOCX writers turn those back into real
    superscripts.
    """
    out: list[str] = []
    for run in inline_runs(text):
        chunk = run["text"]
        if run.get("superscript"):
            chunk = to_superscript(chunk)
        elif run.get("subscript"):
            chunk = to_subscript(chunk)
        out.append(chunk)
    return "".join(out)


def inline(text: str) -> tuple[str, list[dict] | None]:
    """``(plain text, runs or None)``; ``None`` when the text carries no formatting."""
    runs = inline_runs(text)
    plain = "".join(r["text"] for r in runs)
    if all(len(r) == 1 for r in runs):
        return plain, None
    return plain, runs


# ---------------------------------------------------------------------------
# Block reading
# ---------------------------------------------------------------------------


def _content(text: str, line: int, kind: str | None = None) -> dict:
    plain, runs = inline(text)
    block: dict = {"line": line}
    if kind:
        block["type"] = kind
    if runs:
        block["runs"] = runs
    else:
        block["text"] = plain
    return block


def _read_paragraph(lines: list[str], i: int) -> tuple[dict, int]:
    start = i
    buf: list[str] = []
    while (i < len(lines) and not _is_blank(lines[i])
           and not _starts_block(lines[i]) and not _opens_table(lines, i)):
        buf.append(lines[i])
        i += 1
    return _content(_join(buf), start + 1, "paragraph"), i


def _read_quote(lines: list[str], i: int) -> tuple[dict, int]:
    start = i
    # GitHub-style alert: ``> [!TIP] optional title`` followed by lines.
    cm = _RE_CALLOUT.match(lines[i])
    if cm and cm.group(1).lower() in CALLOUT_VARIANTS:
        variant = cm.group(1).lower()
        title = (cm.group(2) or "").strip()
        i += 1
        buf: list[str] = []
        while i < len(lines) and not _is_blank(lines[i]):
            m = _RE_QUOTE.match(lines[i])
            if m:
                buf.append(m.group(1))
            elif buf and not _starts_block(lines[i]) and not _opens_table(lines, i):
                buf.append(lines[i])
            else:
                break
            i += 1
        block = _content(_join(buf), start + 1)
        block["type"] = "callout"
        block["variant"] = variant
        if title:
            block["title"] = _inline_plain(title)
        return block, i

    buf: list[str] = []
    while i < len(lines) and not _is_blank(lines[i]):
        m = _RE_QUOTE.match(lines[i])
        if m:
            buf.append(m.group(1))
        elif buf and not _starts_block(lines[i]) and not _opens_table(lines, i):
            buf.append(lines[i])       # lazy continuation
        else:
            break
        i += 1
    block = _content(_join(buf), start + 1)
    block["type"] = "quote"
    return block, i


def _read_code(lines: list[str], i: int) -> tuple[dict, int]:
    start = i
    match = _RE_FENCE.match(lines[i])
    fence = match.group(1)
    info = (match.group(2) or "").strip().lower()
    char = fence[0]
    i += 1
    body: list[str] = []
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped and set(stripped) == {char} and len(stripped) >= len(fence):
            i += 1
            break
        body.append(lines[i])
        i += 1
    while body and not body[-1].strip():
        body.pop()
    text = "\n".join(body)
    info_kind = info.split()[0] if info else ""
    if info_kind in ("invoice", "chart", "algorithm"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SpecError(f"{info_kind} block starting at line {start + 1} is not "
                            f"valid JSON: {exc.msg} (line {exc.lineno}, column "
                            f"{exc.colno})", info_kind) from None
        if not isinstance(data, dict):
            raise SpecError(f"{info_kind} block at line {start + 1} must be a JSON "
                            "object", info_kind)
        data = dict(data)
        data["type"] = info_kind
        data["line"] = start + 1
        return data, i
    return {"type": "code", "text": text, "line": start + 1}, i


def _read_table(lines: list[str], i: int) -> tuple[dict, int]:
    start = i
    header = _split_row(lines[i])
    delimiters = _split_row(lines[i + 1])
    i += 2
    rows = [header]
    while (i < len(lines) and lines[i].strip() and "|" in lines[i]
           and not _starts_block(lines[i])):
        rows.append(_split_row(lines[i]))
        i += 1
    width = max(len(header), 1)
    fixed = [[_inline_plain(cell) for cell in (row + [""] * width)[:width]]
             for row in rows]
    block: dict = {"type": "table", "header": True, "rows": fixed,
                   "line": start + 1}

    delimiters = (delimiters + ["-"] * width)[:width]
    dashes = [len(d.replace(":", "")) for d in delimiters]
    if len(set(dashes)) > 1 and all(dashes):
        block["widths_pct"] = dashes
    aligns = []
    for d in delimiters:
        left, right = d.startswith(":"), d.endswith(":")
        aligns.append("center" if left and right else "right" if right
                      else "left" if left else None)
    if all(aligns) and len(set(aligns)) == 1:
        block["align"] = aligns[0]
    elif any(aligns):
        block["col_aligns"] = [a or "auto" for a in aligns]
    # Optional Pandoc-style caption line directly below the table:
    #   : توضیح جدول {#tbl1}
    if i < len(lines):
        m = _RE_CAPTION.match(lines[i])
        if m and not lines[i].lstrip().startswith("::"):
            raw = m.group(1).strip()
            attrs: dict[str, Any] = {}
            am = re.search(r"\s*\{([^}]*)\}\s*$", raw)
            if am:
                attrs = _parse_attrs(am.group(1))
                raw = raw[:am.start()].strip()
            if raw:
                block["caption"] = _inline_plain(raw)
            if attrs.get("label"):
                block["label"] = attrs["label"]
            if attrs.get("numbered") is False:
                block["numbered"] = False
            i += 1
    return block, i


def _read_list(lines: list[str], i: int) -> tuple[list[dict], int]:
    items: list[dict] = []
    stack: list[int] = []
    blank_before = False
    while i < len(lines):
        raw = lines[i]
        if _is_blank(raw):
            # A blank line only ends the list when no further item follows.
            j = i + 1
            while j < len(lines) and _is_blank(lines[j]):
                j += 1
            if j < len(lines) and _RE_LIST.match(lines[j]) and not _RE_HR.match(lines[j]):
                blank_before = True
                i = j
                continue
            break
        m = _RE_LIST.match(raw)
        if m and not _RE_HR.match(raw):
            indent = len(m.group(1).replace("\t", "    "))
            marker = m.group(2)
            while stack and indent < stack[-1]:
                stack.pop()
            if not stack or indent > stack[-1]:
                stack.append(indent)
            if marker in "-*+":
                kind, number, mark = "bullet", 0, marker
            else:
                kind, number = "number", int(to_latin_digits(marker[:-1]))
                mark = marker[-1]
            items.append({"level": len(stack) - 1, "kind": kind, "number": number,
                          "mark": mark, "parts": [m.group(3)], "line": i + 1,
                          "blank_before": blank_before})
            blank_before = False
            i += 1
            continue
        if _starts_block(raw) or _opens_table(lines, i) or not items:
            break
        items[-1]["parts"].append(raw.strip())
        i += 1

    # Items are grouped into list blocks.  A blank line before an item, a
    # changed marker, or a number that does not follow the previous one
    # ("1." twice), starts a new block, so two lists never merge; continuous
    # numbering survives the split because each block carries its first
    # number as "start".
    blocks: list[dict] = []
    for item in items:
        group = blocks[-1] if blocks else None
        if group is not None and (group["kind"] != item["kind"]
                                  or group["level"] != item["level"]
                                  or group["mark"] != item["mark"]
                                  or item["blank_before"]
                                  or (item["number"] and item["number"] != group["last"] + 1)):
            group = None
        if group is None:
            group = {"type": "bullets" if item["kind"] == "bullet" else "numbers",
                     "level": item["level"], "items": [], "line": item["line"],
                     "kind": item["kind"], "start": item["number"],
                     "last": item["number"], "mark": item["mark"]}
            blocks.append(group)
        group["last"] = item["number"]
        content = _content(_join(item["parts"]), item["line"])
        group["items"].append({"runs": content["runs"]} if "runs" in content
                              else content["text"])
    for group in blocks:
        kind, start = group.pop("kind"), group.pop("start")
        group.pop("last")
        group.pop("mark")
        if kind == "number" and start != 1:
            group["start"] = start
    return blocks, i


_UNIT_MM = {"mm": 1.0, "cm": 10.0, "pt": 25.4 / 72.0, "px": 25.4 / 96.0, "": 25.4 / 96.0}


def _length_mm(raw: str) -> float | None:
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)\s*(mm|cm|px|pt)?", raw.strip())
    if not m:
        return None
    return round(float(m.group(1)) * _UNIT_MM[m.group(2) or ""], 2)


def _read_image(m: re.Match) -> dict:
    path = m.group(2).strip("<>")
    if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:", path):
        raise SpecError("an image must be a local file path, not a URL "
                        f"({path[:60]})", "image")
    block: dict = {"type": "image", "path": path}
    caption = m.group(1).strip()
    if caption:
        block["caption"] = _inline_plain(caption)
    attrs_raw = m.group(4) or ""
    attrs_text = attrs_raw.strip()
    if attrs_text.startswith("{") and attrs_text.endswith("}"):
        attrs_text = attrs_text[1:-1]
    parsed = _parse_attrs(attrs_text)
    for name in ("width", "height"):
        if name in parsed:
            value = _length_mm(str(parsed[name]))
            if value is not None:
                block[f"{name}_mm"] = value
    if parsed.get("align"):
        align = _text(parsed["align"]).lower()
        if align in ("left", "right", "center", "start", "end", "auto"):
            block["align"] = align
    if parsed.get("alt"):
        block["alt"] = _text(parsed["alt"]).strip()
    if parsed.get("label"):
        block["label"] = parsed["label"]
    if parsed.get("numbered") is False:
        block["numbered"] = False
    if "width_mm" not in block and "height_mm" not in block:
        bare = re.fullmatch(r"\{\s*([0-9]*\.?[0-9]+\s*(?:mm|cm|px|pt)?)\s*\}",
                            attrs_raw.strip())
        if bare:
            block["width_mm"] = _length_mm(bare.group(1))
    return block


def _read_equation(lines: list[str], i: int) -> tuple[dict, int]:
    """Read ``$$ ... $$`` (one or several lines), optional ``{#label}``."""
    start = i
    first = lines[i].strip()
    attrs_text = ""
    if first.startswith("$$") and not first.startswith("$$$"):
        rest = first[2:]
        end = rest.rfind("$$")
        if end != -1:
            latex = rest[:end]
            attrs_text = rest[end + 2:].strip()
            i += 1
        else:
            parts = [rest]
            i += 1
            while i < len(lines):
                end = lines[i].rfind("$$")
                if end != -1:
                    parts.append(lines[i][:end])
                    attrs_text = lines[i][end + 2:].strip()
                    i += 1
                    break
                parts.append(lines[i])
                i += 1
            else:
                raise SpecError(f"equation starting at line {start + 1} is not "
                                "closed with '$$'", "equation")
            latex = "\n".join(parts)
    else:  # pragma: no cover - called only for lines starting with $$
        raise SpecError("equation must start with '$$'", "equation")
    latex = latex.strip()
    if not latex:
        raise SpecError(f"equation at line {start + 1} is empty", "equation")
    block: dict = {"type": "equation", "latex": latex, "line": start + 1}
    if attrs_text:
        if attrs_text.startswith("{") and attrs_text.endswith("}"):
            attrs_text = attrs_text[1:-1]
        attrs = _parse_attrs(attrs_text)
        if attrs.get("label"):
            block["label"] = attrs["label"]
        if attrs.get("numbered") is False:
            block["numbered"] = False
    return block, i


def _read_body(lines: list[str]) -> list[dict]:
    blocks: list[dict] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if _is_blank(line):
            i += 1
            continue
        if _RE_PAGEBREAK.match(line):
            blocks.append({"type": "page_break", "line": i + 1})
            i += 1
            continue
        section_match = _RE_SECTION.match(line)
        if section_match:
            blocks.append({"type": "section",
                           "name": section_match.group(1).strip(),
                           "line": i + 1})
            i += 1
            continue
        if _RE_COMMENT_LINE.match(line):
            i += 1
            continue
        if line.lstrip().startswith("<!--"):
            while i < n and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        m = _RE_HEADING.match(line)
        if m:
            text = re.sub(r"[ \t]+#+[ \t]*$", "", m.group(2).rstrip())
            label = None
            unnumbered = False
            am = re.search(r"[ \t]*\{([^{}]*)\}[ \t]*$", text)
            if am:
                tokens = am.group(1).split()
                attr_like = any(tok.startswith("#") for tok in tokens) or any(
                    tok.lstrip(".").lower() in
                    ("unnumbered", "no-number", "no_number") for tok in tokens)
                if attr_like:
                    text = text[:am.start()].rstrip()
                    for tok in tokens:
                        if tok.startswith("#") and len(tok) > 1:
                            label = tok[1:]
                        elif tok.lstrip(".").lower() in (
                                "unnumbered", "no-number", "no_number"):
                            unnumbered = True
            else:
                lm = _RE_HEADING_LABEL.search(text)
                if lm:
                    label = lm.group(1)
                    text = text[:lm.start()].rstrip()
            block = _content(text, i + 1)
            block["type"] = "heading"
            block["level"] = len(m.group(1))
            if label:
                block["label"] = label
            if unnumbered:
                block["unnumbered"] = True
            blocks.append(block)
            i += 1
            continue
        if line.lstrip().startswith("$$"):
            block, i = _read_equation(lines, i)
            blocks.append(block)
            continue
        fm_def = _RE_FOOTNOTE_DEF.match(line)
        if fm_def:
            start = i
            body = [fm_def.group(2)]
            i += 1
            while i < len(lines) and not _is_blank(lines[i]) and not _starts_block(lines[i]):
                body.append(lines[i].strip())
                i += 1
            blocks.append({"type": "footnote_def", "key": fm_def.group(1).strip(),
                           "text": _inline_plain(_join(body)), "line": start + 1})
            continue
        if _RE_FENCE.match(line):
            block, i = _read_code(lines, i)
            blocks.append(block)
            continue
        if _RE_HR.match(line):
            blocks.append({"type": "divider", "line": i + 1})
            i += 1
            continue
        m = _RE_IMAGE.match(line)
        if m:
            block = _read_image(m)
            block["line"] = i + 1
            blocks.append(block)
            i += 1
            continue
        if _RE_QUOTE.match(line):
            block, i = _read_quote(lines, i)
            blocks.append(block)
            continue
        if _opens_table(lines, i):
            block, i = _read_table(lines, i)
            blocks.append(block)
            continue
        if _RE_LIST.match(line):
            new, i = _read_list(lines, i)
            blocks.extend(new)
            continue
        block, i = _read_paragraph(lines, i)
        if block.get("text", "").strip() or block.get("runs"):
            blocks.append(block)
    return blocks


# ---------------------------------------------------------------------------
# Front matter
# ---------------------------------------------------------------------------

_MARGIN_KEYS = ("top", "right", "bottom", "left")


def _parse_scalar(raw: str) -> Any:
    raw = raw.strip()
    if raw[:1] in "{[":
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SpecError(f"invalid JSON value {raw!r}: {exc.msg}", "front matter")
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] == '"':
        try:
            decoded = json.loads(raw)
            if isinstance(decoded, str):
                return decoded
        except json.JSONDecodeError:
            pass
        return raw[1:-1]
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] == "'":
        return raw[1:-1]
    low = raw.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~", ""):
        return None
    for cast in (int, float):
        try:
            return cast(raw)
        except ValueError:
            pass
    return raw


def _json_balanced(text: str) -> bool:
    """True when brackets/braces outside JSON strings are balanced."""
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and not in_string


def _read_front_matter(lines: list[str]) -> tuple[dict, int]:
    """``(options, index of the first body line)``."""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    options: dict[str, Any] = {}
    i = 1
    while i < len(lines) and lines[i].strip() != "---":
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        key, sep, value = line.partition(":")
        if not sep or not key.strip().isidentifier():
            raise SpecError(f"front matter line {i + 1} must look like 'key: value', "
                            f"got {line.strip()!r}; close the front matter with a "
                            "'---' line before the document starts", "front matter")
        # A JSON array/object may span several lines:
        #   glossary: [
        #     {"term": "...", "definition": "..."}
        #   ]
        if value.strip()[:1] in "[{":
            start_line = i + 1
            while (i + 1 < len(lines) and lines[i + 1].strip() != "---"
                   and not _json_balanced(value)):
                i += 1
                value += "\n" + lines[i]
            if not _json_balanced(value):
                raise SpecError(f"front matter value starting at line {start_line} "
                                "is not closed (missing ']' or '}')", "front matter")
        options[key.strip().lower()] = _parse_scalar(value)
        i += 1
    if i >= len(lines):
        raise SpecError("front matter is not closed with a second '---' line",
                        "front matter")
    return options, i + 1


def _margins(value: Any, key: str) -> dict | float:
    if isinstance(value, dict):
        return {k: float(v) for k, v in value.items() if k in _MARGIN_KEYS}
    if isinstance(value, (list, tuple)):
        nums = [float(v) for v in value]
    else:
        parts = [p for p in re.split(r"[,\s]+", str(value).strip()) if p]
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            nums = []
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        return {"top": nums[0], "bottom": nums[0],
                "left": nums[1], "right": nums[1]}
    if len(nums) == 4:
        return dict(zip(_MARGIN_KEYS, nums))
    raise SpecError(f"{key} needs 1, 2 or 4 numbers (top, right, bottom, left), "
                    f"got {value!r}", "front matter")


def _page_size(value: Any) -> dict:
    if isinstance(value, str):
        name = value.strip().lower()
        if name in PAGE_SIZES_MM:
            return {"size": name}
        m = re.fullmatch(r"([0-9]*\.?[0-9]+)\s*[x×,]\s*([0-9]*\.?[0-9]+)\s*(?:mm)?",
                         value.strip(), re.IGNORECASE)
        if m:
            return {"size": [float(m.group(1)), float(m.group(2))]}
        raise SpecError(f"unknown page size {value!r}; use one of "
                        f"{', '.join(sorted(PAGE_SIZES_MM))} or 'WxH' in mm",
                        "front matter")
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return {"size": [float(value[0]), float(value[1])]}
    raise SpecError("size must be a paper name or 'WxH'", "front matter")


def _hex_color(value: Any, key: str) -> str:
    text = str(value).strip().lstrip("#")
    if re.fullmatch(r"(?:[0-9A-Za-z]{3}|[0-9A-Fa-f]{6})", text):
        return text.lower()
    raise SpecError(f"{key} must be a colour like '#1a2b3c', got {value!r}",
                    "front matter")


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def apply_options(spec: dict, options: dict, source_dir: str | None = None,
                  warnings: list[str] | None = None) -> None:
    """Fold front-matter options into the spec dict (modified in place)."""
    page: dict = {}
    defaults: dict = {}
    meta: dict = {}
    normalize: dict = {}
    labels: dict = {}
    page_numbers: dict | None = None
    digits: str | None = None
    references: dict | None = None

    for key, value in options.items():
        if key in ("title", "subject", "author", "description", "creator"):
            meta[key] = _text(value)
        elif key == "keywords":
            meta["keywords"] = ("، ".join(str(v).strip() for v in value if str(v).strip())
                                if isinstance(value, list) else _text(value))
        elif key == "abstract":
            meta["abstract"] = _text(value)
        elif key in ("authors", "affiliations"):
            meta[key] = value
        elif key == "statements":
            if not isinstance(value, dict):
                raise SpecError("statements must be a JSON object of name -> text",
                                "front matter")
            spec["statements"] = {**spec.get("statements", {}), **value}
        elif key in ("funding", "competing_interests", "data_availability",
                     "author_contributions", "acknowledgements", "ai_statement",
                     "ethics", "limitations", "broader_impact", "reproducibility",
                     "code_availability", "license"):
            if value is not None and _text(value):
                spec["statements"] = {**spec.get("statements", {}),
                                      key: _text(value)}
        elif key in ("glossary", "abbreviations"):
            spec[key] = value
        elif key == "chapter_numbering":
            spec["chapter_numbering"] = bool(value)
        elif key in ("lang", "language"):
            meta["language"] = _text(value)
        elif key == "rtl":
            if value is None or str(value).lower() == "auto":
                continue
            page["rtl"] = bool(value)
        elif key == "size":
            page.update(_page_size(value))
        elif key == "landscape":
            page["orientation"] = "landscape" if value else "portrait"
        elif key in ("margin", "margins"):
            page["margins_mm"] = _margins(value, key)
        elif key == "columns":
            try:
                page["columns"] = int(value)
            except (TypeError, ValueError):
                raise SpecError(f"columns must be an integer 1-4, got {value!r}",
                                "front matter") from None
        elif key in ("column_gap_mm", "column_gap"):
            try:
                page["column_gap_mm"] = float(value)
            except (TypeError, ValueError):
                raise SpecError(f"column_gap_mm must be a number, got {value!r}",
                                "front matter") from None
        elif key == "font":
            defaults["font"] = _text(value)
        elif key == "latin_font":
            defaults["latin_font"] = _text(value)
        elif key in ("font_size", "size_pt"):
            defaults["size_pt"] = float(value)
        elif key == "color":
            defaults["color"] = _hex_color(value, key)
        elif key == "line_spacing":
            defaults["line_spacing"] = float(value)
        elif key == "align":
            defaults["align"] = _text(value).lower()
        elif key == "latin_size_ratio":
            try:
                defaults["latin_size_ratio"] = float(value)
            except (TypeError, ValueError):
                raise SpecError(f"latin_size_ratio must be a number, got {value!r}",
                                "front matter") from None
        elif key == "lists":
            defaults["list_numbering"] = _text(value).lower()
        elif key == "style":
            spec["style"] = _text(value)
        elif key == "cover":
            spec["cover"] = bool(value)
        elif key in ("date", "institution"):
            meta[key] = _text(value)
        elif key == "word_toc":
            spec["word_toc"] = bool(value)
        elif key == "table_caption":
            placement = _text(value).lower()
            if placement not in ("above", "below"):
                raise ValueError("table_caption: expected 'above' or 'below'")
            spec["table_caption"] = placement
        elif key == "digits":
            digits = _text(value).lower()
            normalize["digits"] = digits
        elif key == "quotes":
            normalize["quotes"] = True
        elif key == "toc":
            if isinstance(value, bool):
                spec["toc"] = value
            elif isinstance(value, int):
                spec["toc"] = True
                spec["toc_levels"] = value
            elif value:
                spec["toc"] = True
                labels["toc"] = _text(value)
        elif key == "toc_levels":
            spec["toc_levels"] = int(value)
        elif key == "toc_title":
            labels["toc"] = _text(value)
        elif key == "heading_numbers":
            if isinstance(value, int) and not isinstance(value, bool):
                spec["heading_numbers"] = value > 0
                spec["heading_number_depth"] = int(value)
            else:
                spec["heading_numbers"] = bool(value)
        elif key == "heading_number_depth":
            spec["heading_number_depth"] = int(value)
        elif key == "bookmarks":
            spec["bookmarks"] = bool(value)
        elif key in ("list_of_figures", "list_of_tables"):
            if isinstance(value, str) and value.strip().lower() not in (
                    "true", "yes", "on", "false", "no", "off"):
                spec[key] = True
                labels[key] = value.strip()
            else:
                spec[key] = bool(value)
        elif key == "sections":
            spec["sections"] = value
        elif key == "front_matter_roman":
            spec["front_matter_roman"] = bool(value)
        elif key == "index":
            spec["index"] = bool(value)
        elif key == "equations":
            spec["equations"] = _text(value).lower()
        elif key == "tagged":
            spec["tagged"] = bool(value)
        elif key in ("figure_label", "table_label", "equation_label",
                     "references_title"):
            target = {"figure_label": "figure", "table_label": "table",
                      "equation_label": "equation",
                      "references_title": "references"}[key]
            labels[target] = _text(value)
        elif key == "citation_style":
            spec["citation_style"] = _text(value).lower()
        elif key == "csl":
            spec["csl"] = _text(value)
        elif key == "refs":
            path = Path(_text(value))
            if not path.is_absolute():
                path = Path(source_dir or os.getcwd()) / path
            if not path.exists():
                raise SpecError(f"refs file not found: {path}", "front matter")
            from .refs import parse_bibtex
            references = parse_bibtex(path.read_text(encoding="utf-8-sig"),
                                      warnings=warnings)
        elif key in ("header", "footer"):
            text = _text(value)
            if "{page}" in text:
                page_numbers = {"format": text, "position": key}
            elif text:
                spec[key] = {"text": text}
        elif key == "page_numbers":
            if value is False or value is None:
                continue
            fmt = "{page} / {total}" if value is True else _text(value)
            page_numbers = {"format": fmt, "position": "footer"}
        elif key == "spec":
            if not isinstance(value, dict):
                raise SpecError("spec must be a JSON object", "front matter")
            for name, inner in value.items():
                if isinstance(inner, dict) and isinstance(spec.get(name), dict):
                    spec[name] = {**spec[name], **inner}
                else:
                    spec[name] = inner
        else:
            import difflib
            hint = difflib.get_close_matches(key, OPTION_KEYS, n=1, cutoff=0.6)
            suggestion = f" did you mean {hint[0]!r}?" if hint else ""
            raise SpecError(
                f"unknown front-matter key {key!r};{suggestion} valid keys: "
                + ", ".join(sorted(OPTION_KEYS)), "front matter")

    if page_numbers:
        if digits:
            page_numbers["digits"] = digits
        spec["page_numbers"] = page_numbers
    if normalize:
        spec["normalize"] = {**spec.get("normalize", {}), **normalize}
    if defaults:
        spec["defaults"] = {**spec.get("defaults", {}), **defaults}
    if meta:
        spec["meta"] = {**spec.get("meta", {}), **meta}
    if page:
        spec["page"] = {**spec.get("page", {}), **page}
    if labels:
        spec["labels"] = {**spec.get("labels", {}), **labels}
    if references is not None:
        spec["references"] = references


OPTION_KEYS = (
    "abbreviations", "abstract", "acknowledgements", "ai_statement", "align",
    "author", "author_contributions", "authors", "affiliations", "bookmarks",
    "chapter_numbering", "citation_style", "color", "column_gap",
    "column_gap_mm", "columns", "competing_interests", "csl",
    "cover", "creator", "data_availability", "date", "description", "digits",
    "equation_label", "equations", "ethics", "figure_label", "font",
    "font_size", "footer",
    "funding", "glossary", "header", "heading_number_depth", "heading_numbers",
    "index", "institution", "keywords", "lang", "language", "landscape",
    "latin_font", "latin_size_ratio",
    "license", "limitations", "line_spacing", "list_of_figures", "list_of_tables", "lists",
    "margin", "margins", "page_numbers", "quotes", "references_title", "refs",
    "broader_impact", "reproducibility", "code_availability",
    "front_matter_roman", "rtl", "sections", "size", "size_pt", "spec",
    "statements", "style", "subject", "table_caption", "table_label", "tagged",
    "title", "toc", "toc_levels", "toc_title",
    "word_toc",
)


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def fill_placeholders(text: str, data: dict) -> tuple[str, list[str]]:
    """Replace ``{{key}}`` with values from *data*; return ``(text, unfilled)``."""
    unfilled: list[str] = []

    def sub(match: re.Match) -> str:
        key = match.group(1)
        if key in data:
            value = data[key]
            if value is None:
                return ""
            if isinstance(value, bool):
                return str(value).lower()
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            return str(value)

        if key not in unfilled:
            unfilled.append(key)
        return match.group(0)

    return _RE_PLACEHOLDER.sub(sub, text), unfilled


def _block_text(blocks: list[dict]) -> str:
    words: list[str] = []
    for b in blocks:
        words.extend(r["text"] for r in b.get("runs", []))
        if "text" in b:
            words.append(b["text"])
        for item in b.get("items", []):
            if isinstance(item, dict):
                words.extend(r["text"] for r in item["runs"])
            else:
                words.append(str(item))
        for row in b.get("rows", []):
            words.extend(row)
    return " ".join(words)


def markdown_to_spec(text: str, *, source_dir: str | os.PathLike | None = None,
                     data: dict | None = None) -> tuple[dict, list[str]]:
    """Convert Markdown text into a validated spec dict.

    Returns ``(spec, warnings)``.  Errors carry the Markdown line number.
    """
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    warnings: list[str] = []
    if data or "{{" in text:
        # Without data the placeholders stay; say so, whatever was passed.
        text, unfilled = fill_placeholders(text, data or {})
        if unfilled:
            warnings.append("placeholders without a value were left as is: "
                            + ", ".join(unfilled))
    lines = text.split("\n")
    options, body_start = _read_front_matter(lines)
    blocks = _read_body(lines[body_start:])
    if not blocks:
        raise SpecError("the Markdown has no content", "markdown")
    line_of = [b.pop("line") + body_start for b in blocks]

    footnotes: dict[str, str] = {}
    kept_blocks: list[dict] = []
    kept_lines: list[int] = []
    for block, line in zip(blocks, line_of):
        if block.get("type") == "footnote_def":
            footnotes[block["key"]] = block["text"]
        else:
            kept_blocks.append(block)
            kept_lines.append(line)
    blocks, line_of = kept_blocks, kept_lines
    if not blocks:
        raise SpecError("the Markdown has no content", "markdown")

    base_dir = os.path.abspath(os.fspath(source_dir)) if source_dir else os.getcwd()
    spec: dict = {"blocks": blocks}
    if footnotes:
        spec["footnotes"] = footnotes
    apply_options(spec, options, base_dir, warnings=warnings)

    title = spec.get("meta", {}).get("title", "").strip()
    first = blocks[0] if blocks else {}
    first_is_same_title = (
        first.get("type") == "title"
        or (first.get("type") == "heading" and first.get("level") == 1)) \
        and (first.get("text") or "".join(r["text"] for r in first.get("runs", []))) == title
    if title and not first_is_same_title and not options.get("cover"):
        blocks.insert(0, {"type": "title", "text": title, "align": "center"})
        line_of.insert(0, 1)

    page = spec.setdefault("page", {})
    if "rtl" not in page:
        page["rtl"] = rtl_ratio(_block_text(blocks)) >= 0.5
    numbers = spec.get("page_numbers")
    if numbers and "digits" not in numbers:
        numbers["digits"] = "fa" if page["rtl"] else "en"

    try:
        parse_spec(spec, source_dir=base_dir, resolve=False)
    except SpecError as exc:
        message = exc.args[0]
        if exc.path and message.startswith(exc.path + ": "):
            message = message[len(exc.path) + 2:]
        m = _RE_BLOCK_INDEX.match(exc.path or "")
        if m and int(m.group(1)) < len(line_of):
            message = f"{message} (Markdown line {line_of[int(m.group(1))]})"
        raise SpecError(message, exc.path) from None
    return spec, warnings


def load_markdown(path: str | os.PathLike, *, data: dict | None = None):
    """Load a Markdown file; return ``(DocumentSpec, warnings)``."""
    path = os.fspath(path)
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise SpecError(f"no such file: {path}", "markdown") from None
    base_dir = os.path.dirname(os.path.abspath(path))
    spec, warnings = markdown_to_spec(text, source_dir=base_dir, data=data)
    return parse_spec(spec, source_dir=base_dir), warnings


def markdown_to_blocks(text: str, *, source_dir: str | os.PathLike | None = None
                       ) -> list:
    """Markdown fragment -> model block objects (for inserting into a DOCX)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = [b for b in _read_body(lines) if b.get("type") != "footnote_def"]
    if not blocks:
        raise SpecError("the Markdown fragment has no content", "markdown")
    from .model import _parse_block, _parse_normalization
    norm = _parse_normalization(None, "normalize")
    base_dir = os.path.abspath(os.fspath(source_dir)) if source_dir else os.getcwd()
    out = []
    for i, raw in enumerate(blocks):
        raw.pop("line", None)
        out.extend(_parse_block(raw, f"blocks[{i}]", norm, base_dir))
    return out
