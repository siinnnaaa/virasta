"""Unicode, Persian and bidi text utilities.

This module is deliberately dependency free.  It is the single source of truth
for every direction decision in the package: the DOCX writer, the HTML/PDF
renderer and the CLI all call into it.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import insort
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Character classes
# ---------------------------------------------------------------------------

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
LATIN_DIGITS = "0123456789"

_PERSIAN_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate(PERSIAN_DIGITS)}
_ARABIC_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate(ARABIC_DIGITS)}
_FA_DIGIT_MAP = {ord(c): PERSIAN_DIGITS[i] for i, c in enumerate(LATIN_DIGITS)}

#: Plain-text Unicode superscript/subscript forms used in table cells and
#: captions, where rich runs are not stored in the spec string.
_SUPERSCRIPT_MAP = {
    "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴",
    "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹",
    "+": "⁺", "-": "⁻", "=": "⁼", "(": "⁽", ")": "⁾",
    "a": "ᵃ", "b": "ᵇ", "c": "ᶜ", "d": "ᵈ", "e": "ᵉ", "f": "ᶠ",
    "g": "ᵍ", "h": "ʰ", "i": "ⁱ", "j": "ʲ", "k": "ᵏ", "l": "ˡ",
    "m": "ᵐ", "n": "ⁿ", "o": "ᵒ", "p": "ᵖ", "r": "ʳ", "s": "ˢ",
    "t": "ᵗ", "u": "ᵘ", "v": "ᵛ", "w": "ʷ", "x": "ˣ", "y": "ʸ",
    "z": "ᶻ", "A": "ᴬ", "B": "ᴮ", "D": "ᴰ", "E": "ᴱ", "G": "ᴳ",
    "H": "ᴴ", "I": "ᴵ", "J": "ᴶ", "K": "ᴷ", "L": "ᴸ", "M": "ᴹ",
    "N": "ᴺ", "O": "ᴼ", "P": "ᴾ", "R": "ᴿ", "T": "ᵀ", "U": "ᵁ",
    "V": "ⱽ", "W": "ᵂ", "*": "⁎",
}
_SUBSCRIPT_MAP = {
    "0": "₀", "1": "₁", "2": "₂", "3": "₃", "4": "₄",
    "5": "₅", "6": "₆", "7": "₇", "8": "₈", "9": "₉",
    "+": "₊", "-": "₋", "=": "₌", "(": "₍", ")": "₎",
    "a": "ₐ", "e": "ₑ", "h": "ₕ", "i": "ᵢ", "j": "ⱼ",
    "k": "ₖ", "l": "ₗ", "m": "ₘ", "n": "ₙ", "o": "ₒ",
    "p": "ₚ", "r": "ᵣ", "s": "ₛ", "t": "ₜ", "u": "ᵤ",
    "v": "ᵥ", "x": "ₓ",
}
_SUPERSCRIPT_REVERSE = {v: k for k, v in _SUPERSCRIPT_MAP.items()}
_SUBSCRIPT_REVERSE = {v: k for k, v in _SUBSCRIPT_MAP.items()}


def to_superscript(text: str) -> str:
    """Convert digits/symbols to Unicode superscripts for plain-text cells."""
    text = to_latin_digits(text)
    return "".join(_SUPERSCRIPT_MAP.get(ch, ch) for ch in text)


def to_subscript(text: str) -> str:
    """Convert digits/symbols to Unicode subscripts for plain-text cells."""
    text = to_latin_digits(text)
    return "".join(_SUBSCRIPT_MAP.get(ch, ch) for ch in text)


def script_segments(text: str) -> list[tuple[str, str]]:
    """Split Unicode superscript/subscript characters back into normal text.

    Returns ``[(segment_text, "normal"|"superscript"|"subscript"), ...]``;
    used by the HTML and DOCX writers to render table-cell exponents as real
    superscripts instead of relying on fallback fonts for Unicode glyphs.
    """
    if not text:
        return []
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    kind = "normal"

    def flush() -> None:
        nonlocal buf
        if buf:
            out.append(("".join(buf), kind))
            buf = []

    for ch in text:
        if ch in _SUPERSCRIPT_REVERSE:
            new_kind, normal = "superscript", _SUPERSCRIPT_REVERSE[ch]
        elif ch in _SUBSCRIPT_REVERSE:
            new_kind, normal = "subscript", _SUBSCRIPT_REVERSE[ch]
        else:
            new_kind, normal = "normal", ch
        if new_kind != kind:
            flush()
            kind = new_kind
        buf.append(normal)
    flush()
    return out

# ---------------------------------------------------------------------------
# Caret / underscore auto-scripts (x^2, GF(2^5), Z_7, s_{i-2})
# ---------------------------------------------------------------------------

_RE_SCRIPT_OP = re.compile(
    r"(\^|_)(?:\{([^{}]+)\}|\(([^()]+)\)|([0-9]+|[A-Za-z]|\*)(?![A-Za-z0-9]))")
_RE_SCRIPT_PROTECT = re.compile(r"(\{\{.*?\}\}|https?://[^\s]+|www\.[^\s]+)")
_GREEK = "αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"


def _is_script_base(ch: str) -> bool:
    return bool(ch) and (ch.isalnum() or ch in ")]}" or ch in _GREEK)


def autoscript_segments(text: str) -> list[tuple[str, str]]:
    """Split ``x^2`` / ``Z_7`` / ``s_{i-2}`` into normal and script segments.

    Returns ``[(text, "normal"|"superscript"|"subscript"), ...]``.  Braces
    around a multi-character script are removed, Persian digits are converted
    to ASCII, code/links/LaTeX are not handled here (callers skip those runs),
    and URLs, ``{{placeholders}}`` and ordinary snake_case names are left
    alone.
    """
    if not text or ("^" not in text and "_" not in text):
        return [(text, "normal")] if text else []
    out: list[tuple[str, str]] = []

    def add(chunk: str, kind: str = "normal") -> None:
        if not chunk:
            return
        if out and out[-1][1] == kind:
            out[-1] = (out[-1][0] + chunk, kind)
        else:
            out.append((chunk, kind))

    parts = _RE_SCRIPT_PROTECT.split(text)
    for index, part in enumerate(parts):
        if index % 2:
            add(part)
            continue
        pos = 0
        for match in _RE_SCRIPT_OP.finditer(part):
            op = match.group(1)
            content = (match.group(2) if match.group(2) is not None
                       else match.group(3) if match.group(3) is not None
                       else match.group(4))
            start = match.start()
            prev = part[start - 1] if start > 0 else ""
            if not _is_script_base(prev):
                continue
            if op == "_":
                # Only short math-style bases: Z_7, s_i, GF_2, x_{i-2};
                # keep file_name_1 and user_id intact.
                j = start
                while j > 0 and (part[j - 1].isalnum() or part[j - 1] in "_"):
                    j -= 1
                base = part[j:start]
                if len(base) > 2:
                    continue
            if start < pos:
                continue
            add(part[pos:start])
            add(to_latin_digits(content),
                "superscript" if op == "^" else "subscript")
            pos = match.end()
        if pos < len(part):
            add(part[pos:])
    return out


def auto_script_unicode(text: str) -> str:
    """Convert ``x^2`` / ``Z_7`` markers to Unicode super/subscripts.

    Used for plain-string fields (table cells, captions) that cannot hold
    separate runs.  A script that contains a character with no Unicode
    super/subscript form keeps its ``^``/``_`` marker rather than losing it.
    """
    if not text or ("^" not in text and "_" not in text):
        return text
    out: list[str] = []
    for chunk, kind in autoscript_segments(text):
        if kind == "normal":
            out.append(chunk)
            continue
        table = _SUPERSCRIPT_MAP if kind == "superscript" else _SUBSCRIPT_MAP
        converted = "".join(table.get(ch, "") for ch in chunk)
        if len(converted) == len(chunk):
            out.append(converted)
        else:
            out.append(("^" if kind == "superscript" else "_") + chunk)
    return "".join(out)


#: Bidi control characters that should never leak into a generated document.
BIDI_CONTROLS = dict.fromkeys(
    [0x200E, 0x200F, 0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
     0x2066, 0x2067, 0x2068, 0x2069],
    None,
)

#: Persian letter normalisation map (Arabic forms -> Persian forms).
_ARABIC_TO_PERSIAN = {
    0x064A: 0x06CC,  # ARABIC YEH        -> FARSI YEH
    0x0649: 0x06CC,  # ALEF MAKSURA      -> FARSI YEH
    0x0643: 0x06A9,  # ARABIC KAF        -> KEHEH
    0x06C0: 0x0647,  # HEH WITH YEH ABOVE-> HEH (rare typo)
}

_ZWNJ = "‌"
_TATWEEL = 0x0640

# Ranges that contain right-to-left scripts (Arabic, Hebrew + presentation forms).
_RTL_RANGES = (
    (0x0590, 0x05FF), (0x0600, 0x06FF), (0x0700, 0x074F), (0x0750, 0x077F),
    (0x0780, 0x07BF), (0x07C0, 0x07FF), (0x0800, 0x083F), (0x0840, 0x085F),
    (0x0860, 0x086F), (0x0870, 0x089F), (0x08A0, 0x08FF), (0xFB1D, 0xFB4F),
    (0xFB50, 0xFDFF), (0xFE70, 0xFEFF), (0x10800, 0x10FFF),
    (0x1E800, 0x1EFFF),
)


def _in_ranges(cp: int) -> bool:
    for lo, hi in _RTL_RANGES:
        if lo <= cp <= hi:
            return True
    return False


def is_rtl_char(ch: str) -> bool:
    """True for letters of RTL scripts (strong R/AL characters)."""
    return unicodedata.bidirectional(ch) in ("R", "AL")


def in_rtl_block(ch: str) -> bool:
    """True if the code point belongs to an RTL script block (incl. digits/punct)."""
    return _in_ranges(ord(ch))


def is_persian_letter(ch: str) -> bool:
    return "؀" <= ch <= "ۿ" or "ﭐ" <= ch <= "﷿" or "ﹰ" <= ch <= "﻿"


def is_zwnj(ch: str) -> bool:
    return ch == _ZWNJ


# ---------------------------------------------------------------------------
# Direction detection
# ---------------------------------------------------------------------------

def first_strong_direction(text: str) -> str | None:
    """UAX #9 rules P2/P3: direction of the first strong character."""
    for ch in text:
        cls = unicodedata.bidirectional(ch)
        if cls in ("R", "AL"):
            return "rtl"
        if cls == "L":
            return "ltr"
    return None


