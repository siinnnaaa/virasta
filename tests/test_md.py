"""Markdown -> spec conversion."""

from __future__ import annotations

import pytest

from virasta import md
from virasta.model import SpecError, parse_spec


def convert(text, **kw):
    spec, warnings = md.markdown_to_spec(text, **kw)
    return spec, warnings


# --- inline -----------------------------------------------------------------


def test_inline_formats():
    runs = md.inline_runs("متن **پررنگ** و *مورب* و _مورب2_ و ~~خط~~ و `کد` و [لینک](https://x.ir)")
    styles = {(r["text"], tuple(sorted(k for k in r if k != "text"))) for r in runs}
    assert ("پررنگ", ("bold",)) in styles
    assert ("مورب", ("italic",)) in styles
    assert ("مورب2", ("italic",)) in styles
    assert ("خط", ("strike",)) in styles
    assert ("کد", ("code",)) in styles
    link = next(r for r in runs if r["text"] == "لینک")
    assert link["link"] == "https://x.ir"
    # the spaces around the bold piece belong to the plain runs
    assert md.inline_runs("a &amp; b **x** c d") == [
        {"text": "a & b "}, {"text": "x", "bold": True}, {"text": " c d"}]


def test_inline_html_tags_breaks_and_escapes():
    runs = md.inline_runs("<u>زیرخط</u> x<sup>2</sup> H<sub>2</sub>O<br>خط دوم &amp;更多 "
                          r"\*literal\* a_b_c")
    assert any(r["text"] == "زیرخط" and r.get("underline") for r in runs)
    assert any(r["text"] == "2" and r.get("superscript") for r in runs)
    assert any(r["text"] == "2" and r.get("subscript") for r in runs)
    assert any("\n" in r["text"] for r in runs)
    plain = "".join(r["text"] for r in runs)
    assert "&更多" in plain and "*literal*" in plain and "a_b_c" in plain


def test_unclosed_markers_stay_literal():
    text, runs = md.inline("قیمت * بالا و ** ناقص")
    assert text == "قیمت * بالا و ** ناقص" and runs is None
    assert md.inline("2 * 3 = 6")[0] == "2 * 3 = 6"


def test_nested_formatting_inside_link():
    runs = md.inline_runs("ببین [**مهم** است](https://x)")
    bold = next(r for r in runs if r["text"] == "مهم")
    assert bold["bold"] and bold["link"] == "https://x"


# --- blocks -----------------------------------------------------------------


def test_headings_paragraphs_and_breaks():
    spec, _ = convert("# یک\n\nمتن اول\nادامهٔ خط  \nخط جدید\n\n###### شش\n### سه #\n")
    kinds = [(b["type"], b.get("level"), b.get("text")) for b in spec["blocks"]]
    assert kinds[0] == ("heading", 1, "یک")
    assert kinds[1][2] == "متن اول ادامهٔ خط\nخط جدید"
    assert kinds[2] == ("heading", 6, "شش")
    assert kinds[3] == ("heading", 3, "سه")


def test_lists_nested_numbered_and_restarted():
    spec, _ = convert("- الف\n- ب\n  - ب۱\n  - ب۲\n- ج\n\n1. یک\n2. دو\n   1. دو۱\n3. سه\n\n"
                      "۱. دوباره\n۲. دومی\n")
    blocks = spec["blocks"]
    lists = [(b["type"], b["level"], len(b["items"]), b.get("start")) for b in blocks]
    assert lists == [
        ("bullets", 0, 2, None), ("bullets", 1, 2, None), ("bullets", 0, 1, None),
        ("numbers", 0, 2, None), ("numbers", 1, 1, None), ("numbers", 0, 1, 3),
        ("numbers", 0, 2, None),   # restart at ۱ == default start, key omitted
    ]
    assert blocks[0]["items"][0] == "الف"


def test_list_items_keep_inline_formatting_and_continuation():
    spec, _ = convert("* مورد **مهم**\n  که ادامه دارد\n+ دیگر\n")
    first = spec["blocks"][0]["items"][0]
    assert first["runs"][1] == {"text": "مهم", "bold": True}
    assert "".join(r["text"] for r in first["runs"]) == "مورد مهم که ادامه دارد"
    assert spec["blocks"][1]["items"] == ["دیگر"]


