"""Tagged-PDF helpers: detect tags and add basic page tags to lite PDFs.

Chrome/Chromium prints already carry a rich structure tree (Headings,
Paragraphs, Tables, Figures with ``Alt``, language, ``MarkInfo``).  The
browser-free Story engine does not tag its output, so :func:`tag_pdf` adds a
minimal valid structure tree around each page's content stream: a
``Document`` with one ``P`` per page, ``StructParents`` on every page, a
``ParentTree`` map, ``MarkInfo /Marked true``, the document language and
``DisplayDocTitle``.  This is page-level tagging (screen readers read the
whole page in order); use Chrome/Edge for full heading/table/figure roles.
"""

from __future__ import annotations

import re

from .model import DocumentSpec


def _resolved_value(doc, xref: int, key: str):
    kind, value = doc.xref_get_key(xref, key)
    if kind == "xref":
        try:
            target = int(value.split()[0])
        except (ValueError, IndexError):
            return kind, value
        return "object", doc.xref_object(target, compressed=True)
    return kind, value


def is_tagged(doc) -> bool:
    """True when the PDF has MarkInfo/Marked true and a StructTreeRoot."""
    try:
        catalog = doc.pdf_catalog()
        mark_info = _resolved_value(doc, catalog, "MarkInfo")[1] or ""
        marked = bool(re.search(r"/Marked\s+true", mark_info))
        root_kind, root_value = doc.xref_get_key(catalog, "StructTreeRoot")
        has_root = root_kind != "null" and bool(root_value) and root_value != "null"
        return marked and has_root
    except Exception:
        return False


def _pdf_lang(spec: DocumentSpec) -> str:
    lang = (spec.meta.get("language") or "").strip()
    if lang:
        return lang
    return "fa-IR" if spec.page.rtl else "en-US"


def _pdf_string(text: str) -> str:
    return "(" + text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def tag_pdf(doc, spec: DocumentSpec) -> bool:
    """Add a basic structure tree to *doc* in place; return True on success."""
    if is_tagged(doc):
        return True
    catalog = doc.pdf_catalog()
    pages = list(doc)
    if not pages:
        return False
    page_xrefs = [page.xref for page in pages]
    p_xrefs = [doc.get_new_xref() for _ in pages]
    doc_xref = doc.get_new_xref()
    root_xref = doc.get_new_xref()
    parent_tree_xref = doc.get_new_xref()
    stream_xrefs = [doc.get_new_xref() for _ in pages]

    for pno, (page, page_xref) in enumerate(zip(pages, page_xrefs)):
        kind, value = doc.xref_get_key(page_xref, "Contents")
        if kind == "xref":
            refs = [int(value.split()[0])]
        elif kind == "array":
            refs = [int(v) for v in re.findall(r"(\d+)\s+0\s+R", value or "")]
        else:
            refs = []
        data = b"\n".join(doc.xref_stream(ref) or b"" for ref in refs)
        wrapped = b"/P <</MCID 0>> BDC\n" + data + b"\nEMC\n"
        stream_xref = stream_xrefs[pno]
        doc.update_object(stream_xref, f"<< /Length {len(wrapped)} >>")
        doc.update_stream(stream_xref, wrapped)
        doc.xref_set_key(page_xref, "Contents", f"{stream_xref} 0 R")
        doc.xref_set_key(page_xref, "StructParents", str(pno))

    for pno, (page_xref, p_xref) in enumerate(zip(page_xrefs, p_xrefs)):
        doc.update_object(
            p_xref,
            f"<< /Type /StructElem /S /P /P {doc_xref} 0 R "
            f"/Pg {page_xref} 0 R /K 0 >>")
    kids = " ".join(f"{p_xref} 0 R" for p_xref in p_xrefs)
    lang = _pdf_lang(spec)
    doc.update_object(
        doc_xref,
        f"<< /Type /StructElem /S /Document /Lang {_pdf_string(lang)} "
        f"/P {root_xref} 0 R /K [{kids}] >>")
    nums = " ".join(f"{pno} [{p_xref} 0 R]"
                    for pno, p_xref in enumerate(p_xrefs))
    doc.update_object(parent_tree_xref, f"<< /Nums [{nums}] >>")
    doc.update_object(
        root_xref,
        f"<< /Type /StructTreeRoot /K {doc_xref} 0 R "
        f"/ParentTree {parent_tree_xref} 0 R "
        f"/ParentTreeNextKey {len(pages)} >>")
    doc.xref_set_key(catalog, "MarkInfo", "<< /Marked true >>")
    doc.xref_set_key(catalog, "StructTreeRoot", f"{root_xref} 0 R")
    doc.xref_set_key(catalog, "Lang", _pdf_string(lang))
    doc.xref_set_key(catalog, "ViewerPreferences", "<< /DisplayDocTitle true >>")
    return True