def detect_direction(text: str, default: str = "ltr") -> str:
    """Detect paragraph direction using the first strong character.

    ``default`` is returned for text without strong characters (numbers,
    punctuation, whitespace, emoji).  Defaults to ``"ltr"`` so English is the
    default language, as required.
    """
    default = "rtl" if default == "rtl" else "ltr"
    return first_strong_direction(text) or default


def has_rtl(text: str) -> bool:
    return any(is_rtl_char(ch) for ch in text)


def has_ltr(text: str) -> bool:
    """True for Latin-script letters (used to keep pure-Latin runs LTR)."""
    return any(unicodedata.bidirectional(ch) == "L" for ch in text)


def is_mixed_script(text: str) -> bool:
    """True when *text* contains both RTL letters and Latin letters."""
    return has_rtl(text) and has_ltr(text)


def latin_script_size(size_pt: float, ratio: float) -> float:
    """Font size for Latin segments inside a mixed RTL line.

    Rounded to the half-point grid Word stores (``w:sz``/``w:szCs``), with a
    4 pt floor; a ratio of 1 returns *size_pt* unchanged.
    """
    if not ratio or ratio == 1:
        return size_pt
    return max(4.0, round(size_pt * ratio * 2) / 2)


# ---------------------------------------------------------------------------
# Number + Latin unit in RTL text
# ---------------------------------------------------------------------------

_NUMERIC = r"[0-9۰-۹٠-٩]+(?:[٫.,][0-9۰-۹٠-٩]+)*"
_NUMERIC_RANGE = rf"{_NUMERIC}(?:[ \t]*[–—\-~][ \t]*{_NUMERIC})?"
_LATIN_UNIT = r"[A-Za-z\u0370-\u03ff\u00b5][A-Za-z0-9/\u0370-\u03ff\u00b5°º٪%·]{0,8}"
_BOUNDARY = r"(?:^|[\s–—\-~،؛:()«»\[\]{}])"

_RE_SPACED_UNIT = re.compile(
    rf"({_BOUNDARY})({_NUMERIC_RANGE})[ \t]+({_LATIN_UNIT})(?![A-Za-z0-9٫])"
)
_RE_JOINED_UNIT = re.compile(
    rf"({_BOUNDARY})({_NUMERIC_RANGE})({_LATIN_UNIT})(?![A-Za-z0-9٫])"
)
_RE_REVERSED_UNIT = re.compile(
    rf"({_BOUNDARY})({_LATIN_UNIT})[ \t]+({_NUMERIC_RANGE})(?![A-Za-z0-9٫])"
)
_LRE = "\u202a"
_PDF = "\u202c"
# Characters that make a number a Latin/technical token: Latin letters,
# Greek letters/unit symbols (Ω, µ, μ, …), percent and degree signs.
_LATIN_TOKEN_CHARS = r"A-Za-z0-9۰-۹٠-٩\u0370-\u03ff\u00b5%٪°º"
# Parentheses are isolated only when they contain Latin/digits and NO Persian
# letters; a mixed phrase such as «(قطع حدود 362kHz)» must stay RTL with only
# its token isolated, otherwise Word reverses the Persian words inside it.
_RE_LTR_SPAN = re.compile(
    rf"(?:\([^()\u0600-\u06FF]*[A-Za-z][^()\u0600-\u06FF]*\)"
    rf"|/[{_LATIN_TOKEN_CHARS}]+(?:[./:–—\-_+|]{{1,2}}[{_LATIN_TOKEN_CHARS}]+)*"
    rf"|[{_LATIN_TOKEN_CHARS}]+(?:[./:–—\-_+|]{{1,2}}[{_LATIN_TOKEN_CHARS}]+)*[٪%]?)"
)
_RE_LATIN_DIGITS = re.compile(
    r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9-]*)[ \t]+"
    r"([0-9۰-۹٠-٩]+(?:[./][0-9۰-۹٠-٩]+)*)(?![A-Za-z0-9])"
)

