"""Keep ASCII digits Latin in Word when the document language is Persian.

Word's *Numeral: Context* setting replaces ASCII digits with Persian/Arabic-Indic
glyphs whenever the selected font contains those glyphs, even inside Latin
identifiers and units such as ``C8``, ``SRC10``, ``Is=1e-15`` or ``0.3V``.
The replacement happens at layout time, so bidi marks or a ``w:lang`` value
cannot prevent it; the reliable per-run switch is the font's glyph coverage.

This module creates a private alias of each font used by a digit-bearing run
with the Persian/Arabic-Indic digit code points removed from its ``cmap``, and
rewrites those runs to use the alias.  The alias keeps every other glyph and
all metrics, so line breaking and appearance do not change; Persian text and
Persian numerals keep using the original (embedded) font.
"""

from __future__ import annotations

import copy
import hashlib
import os
import re
import zipfile
from pathlib import Path

from . import fonts as fontlib
from .text import segment_runs

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
ALIAS_PREFIX = "Virasta "

#: Arabic-Indic and Extended Arabic-Indic digits plus their decimal/thousands
#: separators.  A font without these glyphs makes Word leave ASCII digits as
#: ASCII digits.
_DIGIT_RANGES = (
    (0x0660, 0x0669),
    (0x066B, 0x066C),
    (0x06F0, 0x06F9),
)

_DOC_PART_RE = re.compile(
    r"^word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$"
)


