"""Persian copy-editing linter and document statistics.

``virasta lint`` checks ordinary Persian/Markdown prose for the mistakes a
copy editor fixes most often (Arabic letters, missing ZWNJ, punctuation
spacing, repeated words, mixed digits, trailing spaces) and can write a
corrected copy with ``--fix``.  Code fences, inline code, URLs, HTML tags and
front matter are left untouched.

Rules are intentionally conservative: every suggested replacement is a plain
string range in the source text, so fixes never rearrange the document.
"""

from __future__ import annotations

import re

from .text import to_latin_digits, to_persian_digits

FA = r"\u0600-\u06FF"
AR_DIGITS = "\u0660-\u0669"
FA_DIGITS = "\u06f0-\u06f9"
_LATIN_TOKEN_MARK = re.compile(r"[A-Za-z\u0370-\u03ff\u00b5%٪°º]")
_PERSIAN_NUMBER = re.compile(r"[۰-۹٠-٩]+(?:[٫٬][۰-۹٠-٩]+)*")

RULES = (
    "arabic_letters", "arabic_digits", "mixed_digits", "latin_attached_digits",
    "missing_multiplication",
    "missing_zwnj_prefix", "missing_zwnj_suffix", "space_before_punct",
    "missing_space_after_punct", "quote_spacing", "double_space",
    "repeated_word", "ellipsis", "trailing_space",
)

# Words that legitimately end in a "suffix-like" sequence.
_SUFFIX_WHITELIST = {"بها", "جها", "ماها", "دوازده", "پانزده", "شانزده",
                     "هفده", "هجده", "نوزده", "بیست", "صد", "هزار"}
# Words beginning with «می» that are nouns/adjectives, not the verb prefix «می-».
_PREFIX_WHITELIST = {
    "میان", "میانه", "میانگین", "میز", "میزان", "میل", "میلیون", "میلیارد",
    "میوه", "میخ", "مینا", "مینو", "میراث", "میهمان", "میهن", "میدان",
    "میلاد", "میخانه", "میکروسکوپ", "میترا", "میثم", "میر", "میش",
}

_PROTECT_RE = re.compile(
    r"`[^`\n]*`|https?://\S+|<[^>\n]+>|\]\([^)\n]*\)|(?<!\!)\[[^\]\n]*\]\([^)\n]*\)")

_RULE_SPECS = [
    ("arabic_letters", re.compile(r"[ي\u0643]"),
     "Arabic letter in Persian text (ي → ی, ك → ک)",
     lambda m: {"ي": "ی", "\u0643": "ک"}[m.group(0)]),
    ("arabic_digits", re.compile(f"[{AR_DIGITS}]"),
     "Arabic-Indic digit; use Persian digits (۰–۹)",
     lambda m: to_persian_digits(m.group(0))),
    ("mixed_digits", re.compile(f"[0-9{FA_DIGITS}{AR_DIGITS}]+"),
     "mixed Latin and Persian/Arabic digits in one number",
     lambda m: to_persian_digits(m.group(0))
     if (re.search(r"[0-9]", m.group(0))
         and re.search(f"[{FA_DIGITS}{AR_DIGITS}]", m.group(0))) else None),
    ("missing_multiplication", re.compile(r"(?<=[0-9۰-۹])[xX](?=[0-9۰-۹])"),
     "use the multiplication sign × instead of x (3×5)", lambda m: "×"),
    ("missing_zwnj_prefix", re.compile(rf"(?<=[\s(«\"'])(ن?می[{FA}]+)"),
     "missing ZWNJ after «می/نمی» (می‌کند، نمی‌تواند)",
     lambda m: None if (not m.group(1).startswith("نمی")
                        and m.group(1) in _PREFIX_WHITELIST)
     else ("نمی" if m.group(1).startswith("نمی") else "می")
     + "\u200c" + m.group(1)[3 if m.group(1).startswith("نمی") else 2:]),
    ("missing_space_after_punct", re.compile(rf"([،؛:؟!])(?=[{FA}A-Za-z0-9])"),
     "missing space after punctuation",
     lambda m: None if (m.group(1) == ":" and m.end() < len(m.string)
                        and m.string[m.end() - 2].isdigit()
                        and m.string[m.end()].isdigit())
     else m.group(1) + " "),
    ("space_before_punct", re.compile(rf"(?<=[{FA}A-Za-z0-9])[ \t]+([،؛:؟!])"),
     "extra space before punctuation",
     lambda m: None if (m.group(1) == ":" and m.start() > 0
                        and m.string[m.start() - 1].isdigit()
                        and m.end() < len(m.string)
                        and m.string[m.end()].isdigit())
     else m.group(1)),
    ("quote_spacing", re.compile(r"«[ \t]+|[ \t]+»|(?<=[^\s«])(?=«)"),
     "spacing around Persian quotation marks « »", None),
    # Two spaces after a full stop are acceptable sentence spacing in English.
    ("double_space", re.compile(r"(?<=[^\s.!?])[ \t]{2,}(?=[^\s])"),
     "multiple spaces in prose", lambda m: " "),
    ("repeated_word", re.compile(
        rf"(?<![{FA}A-Za-z])([{FA}]{{2,}})[ \t]+\1(?![{FA}A-Za-z])"),
     "repeated word", None),
    ("ellipsis", re.compile(r"\.{3,}"),
     "use the ellipsis character …", lambda m: "…"),
    ("trailing_space", re.compile(r"[ \t]+$"),
     "trailing whitespace (two spaces are a Markdown hard line break)", None),
]