_KNOWN_UNITS = frozenset(
    "m cm mm km nm um s ms us ns min h d bps kbps mbps gbps tbps "
    "hz khz mhz ghz b kb mb gb tb w kw v kv a ma db px pt dpi rpm fps "
    "c f kpa mpa bar rpm".split()
)


def join_latin_units(text: str) -> str:
    """Keep ``number + Latin unit`` as one LTR token in RTL text.

    In an RTL paragraph, a space between a number and a Latin unit makes Word
    and Chrome display the unit to the *left* of the number («m ۱۰۰» instead of
    «100m», «Gbps ۱» instead of «1Gbps»), and Persian-Indic digits (AN) keep
    that reversed order even without a space.  Joining the token and using
    ASCII digits for it gives the standard LTR form: ``100m``, ``1Gbps``,
    ``10Mbps–1Gbps``, ``10–50m``.  A reversed source form of a known unit
    («m ۱۰۰») is normalised too; Latin references such as «RFC ۷۹۱» stay intact.
    """
    if not text or not any(ch.isdigit() for ch in text):
        return text

    def _join_spaced(m: re.Match) -> str:
        unit = m[3]
        # All-caps words of 3+ letters are standard names ("802.11 PHY",
        # "RFC 791"), and mod/div are arithmetic operators ("17 mod 5"), not
        # units that should glue to a number.
        if (unit.isupper() and len(unit) > 2) or unit.lower() in ("mod", "div"):
            return m[0]
        return f"{m[1]}{to_latin_digits(m[2])}{unit}"

    def _fix_reversed(m: re.Match) -> str:
        unit = m[2].lower().lstrip("°º")
        if unit in _KNOWN_UNITS:
            return f"{m[1]}{to_latin_digits(m[3])}{m[2]}"
        return m[0]

    parts = re.split(r"(\{\{.*?\}\})", text)
    for i in range(0, len(parts), 2):  # leave {{placeholders}} untouched
        piece = parts[i]
        piece = _RE_JOINED_UNIT.sub(
            lambda m: f"{m[1]}{to_latin_digits(m[2])}{m[3]}", piece)
        piece = _RE_SPACED_UNIT.sub(_join_spaced, piece)
        piece = _RE_REVERSED_UNIT.sub(_fix_reversed, piece)
        parts[i] = piece
    return "".join(parts)


_SCRIPT_CHARS = "".join(sorted(set(_SUPERSCRIPT_REVERSE) | set(_SUBSCRIPT_REVERSE)))
_MATH_OP = r"(?:[+\-−×÷⊕·*/=<>≤≥≠≈≡≅∼~→↦∈]|mod\b|div\b)"
_MATH_ATOM = (
    rf"(?:\([^()\n]+\)"
    rf"|(?:[0-9۰-۹٠-٩]+(?:\.[0-9۰-۹٠-٩]+)?[A-Za-zµμΩ%٪]*'?"
    rf"|[A-Za-z][A-Za-z0-9]{{0,8}}'?|[{_GREEK}])[{_SCRIPT_CHARS}]*)")
_RE_SIGNED_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])(?P<tok>[+\-−][0-9۰-۹٠-٩]+(?:\.[0-9۰-۹٠-٩]+)?"
    r"[A-Za-zµμΩ%٪]*)(?![A-Za-z0-9])")
_RE_MATH_PRODUCT = re.compile(
    r"(?<![A-Za-z0-9۰-۹٠-٩])\([^()\n]*\)(?:[ \t]*\([^()\n]*\))+"
    r"(?![A-Za-z0-9۰-۹٠-٩])")
_MATH_CONNECTOR = rf"(?:[ \t]*{_MATH_OP}[ \t]*|[ \t]+(?=\())"
_RE_MATH_EXPR = re.compile(
    rf"(?<![A-Za-z0-9۰-۹٠-٩])(?P<expr>[+\-−≡]?{_MATH_ATOM}"
    rf"(?:{_MATH_CONNECTOR}{_MATH_ATOM})+)(?![A-Za-z0-9۰-۹٠-٩])")


def _valid_math(expr: str) -> bool:
    if any(ch.isdigit() for ch in expr):
        return True
    return any(ch in "=×÷⊕+−<>≤≥≠≈*" for ch in expr)


def _wrap_plain_ltr(piece: str, left: str = _LRE, right: str = _PDF) -> str:
    def _wrap(m: re.Match) -> str:
        tok = m.group(0)
        # Plain Latin words ("Sara Smith", "GET") already render fine in RTL;
        # only digits, separators and parentheses can flip under bidi.
        if not (any(ch in "./:–—-_+()" for ch in tok)
                or (any(ch.isdigit() for ch in tok) and has_ltr(tok))):
            return tok
        return f"{left}{to_latin_digits(tok)}{right}"

    piece = _RE_LTR_SPAN.sub(_wrap, piece)
    return _RE_LATIN_DIGITS.sub(
        lambda m: f"{left}{m[1]} {to_latin_digits(m[2])}{right}", piece)


def _isolate_piece(piece: str, left: str = _LRE, right: str = _PDF) -> str:
    spans: list[tuple[int, int]] = []
    for regex in (_RE_MATH_PRODUCT, _RE_SIGNED_TOKEN):
        for match in regex.finditer(piece):
            spans.append((match.start(), match.end()))
    for match in _RE_MATH_EXPR.finditer(piece):
        expr = match.group("expr")
        if _valid_math(expr):
            spans.append((match.start(), match.end()))
    spans.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    out: list[str] = []
    pos = 0
    for start, end in spans:
        if start < pos:
            continue
        out.append(_wrap_plain_ltr(piece[pos:start], left, right))
        out.append(f"{left}{to_latin_digits(piece[start:end])}{right}")
        pos = end
    out.append(_wrap_plain_ltr(piece[pos:], left, right))
    return "".join(out)


def _isolate_with(text: str, left: str, right: str) -> str:
    if not text:
        return text
    text = join_latin_units(text)
    parts = re.split(r"(\{\{.*?\}\})", text)
    for i in range(0, len(parts), 2):
        parts[i] = _isolate_piece(parts[i], left, right)
    return "".join(parts)


def isolate_caption_label(text: str) -> str:
    """Isolate a caption label unless it is purely Persian/digits.

    Generated labels such as ``شکل ۲-۱`` must keep their Persian digits;
    running the generic LTR-token isolator would turn ``۲-۱`` into ASCII
    ``2-1``.  Latin labels (``Figure 1``) are still isolated normally.
    """
    if not has_ltr(text):
        return text
    return isolate_rtl_ltr_tokens(text)


def isolate_rtl_ltr_tokens(text: str) -> str:
    """Normalise and isolate Latin/technical tokens inside RTL prose.

    Numbers alone in Persian prose keep their digits («۱۰ فصل»), but numeric
    ranges, IP/CIDR/MAC addresses, Latin parentheticals and number+unit
    quantities must read left-to-right in both Word and Chrome.  Wrapping each
    token in LRE…PDF (U+202A…U+202C) with ASCII digits keeps «۴۶–۱۵۰۰»,
    «۲۵۵.۲۵۵.۲۵۵.۲۵۲», «/30», «۱۰۰ m» and «FCS (CRC-32)» in their natural
    order; a bare Persian number stays untouched.
    """
    return _isolate_with(text, _LRE, _PDF)


