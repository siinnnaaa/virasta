"""A small, strict subset of Citation Style Language (CSL) 1.0.

Real CSL files are programs (macros, ``choose``/``if``, locales, …).  This
module supports the declarative core that covers numeric, author-year and
author-date journal styles; anything outside the subset raises ``SpecError``
with the exact element path instead of silently rendering the wrong citation.

Supported elements::

    style
      info                          (metadata is ignored)
      citation [et-al-min, et-al-use-first]
        layout [prefix, suffix, delimiter]
          group [prefix, suffix, delimiter]
            text   [variable, prefix, suffix, quotes, text-case]
            number [variable, prefix, suffix]
            names  [variable]
              name [form, initialize-with, name-as-sort-order,
                    sort-separator, delimiter, and, delimiter-precedes-last,
                    et-al-min, et-al-use-first]
            date   [variable]
              date-part [name="year", prefix, suffix]
      bibliography [et-al-min, et-al-use-first]
        sort  -> key [variable, sort]
        layout …

Variables: citation-number, locator, title, container-title, volume, issue,
page, publisher, publisher-place, edition, genre, DOI, URL, year/issued,
author, editor.  Micro-macros, ``choose``, locale terms, month/day dates and
rich typography (italic labels) are deliberately out of scope.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from .model import SpecError

_SUPPORTED_CHILDREN = {
    "style": {"info", "citation", "bibliography"},
    "citation": {"layout", "sort"},
    "bibliography": {"layout", "sort"},
    "sort": {"key"},
    "layout": {"text", "names", "group", "date", "number"},
    "group": {"text", "names", "group", "date", "number"},
    "names": {"name"},
    "date": {"date-part"},
}
_LEAF_TAGS = {"text", "number", "key", "name", "date-part"}
_PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")


def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _node(el, path: str, parent: str) -> dict | None:
    tag = _local(el.tag)
    if tag not in _SUPPORTED_CHILDREN[parent]:
        supported = ", ".join(f"<{t}>" for t in sorted(_SUPPORTED_CHILDREN[parent]))
        raise SpecError(
            f"unsupported CSL element <{tag}> at {path}; supported here: {supported}",
            "csl")
    if tag == "info":
        return None
    attrs = {str(k): str(v) for k, v in el.attrib.items()}
    if tag in ("text", "number") and "macro" in attrs:
        raise SpecError(
            f"CSL macro references are not supported at {path} "
            "(inline the <text> elements instead)", "csl")
    node = {"tag": tag, "attrs": attrs, "children": []}
    if tag in _LEAF_TAGS:
        return node
    for child in el:
        if not isinstance(child.tag, str):
            continue
        ctag = _local(child.tag)
        cpath = f"{path}/{ctag}"
        checked = _node(child, cpath, tag)
        if checked is not None:
            node["children"].append(checked)
    return node


def _uses_citation_number(node: dict) -> bool:
    if node["tag"] in ("text", "number") and \
            node["attrs"].get("variable") == "citation-number":
        return True
    return any(_uses_citation_number(ch) for ch in node["children"])


def parse_csl(xml_text: str) -> dict[str, Any]:
    """Parse and validate the supported CSL subset into a small style dict."""
    try:
        root = ET.fromstring(xml_text.lstrip("\ufeff"))
    except ET.ParseError as exc:
        line, col = getattr(exc, "position", (0, 0))
        raise SpecError(
            f"invalid CSL XML at line {line}, column {col}: {exc}", "csl") from None
    if _local(root.tag) != "style":
        raise SpecError(
            f"CSL root element must be <style>, got <{_local(root.tag)}>", "csl")
    style_node = {
        "tag": "style", "attrs": {str(k): str(v) for k, v in root.attrib.items()},
        "children": []}
    title = ""
    for child in root:
        if not isinstance(child.tag, str):
            continue
        ctag = _local(child.tag)
        if ctag == "info":
            for meta in child:
                if isinstance(meta.tag, str) and _local(meta.tag) == "title":
                    title = "".join(meta.itertext()).strip()
            continue
        if ctag not in _SUPPORTED_CHILDREN["style"]:
            supported = ", ".join(f"<{t}>" for t in sorted(_SUPPORTED_CHILDREN["style"]))
            raise SpecError(
                f"unsupported CSL element <{ctag}> at style/{ctag}; "
                f"supported here: {supported}", "csl")
        checked = _node(child, f"style/{ctag}", "style")
        if checked is not None:
            style_node["children"].append(checked)

    citation = next((n for n in style_node["children"] if n["tag"] == "citation"), None)
    bibliography = next(
        (n for n in style_node["children"] if n["tag"] == "bibliography"), None)
    if citation is None:
        raise SpecError("CSL style has no <citation> element", "csl")
    if bibliography is None:
        raise SpecError("CSL style has no <bibliography> element", "csl")

    def layout_of(node: dict, name: str) -> dict:
        layout = next((c for c in node["children"] if c["tag"] == "layout"), None)
        if layout is None:
            raise SpecError(f"CSL <{name}> has no <layout>", "csl")
        return layout

    def sort_of(node: dict) -> list[dict]:
        sort = next((c for c in node["children"] if c["tag"] == "sort"), None)
        if sort is None:
            return []
        keys = []
        for key in sort["children"]:
            if key["tag"] != "key" or not key["attrs"].get("variable"):
                raise SpecError("CSL <sort> needs <key variable=\"…\"/> entries", "csl")
            keys.append({"variable": key["attrs"]["variable"].strip(),
                         "sort": key["attrs"].get("sort", "ascending")})
        return keys

    citation_layout = layout_of(citation, "citation")
    bibliography_layout = layout_of(bibliography, "bibliography")
    return {
        "title": title,
        "class": style_node["attrs"].get("class", "in-text"),
        "default_locale": style_node["attrs"].get("default-locale", ""),
        "citation": {"attrs": citation["attrs"], "layout": citation_layout},
        "bibliography": {
            "attrs": bibliography["attrs"],
            "layout": bibliography_layout,
            "sort": sort_of(bibliography),
        },
        "uses_citation_number": _uses_citation_number(citation_layout)
        or _uses_citation_number(bibliography_layout),
    }


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _int_attr(attrs: dict[str, str], key: str) -> int | None:
    raw = attrs.get(key)
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


def _int_from(*attrs: dict[str, str], key: str) -> int | None:
    for a in attrs:
        val = _int_attr(a, key)
        if val is not None:
            return val
    return None


def _split_name(raw: str) -> tuple[str, str]:
    """``(given, family)`` for a BibTeX name (``Family, Given`` or Given Family)."""
    raw = raw.strip()
    if "," in raw:
        family, given = [p.strip() for p in raw.split(",", 1)]
        return given, family
    parts = raw.split()
    if len(parts) <= 1:
        return "", raw
    return " ".join(parts[:-1]), parts[-1]


def _surname(raw: str) -> str:
    return _split_name(raw)[1]


def _initials(given: str, initialize_with: str) -> str:
    out: list[str] = []
    for token in re.split(r"[\s\-]+", given.strip()):
        token = token.strip().rstrip(".")
        if token:
            out.append(token[0] + initialize_with)
    return "".join(out).strip()


def _format_person(raw: str, attrs: dict[str, str], index: int) -> tuple[str, bool]:
    given, family = _split_name(raw)
    if not family and given:
        return given, False
    persian = bool(_PERSIAN_RE.search(raw))
    form = attrs.get("form", "long")
    if form == "short":
        return family, persian
    iw = attrs.get("initialize-with")
    given_out = _initials(given, iw) if iw is not None else given
    sort_order = attrs.get("name-as-sort-order")
    sort_here = sort_order == "all" or (sort_order == "first" and index == 0)
    if sort_here:
        sep = attrs.get("sort-separator", ", ")
        text = f"{family}{sep}{given_out}" if given_out else family
    else:
        text = f"{given_out} {family}".strip() if given_out else family
    return text, persian


def _names_text(node: dict, entry: dict[str, str], scope: dict[str, str]) -> str:
    attrs = node["attrs"]
    variables = (attrs.get("variable") or "author").split()
    raw_names: list[str] = []
    for var in variables:
        raw = (entry.get(var) or "").strip()
        if raw:
            raw_names = [p.strip() for p in re.split(r"\s+and\s+", raw) if p.strip()]
            break
    if not raw_names:
        return ""
    name_attrs: dict[str, str] = {}
    for child in node["children"]:
        if child["tag"] == "name":
            name_attrs = child["attrs"]
            break
    et_al_min = _int_from(name_attrs, attrs, scope, key="et-al-min")
    et_al_use = _int_from(name_attrs, attrs, scope, key="et-al-use-first") or 1
    formatted: list[str] = []
    persian_any = False
    for i, raw in enumerate(raw_names):
        text, is_persian = _format_person(raw, name_attrs, i)
        persian_any = persian_any or is_persian
        formatted.append(text)
    et_al = False
    if et_al_min and len(formatted) >= et_al_min:
        formatted = formatted[:max(1, et_al_use)]
        et_al = True
    delimiter = name_attrs.get("delimiter") or attrs.get("delimiter") or (
        "، " if persian_any else ", ")
    and_attr = name_attrs.get("and") or attrs.get("and")
    if et_al:
        tail = " و همکاران" if persian_any else " et al."
        return delimiter.join(formatted) + tail
    if and_attr in ("text", "symbol") and len(formatted) > 1:
        core = "و" if persian_any else ("&" if and_attr == "symbol" else "and")
        if len(formatted) == 2:
            return f"{formatted[0]} {core} {formatted[1]}"
        cpl = (name_attrs.get("delimiter-precedes-last")
               or attrs.get("delimiter-precedes-last") or "contextual")
        head = delimiter.join(formatted[:-1])
        if cpl == "never":
            return f"{head} {core} {formatted[-1]}"
        return f"{head}{delimiter.rstrip()} {core} {formatted[-1]}"
    return delimiter.join(formatted)


def _var_value(entry: dict[str, str], variable: str, number: int | None,
               locator: str) -> str:
    var = (variable or "").strip()
    if var == "citation-number":
        return "" if number is None else str(number)
    if var == "locator":
        return locator or ""
    if var in ("issued", "year"):
        return (entry.get("year") or entry.get("date", "")[:4]).strip()
    if var == "container-title":
        return (entry.get("journal") or entry.get("journaltitle")
                or entry.get("booktitle") or "").strip()
    if var in ("issue", "number"):
        return (entry.get("number") or entry.get("issue") or "").strip()
    if var in ("page", "pages"):
        return (entry.get("pages") or entry.get("page") or "").replace("--", "–")
    if var == "publisher-place":
        return (entry.get("address") or entry.get("location") or "").strip()
    if var == "DOI":
        return entry.get("doi", "").strip()
    if var == "URL":
        return entry.get("url", "").strip()
    if var == "genre":
        return (entry.get("type") or "").strip()
    mapping = {
        "title": "title", "volume": "volume", "publisher": "publisher",
        "edition": "edition", "ISSN": "issn", "ISBN": "isbn", "note": "note",
    }
    return (entry.get(mapping.get(var, var.lower()), "") or "").strip()


def _case(text: str, mode: str | None) -> str:
    if not text or not mode:
        return text
    if mode == "uppercase":
        return text.upper()
    if mode == "lowercase":
        return text.lower()
    if mode == "capitalize":
        return text[:1].upper() + text[1:]
    if mode == "title":
        return " ".join(w[:1].upper() + w[1:] for w in text.split(" "))
    return text


def _affix(text: str, attrs: dict[str, str]) -> str:
    if not text:
        return ""
    return attrs.get("prefix", "") + text + attrs.get("suffix", "")


def _render_node(node: dict, entry: dict[str, str], scope: dict[str, str],
                 number: int | None, locator: str) -> str:
    tag = node["tag"]
    attrs = node["attrs"]
    if tag in ("group", "layout"):
        parts = [_render_node(ch, entry, scope, number, locator)
                 for ch in node["children"]]
        parts = [p for p in parts if p]
        text = attrs.get("delimiter", "").join(parts) if tag == "group" \
            else "".join(parts)
        return _affix(text, attrs)
    if tag in ("text", "number"):
        value = _var_value(entry, attrs.get("variable", ""), number, locator)
        value = _case(value, attrs.get("text-case"))
        if value and attrs.get("quotes") == "true":
            if _PERSIAN_RE.search(value):
                value = f"«{value}»"
            else:
                value = f"“{value}”"
        return _affix(value, attrs)
    if tag == "names":
        return _affix(_names_text(node, entry, scope), attrs)
    if tag == "date":
        year = _var_value(entry, attrs.get("variable", "issued"), number, locator)
        children = [c for c in node["children"] if c["tag"] == "date-part"]
        if not children:
            return _affix(year, attrs)
        parts = []
        for part in children:
            if part["attrs"].get("name", "year") != "year":
                continue
            val = _case(year, part["attrs"].get("text-case"))
            if val:
                parts.append(_affix(val, part["attrs"]))
        return _affix("".join(parts), attrs)
    return ""


def _render_layout(layout: dict, entry: dict[str, str], scope: dict[str, str],
                   number: int | None, locator: str) -> str:
    return "".join(_render_node(ch, entry, scope, number, locator)
                   for ch in layout["children"])


def format_citation(style: dict[str, Any], items: list[dict[str, Any]]) -> str:
    """Render one citation cluster from ``[{entry, number, locator}, …]``."""
    citation = style["citation"]
    layout = citation["layout"]
    scope = citation["attrs"]
    rendered = [_render_layout(layout, item["entry"], scope,
                               item.get("number"), item.get("locator") or "")
                for item in items]
    if not any(rendered):
        return ""
    joined = layout["attrs"].get("delimiter", "").join(rendered)
    return _affix(joined, layout["attrs"])


def format_bibliography_entry(style: dict[str, Any], key: str,
                              entry: dict[str, str], number: int | None) -> str:
    del key
    bibliography = style["bibliography"]
    layout = bibliography["layout"]
    text = _render_layout(layout, entry, bibliography["attrs"], number, "")
    return text


def _sort_value(entry: dict[str, str], variable: str,
                cited_order: list[str], key: str) -> str:
    if variable in ("author", "editor"):
        raw = entry.get(variable) or entry.get("author") or entry.get("editor") or ""
        first = re.split(r"\s+and\s+", raw)[0].strip()
        return (_surname(first) if first else entry.get("title", "")).lower()
    if variable in ("issued", "year", "date"):
        return (entry.get("year") or entry.get("date", "")[:4]).strip()
    if variable == "title":
        return entry.get("title", "").lower()
    if variable == "citation-number":
        return f"{cited_order.index(key) if key in cited_order else 9999:08d}"
    return (entry.get(variable, "") or "").lower()


def bibliography_order(style: dict[str, Any], references: dict[str, dict[str, str]],
                       cited_order: list[str]) -> list[str]:
    """Keys in bibliography order: explicit <sort>, citation order or author/year."""
    keys = list(references)
    sort = style["bibliography"].get("sort") or []
    if sort:
        ordered = list(keys)
        for spec in reversed(sort):
            variable = spec["variable"]
            reverse = spec.get("sort") == "descending"
            ordered.sort(key=lambda k: _sort_value(references[k], variable,
                                                    cited_order, k),
                         reverse=reverse)
        return ordered
    if style.get("uses_citation_number"):
        order = [k for k in cited_order if k in references]
        order += sorted(k for k in keys if k not in set(cited_order))
        return order
    return sorted(keys, key=lambda k: (
        _sort_value(references[k], "author", cited_order, k),
        _sort_value(references[k], "issued", cited_order, k),
        references[k].get("title", "").lower(), k))