def test_changed_bullet_marker_starts_a_new_list():
    spec, _ = convert("- الف\n- ب\n+ ج\n+ د\n")
    assert [b["items"] for b in spec["blocks"]] == [["الف", "ب"], ["ج", "د"]]


def test_quote_code_rule_pagebreak_and_comment():
    spec, _ = convert("> نقل\n> دوم\n<!-- note -->\n```python\nx = 1\n\ny = '<b>'\n```\n"
                      "***\n\\newpage\n<div style=\"page-break-after: always\"></div>\nپس از")
    blocks = spec["blocks"]
    assert blocks[0] == {"type": "quote", "text": "نقل دوم"}
    assert blocks[1] == {"type": "code", "text": "x = 1\n\ny = '<b>'"}
    assert [b["type"] for b in blocks[2:6]] == ["divider", "page_break", "page_break", "paragraph"]
    assert len(blocks) == 6


def test_tables_widths_from_dashes_and_alignment():
    spec, _ = convert("| الف | ب |\n|:----|---:|\n| 1 \\| x | **دو** |\n| 3 |\n\n"
                      "| a | b |\n|---|---|\n| 1 | 2 |")
    table, plain = spec["blocks"]
    assert table["rows"] == [["الف", "ب"], ["1 | x", "دو"], ["3", ""]]
    assert table["widths_pct"] == [4, 3]          # dash counts, alignment colons stripped
    assert "align" not in table                # mixed alignments are ignored
    assert "widths_pct" not in plain and "align" not in plain
    assert plain["rows"][0] == ["a", "b"]


def test_table_all_columns_aligned_the_same_way():
    spec, _ = convert("| a | b |\n|:--|:--|\n| 1 | 2 |")
    assert spec["blocks"][0]["align"] == "left"


def test_paragraph_ends_at_table_list_and_heading():
    spec, _ = convert("متن\n| a |\n|---|\n| 1 |\nعنوان\n# سر\n- مورد\n")
    assert [b["type"] for b in spec["blocks"]] == ["paragraph", "table", "paragraph",
                                                  "heading", "bullets"]
    assert spec["blocks"][0]["text"] == "متن" and spec["blocks"][2]["text"] == "عنوان"


def test_image_line(examples_dir):
    spec, _ = convert("![عنوان](assets/sample.png){width=80mm height=50mm}", source_dir=examples_dir)
    image = spec["blocks"][0]
    assert image["type"] == "image" and image["caption"] == "عنوان"
    assert image["width_mm"] == 80 and image["height_mm"] == 50
    with pytest.raises(SpecError, match="local file path"):
        convert("![x](https://example.com/a.png)")


def test_inline_image_inside_paragraph_is_literal():
    spec, _ = convert("متن ![x](a.png) بیشتر")
    assert spec["blocks"][0]["text"] == "متن ![x](a.png) بیشتر"


# --- front matter -----------------------------------------------------------


def test_front_matter_options():
    spec, _ = convert(
        "---\n"
        "title: گزارش\n"
        "rtl: true\n"
        "size: A5\n"
        "landscape: true\n"
        "margin: 20,25,20,25\n"
        "font: Vazirmatn\n"
        "font_size: 11\n"
        "color: '#112233'\n"
        "line_spacing: 1.2\n"
        "header: سربرگ\n"
        "footer: صفحه {page} از {total}\n"
        "author: سینا\n"
        "digits: en\n"
        "---\n"
        "متن")
    assert spec["meta"] == {"title": "گزارش", "author": "سینا"}
    assert spec["page"] == {"rtl": True, "size": "a5", "orientation": "landscape",
                            "margins_mm": {"top": 20.0, "right": 25.0, "bottom": 20.0, "left": 25.0}}
    assert spec["defaults"] == {"font": "Vazirmatn", "size_pt": 11.0, "color": "112233",
                                "line_spacing": 1.2}
    assert spec["header"] == {"text": "سربرگ"}
    assert spec["page_numbers"] == {"format": "صفحه {page} از {total}", "position": "footer",
                                    "digits": "en"}
    assert spec["normalize"] == {"digits": "en"}
    assert spec["blocks"][0] == {"type": "title", "text": "گزارش", "align": "center"}