def isolate_rtl_ltr_tokens_lrm(text: str) -> str:
    """LRM-marked variant of :func:`isolate_rtl_ltr_tokens` for DOCX.

    Word handles LRM (U+200E) marks around technical tokens without the
    run-reordering side effect that LRE/PDF controls have across formatted
    runs (inline code, bold, italic), while keeping ranges, IPs, signs,
    parentheses and number+unit tokens in their left-to-right order.
    """
    return _isolate_with(text, "\u200e", "\u200e")


def document_direction(spec) -> str:
    """Base direction of the document (used as the default for every block).

    An explicit ``defaults.direction`` wins; otherwise an RTL page (as detected
    from the document language / majority of letters by the Markdown reader)
    makes the whole document RTL.  Individual blocks can still override this
    with ``direction: ltr`` / ``direction: rtl``.
    """
    d = getattr(getattr(spec, "defaults", None), "direction", "auto")
    if d in ("rtl", "ltr"):
        return d
    return "rtl" if getattr(getattr(spec, "page", None), "rtl", False) else "ltr"


def rtl_ratio(text: str) -> float:
    """Fraction of letters that are RTL letters (0.0 for empty text)."""
    rtl = ltr = 0
    for ch in text:
        cls = unicodedata.bidirectional(ch)
        if cls in ("R", "AL"):
            rtl += 1
        elif cls == "L":
            ltr += 1
    total = rtl + ltr
    return rtl / total if total else 0.0


# ---------------------------------------------------------------------------
# Run segmentation (used by the DOCX writer)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RunSegment:
    text: str
    rtl: bool


def _char_class(ch: str, base: str) -> str:
    """Coarse bidi class used for run splitting: 'R', 'L' or 'N'."""
    cls = unicodedata.bidirectional(ch)
    if cls in ("LRE", "LRO", "PDF", "PDI", "LRM"):
        # Keep directional isolates/marks with the LTR token they wrap.
        return "L"
    if cls in ("R", "AL", "AN"):
        return "R"
    if cls == "EN":
        # Persian/Arabic-Indic digits behave like RTL text inside Persian
        # paragraphs (this is what Word itself writes), ASCII digits stay LTR.
        if "۰" <= ch <= "۹" or "٠" <= ch <= "٩":
            return "R" if base == "rtl" else "L"
        return "L"
    if cls == "L":
        return "L"
    return "N"


def segment_runs(text: str, base: str | None = None) -> list[RunSegment]:
    """Split *text* into runs of RTL and LTR text.

    Neutral characters (spaces, punctuation) are resolved the way the Unicode
    bidi algorithm does at the paragraph level: between two same-direction
    runs they join that run, otherwise they take the paragraph direction.
    Each returned segment is safe to place in a single Word run with or
    without the ``w:rtl`` flag.
    """
    if not text:
        return []
    if base is None:
        base = detect_direction(text)
    base = "rtl" if base == "rtl" else "ltr"

    classes = [_char_class(ch, base) for ch in text]

    # Resolve neutral runs.
    resolved = list(classes)
    i = 0
    n = len(text)
    while i < n:
        if classes[i] != "N":
            i += 1
            continue
        j = i
        while j < n and classes[j] == "N":
            j += 1
        prev_cls = classes[i - 1] if i > 0 else None
        next_cls = classes[j] if j < n else None
        if prev_cls == next_cls and prev_cls in ("R", "L"):
            fill = prev_cls
        else:
            fill = "R" if base == "rtl" else "L"
        for k in range(i, j):
            resolved[k] = fill
        i = j

    segments: list[RunSegment] = []
    start = 0
    for idx in range(1, n + 1):
        if idx == n or resolved[idx] != resolved[start]:
            segments.append(RunSegment(text[start:idx], resolved[start] == "R"))
            start = idx
    return segments


# ---------------------------------------------------------------------------
# Table column widths
# ---------------------------------------------------------------------------

_NARROW_CHARS = "ilIjtf.,:;!|'`/\\()[]{}-"
_WIDE_CHARS = "mwMW@%&"


def estimate_text_width_em(text: str) -> float:
    """Approximate the rendered width of *text* in font-size units (em)."""
    total = 0.0
    for ch in text:
        if ch.isspace():
            total += 0.28
        elif unicodedata.bidirectional(ch) in ("R", "AL"):
            total += 0.55
        elif ch in _NARROW_CHARS:
            total += 0.32
        elif ch in _WIDE_CHARS:
            total += 0.85
        elif ch.isdigit():
            total += 0.52
        elif ch.isupper():
            total += 0.66
        else:
            total += 0.54
    return total


def auto_column_widths_pct(rows: list[list[str]], *,
                           padding_em: float = 1.4,
                           min_pct: float = 8.0) -> list[float]:
    """Content-aware column widths as percentages summing to 100.

    Every column gets enough room for its longest unbreakable token (such as
    ``(Bandwidth)``) plus cell padding, and a share proportional to its typical
    cell text instead of an equal split across all columns.
    """
    n_cols = max((len(row) for row in rows), default=0)
    if n_cols == 0:
        return []
    minimums: list[float] = []
    desired: list[float] = []
    for c in range(n_cols):
        cells = [row[c] if c < len(row) else "" for row in rows]
        widths = [estimate_text_width_em(cell) for cell in cells]
        tokens = [estimate_text_width_em(tok)
                  for cell in cells for tok in cell.split()]
        token_floor = max(tokens, default=0.0) + padding_em
        avg = sum(widths) / len(widths)
        maximum = max(widths, default=0.0)
        minimums.append(token_floor)
        desired.append(max(token_floor, 0.45 * maximum + 0.55 * avg, 0.5))
    raw = desired
    total = sum(raw)
    shares = [100.0 * d / total for d in raw]
    floors = [max(min_pct, 100.0 * m / total) for m in minimums]
    for _ in range(8):
        short = [c for c in range(n_cols) if shares[c] < floors[c]]
        if not short:
            break
        deficit = sum(floors[c] - shares[c] for c in short)
        donors = [c for c in range(n_cols) if shares[c] > floors[c]]
        donor_weight = sum(raw[c] for c in donors)
        if not donors or donor_weight <= 0:
            break
        for c in short:
            shares[c] = floors[c]
        for c in donors:
            shares[c] -= deficit * raw[c] / donor_weight
    total = sum(shares)
    return [100.0 * s / total for s in shares]


# ---------------------------------------------------------------------------
# Persian normalisation
# ---------------------------------------------------------------------------

def to_persian_digits(text: str) -> str:
    return text.translate(_FA_DIGIT_MAP)


def to_latin_digits(text: str) -> str:
    return (text.translate(_PERSIAN_DIGIT_MAP)
                .translate(_ARABIC_DIGIT_MAP)
                .translate({0x06F4: ".", 0x066B: ".", 0x06F5: ",", 0x066C: ","}))


#: List number formats understood by the DOCX writer, the HTML renderer and
#: the DOCX reader.  The names are the OOXML ``w:numFmt`` values.
LIST_NUMBER_FORMATS = ("decimal", "lowerLetter", "upperLetter",
                       "lowerRoman", "upperRoman")

