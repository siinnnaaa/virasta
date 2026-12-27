"""BibTeX/DOI checks in verification and citation bookkeeping."""

from __future__ import annotations

import json

from virasta import verify as verifylib
from virasta.cli import main
from virasta.md import markdown_to_spec
from virasta.model import parse_spec
from virasta.refs import parse_bibtex


def _md_with_refs(tmp_path, bib: str, body: str = "See [@good].\n"):
    (tmp_path / "refs.bib").write_text(bib, encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text(
        "---\nrtl: false\ncitation_style: numeric\nrefs: refs.bib\n---\n\n"
        "# Title\n\n" + body, encoding="utf-8")
    return doc


def test_reference_checks_report_missing_fields_bad_doi_and_uncited(tmp_path):
    bib = """
@article{good, author = {A. One}, title = {Good Paper},
  journal = {Journal}, year = {2020}, doi = {10.1000/abc}}
@article{bad, author = {B. Two}, title = {Sparse Paper},
  year = {2021}, doi = {not-a-doi}}
@book{unused, editor = {C. Three}, title = {Unused Book},
  publisher = {Press}, year = {2019}}
"""
    doc = _md_with_refs(tmp_path, bib, "See [@good] and [@bad].\n")
    spec_dict, _warnings = markdown_to_spec(
        doc.read_text(encoding="utf-8"), source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    assert spec.cited_keys == ["good", "bad"]

    issues = verifylib.spec_issues(spec)
    by_rule: dict[str, list[dict]] = {}
    for item in issues:
        by_rule.setdefault(item["rule"], []).append(item)
    assert "invalid_doi" in by_rule
    assert "not-a-doi" in by_rule["invalid_doi"][0]["message"]
    assert "bibtex_missing_field" in by_rule
    assert "journal" in by_rule["bibtex_missing_field"][0]["message"]
    assert "bad" in by_rule["bibtex_missing_field"][0]["message"]
    assert "uncited_reference" in by_rule
    assert [i["message"] for i in by_rule["uncited_reference"]
            if "'unused'" in i["message"]]
    assert all(item["severity"] == "warning" for item in issues)
    # The book uses editor instead of author and is otherwise complete.
    assert not any("unused" in item["message"]
                   and item["rule"] == "bibtex_missing_field" for item in issues)


def test_doi_prefixes_are_accepted_and_normalised():
    assert verifylib.normalize_doi("10.1000/xyz") == "10.1000/xyz"
    assert verifylib.normalize_doi("https://doi.org/10.1000/xyz") == "10.1000/xyz"
    assert verifylib.normalize_doi("doi: 10.1000/xyz") == "10.1000/xyz"
    assert verifylib.normalize_doi("http://dx.doi.org/10.1234/abc") == "10.1234/abc"
    assert verifylib.normalize_doi("11.1000/xyz") == ""
    assert verifylib.normalize_doi("10.12/abc") == ""
    assert verifylib.normalize_doi("10.1000/a b") == ""


def test_online_doi_check_is_opt_in_and_uses_resolver(tmp_path, monkeypatch, capsys):
    bib = """
@article{good, author = {A. One}, title = {Good Paper},
  journal = {Journal}, year = {2020}, doi = {10.1000/abc}}
"""
    doc = _md_with_refs(tmp_path, bib)
    spec_dict, _ = markdown_to_spec(doc.read_text(encoding="utf-8"),
                                    source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    issues = verifylib.spec_issues(spec, check_doi=True,
                                   doi_resolver=lambda d: False)
    assert any(i["rule"] == "doi_unresolved" for i in issues)
    assert not any(i["rule"] == "uncited_reference" for i in issues)
    assert not any(i["rule"] == "doi_unresolved"
                   for i in verifylib.spec_issues(spec, check_doi=False))
    assert not any(i["rule"] == "doi_unresolved" for i in
                   verifylib.spec_issues(spec, check_doi=True,
                                         doi_resolver=lambda d: True))

    # CLI: without --check-doi the document verifies clean; with the flag and a
    # failing resolver it reports doi_unresolved (and strict fails on it).
    code = main(["verify", str(doc), "--engine", "lite"])
    data = json.loads(capsys.readouterr().out)
    assert code == 0, data
    monkeypatch.setattr(verifylib, "_doi_resolves", lambda doi: False)
    code = main(["verify", str(doc), "--engine", "lite", "--check-doi", "--strict"])
    data = json.loads(capsys.readouterr().out)
    assert code == 2 and data["ok"] is False
    assert any(i["rule"] == "doi_unresolved" for i in data["items"])


def test_duplicate_bibtex_key_is_reported(tmp_path, capsys):
    bib = """
@article{dup, author = {A}, title = {First}, journal = {J}, year = {2020}}
@article{dup, author = {B}, title = {Second}, journal = {J}, year = {2021}}
"""
    warnings: list[str] = []
    entries = parse_bibtex(bib, warnings=warnings)
    assert entries["dup"]["title"] == "Second"
    assert any("duplicate citation key 'dup'" in w for w in warnings)

    doc = _md_with_refs(tmp_path, bib, "See [@dup].\n")
    spec_dict, md_warnings = markdown_to_spec(doc.read_text(encoding="utf-8"),
                                              source_dir=tmp_path)
    assert any("duplicate citation key 'dup'" in w for w in md_warnings)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    issues = verifylib.spec_issues(spec, md_warnings)
    dup = [i for i in issues if i["rule"] == "duplicate_citation_key"]
    assert dup and dup[0]["severity"] == "warning"
    assert all(i["rule"] != "unresolved_citation" for i in issues)

    code = main(["verify", str(doc), "--engine", "lite", "--strict"])
    data = json.loads(capsys.readouterr().out)
    assert code == 2 and any(i["rule"] == "duplicate_citation_key"
                             for i in data["items"])