# Separate rules whose match is not the full replacement span.
_REPEATED_RE = _RULE_SPECS[9][1]
_QUOTE_OPEN = re.compile(rf"(?<=[{FA}A-Za-z0-9])«")
_QUOTE_INNER = re.compile(r"«[ \t]+|[ \t]+»")


def _mask(line: str) -> bytearray:
    mask = bytearray(len(line))
    for match in _PROTECT_RE.finditer(line):
        for i in range(match.start(), match.end()):
            mask[i] = 1
    return mask


def _overlaps(mask: bytearray, start: int, end: int) -> bool:
    return any(mask[start:end])


def _suffix_matches(line: str, mask: bytearray):
    """Find words that need a ZWNJ before a plural/superlative suffix."""
    for match in re.finditer(
            rf"[{FA}]+(?:ها|های|ترین)(?![{FA}])", line):
        word = match.group(0)
        if len(word) < 5 or word in _SUFFIX_WHITELIST:
            continue
        if _overlaps(mask, match.start(), match.end()):
            continue
        for suffix in ("های", "ها", "ترین"):
            if word.endswith(suffix) and len(word) > len(suffix) + 1:
                pos = match.end() - len(suffix)
                yield (pos, pos, "\u200c",
                       f"missing ZWNJ before «{suffix}» ({word[:pos - match.start()]}\u200c{suffix})")


def _latin_attached_digit_matches(line: str):
    """Persian/Arabic numbers inside a token containing Latin letters/units.

    Runs over the whole line (including inline code) because `C۸` inside
    backticks is still an identifier that must read `C8`.  URLs are skipped.
    """
    for token_match in re.finditer(r"\S+", line):
        token = token_match.group(0)
        if "://" in token or token.startswith("<"):
            continue
        if not _LATIN_TOKEN_MARK.search(token):
            continue
        for match in _PERSIAN_NUMBER.finditer(token):
            start = token_match.start() + match.start()
            end = token_match.start() + match.end()
            yield (start, end, to_latin_digits(match.group(0)))