_ROMAN = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
          (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"),
          (5, "V"), (4, "IV"), (1, "I"))


def _to_roman(number: int) -> str:
    out = []
    for value, glyph in _ROMAN:
        while number >= value:
            out.append(glyph)
            number -= value
    return "".join(out)


def _to_letters(number: int) -> str:
    """1 -> a, 26 -> z, 27 -> aa (Word's letter numbering)."""
    out = []
    while number > 0:
        number, rem = divmod(number - 1, 26)
        out.append(chr(ord("a") + rem))
    return "".join(reversed(out))


def format_list_number(number: int, fmt: str = "decimal") -> str:
    """Format *number* the way Word's ``w:numFmt`` values do.

    ``number`` is 1-based.  Unknown formats fall back to ``decimal``.
    """
    if number < 1:
        raise ValueError("list numbers are 1-based")
    if fmt == "lowerLetter":
        return _to_letters(number)
    if fmt == "upperLetter":
        return _to_letters(number).upper()
    if fmt == "lowerRoman":
        return _to_roman(number).lower()
    if fmt == "upperRoman":
        return _to_roman(number)
    return str(number)


def strip_bidi_controls(text: str) -> str:
    return text.translate(BIDI_CONTROLS)


# A number attached to a Latin letter or a technical unit is part of a Latin
# token: `C8`, `SRC10`, `Is=1e-15`, `0.3V`, `10MHz`, `100pF`, `220Ω`, `5G`.
_LATIN_LETTER = re.compile(r"[A-Za-z\u0370-\u03ff\u00b5%٪°º]")
_IPV4 = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}")
_TOKEN_EDGE = "()[]{}<>«»\"'،؛,.:;!?"


def _is_latin_token(token: str) -> bool:
    return bool(_LATIN_LETTER.search(token)
                or _IPV4.fullmatch(token.strip(_TOKEN_EDGE)))


def _persian_digits_outside_latin(text: str) -> str:
    """Persian digits, except in tokens that belong to Latin text.

    In a right-to-left line the bidi algorithm moves an Arabic-Indic digit to
    the other end of the Latin word it is glued to (``M/M/1`` reads ``۱/M/M``
    in Word, ``NS-3`` reads ``۳-NS``), so a token with a Latin letter or a
    technical unit in it, or an IPv4 address, gets Latin digits instead.
    Numbers attached to Latin letters/units (`C8`, `SRC10`, `Is=1e-15`,
    `0.3V`, `10MHz`, `100pF`, `220Ω`) always use ASCII digits.
    """
    out: list[str] = []
    for token in re.split(r"(\s+)", text):
        if _is_latin_token(token):
            out.append(to_latin_digits(token))
        else:
            out.append(to_persian_digits(to_latin_digits(token)))
    return "".join(out)


def _latinize_latin_tokens(text: str) -> str:
    """Convert Persian/Arabic digits only inside tokens with Latin/units.

    Used when the digit policy is ``None`` (leave digits as typed) so a
    Persian number in prose keeps its digits while `C۸`, `SRC۱۰`, `Is=۱e−۱۵`
    or `۲۲۰Ω` are still corrected to ASCII digits.
    """
    out: list[str] = []
    for token in re.split(r"(\s+)", text):
        out.append(to_latin_digits(token) if _is_latin_token(token) else token)
    return "".join(out)


def normalize_persian(
    text: str,
    *,
    digits: str | None = None,
    arabic_letters: bool = True,
    tatweel: bool = True,
    strip_controls: bool = True,
) -> str:
    """Normalise Persian text without changing its meaning.

    Parameters
    ----------
    digits:
        ``"fa"`` converts 0-9 to ۰-۹, ``"en"`` converts Persian/Arabic digits
        to 0-9, ``None`` leaves digits untouched.  With ``"fa"``, digits that
        belong to a Latin token (``5G``, ``NS-3``, ``M/M/1``, an IPv4
        address) stay or become Latin, so that a right-to-left line keeps
        them in place.
    arabic_letters:
        Convert Arabic yeh/kaf/teh-marbuta to their Persian forms.  Leave
        ``False`` for genuinely Arabic text.
    tatweel:
        Remove the decorative kashida (U+0640).
    strip_controls:
        Remove invisible bidi control characters (LRM/RLM/isolates).
    """
    if not text:
        return text
    # Canonical composition first; also folds presentation forms of letters
    # that are canonically equivalent.  NFKC would also change "①" -> "1",
    # which we do not want for user content, so we stay on NFC.
    text = unicodedata.normalize("NFC", text)
    if strip_controls:
        text = strip_bidi_controls(text)
    if arabic_letters:
        text = text.translate(_ARABIC_TO_PERSIAN)
    if tatweel:
        text = text.replace(chr(_TATWEEL), "")
    if digits == "fa":
        text = _persian_digits_outside_latin(text)
    elif digits == "en":
        text = to_latin_digits(text)
    elif digits is not None:
        raise ValueError(f"digits must be None, 'fa' or 'en', got {digits!r}")
    else:
        # Even without a global digit policy, numbers attached to Latin
        # letters or technical units must stay ASCII (`C8`, `0.3V`, `220Ω`).
        text = _latinize_latin_tokens(text)
    return text


# ---------------------------------------------------------------------------
# PDF text extraction repair
# ---------------------------------------------------------------------------

_MIRROR = {
    "(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{",
    "<": ">", ">": "<", "«": "»", "»": "«", "‹": "›", "›": "‹",
    "“": "”", "”": "“", "‘": "’", "’": "‘",
}


def repair_extracted_text(text: str) -> str:
    """Repair the most common kinds of mangled Persian PDF text.

    * Arabic presentation forms (``سلام``) are folded back to base letters.
    * Non-breaking spaces inserted by some extractors become normal spaces.
    * Invisible bidi control characters are dropped.
    * Kaf/yeh variants are canonicalised to Persian letters.
    """
    text = unicodedata.normalize("NFKC", text)
    text = text.replace(" ", " ").replace(" ", " ")
    text = text.replace("​", "")
    text = strip_bidi_controls(text)
    text = text.translate(_ARABIC_TO_PERSIAN)
    return text


def reverse_bidi_line(visual: str, base: str = "rtl") -> str:
    """Best-effort conversion of a visually ordered line to logical order.

    This is a legacy fallback for callers that only have the visual string
    (not glyph boxes).  It reverses everything, then restores the maximal LTR
    islands and mirrors paired punctuation.  Prefer :func:`visual_to_logical`,
    which uses the actual glyph positions and is much more reliable.
    """
    if base not in ("rtl", "ltr"):
        raise ValueError("base must be 'rtl' or 'ltr'")
    if base == "ltr":
        return visual
    out = [ _MIRROR.get(ch, ch) for ch in reversed(visual) ]
    result: list[str] = []
    i = 0
    n = len(out)
    while i < n:
        ch = out[i]
        cls = unicodedata.bidirectional(ch)
        if cls in ("L", "EN"):
            j = i
            while j < n and unicodedata.bidirectional(out[j]) in ("L", "EN"):
                j += 1
            segment = out[i:j]
            result.extend(segment)
            i = j
        else:
            result.append(ch)
            i += 1
    return "".join(result)


# ---------------------------------------------------------------------------
# Misc helpers
# ---------------------------------------------------------------------------

