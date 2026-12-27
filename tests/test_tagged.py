"""Tagged / accessible PDF output (Chrome semantic tree + lite basic tags)."""

from __future__ import annotations

import re

import pymupdf
import pytest

from virasta import tagging
from virasta.md import markdown_to_spec
from virasta.model import parse_spec
from virasta.pdf_lite import build_pdf_lite
from virasta.verify import verify_pdf

MD = """---
rtl: false
lang: en-US
toc: true
header: "Header text"
---
# Introduction

A paragraph with **bold** text.

| a | b |
|---|---|
| 1 | 2 |
: Sample table

![Caption of figure](examples/assets/sample.png){width: 60mm alt="Alt text for figure"}
"""


def _spec(md: str = MD):
    raw, _ = markdown_to_spec(md, source_dir=".")
    return parse_spec(raw, source_dir=".")


def _structure_roles(doc) -> set[str]:
    roles: set[str] = set()
    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref, compressed=True)
        except Exception:
            continue
        if "/StructElem" not in obj:
            continue
        m = re.search(r"/S\s*/(\w+)", obj)
        if m:
            roles.add(m.group(1))
    return roles


def test_lite_pdf_is_tagged_by_default(tmp_path):
    spec = _spec()
    report = build_pdf_lite(spec, tmp_path / "tagged.pdf")
    assert report["tagged"] is True
    doc = pymupdf.open(str(tmp_path / "tagged.pdf"))
    try:
        assert tagging.is_tagged(doc)
        catalog = doc.pdf_catalog()
        mark = doc.xref_get_key(catalog, "MarkInfo")[1]
        assert "/Marked true" in mark
        assert doc.xref_get_key(catalog, "StructTreeRoot")[0] != "null"
        assert "en-US" in doc.xref_get_key(catalog, "Lang")[1]
        for page in doc:
            assert doc.xref_get_key(page.xref, "StructParents")[0] != "null"
        # Text and TOC links survive the content-stream wrapping.
        assert "Introduction" in doc[0].get_text()
        assert any(page.get_links() for page in doc)
    finally:
        doc.close()
    report2 = verify_pdf(tmp_path / "tagged.pdf", spec=spec)
    assert not any(i["rule"] == "pdf_not_tagged" for i in report2["items"])


def test_lite_tagged_false_warns_in_verify(tmp_path):
    raw, _ = markdown_to_spec("---\ntagged: false\n---\n# Title\n\nBody text.\n")
    spec = parse_spec(raw)
    assert spec.tagged is False
    report = build_pdf_lite(spec, tmp_path / "plain.pdf")
    assert report["tagged"] is False
    doc = pymupdf.open(str(tmp_path / "plain.pdf"))
    try:
        assert not tagging.is_tagged(doc)
        assert doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")[0] == "null"
    finally:
        doc.close()
    checked = verify_pdf(tmp_path / "plain.pdf", spec=spec)
    item = next(i for i in checked["items"] if i["rule"] == "pdf_not_tagged")
    assert item["severity"] == "warning"
    assert any("StructTreeRoot" in i["message"] for i in checked["items"]
               if i["rule"] == "pdf_not_tagged")


def test_blank_pdf_is_not_tagged(tmp_path):
    path = tmp_path / "blank.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(path))
    doc.close()
    check = pymupdf.open(str(path))
    try:
        assert tagging.is_tagged(check) is False
    finally:
        check.close()


@pytest.mark.slow
def test_chrome_emits_semantic_structure_tree(tmp_path):
    from virasta.pdf_writer import BrowserNotFound, build_pdf, find_browser
    try:
        browser = find_browser()
    except BrowserNotFound:
        pytest.skip("no Chromium browser available")
    spec = _spec()
    out = tmp_path / "chrome.pdf"
    report = build_pdf(spec, out, browser=browser)
    assert report["tagged"] is True
    doc = pymupdf.open(str(out))
    try:
        assert tagging.is_tagged(doc)
        assert doc.xref_get_key(doc.pdf_catalog(), "Lang")[1].endswith("(en-US)") or \
            "en-US" in doc.xref_get_key(doc.pdf_catalog(), "Lang")[1]
        roles = _structure_roles(doc)
        assert {"Document", "H1", "P", "Table", "Figure"} <= roles
        objects = "\n".join(
            doc.xref_object(x, compressed=True)
            for x in range(1, doc.xref_length()))
        assert "Alt text for figure" in objects
        assert "/Caption" in objects
    finally:
        doc.close()