def _q(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


Q_TEXT = _q("t")
Q_RUN = _q("r")
Q_RPR = _q("rPr")
Q_PAR = _q("p")
Q_PPR = _q("pPr")
Q_BIDI = _q("bidi")
Q_RTL = _q("rtl")
Q_RFONTS = _q("rFonts")


def alias_family(family: str) -> str:
    """Deterministic private family name for the digit-safe copy of *family*."""
    name = ALIAS_PREFIX + family
    if len(name) <= 31:
        return name
    digest = hashlib.sha1(family.encode("utf-8")).hexdigest()[:6]
    return f"{ALIAS_PREFIX}{family[:31 - len(ALIAS_PREFIX) - 7]}-{digest}"


def original_family(family: str) -> str:
    """Undo :func:`alias_family` (used when reading a generated DOCX back)."""
    if not family.startswith(ALIAS_PREFIX):
        return family
    base = family[len(ALIAS_PREFIX):]
    if re.fullmatch(r".+-[0-9a-f]{6}", base):
        base = base.rsplit("-", 1)[0]
    return base


def _has_localized_digits(path: str | Path) -> bool:
    try:
        from fontTools.ttLib import TTFont
    except Exception:  # pragma: no cover
        return False
    font = None
    try:
        font = TTFont(str(path), lazy=True)
        cmap = font.getBestCmap() or {}
        return any(lo <= cp <= hi
                   for cp in cmap for lo, hi in _DIGIT_RANGES)
    except Exception:
        return False
    finally:
        if font is not None:
            try:
                font.close()
            except Exception:
                pass


def _alias_cache_dir() -> Path:
    try:
        folder = fontlib.ttc_cache_dir()
        if folder is not None:
            target = folder.parent / "digit_aliases"
            target.mkdir(parents=True, exist_ok=True)
            return target
    except Exception:
        pass
    import tempfile
    target = Path(tempfile.gettempdir()) / "virasta_digit_aliases"
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return target


def _postscript_name(family: str, style: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9]", "", family) or "VirastaAlias"
    suffix = {"regular": "", "bold": "Bold", "italic": "Italic",
              "bolditalic": "BoldItalic"}.get(style, style.title())
    return (clean[:54] + suffix)[:63]


def _rename_font(font, alias: str, style: str) -> None:
    names = font["name"]
    subfamily = (names.getDebugName(2) or "Regular").strip()
    style_word = "" if subfamily.lower() == "regular" else subfamily
    full = f"{alias} {style_word}".strip()
    ps = _postscript_name(alias, style)
    for record in names.names:
        if record.nameID in (1, 16, 21):
            record.string = alias
        elif record.nameID == 3:
            record.string = f"{alias};{subfamily}"
        elif record.nameID == 4:
            record.string = full
        elif record.nameID == 6:
            record.string = ps


def _make_alias(source: str | Path, dest: Path, alias: str, style: str) -> bool:
    from fontTools.ttLib import TTFont
    font = TTFont(str(source))
    try:
        changed = False
        for table in font["cmap"].tables:
            for cp in list(table.cmap):
                if any(lo <= cp <= hi for lo, hi in _DIGIT_RANGES):
                    del table.cmap[cp]
                    changed = True
        if not changed:
            return False
        _rename_font(font, alias, style)
        tmp = dest.with_name(dest.name + f".{os.getpid()}.tmp")
        font.save(str(tmp))
        os.replace(tmp, dest)
        return True
    finally:
        font.close()


def _ensure_alias(family: str, aliases: dict[str, dict[str, str]],
                  cache: dict[str, str | None]) -> str | None:
    """Create/reuse the digit-safe alias for *family*; return its family name."""
    if family in cache:
        return cache[family]
    files = fontlib.resolve_font_files(family)
    if not files:
        cache[family] = None
        return None
    alias = alias_family(family)
    styles: dict[str, str] = {}
    any_changed = False
    folder = _alias_cache_dir()
    for style in ("regular", "bold", "italic", "bolditalic"):
        path = files.get(style)
        if not path or not fontlib.can_embed(path):
            continue
        if not _has_localized_digits(path):
            # This style cannot trigger Word's numeral substitution at all;
            # use the original file for the alias style slot.
            styles[style] = path
            continue
        try:
            stat = os.stat(path)
            key = hashlib.sha1(
                f"{path}|{stat.st_mtime_ns}|{stat.st_size}|{alias}|{style}"
                .encode("utf-8")).hexdigest()[:24]
            dest = folder / f"{key}.ttf"
            if not dest.exists():
                if not _make_alias(path, dest, alias, style):
                    styles[style] = path
                    continue
            styles[style] = str(dest)
            any_changed = True
        except Exception:
            styles[style] = path
    if not styles:
        cache[family] = None
        return None
    if not any_changed:
        # No localized digit glyphs in any style: Word already leaves the
        # ASCII digits alone, so there is nothing to alias.
        cache[family] = None
        return None
    aliases[alias] = styles
    cache[family] = alias
    return alias


def _run_text(run) -> tuple[str, list] | None:
    """Text and text nodes of a simple run, or ``None`` for complex runs."""
    texts = []
    for child in run:
        if child.tag == Q_RPR:
            continue
        if child.tag != Q_TEXT:
            return None
        texts.append(child)
    if len(texts) != 1:
        return None
    return texts[0].text or "", texts


def _paragraph_direction(paragraph) -> str:
    pPr = paragraph.find(Q_PPR)
    if pPr is not None and pPr.find(Q_BIDI) is not None:
        return "rtl"
    return "ltr"


def _set_run_fonts(rPr, *, ascii_family: str | None = None,
                   cs_family: str | None = None) -> None:
    if rPr is None:
        return
    rFonts = rPr.find(Q_RFONTS)
    if rFonts is None:
        if ascii_family is None and cs_family is None:
            return
        from lxml import etree
        rFonts = etree.Element(Q_RFONTS)
        rPr.insert(0, rFonts)
    if ascii_family:
        rFonts.set(_q("ascii"), ascii_family)
        rFonts.set(_q("hAnsi"), ascii_family)
    if cs_family:
        rFonts.set(_q("cs"), cs_family)


def _set_rtl(rPr, rtl: bool) -> None:
    if rPr is None:
        return
    for el in rPr.findall(Q_RTL):
        rPr.remove(el)
    if rtl:
        from lxml import etree
        # w:rtl sorts before w:cs and w:lang in CT_RPr.
        el = etree.Element(Q_RTL)
        successor = None
        for child in rPr:
            if child.tag in (_q("cs"), _q("em"), _q("lang"),
                             _q("eastAsianLayout"), _q("specVanish"),
                             _q("oMath")):
                successor = child
                break
        if successor is not None:
            successor.addprevious(el)
        else:
            rPr.append(el)


def _apply_aliases(root, aliases: dict[str, dict[str, str]],
                   cache: dict[str, str | None],
                   default_latin: str | None,
                   default_cs: str | None) -> None:
    parents = {child: parent for parent in root.iter() for child in parent}
    for paragraph in list(root.iter(Q_PAR)):
        base = _paragraph_direction(paragraph)
        for run in list(paragraph.iter(Q_RUN)):
            # Nearest paragraph ancestor must be this paragraph (nested text
            # boxes have their own).
            anc = parents.get(run)
            while anc is not None and anc.tag != Q_PAR:
                anc = parents.get(anc)
            if anc is not paragraph:
                continue
            info = _run_text(run)
            if info is None:
                continue
            text, nodes = info
            if not any("0" <= ch <= "9" for ch in text):
                continue
            has_fa_digits = any(
                "۰" <= ch <= "۹" or "٠" <= ch <= "٩" for ch in text)
            rPr = run.find(Q_RPR)
            rFonts = rPr.find(Q_RFONTS) if rPr is not None else None
            latin = ((rFonts.get(_q("ascii")) if rFonts is not None else None)
                     or (rFonts.get(_q("hAnsi")) if rFonts is not None else None)
                     or default_latin)
            cs = ((rFonts.get(_q("cs")) if rFonts is not None else None)
                  or default_cs or latin)
            latin_alias = (_ensure_alias(latin, aliases, cache)
                           if latin else None)
            cs_alias = _ensure_alias(cs, aliases, cache) if cs else None
            if has_fa_digits:
                # The run mixes ASCII and Persian numerals.  Split it along
                # bidi boundaries so Persian numerals keep the normal Persian
                # font while Latin tokens (with ASCII digits) use the aliases.
                if len(nodes) != 1:
                    continue
                segments = segment_runs(text, base=base)
                if len(segments) <= 1:
                    continue
                parent = parents.get(run)
                if parent is None:
                    continue
                idx = list(parent).index(run)
                parent.remove(run)
                for offset, seg in enumerate(segments):
                    new_run = copy.deepcopy(run)
                    for child in list(new_run):
                        if child.tag == Q_TEXT:
                            new_run.remove(child)
                    new_rPr = new_run.find(Q_RPR)
                    if seg.rtl:
                        _set_rtl(new_rPr, True)
                    else:
                        _set_rtl(new_rPr, False)
                        _set_run_fonts(new_rPr,
                                       ascii_family=latin_alias,
                                       cs_family=cs_alias or latin_alias)
                    from lxml import etree
                    t = etree.SubElement(new_run, Q_TEXT)
                    t.text = seg.text
                    if seg.text[:1].isspace() or seg.text[-1:].isspace():
                        t.set(f"{{{XML_NS}}}space", "preserve")
                    parent.insert(idx + offset, new_run)
                parents = {child: parent for parent in root.iter()
                           for child in parent}
                continue
            if latin_alias or cs_alias:
                if rPr is None:
                    continue
                _set_run_fonts(rPr, ascii_family=latin_alias,
                               cs_family=cs_alias)


def apply_digit_safe_fonts(docx_path: str | Path, *,
                           default_latin: str | None = None,
                           default_cs: str | None = None) -> dict[str, dict[str, str]]:
    """Rewrite digit-bearing runs to digit-safe font aliases.

    Returns ``{alias_family: {style: ttf_path}}`` for embedding.  The XML is
    updated in place; runs that do not contain ASCII digits are untouched.
    """
    path = Path(docx_path)
    with zipfile.ZipFile(path, "r") as zf:
        entries = {info.filename: zf.read(info.filename) for info in zf.infolist()}
        infos = zf.infolist()

    from lxml import etree
    aliases: dict[str, dict[str, str]] = {}
    cache: dict[str, str | None] = {}
    parts = [name for name in entries if _DOC_PART_RE.match(name)]
    changed = False
    for name in parts:
        root = etree.fromstring(entries[name])
        _apply_aliases(root, aliases, cache, default_latin, default_cs)
        new_xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8",
                                 standalone=True)
        if new_xml != entries[name]:
            entries[name] = new_xml
            changed = True
    if changed:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in infos:
                zout.writestr(info, entries[info.filename])
    return aliases
