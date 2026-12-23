"""Academic style presets and APA/Vancouver citation styles."""

from __future__ import annotations

import pytest

from virasta.md import markdown_to_spec
from virasta.model import SpecError, parse_spec
from virasta.pdf_lite import build_pdf_lite
from virasta.refs import labels_for


def _parse(body: str, source_dir=None, **options):
    spec_dict, _ = markdown_to_spec(body, source_dir=source_dir)
    spec_dict.update(options)
    return parse_spec(spec_dict, source_dir=source_dir)


def test_style_ieee_sets_academic_defaults():
    spec = _parse("# Intro\n\nText [@k].\n", style="ieee",
                  references={"k": {"type": "article",
                                    "author": "Shannon, Claude E.",
                                    "title": "A Mathematical Theory",
                                    "journal": "Bell System Technical Journal",
                                    "volume": "27", "number": "3",
                                    "pages": "379--423", "year": "1948"}})
    assert spec.page.rtl is False
    assert spec.page.width_mm == pytest.approx(215.9)
    assert spec.defaults.font == "Times New Roman"
    assert spec.defaults.size_pt == 10
    assert spec.heading_numbers is True
    assert labels_for(spec)["figure"] == "Fig. {n}"
    assert spec.citation_style == "numeric"
    assert spec.blocks[0].text.startswith("1 ")


def test_explicit_front_matter_wins_over_style(tmp_path):
    from PIL import Image

    Image.new("RGB", (20, 20), "white").save(tmp_path / "x.png")
    body = ("---\nfont: Sahel\nfigure_label: \"نمودار {n}\"\n---\n"
            "# مقدمه\n\n![کپشن](x.png){width=30mm}\n")
    spec = _parse(body, source_dir=tmp_path, style="persian-journal")
    assert spec.defaults.font == "Sahel"
    assert spec.page.rtl is True
    assert labels_for(spec)["figure"] == "نمودار {n}"


def test_style_thesis_inserts_toc_and_lists(tmp_path):
    from PIL import Image
    (tmp_path / "p.png").write_bytes(b"")
    Image.new("RGB", (20, 20), "white").save(tmp_path / "p.png")
    spec_dict, _ = markdown_to_spec(
        "# فصل اول\n\n![شکل](p.png){width=30mm}\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n: جدول\n",
        source_dir=tmp_path)
    spec_dict["style"] = "thesis"
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    assert spec.toc and spec.list_of_figures and spec.list_of_tables
    assert spec.page_numbers.enabled
    kinds = [getattr(b, "kind", "") for b in spec.blocks]
    assert kinds[:3] == ["toc", "figures", "tables"]


def test_unknown_style_reports_valid_choices():
    with pytest.raises(SpecError, match="unknown style 'vogue'"):
        _parse("# x\n", style="vogue")
    with pytest.raises(SpecError, match="persian-journal"):
        _parse("# x\n", style="vogue")


def test_apa_and_vancouver_citation_styles():
    refs = {
        "a": {"type": "article", "author": "Shannon, Claude E. and Weaver, Warren",
              "title": "The Mathematical Theory of Communication",
              "journal": "Bell System Technical Journal", "volume": "27",
              "number": "3", "pages": "379--423", "year": "1948"},
        "b": {"type": "book", "author": "Knuth, Donald E.",
              "title": "The Art of Computer Programming",
              "publisher": "Addison-Wesley", "year": "1997"},
    }
    apa = _parse("See [@a] and [@b].\n", citation_style="apa", references=refs)
    runs = [r.text for r in apa.blocks[0].runs]
    assert "(Shannon & Weaver, 1948)" in runs
    assert "(Knuth, 1997)" in runs
    entries = [b.text for b in apa.blocks if getattr(b, "kind", "") == "paragraph"]
    assert any(e.startswith("D. E. Knuth (1997). The Art of Computer Programming.")
               for e in entries)
    apa_shannon = next(e for e in entries if "C. E. Shannon & W. Weaver (1948)." in e)
    assert "Bell System Technical Journal, 27(3), 379–423." in apa_shannon

    van = _parse("See [@a] and [@b].\n", citation_style="vancouver", references=refs)
    runs = [r.text for r in van.blocks[0].runs]
    assert "[1]" in runs and "[2]" in runs
    entries = [b.text for b in van.blocks if getattr(b, "kind", "") == "paragraph"]
    van_shannon = next(e for e in entries if "[1] C. E. Shannon, W. Weaver." in e)
    assert "1948;27(3):379–423." in van_shannon
    assert any("[2] D. E. Knuth. The Art of Computer Programming." in e
               for e in entries)


def test_style_ieee_builds_lite_pdf(tmp_path):
    from PIL import Image

    Image.new("RGB", (40, 20), "white").save(tmp_path / "x.png")
    spec = _parse("# Intro\n\n![Caption](x.png){width=40mm}\nText [@k].\n",
                  source_dir=tmp_path, style="ieee",
                  references={"k": {"type": "article", "author": "A. Smith",
                                    "title": "Paper", "journal": "Journal",
                                    "year": "2020"}})
    report = build_pdf_lite(spec, tmp_path / "ieee.pdf")
    assert report["pages"] >= 1
    # Times New Roman is not bundled; on Linux it is legitimately substituted.
    assert [w for w in report["warnings"] if "Times New Roman" not in w] == []
