"""Embed TrueType fonts into a .docx package.

Word can carry font programs inside the document, so the file renders with the
intended typeface even on machines where the font is not installed.  The font
data is stored in the classic "ODTTF" obfuscated form: the first 32 bytes are
XOR-ed with a key derived from the font GUID.

This module post-processes a finished .docx (a zip file) so that it does not
depend on python-docx internals.
"""

from __future__ import annotations

import io
import re
import uuid
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

FONT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
ODTTF_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.obfuscatedFont"
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def obfuscate_font(font_bytes: bytes, font_key: str) -> bytes:
    """Apply the ECMA-376 font obfuscation to *font_bytes*."""
    raw = font_key.strip("{").strip("}").replace("-", "")
    if len(raw) != 32:
        raise ValueError(f"bad font key: {font_key!r}")
    key = bytes.fromhex(raw)[::-1]
    data = bytearray(font_bytes)
    for i in range(min(32, len(data))):
        data[i] ^= key[i % 16]
    return bytes(data)


_FONT_ENTRY_RE = r'(<w:font w:name="%s"[^>]*>)(.*?)(</w:font>)'


def _add_font_entry(font_table_xml: str, family: str, embeds: list[tuple[str, str, str]]) -> str:
    """Attach the embedding relationships to the family's ``<w:font>`` element.

    ``embeds`` is a list of (slot, relationship_id, font_key) where slot is one
    of ``embedRegular``/``embedBold``/``embedItalic``/``embedBoldItalic``.

    The python-docx template already lists the common Latin families (Times
    New Roman, Arial, Calibri, ...).  A second ``<w:font>`` with the same
    name would be a duplicate, so an existing entry gets the ``w:embed*``
    children instead.  They go last, which is their place in ``CT_Font``.
    """
    embed_xml = "".join(
        f'<w:{slot} r:id="{escape(rid)}" w:fontKey="{escape(key)}" '
        f'w:subsetted="0"/>'
        for slot, rid, key in embeds
    )
    existing = re.search(_FONT_ENTRY_RE % re.escape(family), font_table_xml,
                         re.IGNORECASE | re.DOTALL)
    if existing:
        return (font_table_xml[:existing.end(2)] + embed_xml
                + font_table_xml[existing.end(2):])
    entry = (
        f'<w:font w:name="{escape(family)}">'
        '<w:charset w:val="00"/>'
        '<w:family w:val="swiss"/>'
        '<w:pitch w:val="variable"/>'
        + embed_xml
        + "</w:font>"
    )
    return font_table_xml.replace("</w:fonts>", entry + "</w:fonts>")


def _ensure_default_content_type(content_types: str) -> str:
    if 'Extension="odttf"' in content_types:
        return content_types
    default = f'<Default Extension="odttf" ContentType="{ODTTF_CONTENT_TYPE}"/>'
    pos = content_types.find("<Default ")
    if pos != -1:
        return content_types[:pos] + default + content_types[pos:]
    # A package without any Default extension: add ours after <Types>.
    match = re.search(r"<Types[^>]*>", content_types)
    if match:
        return content_types[:match.end()] + default + content_types[match.end():]
    return content_types


def _ensure_rels(names: list[str], rels_xml: str | None, rels_path: str,
                 targets: list[tuple[str, str]]) -> str:
    """Add relationships, creating the rels part if needed."""
    if rels_xml is None:
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            "</Relationships>"
        )
    existing_ids = set(re.findall(r'Id="([^"]+)"', rels_xml))
    counter = 1
    additions = []
    for rid, target in targets:
        while rid in existing_ids:
            counter += 1
            rid = f"rId{counter}"
        existing_ids.add(rid)
        additions.append(
            f'<Relationship Id="{rid}" Type="{FONT_REL_TYPE}" Target="{escape(target)}"/>'
        )
    return rels_xml.replace("</Relationships>", "".join(additions) + "</Relationships>")


#: Tail of the ``CT_Settings`` element sequence (ECMA-376 A.1.2.19), from
#: ``w:embedSystemFonts`` on.  Children of ``w:settings`` are order-sensitive,
#: so a new element is inserted before its first successor that is present.
_SETTINGS_TAIL = (
    "w:embedSystemFonts", "w:saveSubsetFonts", "w:saveFormsData", "w:mirrorMargins",
    "w:alignBordersAndEdges", "w:bordersDoNotSurroundHeader", "w:bordersDoNotSurroundFooter",
    "w:gutterAtTop", "w:hideSpellingErrors", "w:hideGrammaticalErrors",
    "w:activeWritingStyle", "w:proofState", "w:formsDesign", "w:attachedTemplate",
    "w:linkStyles", "w:stylePaneFormatFilter", "w:stylePaneSortMethod", "w:documentType",
    "w:mailMerge", "w:revisionView", "w:trackRevisions", "w:doNotTrackMoves",
    "w:doNotTrackFormatting", "w:documentProtection", "w:autoFormatOverride",
    "w:styleLockTheme", "w:styleLockQFSet", "w:defaultTabStop", "w:autoHyphenation",
    "w:consecutiveHyphenLimit", "w:hyphenationZone", "w:doNotHyphenateCaps",
    "w:showEnvelope", "w:summaryLength", "w:clickAndTypeStyle", "w:defaultTableStyle",
    "w:evenAndOddHeaders", "w:bookFoldRevPrinting", "w:bookFoldPrinting",
    "w:bookFoldPrintingSheets", "w:drawingGridHorizontalSpacing",
    "w:drawingGridVerticalSpacing", "w:displayHorizontalDrawingGridEvery",
    "w:displayVerticalDrawingGridEvery", "w:doNotUseMarginsForDrawingGridOrigin",
    "w:drawingGridHorizontalOrigin", "w:drawingGridVerticalOrigin", "w:doNotShadeFormData",
    "w:noPunctuationKerning", "w:characterSpacingControl", "w:printTwoOnOne",
    "w:strictFirstAndLastChars", "w:noLineBreaksAfter", "w:noLineBreaksBefore",
    "w:savePreviewPicture", "w:doNotValidateAgainstSchema", "w:saveInvalidXml",
    "w:ignoreMixedContent", "w:alwaysShowPlaceholderText", "w:doNotDemarcateInvalidXml",
    "w:saveXmlDataOnly", "w:useXSLTWhenSaving", "w:saveThroughXslt", "w:showXMLTags",
    "w:alwaysMergeEmptyNamespace", "w:updateFields", "w:hdrShapeDefaults", "w:footnotePr",
    "w:endnotePr", "w:compat", "w:docVars", "w:rsids", "m:mathPr", "w:attachedSchema",
    "w:themeFontLang", "w:clrSchemeMapping", "w:doNotIncludeSubdocsInStats",
    "w:doNotAutoCompressPictures", "w:forceUpgrade", "w:captions", "w:readModeInkLockDown",
    "w:smartTagType", "sl:schemaLibrary", "w:shapeDefaults", "w:doNotEmbedSmartTags",
    "w:decimalSymbol", "w:listSeparator",
)


