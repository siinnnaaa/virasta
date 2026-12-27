"""CSL subset: parsing, citation/bibliography rendering and errors."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from virasta import csl
from virasta.md import markdown_to_spec
from virasta.model import SpecError, parse_spec

BIB = """@article{one,
  author = {Alice One and Bob Two},
  title = {First Paper},
  journal = {Journal of Tests},
  volume = {3}, number = {2}, pages = {10--20}, year = {2020}
}
@book{two,
  author = {Carol Three},
  title = {A Book},
  publisher = {Press},
  year = {2019}
}
"""


def _spec(tmp_path, examples_dir, csl_name: str, body: str):
    shutil.copy(examples_dir / csl_name, tmp_path / csl_name)
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    md = (f"---\nrtl: false\nrefs: refs.bib\ncsl: {csl_name}\n---\n"
          "# Intro\n\n" + body)
    spec_dict, _ = markdown_to_spec(md, source_dir=tmp_path)
    return parse_spec(spec_dict, source_dir=tmp_path)


def _runs(spec, index: int) -> list[str]:
    return [r.text for r in spec.blocks[index].runs]


def test_ieee_csl_numbers_in_citation_and_bibliography(tmp_path, examples_dir):
    spec = _spec(tmp_path, examples_dir, "ieee.csl",
                 "See [@two] and [@one].\n")
    # Intro, then the paragraph with the two citations in first-cited order.
    body_runs = [r.text for r in spec.blocks[1].runs]
    assert "[1]" in body_runs and "[2]" in body_runs
    assert body_runs.index("[1]") < body_runs.index("[2]")
    assert spec.blocks[2].text == "References"
    entries = [b.text for b in spec.blocks[3:]]
    assert entries[0].startswith("[1] C. Three, “A Book”")
    assert "Press" in entries[0] and "2019" in entries[0]
    assert entries[1].startswith("[2] A. One and B. Two, “First Paper”")
    assert "Journal of Tests, vol. 3, no. 2, pp. 10–20, 2020" in entries[1]
    assert spec.cited_keys == ["two", "one"]


def test_apa_csl_author_date_and_sorted_bibliography(tmp_path, examples_dir):
    spec = _spec(tmp_path, examples_dir, "apa.csl",
                 "See [@two] and [@one, p. 5].\n")
    body_runs = _runs(spec, 1)
    assert "(Three, 2019)" in body_runs
    assert "(One & Two, 2020, p. 5)" in body_runs
    entries = [b.text for b in spec.blocks[3:]]
    # Sorted by first author surname: One before Three (cited order reversed).
    assert entries[0].startswith("A. One & B. Two (2020). First Paper.")
    assert "Journal of Tests 3, 10–20" in entries[0]
    assert entries[1].startswith("C. Three (2019). A Book.")


def test_inline_csl_and_et_al(monkeypatch):
    xml = """<style version="1.0">
      <info><title>Inline</title></info>
      <citation et-al-min="3" et-al-use-first="1">
        <layout prefix="(" suffix=")" delimiter="; ">
          <names variable="author"><name form="short" and="symbol"/></names>
        </layout>
      </citation>
      <bibliography et-al-min="3" et-al-use-first="1">
        <sort><key variable="author" sort="descending"/></sort>
        <layout><names variable="author">
          <name initialize-with=". " delimiter=", "/>
        </names></layout>
      </bibliography>
    </style>"""
    style = csl.parse_csl(xml)
    entry = {"author": "Alice One and Bob Two and Carol Three", "year": "2020"}
    assert csl.format_citation(style, [{"entry": entry, "number": 1}]) == "(One et al.)"
    assert csl.format_bibliography_entry(style, "k", entry, 1) == "A. One et al."
    refs = {"a": {"author": "Alpha", "year": "2020"},
            "z": {"author": "Zeta", "year": "2021"}}
    assert csl.bibliography_order(style, refs, []) == ["z", "a"]

    # Inline XML also works through a JSON spec.
    spec = parse_spec({
        "citation_style": "numeric", "csl": xml,
        "references": {"k": {"author": "Alice One and Bob Two and Carol Three",
                             "title": "T", "year": "2020"}},
        "blocks": [{"type": "paragraph",
                    "runs": [{"text": "See "}, {"text": "", "cite": "k"}]}],
    })
    assert "(One et al.)" in [r.text for r in spec.blocks[0].runs]


def test_csl_is_relative_to_source_dir_and_errors_are_clear(tmp_path):
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    local = tmp_path / "mine.csl"
    examples = Path(__file__).resolve().parent.parent / "examples"
    shutil.copy(examples / "ieee.csl", local)
    spec_dict, _ = markdown_to_spec(
        "---\nrefs: refs.bib\ncsl: mine.csl\n---\n# T\n\n[@two]\n",
        source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    assert spec.csl_style["title"].startswith("IEEE")

    with pytest.raises(SpecError, match="csl file not found"):
        parse_spec({"csl": "missing.csl", "blocks": [
            {"type": "paragraph", "text": "x"}]}, source_dir=tmp_path)

    with pytest.raises(SpecError, match="invalid CSL XML"):
        parse_spec({"csl": "<style><citation>", "blocks": [
            {"type": "paragraph", "text": "x"}]})

    with pytest.raises(SpecError, match=r"unsupported CSL element <choose>"):
        parse_spec({"csl": """<style><citation><layout>
          <choose><if variable="title"><text variable="title"/></if></choose>
        </layout></citation><bibliography><layout>
          <text variable="title"/></layout></bibliography></style>""",
            "blocks": [{"type": "paragraph", "text": "x"}]})

    with pytest.raises(SpecError, match="CSL macro references are not supported"):
        parse_spec({"csl": """<style><citation><layout>
          <text macro="author"/>
        </layout></citation><bibliography><layout>
          <text variable="title"/></layout></bibliography></style>""",
            "blocks": [{"type": "paragraph", "text": "x"}]})

    with pytest.raises(SpecError, match=r"CSL <citation> has no <layout>"):
        parse_spec({"csl": "<style><citation/><bibliography><layout/>"
                           "</bibliography></style>",
                    "blocks": [{"type": "paragraph", "text": "x"}]})
