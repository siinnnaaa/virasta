"""Paper metadata: authors, affiliations, abstract, keywords and statements."""

from __future__ import annotations

import zipfile

import pymupdf
import pytest

from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import SpecError, TextBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite
from virasta.verify import verify_source


def _md(tmp_path, body: str):
    path = tmp_path / "paper.md"
    path.write_text(body, encoding="utf-8")
    return path


FRONT = """---
rtl: true
title: روش نوین پردازش متن
cover: true
authors: [{"name": "سینا رضایی", "affiliation": "دانشگاه تهران", "email": "sina@example.com", "orcid": "0000-0002-1825-0097", "corresponding": true}, {"name": "Sara Smith", "affiliation": "Example University"}]
affiliations: ["دانشگاه تهران", "Example University"]
abstract: "این مقاله یک روش نوین برای پردازش متن فارسی ارائه می‌دهد."
keywords: "پردازش متن، ویرایش، مستندسازی"
funding: "گرنت شمارهٔ ۱۲۳۴"
competing_interests: "نویسندگان تعارض منافعی ندارند."
data_availability: "داده‌ها در مخزن عمومی موجود است."
ai_statement: "برای ویرایش زبانی از هوش مصنوعی استفاده شد."
---

# مقدمه

متن کوتاه مقاله.
"""


def test_markdown_paper_metadata_and_cover(tmp_path):
    raw, warnings = markdown_to_spec(FRONT)
    spec = parse_spec(raw, source_dir=tmp_path)
    assert not warnings
    assert [a["name"] for a in spec.authors] == ["سینا رضایی", "Sara Smith"]
    assert spec.authors[0]["corresponding"] is True
    assert spec.authors[0]["orcid"] == "0000-0002-1825-0097"
    assert spec.authors[1]["affiliations"] == ["Example University"]
    assert spec.affiliations == ["دانشگاه تهران", "Example University"]
    assert spec.abstract.startswith("این مقاله")
    assert spec.keywords == ["پردازش متن", "ویرایش", "مستندسازی"]
    assert set(spec.statements) == {
        "funding", "competing_interests", "data_availability", "ai_statement"}

    cover_texts = [b.text for b in spec.blocks if isinstance(b, TextBlock)][:12]
    assert "روش نوین پردازش متن" in cover_texts
    assert any("سینا رضایی" in t and "Sara Smith" in t for t in cover_texts)
    assert any("sina@example.com" in t for t in cover_texts)
    assert any("واژگان کلیدی" in t and "پردازش متن" in t for t in cover_texts)
    titles = [b.text for b in spec.blocks if isinstance(b, TextBlock)
              and b.kind == "heading" and b.unnumbered]
    assert "بیانیه‌ها" in titles

    docx_out = tmp_path / "paper.docx"
    build_docx(spec, docx_out, embed=False)
    with zipfile.ZipFile(docx_out) as zf:
        core = zf.read("docProps/core.xml").decode("utf-8")
        document = zf.read("word/document.xml").decode("utf-8")
    assert "سینا رضایی" in core and "Sara Smith" in core
    assert "بیانیه‌ها" in document and "گرنت شمارهٔ ۱۲۳۴" in document

    pdf_out = tmp_path / "paper.pdf"
    report = build_pdf_lite(spec, pdf_out)
    assert report["pages"] >= 2
    with pymupdf.open(str(pdf_out)) as doc:
        text = " ".join(" ".join(page.get_text() for page in doc).split())
    text = text.replace("\xad", "-").replace("\xa0", " ")
    assert "Sara Smith" in text
    assert "0000-0002-1825-0097" in text
    assert "ORCID" in text


def test_paper_cover_and_statements_verify_clean(tmp_path):
    path = _md(tmp_path, FRONT)
    report = verify_source(path, dest_pdf=tmp_path / "out.pdf", engine="lite")
    assert report["errors"] == 0, report["items"]
    assert report["warnings"] == 0, report["items"]


def test_json_spec_structured_metadata_and_statements(tmp_path):
    raw = {
        "page": {"rtl": False},
        "meta": {
            "title": "A Paper",
            "authors": [{"name": "A. Author", "affiliation": "Lab",
                         "email": "a@example.org", "corresponding": True}],
            "affiliations": ["Lab, University"],
            "abstract": "Short abstract.",
            "keywords": ["nlp", "rtl"],
            "statements": {"funding": "Grant 42", "competing_interests": "None"},
        },
        "cover": True,
        "blocks": [
            {"type": "heading", "level": 1, "text": "Introduction"},
            {"type": "paragraph", "text": "Body."},
        ],
    }
    spec = parse_spec(raw)
    assert spec.authors[0]["name"] == "A. Author"
    assert spec.keywords == ["nlp", "rtl"]
    assert spec.statements == {"funding": "Grant 42",
                               "competing_interests": "None"}
    labels = [b.text for b in spec.blocks if isinstance(b, TextBlock)
              and b.kind == "paragraph"]
    assert any(t.startswith("Funding: ") for t in labels)
    assert any(t.startswith("Competing interests: ") for t in labels)
    assert any(t.startswith("Keywords: ") for t in labels)


def test_invalid_metadata_is_rejected():
    with pytest.raises(SpecError, match="authors"):
        parse_spec({"meta": {"authors": 5}, "blocks": ["x"]})
    with pytest.raises(SpecError, match="name"):
        parse_spec({"meta": {"authors": [{"email": "x@y"}]}, "blocks": ["x"]})
    with pytest.raises(SpecError, match="keywords"):
        parse_spec({"meta": {"keywords": 5}, "blocks": ["x"]})