def _insert_setting(settings_xml: str, tag: str, successors: tuple[str, ...]) -> str:
    """Add ``<tag w:val="true"/>`` before its first present successor."""
    if re.search(r"<" + re.escape(tag) + r"[\s/>]", settings_xml):
        return settings_xml
    flag = f'<{tag} w:val="true"/>'
    for successor in successors:
        match = re.search(r"<" + re.escape(successor) + r"[\s/>]", settings_xml)
        if match:
            return settings_xml[:match.start()] + flag + settings_xml[match.start():]
    return settings_xml.replace("</w:settings>", flag + "</w:settings>")


def _add_settings_flags(settings_xml: str) -> str:
    """Ask Word to use the embedded fonts and to refresh fields on open."""
    xml = _insert_setting(settings_xml, "w:embedTrueTypeFonts", _SETTINGS_TAIL)
    after_update = _SETTINGS_TAIL[_SETTINGS_TAIL.index("w:updateFields") + 1:]
    return _insert_setting(xml, "w:updateFields", after_update)


def embed_fonts(docx_path: str | Path, fonts: dict[str, dict[str, str]]) -> dict:
    """Embed fonts into an existing .docx file.

    ``fonts`` maps a family name to a dict of style -> TTF path, e.g.::

        {"Vazirmatn": {"regular": ".../Vazirmatn-Regular.ttf",
                       "bold": ".../Vazirmatn-Bold.ttf"}}

    Returns a small report dict.
    """
    docx_path = Path(docx_path)
    style_slots = {
        "regular": "embedRegular",
        "bold": "embedBold",
        "italic": "embedItalic",
        "boldItalic": "embedBoldItalic",
    }

    with zipfile.ZipFile(docx_path, "r") as zf:
        entries = {info.filename: zf.read(info.filename) for info in zf.infolist()}
        infos = zf.infolist()

    font_table = entries["word/fontTable.xml"].decode("utf-8")
    rels_path = "word/_rels/fontTable.xml.rels"
    rels_xml = entries.get(rels_path, b"").decode("utf-8") if rels_path in entries else None
    content_types = entries["[Content_Types].xml"].decode("utf-8")
    settings = entries["word/settings.xml"].decode("utf-8")

    new_parts: dict[str, bytes] = {}
    targets: list[tuple[str, str]] = []
    report_fonts = []
    counter = 0
    for family, styles in fonts.items():
        embeds: list[tuple[str, str, str]] = []
        for style, path in styles.items():
            slot = style_slots.get(style)
            if slot is None or not path:
                continue
            font_bytes = Path(path).read_bytes()
            counter += 1
            font_key = "{" + str(uuid.uuid4()).upper() + "}"
            rid = f"rIdF{counter}"
            part_name = f"fonts/font{counter}.odttf"
            new_parts[f"word/{part_name}"] = obfuscate_font(font_bytes, font_key)
            embeds.append((slot, rid, font_key))
            targets.append((rid, part_name))
            report_fonts.append({"family": family, "style": style, "part": part_name})
        if embeds:
            font_table = _add_font_entry(font_table, family, embeds)

    if not new_parts:
        return {"embedded": 0, "fonts": []}

    content_types = _ensure_default_content_type(content_types)
    rels_xml = _ensure_rels(list(entries), rels_xml, rels_path, targets)
    settings = _add_settings_flags(settings)

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        written = set()
        for info in infos:
            name = info.filename
            if name in new_parts:
                continue
            data = entries[name]
            if name == "word/fontTable.xml":
                data = font_table.encode("utf-8")
            elif name == "[Content_Types].xml":
                data = content_types.encode("utf-8")
            elif name == "word/settings.xml":
                data = settings.encode("utf-8")
            elif name == rels_path:
                data = rels_xml.encode("utf-8")
            zout.writestr(info, data)
            written.add(name)
        if rels_path not in written:
            zout.writestr(rels_path, rels_xml.encode("utf-8"))
        for name, data in new_parts.items():
            zout.writestr(name, data)

    docx_path.write_bytes(out.getvalue())
    return {"embedded": len(report_fonts), "fonts": report_fonts}