def test_page_numbers_digits_follow_document_direction():
    fa, _ = convert("---\nfooter: صفحه {page}\n---\nمتن فارسی")
    en, _ = convert("---\nfooter: Page {page}\n---\nSome English text here.")
    assert fa["page_numbers"]["digits"] == "fa" and fa["page"]["rtl"] is True
    assert en["page_numbers"]["digits"] == "en" and en["page"]["rtl"] is False


def test_rtl_is_detected_and_can_be_forced():
    spec, _ = convert("متن فارسی کوتاه")
    assert spec["page"]["rtl"] is True
    spec, _ = convert("Just English here")
    assert spec["page"]["rtl"] is False
    spec, _ = convert("---\nrtl: false\n---\nمتن فارسی کوتاه")
    assert spec["page"]["rtl"] is False


def test_title_is_not_duplicated():
    spec, _ = convert("---\ntitle: همان\n---\n# همان\nمتن")
    assert [b["type"] for b in spec["blocks"]] == ["heading", "paragraph"]
    spec, _ = convert("---\ntitle: عنوان\n---\n## بخش\nمتن")
    assert [b["type"] for b in spec["blocks"]] == ["title", "heading", "paragraph"]
    assert spec["meta"]["title"] == "عنوان"


def test_front_matter_errors():
    with pytest.raises(SpecError, match="unknown front-matter key 'foo'"):
        convert("---\nfoo: 1\n---\nمتن")
    with pytest.raises(SpecError, match="did you mean 'font'"):
        convert("---\nfint: Vazirmatn\n---\nمتن")
    with pytest.raises(SpecError, match="key: value"):
        convert("---\njust text\n---\nمتن")
    with pytest.raises(SpecError, match="close the front matter"):
        convert("---\ntitle: x\nمتن بدنه\n")
    with pytest.raises(SpecError, match="unknown page size"):
        convert("---\nsize: Quarto\n---\nمتن")
    with pytest.raises(SpecError, match="margin needs"):
        convert("---\nmargin: 1,2,3\n---\nمتن")


def test_spec_escape_hatch():
    spec, _ = convert('---\nspec: {"defaults": {"latin_font": "Arial"}, "normalize": {"quotes": true}}\n---\nمتن')
    assert spec["defaults"]["latin_font"] == "Arial"
    assert spec["normalize"] == {"quotes": True}


# --- placeholders, errors, api ----------------------------------------------


def test_placeholders_are_filled_and_reported():
    spec, warnings = convert("سلام {{name}} و {{ age }} و {{name}}", data={"name": "علی"})
    assert spec["blocks"][0]["text"] == "سلام علی و {{ age }} و علی"
    assert warnings == ["placeholders without a value were left as is: age"]
    spec, warnings = convert("نمره {{score}}", data={"score": 32.0})
    assert spec["blocks"][0]["text"] == "نمره 32" and warnings == []
    assert md.fill_placeholders("{{b}} {{a}} {{a}}", {})[1] == ["b", "a"]


def test_errors_carry_the_markdown_line():
    with pytest.raises(SpecError) as info:
        convert("# عنوان\n\n![گم](nope.png)")
    assert "Markdown line 3" in str(info.value)
    with pytest.raises(SpecError, match="no content"):
        convert("\n\n<!-- only a comment -->\n")


def test_load_markdown_and_fragment(examples_dir, tmp_path):
    path = tmp_path / "doc.md"
    path.write_text("# عنوان\n\nمتن", encoding="utf-8")
    document, warnings = md.load_markdown(path)
    assert document.blocks[0].kind == "heading" and warnings == []
    with pytest.raises(SpecError, match="no such file"):
        md.load_markdown(tmp_path / "nope.md")
    blocks = md.markdown_to_blocks("## بخش\n\n- یک\n\n![i](assets/sample.png)", source_dir=examples_dir)
    assert [b.kind for b in blocks] == ["heading", "paragraph", "image"]
    with pytest.raises(SpecError, match="no content"):
        md.markdown_to_blocks("   ")


def test_result_is_a_valid_spec_and_survives_normalisation():
    spec, _ = convert("---\nrtl: true\ndigits: fa\n---\nعدد 12 و ۱۳\n")
    document = parse_spec(spec)
    assert document.blocks[0].text == "عدد ۱۲ و ۱۳"