_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")


def _visual_char_direction(ch: str) -> str:
    """Bidi class used when rebuilding a PDF line.

    Digits are treated as left-to-right islands: a number keeps its internal
    order on screen, even in an RTL line.
    """
    cls = unicodedata.bidirectional(ch)
    if cls in ("R", "AL"):
        return "R"
    if cls in ("L", "EN", "AN") or ch.isdigit():
        return "L"
    return "N"


_ALEFS = "اأإآ"


def _is_lam_alef(a: str, b: str) -> bool:
    """Two letters that are drawn as one lam-alef ligature, in either order."""
    return (a == "ل" and b in _ALEFS) or (b == "ل" and a in _ALEFS)


def _one_glyph(a: tuple, b: tuple) -> bool:
    """True when one of the two boxes lies (almost) entirely inside the other."""
    small = min(a[3] - a[1], b[3] - b[1])
    return small > 0.01 and min(a[3], b[3]) - max(a[1], b[1]) >= 0.85 * small


def _build_visual_clusters(chars: list[tuple],
                           carry: dict | None = None) -> list[dict]:
    """Group PDF characters into positioning clusters.

    A cluster is one glyph's worth of characters: a base letter, the combining
    marks drawn on it, and the extra letters of a lam-alef ligature (MuPDF
    reports the second component with a zero-width box).

    Each item of *chars* is ``(char, x0, x1)`` or ``(char, x0, y0, x1, y1)``
    (the same order as a MuPDF ``bbox``).  Vertical positions are optional and
    only used by callers that need full boxes, such as text search.

    ``carry`` is shared between the text objects of one block by
    :func:`visual_lines`.  A mark that has no letter of its own object
    underneath (Word writes it into a separate object) is collected there and
    placed once the whole line is known.
    """
    # Bring both shapes into one form first.  Reading ``c[2]`` as the right
    # edge on a five-tuple makes the "width" y0 - x0: negative for most of the
    # page, so nothing is a base letter and the line comes back empty.
    chars = [
        (c[0], float(c[1]), float(c[2]), float(c[3]), float(c[4]))
        if len(c) >= 5 else
        (c[0], float(c[1]), 0.0, float(c[2]), 0.0)
        for c in chars
    ]
    n = len(chars)
    is_mark = [unicodedata.category(c[0]).startswith("M") for c in chars]
    width = [c[3] - c[1] for c in chars]
    is_base = [not is_mark[i] and width[i] > 0.01 for i in range(n)]

    clusters: list[dict] = []
    cluster_of: list[int | None] = [None] * n
    for i in range(n):
        if is_base[i]:
            ch, x0, y0, x1, y1 = chars[i]
            cluster_of[i] = len(clusters)
            clusters.append({"x0": x0, "x1": x1, "y0": y0, "y1": y1,
                             "chars": [(x0, i, ch)]})

    def add(i: int, target: int) -> None:
        ch, x0, y0, x1, y1 = chars[i]
        cl = clusters[target]
        cl["chars"].append((x0, i, ch))
        cl["x0"] = min(cl["x0"], x0)
        cl["x1"] = max(cl["x1"], x1)
        cl["y0"] = min(cl["y0"], y0)
        cl["y1"] = max(cl["y1"], y1)
        cluster_of[i] = target

    def attach_mark(i: int, target: dict) -> None:
        """Put a combining mark on its base letter.

        The box stays that of the base glyph: a mark that MuPDF reports a
        little to the side (as Word writes them) must not shift the centre of
        the cluster and change the order of the line.
        """
        ch, x0, y0, x1, y1 = chars[i]
        target["chars"].append((x0, i, ch))
        target["y0"] = min(target["y0"], y0)
        target["y1"] = max(target["y1"], y1)

    def distance(cl: dict, x: float) -> float:
        if cl["x0"] - 0.5 <= x <= cl["x1"] + 0.5:
            return 0.0
        return min(abs(x - cl["x0"]), abs(x - cl["x1"]))

    # Chrome with a legacy font (B Nazanin): both halves of a lam-alef ligature
    # arrive with a box of their own, the alef's lying inside the lam's, and in
    # the order alef, lam.  It is one glyph: one cluster that reads "لا".
    merged: set[int] = set()
    i = 0
    while i + 1 < n:
        a, b = chars[i], chars[i + 1]
        if (i not in merged and is_base[i] and is_base[i + 1]
                and _is_lam_alef(a[0], b[0]) and _one_glyph(a, b)):
            target, source = clusters[cluster_of[i]], clusters[cluster_of[i + 1]]
            target["chars"].extend(source["chars"])
            target["x0"] = min(target["x0"], source["x0"])
            target["x1"] = max(target["x1"], source["x1"])
            target["y0"] = min(target["y0"], source["y0"])
            target["y1"] = max(target["y1"], source["y1"])
            source["dead"] = True
            cluster_of[i + 1] = cluster_of[i]
            merged.update((i, i + 1))
            i += 2
            continue
        i += 1

    # A combining mark has no position of its own that can be trusted, so its
    # base letter is looked up by raw order first and by distance second:
    #   * Chrome lists a mark right before the letter it belongs to;
    #   * Word puts it at the end of a separate text object, *after* the base.
    # A space is never taken for the base while a letter is in sight.
    for i in range(n):
        if not is_mark[i]:
            continue
        bases_after = [j for j in range(i + 1, n) if is_base[j]]
        bases_before = [j for j in range(i - 1, -1, -1) if is_base[j]]
        if carry is None:
            # A single text object: keep to its raw order.
            if bases_after or bases_before:
                add(i, cluster_of[(bases_after or bases_before)[0]])  # type: ignore[arg-type,index]
            continue
        chosen, best = None, 2.0
        for j in (k for k in bases_after + bases_before
                  if not chars[k][0].isspace()):
            # The next letter wins a tie against the previous one.
            d = distance(clusters[cluster_of[j]], chars[i][1])  # type: ignore[index]
            if d < best:
                chosen, best = clusters[cluster_of[j]], d  # type: ignore[index]
        if chosen is not None:
            attach_mark(i, chosen)
        else:
            # No letter of this object sits under the mark: place it once the
            # whole line has been assembled (see :func:`visual_lines`).
            carry.setdefault("pending", []).append(chars[i])

    # Zero-width letters are the second component of a lam-alef ligature.
    for i in range(n):
        if is_mark[i] or is_base[i] or i in merged:
            continue
        ch = chars[i][0]
        target = None
        if ch == "ا" and i + 1 < n and chars[i + 1][0] == "ل":
            target = cluster_of[i + 1]
        elif ch == "ل" and i > 0 and chars[i - 1][0] == "ا":
            target = cluster_of[i - 1]
        if target is None and clusters:
            x = chars[i][1]
            best, best_dist = 0, float("inf")
            for k, cl in enumerate(clusters):
                if cl["x0"] - 0.1 <= x <= cl["x1"] + 0.1:
                    dist = 0.0
                else:
                    dist = min(abs(x - cl["x0"]), abs(x - cl["x1"]))
                if dist < best_dist:
                    best, best_dist = k, dist
            target = best
        if target is not None:
            add(i, target)

    clusters = [cl for cl in clusters if not cl.get("dead")]
    for cl in clusters:
        _set_cluster_text(cl)

    clusters.sort(key=lambda c: ((c["x0"] + c["x1"]) / 2, c["chars"][0][1]))
    return clusters