def lint_text(text: str, *, select: set[str] | None = None,
              ignore: set[str] | None = None) -> list[dict]:
    """Return issues as dicts with line, column, rule, message and fix span."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    issues: list[dict] = []
    in_front = bool(lines and lines[0].strip() == "---")
    in_fence = False
    fence_char = ""

    for line_no, line in enumerate(lines, 1):
        stripped = line.strip()
        if in_front:
            if line_no > 1 and stripped == "---":
                in_front = False
            continue
        fm = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if fm:
            if not in_fence:
                in_fence, fence_char = True, fm.group(1)[0]
            elif fm.group(1)[0] == fence_char and stripped.lstrip("`~") == "":
                in_fence = False
            continue
        if in_fence:
            continue
        mask = _mask(line)
        found: list[tuple[int, int, str, str, str]] = []

        for name, pattern, message, replacement in _RULE_SPECS:
            if name in ("repeated_word", "quote_spacing", "trailing_space"):
                continue
            if select is not None and name not in select:
                continue
            if ignore and name in ignore:
                continue
            for match in pattern.finditer(line):
                if _overlaps(mask, match.start(), match.end()):
                    continue
                if name == "mixed_digits":
                    if not (re.search(r"[0-9]", match.group(0))
                            and re.search(f"[{FA_DIGITS}{AR_DIGITS}]", match.group(0))):
                        continue
                rep = replacement(match)
                if rep is None or rep == match.group(0):
                    continue
                found.append((match.start(), match.end(), rep, message, name))

        if (select is None or "quote_spacing" in select) and not (
                ignore and "quote_spacing" in ignore):
            msg = "spacing around Persian quotation marks « »"
            for match in _QUOTE_OPEN.finditer(line):
                if not _overlaps(mask, match.start(), match.end()):
                    found.append((match.start(), match.start(), " ", msg, "quote_spacing"))
            for match in _QUOTE_INNER.finditer(line):
                if not _overlaps(mask, match.start(), match.end()):
                    keep = "«" if match.group(0).startswith("«") else "»"
                    found.append((match.start(), match.end(), keep, msg, "quote_spacing"))

        if (select is None or "repeated_word" in select) and not (
                ignore and "repeated_word" in ignore):
            for match in _REPEATED_RE.finditer(line):
                if _overlaps(mask, match.start(), match.end()):
                    continue
                start = match.start(1) + len(match.group(1))
                end = match.end(0)
                found.append((start, end, "", "repeated word", "repeated_word"))

        if (select is None or "missing_zwnj_suffix" in select) and not (
                ignore and "missing_zwnj_suffix" in ignore):
            for start, end, rep, message in _suffix_matches(line, mask):
                found.append((start, end, rep, message, "missing_zwnj_suffix"))

        if (select is None or "latin_attached_digits" in select) and not (
                ignore and "latin_attached_digits" in ignore):
            for start, end, rep in _latin_attached_digit_matches(line):
                found.append((
                    start, end, rep,
                    "number attached to Latin letters/units must use ASCII "
                    "digits (C8, SRC10, 0.3V, 10MHz)",
                    "latin_attached_digits"))

        if (select is None or "trailing_space" in select) and not (
                ignore and "trailing_space" in ignore):
            m = re.search(r"[ \t]+$", line)
            if m and len(m.group(0)) != 2:   # exactly 2 spaces = Markdown hard break
                found.append((m.start(), m.end(), "", "trailing whitespace",
                              "trailing_space"))

        # Drop overlapping ranges (keep the earliest) so fixes are exact.
        found.sort(key=lambda item: (item[0], item[1]))
        last_end = -1
        base = sum(len(prev) + 1 for prev in lines[:line_no - 1])
        for start, end, rep, message, rule in found:
            if start < last_end or end < start:
                continue
            last_end = max(end, start)
            issues.append({
                "line": line_no, "col": start + 1, "rule": rule,
                "message": message,
                "original": line[start:end],
                "fix": rep,
                "_start": base + start,
                "_end": base + end,
            })
    return issues


def fix_text(text: str, issues: list[dict]) -> tuple[str, int]:
    """Apply the suggested replacements from *issues*; return ``(text, count)``."""
    changes = sorted(
        ((i["_start"], i["_end"], i["fix"]) for i in issues
         if i.get("fix") is not None),
        reverse=True,
    )
    out = text.replace("\r\n", "\n").replace("\r", "\n")
    for start, end, rep in changes:
        out = out[:start] + rep + out[end:]
    return out, len(changes)


def public_issues(issues: list[dict]) -> list[dict]:
    return [{k: v for k, v in item.items() if not k.startswith("_")}
            for item in issues]


def stats_text(text: str) -> dict:
    """Compact document statistics."""
    plain = text.replace("\r\n", "\n")
    words = plain.split()
    fa_words = sum(1 for w in words if re.search(f"[{FA}]", w))
    lines = plain.split("\n")
    return {
        "lines": len(lines),
        "words": len(words),
        "chars": len(plain),
        "persian_words": fa_words,
        "latin_words": sum(1 for w in words if re.search(r"[A-Za-z]", w)),
        "headings": sum(1 for line in lines if re.match(r"^ {0,3}#{1,6}\s", line)),
        "figures": len(re.findall(r"!\[[^\]]*\]\(", plain)),
        "tables": len(re.findall(r"^\s*\|.*\|\s*$", plain, re.M)),
        "equations": len(re.findall(r"\$\$", plain)) // 2,
        "citations": len(re.findall(r"\[@[^\]]+\]", plain)),
        "cross_references": len(re.findall(r"(?<![\w@\[])@[A-Za-z_][\w\-.:]*", plain)),
    }