def _set_cluster_text(cluster: dict) -> None:
    """Derive a cluster's ``text`` from its characters."""
    cluster["chars"].sort(key=lambda t: (t[0], t[1]))
    marks = [ch for _, _, ch in cluster["chars"]
             if unicodedata.category(ch).startswith("M")]
    letters = [ch for _, _, ch in cluster["chars"]
               if not unicodedata.category(ch).startswith("M")]
    # The two halves of a lam-alef ligature are stored in glyph order,
    # which is "ال"; the logical order is "لا".
    if letters == ["ا", "ل"]:
        letters = ["ل", "ا"]
    cluster["text"] = "".join(letters) + "".join(marks)


def _cluster_direction(cluster: dict) -> str:
    for _, _, ch in cluster["chars"]:
        d = _visual_char_direction(ch)
        if d != "N":
            return d
    return "N"


def visual_clusters(chars: list[tuple], *,
                    left: float | None = None, right: float | None = None,
                    base: str | None = None) -> list[dict]:
    """Return the glyph clusters of one PDF line in *logical* order.

    Each cluster is a dict with ``text`` and its bounding box in PDF points
    (``x0``, ``y0``, ``x1``, ``y1``).  ``chars`` is a sequence of
    ``(character, x0, x1)`` or ``(character, x0, y0, x1, y1)`` tuples in
    extraction order.

    PDF stores text in visual order: runs are laid out left to right, even
    when the paragraph is right-to-left.  PyMuPDF's character stream keeps
    each run's *letters* in logical order but concatenates runs visually, and
    the same happens inside a merged span.  Sorting the glyph clusters by
    ``x`` and then re-ordering whole bidi runs recovers the logical string.

    ``left``/``right`` are the content-box edges of the page; when given they
    let the alignment reveal the paragraph direction.  ``base`` overrides the
    decision (``"rtl"`` or ``"ltr"``).
    """
    chars = [c for c in chars if c[0]]
    if not chars:
        return []
    return _order_clusters(_build_visual_clusters(chars), left=left, right=right,
                           base=base)


def _script_of(cluster: dict) -> str | None:
    """``"R"`` or ``"L"``: direction of the first real letter of a cluster.

    Digits and punctuation are left out on purpose; they take the direction
    of the surrounding text.
    """
    for _, _, ch in cluster["chars"]:
        if unicodedata.category(ch).startswith("L"):
            direction = _visual_char_direction(ch)
            if direction in ("R", "L"):
                return direction
    return None


_BULLETS = set("•◦▪‣⁃●○◆◇■□")
_MARKER_PUNCT = ".()"


def _edge_marker(clusters: list[dict]) -> bool:
    """True when a bullet or a list number sits at an end of the (x-sorted) line."""
    items = [cl["text"] for cl in clusters if cl["text"].strip()]
    if not items:
        return False

    def numbered(edge: list[str]) -> bool:
        digits = 0
        for text in edge:
            if all(ch.isdigit() for ch in text):
                digits += 1
                continue
            return 0 < digits <= 4 and text[0] in _MARKER_PUNCT
        return False

    for edge in (items, list(reversed(items))):
        if all(ch in _BULLETS for ch in edge[0]) or numbered(edge):
            return True
    return False


def _order_clusters(clusters: list[dict], *, left: float | None = None,
                    right: float | None = None,
                    base: str | None = None) -> list[dict]:
    """Put the x-sorted clusters of one printed line into logical order.

    ``left``/``right`` and ``base`` mean what they do in :func:`visual_clusters`.
    """
    if not clusters:
        return []

    text = "".join(cl["text"] for cl in clusters)
    if base not in ("rtl", "ltr") and not _edge_marker(clusters):
        # Without a bullet or list number at either end, a line written in a
        # single script reads in that script's direction whatever its
        # alignment: a Persian line that happens to sit at the left margin is
        # still right-to-left.  A marker at the end is a different matter: it
        # belongs to the list, not to the item, and sits on the list's starting
        # side, so such lines keep to the alignment rules below.
        scripts = {_script_of(cl) for cl in clusters} - {None}
        if scripts == {"R"}:
            base = "rtl"
        elif scripts == {"L"}:
            base = "ltr"
    if base not in ("rtl", "ltr"):
        bb_left = min(cl["x0"] for cl in clusters)
        bb_right = max(cl["x1"] for cl in clusters)
        if left is not None and right is not None and right > left:
            width = right - left
            near_left = bb_left - left <= 0.02 * width
            near_right = right - bb_right <= 0.02 * width
            if near_right and not near_left:
                base = "rtl"
            elif near_left and not near_right:
                base = "ltr"
        if base not in ("rtl", "ltr"):
            base = "rtl" if rtl_ratio(text) >= 0.5 else "ltr"

    dirs = [_cluster_direction(cl) for cl in clusters]
    n = len(dirs)
    i = 0
    while i < n:
        if dirs[i] != "N":
            i += 1
            continue
        j = i
        while j < n and dirs[j] == "N":
            j += 1
        prev = dirs[i - 1] if i > 0 else None
        nxt = dirs[j] if j < n else None
        fill = prev if (prev == nxt and prev in ("R", "L")) else (
            "R" if base == "rtl" else "L")
        for k in range(i, j):
            dirs[k] = fill
        i = j

    runs: list[tuple[str, list[int]]] = []
    for k in range(n):
        if runs and runs[-1][0] == dirs[k]:
            runs[-1][1].append(k)
        else:
            runs.append((dirs[k], [k]))

    if base == "rtl":
        runs.reverse()
    ordered: list[dict] = []
    for direction, indexes in runs:
        order = list(reversed(indexes)) if direction == "R" else indexes
        for idx in order:
            ordered.append(clusters[idx])
    return ordered


def visual_to_logical(chars: list[tuple], *,
                      left: float | None = None, right: float | None = None,
                      base: str | None = None) -> str:
    """Rebuild the logical text of one PDF line from its glyph boxes.

    See :func:`visual_clusters`, which also returns the position of every
    glyph cluster.
    """
    return "".join(cl["text"]
                   for cl in visual_clusters(chars, left=left, right=right,
                                             base=base))


def _same_row(centers: list[float], heights: list[float], cluster: dict) -> bool:
    """Does *cluster* sit on the baseline band of the current row?"""
    n = len(centers)
    mid = n // 2
    cy = centers[mid] if n % 2 else (centers[mid - 1] + centers[mid]) / 2
    h = heights[mid] if n % 2 else (heights[mid - 1] + heights[mid]) / 2
    ch = cluster["y1"] - cluster["y0"]
    if h <= 0.01 or ch <= 0.01:
        return True  # no vertical information: assume one line
    overlap = (min(cy + h / 2, cluster["y1"])
               - max(cy - h / 2, cluster["y0"]))
    return overlap >= 0.5 * min(h, ch)


def _group_rows(clusters: list[dict]) -> list[list[dict]]:
    """Merge glyph clusters that share a baseline into rows, top to bottom.

    Membership is judged against the median band of the row, not its full
    extent, so one large glyph cannot chain the rows below it into the row.
    Overlap of at least half of the smaller height keeps superscripts on their
    line while consecutive lines (whose boxes may touch or slightly overlap)
    stay apart.
    """
    order = sorted(clusters, key=lambda c: ((c["y0"] + c["y1"]) / 2,
                                            (c["x0"] + c["x1"]) / 2))
    rows: list[list[dict]] = []
    centers: list[float] = []
    heights: list[float] = []
    for cl in order:
        cy = (cl["y0"] + cl["y1"]) / 2
        h = max(cl["y1"] - cl["y0"], 0.0)
        if rows and _same_row(centers, heights, cl):
            rows[-1].append(cl)
            insort(centers, cy)
            insort(heights, h)
            continue
        rows.append([cl])
        centers, heights = [cy], [h]
    for row in rows:
        row.sort(key=lambda c: ((c["x0"] + c["x1"]) / 2, c["chars"][0][1]))
    return rows


def visual_lines(lines: list[list[tuple]], *, left: float | None = None,
                 right: float | None = None) -> list[list[dict]]:
    """Rebuild the printed lines of one group of PDF text objects.

    *lines* holds, for each text object MuPDF reported, its characters as
    ``(character, x0, y0, x1, y1)`` tuples in extraction order.  Word writes
    every change of font or script as a separate object, so one printed line
    arrives as several "lines" that merely share a baseline.  This merges
    them again *before* the bidi reordering and returns one list of
    logical-order clusters (see :func:`visual_clusters`) per printed line,
    top to bottom.

    Only pass objects that belong together (one MuPDF block): columns of a
    multi-column page would otherwise be interleaved.
    """
    pooled: list[dict] = []
    carry: dict = {}
    for chars in lines:
        chars = [c for c in chars if c[0]]
        if chars:
            pooled.extend(_build_visual_clusters(chars, carry))
    if not pooled:
        return []
    rows = _group_rows(pooled)
    for row in rows:
        _drop_phantom_spaces(row)
    for mark in carry.get("pending", ()):
        _place_pending_mark(mark, rows)
    return [_order_clusters(row, left=left, right=right)
            for row in rows]


def _drop_phantom_spaces(row: list[dict]) -> None:
    """Remove space glyphs that are drawn underneath another glyph.

    Word writes a space at the very position of the punctuation that follows a
    word, which would otherwise read "است .".  What marks such a space is
    that another glyph *starts where the space starts* and covers it.  Mere
    overlap is not enough: bold letters of fonts like B Nazanin are reported
    with boxes far wider than their advance and legitimately lie over the
    spaces next to them.
    """
    kept: list[dict] = []
    for space in row:  # x order
        if space["text"].isspace():
            width = space["x1"] - space["x0"]
            if width > 0.01 and any(
                    other is not space
                    and abs(other["x0"] - space["x0"]) <= 0.25 * width
                    and min(other["x1"], space["x1"])
                    - max(other["x0"], space["x0"])
                    >= 0.5 * min(width, other["x1"] - other["x0"])
                    for other in row):
                continue
        kept.append(space)
    row[:] = kept


def _place_pending_mark(mark: tuple, rows: list[list[dict]]) -> None:
    """Attach a mark that arrived in its own text object to its base letter.

    The base is the nearest real letter of the printed line the mark sits on.
    """
    ch, x0, y0, x1, y1 = mark
    x = (x0 + x1) / 2

    def band(row: list[dict]) -> tuple[float, float]:
        tops = sorted(cl["y0"] for cl in row)
        bottoms = sorted(cl["y1"] for cl in row)
        return tops[len(tops) // 2], bottoms[len(bottoms) // 2]

    def row_distance(row: list[dict]) -> float:
        top, bottom = band(row)
        if y1 < top:
            return top - y1
        if y0 > bottom:
            return y0 - bottom
        return 0.0

    def is_letter(cl: dict) -> bool:
        return any(unicodedata.category(c).startswith("L") for _, _, c in cl["chars"])

    def x_distance(cl: dict) -> float:
        if cl["x0"] - 0.5 <= x <= cl["x1"] + 0.5:
            return 0.0
        return min(abs(x - cl["x0"]), abs(x - cl["x1"]))

    if all(band(row) == (0.0, 0.0) for row in rows):
        pool = [cl for row in rows for cl in row]  # no vertical information
    else:
        pool = min(rows, key=row_distance)
    targets = [cl for cl in pool if is_letter(cl)]
    targets = targets or [cl for cl in pool
                          if not all(c.isspace() for _, _, c in cl["chars"])]
    if not targets:
        return
    target = min(targets, key=x_distance)
    target["chars"].append((x0, -1, ch))
    target["y0"] = min(target["y0"], y0)
    target["y1"] = max(target["y1"], y1)
    _set_cluster_text(target)


_MATCH_WS_RE = re.compile(r"\s+")


def fold_for_match(text: str) -> str:
    """Fold *text* so that search needles and extracted PDF text compare equal.

    Applies the same canonicalisation as text extraction (compatibility
    folding, Persian letters, no tatweel or bidi controls), converts every
    digit to its Latin form so ``۱`` matches ``1``, collapses whitespace and
    case-folds.  The result is only meaningful for comparison, not display.
    """
    text = unicodedata.normalize("NFKC", text)
    text = strip_bidi_controls(text)
    text = text.translate(_ARABIC_TO_PERSIAN)
    text = text.replace(chr(_TATWEEL), "")
    text = to_latin_digits(text)
    text = _MATCH_WS_RE.sub(" ", text)
    return text.casefold()



def collapse_spaces(text: str) -> str:
    """Collapse runs of spaces/tabs while preserving newlines and ZWNJ."""
    return _WHITESPACE_RE.sub(" ", text)


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", text.strip()) if w])


_OPENERS = "([{«“‘‹—–-"


def smart_quotes(text: str) -> str:
    """Convert straight quotes to typographic quotes.

    Text that contains RTL letters gets Persian guillemets (``« »``); other
    text gets English curly quotes.  An apostrophe inside a word (``don't``,
    ``كانون‌makers``) always becomes ``’``.  Quotes are only paired when the
    run contains a balanced number of them, so a quotation mark split across
    two runs is left alone rather than guessed at.
    """
    if not text or ('"' not in text and "'" not in text):
        return text
    guillemets = has_rtl(text)
    open_double, close_double = ("«", "»") if guillemets else ("“", "”")
    open_single, close_single = "‘", "’"

    # Apostrophes are unambiguous; resolve them first.
    chars = list(text)
    singles = 0
    for i, ch in enumerate(chars):
        if ch != "'":
            continue
        prev = chars[i - 1] if i else ""
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if prev.isalnum() and nxt.isalnum():
            chars[i] = close_single
        else:
            singles += 1
    pair_singles = singles % 2 == 0
    pair_doubles = chars.count('"') % 2 == 0

    out: list[str] = []
    open_d = True
    for i, ch in enumerate(chars):
        if ch == '"' and pair_doubles:
            out.append(open_double if open_d else close_double)
            open_d = not open_d
        elif ch == "'" and pair_singles:
            prev = out[-1] if out else ""
            if not prev or prev.isspace() or prev in _OPENERS:
                out.append(open_single)
            else:
                out.append(close_single)
        else:
            out.append(ch)
    return "".join(out)
