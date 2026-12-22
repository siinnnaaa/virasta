"""In-place DOCX editing: ``docx outline`` and ``docx edit`` (virasta.docx_edit)."""

from __future__ import annotations

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn

from virasta.docx_edit import EditError, apply_ops, outline, paragraph_text
from virasta.docx_writer import build_docx
from virasta.model import parse_spec


def build(path, *blocks, **top):
    """A .docx made by virasta from spec blocks (lists carry literal markers)."""
    spec = {"page": {"rtl": True}, **top, "blocks": list(blocks)}
    build_docx(parse_spec(spec), path, embed=False)
    return path


def bare(path, *texts):
    """A 'foreign' file: plain python-docx, without heading/title/quote styles."""
    doc = Document()
    for style in list(doc.styles.element.findall(qn("w:style"))):
        name = style.find(qn("w:name"))
        name = (name.get(qn("w:val")) if name is not None else "").lower()
        if name.startswith("heading") or name in ("title", "quote"):
            doc.styles.element.remove(style)
    for text in texts:
        doc.add_paragraph(text)
    doc.save(str(path))
    return path


def texts(path):
    return [paragraph_text(p._p) for p in Document(str(path)).paragraphs]


def runs_of(path, index):
    return [(r.text, r.bold) for r in Document(str(path)).paragraphs[index].runs]


# --- outline -----------------------------------------------------------------


def test_outline_describes_every_block_type(tmp_path, examples_dir):
    image = examples_dir / "assets" / "sample.png"
    src = build(
        tmp_path / "a.docx",
        {"type": "title", "text": "گزارش {{name}}"},
        {"type": "heading", "level": 2, "text": "بخش اول"},
        {"type": "paragraph", "text": "متن ساده"},
        {"type": "bullets", "items": ["نکتهٔ اول", "Second point"]},
        {"type": "numbers", "items": ["مرحلهٔ اول"]},
        {"type": "quote", "text": "«نقل قول»"},
        {"type": "code", "text": "print(1)"},
        {"type": "divider"},
        {"type": "table", "rows": [["نام", "سن"], ["علی", "۳۲"]]},
        {"type": "image", "path": str(image), "width_mm": 40},
        header={"text": "سربرگ"}, footer={"text": "پاورقی"},
    )
    result = outline(src)
    assert result["blocks"] == 12 and result["vars"] == ["name"]
    assert result["header"] == "سربرگ" and result["footer"] == "پاورقی"
    assert result["page"] == {"size": "a4", "margins_mm": [25.0] * 4, "rtl": True}
    items = result["items"]
    assert items[0] == {"i": 0, "type": "title", "text": "گزارش {{name}}"}
    assert items[1] == {"i": 1, "type": "heading", "text": "بخش اول", "level": 2}
    assert items[3] == {"i": 3, "type": "list", "text": "• نکتهٔ اول", "list": "bullet",
                        "level": 0}
    assert items[5]["list"] == "number" and items[5]["text"] == "۱. مرحلهٔ اول"
    assert items[9] == {"i": 9, "type": "table", "text": "", "rows": 2, "cols": 2,
                        "head": ["نام", "سن"]}
    assert items[11]["type"] == "image" and items[11]["width_mm"] == 40.0
    assert items[11]["height_mm"] > 0
    assert [item["type"] for item in items] == [
        "title", "heading", "paragraph", "list", "list", "list", "quote", "code",
        "divider", "table", "paragraph", "image"]


def test_outline_truncates_text_and_can_show_table_data(tmp_path, examples_dir):
    src = build(
        tmp_path / "a.docx",
        {"type": "paragraph", "text": "گزارش سالانه"},
        {"type": "table", "rows": [["نام", "سن"], ["علی", "۳۲"]]},
    )
    # The writer leaves an empty paragraph behind a table that ends the file.
    assert [item["text"] for item in outline(src, chars=4)["items"]] == ["گزا…", "", ""]
    assert len(outline(src)["items"][0]["text"]) <= 100
    full = outline(src, chars=0)
    assert full["items"][0]["text"] == "گزارش سالانه"
    assert full["items"][1]["data"] == [["نام", "سن"], ["علی", "۳۲"]]
    assert "data" not in outline(src)["items"][1]


def test_outline_reports_line_breaks_as_newlines(tmp_path):
    src = build(tmp_path / "a.docx",
                {"type": "paragraph", "text": "خط اول\nو خط دوم"})
    assert outline(src)["items"][0]["text"] == "خط اول\nو خط دوم"


# --- fill / replace ----------------------------------------------------------


def test_fill_placeholders_in_body_and_header(tmp_path):
    src = build(
        tmp_path / "a.docx",
        {"type": "title", "text": "گزارش {{name}}"},
        {"type": "paragraph", "runs": [{"text": "تاریخ: "}, {"text": "{{date}}", "bold": True}]},
        {"type": "paragraph", "runs": [{"text": "{{"}, {"text": "sign", "bold": True},
                                       {"text": "}}"}]},
        header={"text": "سربرگ {{name}}"},
    )
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"fill": {"name": "علی", "date": "۱۴۰۴", "sign": "امضا"}}])
    assert result["results"] == [{"fill": 4}]
    assert texts(out) == ["گزارش علی", "تاریخ: ۱۴۰۴", "امضا"]
    assert runs_of(out, 1) == [("تاریخ: ", None), ("۱۴۰۴", True)]
    assert outline(out)["header"] == "سربرگ علی"
    assert "vars" not in outline(out)

    with pytest.raises(EditError, match="placeholders left without a value: name, sign"):
        apply_ops(src, tmp_path / "x.docx", [{"fill": {"date": "۱"}}])
    assert not (tmp_path / "x.docx").exists()
    result = apply_ops(src, out, [{"fill": {"date": "۱"}, "if_missing": "ignore"}])
    assert result["results"] == [{"fill": 1, "unfilled": ["name", "sign"]}]


def test_replace_across_runs_keeps_formatting_and_surrounding_text(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "runs": [
        {"text": "سلام "}, {"text": "Sara Smith", "bold": True}, {"text": " پایان"}]})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"replace": {"find": "Sara Smith", "with": "Sara Ahmadi"}}])
    assert result["ops"] == 1 and result["results"] == [{"replace": 1}]
    assert runs_of(out, 0) == [("سلام ", None), ("Sara Ahmadi", True), (" پایان", None)]

    apply_ops(src, out, [{"replace": {"find": "Sara", "with": "X"}}])
    assert runs_of(out, 0) == [("سلام ", None), ("X", True), (" Smith", True),
                               (" پایان", None)]

    src = build(tmp_path / "b.docx", {"type": "paragraph", "text": "الف و الف"})
    result = apply_ops(src, out, [{"replace": {"find": "الف", "with": "ب"}}])
    assert result["results"] == [{"replace": 2}] and texts(out) == ["ب و ب"]


def test_replace_scope_body_leaves_headers_alone(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "علی Ali"},
                header={"text": "سربرگ Ali"})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"replace": {"find": "Ali", "with": "X", "scope": "body"}}])
    assert result["results"] == [{"replace": 1}]
    assert texts(out) == ["علی X"] and outline(out)["header"] == "سربرگ Ali"

    result = apply_ops(src, out, [{"replace": {"find": "Ali", "with": "X"}}])
    assert result["results"] == [{"replace": 2}]
    assert outline(out)["header"] == "سربرگ X"


def test_replace_with_regex(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "سلام Sara   Smith پایان"})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"replace": {"find": r"Sara\s+Smith", "with": "آیدا",
                                               "regex": True}}])
    assert result["results"] == [{"replace": 1}] and texts(out) == ["سلام آیدا پایان"]
    with pytest.raises(EditError, match="invalid regular expression"):
        apply_ops(src, tmp_path / "x.docx", [{"replace": {"find": "(", "with": "x",
                                                          "regex": True}}])


# --- set ---------------------------------------------------------------------


def test_set_text_keeps_formatting_and_the_list_marker(tmp_path):
    src = build(tmp_path / "a.docx",
                {"type": "paragraph", "runs": [{"text": "متن قدیمی", "color": "#b00020"}]},
                {"type": "bullets", "items": ["نکتهٔ قدیمی"]})
    out = tmp_path / "out.docx"
    apply_ops(src, out, [{"set": {"block": 0, "text": "سلام **خداعلی**"}},
                         {"set": {"block": 1, "text": "نکتهٔ **تازه**"}}])
    doc = Document(str(out))
    assert [(r.text, r.bold) for r in doc.paragraphs[0].runs] == [
        ("سلام ", None), ("خداعلی", True)]
    assert str(doc.paragraphs[0].runs[1].font.color.rgb) == "B00020"
    assert [(r.text, r.bold) for r in doc.paragraphs[1].runs] == [
        ("• ", None), ("نکتهٔ ", None), ("تازه", True)]
    assert outline(out)["items"][1]["type"] == "list"


def test_set_style_creates_the_missing_styles(tmp_path):
    src = bare(tmp_path / "bare.docx", "First", "Second")
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"set": {"block": 0, "style": "heading", "level": 3}},
                                  {"set": {"block": 1, "style": "title"}}])
    assert result["results"] == [{"set": 0}, {"set": 1}]
    assert [(item["type"], item.get("level")) for item in outline(out)["items"]] == [
        ("heading", 3), ("title", None)]
    names = {style.name.lower() for style in Document(str(out)).styles}
    assert {"heading 3", "title"} <= names

    # quote and code are paragraph properties, not styles
    apply_ops(src, out, [{"set": {"block": 0, "style": "quote"}},
                         {"set": {"block": 1, "style": "code"}}])
    assert [item["type"] for item in outline(out)["items"]] == ["quote", "code"]
    with pytest.raises(EditError, match="unknown style"):
        apply_ops(src, tmp_path / "x.docx", [{"set": {"block": 0, "style": "sideways"}}])


def test_set_run_and_paragraph_properties(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "متن"},
                {"type": "heading", "level": 2, "text": "بخش"})
    out = tmp_path / "out.docx"
    apply_ops(src, out, [
        {"set": {"block": 0, "bold": True, "italic": True, "underline": True,
                 "color": "#b00020", "size_pt": 14, "font": "Vazirmatn"}},
        {"set": {"block": 1, "align": "center", "direction": "ltr", "space_after_pt": 12,
                 "keep_with_next": True}},
    ])
    doc = Document(str(out))
    run = doc.paragraphs[0].runs[0]
    assert (run.bold, run.italic, run.underline) == (True, True, True)
    assert str(run.font.color.rgb) == "B00020"
    assert run.font.size.pt == 14 and run.font.name == "Vazirmatn"
    heading = doc.paragraphs[1]
    assert heading.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert heading.paragraph_format.keep_with_next is True
    assert heading.paragraph_format.space_after.pt == 12
    assert heading._p.pPr.find(qn("w:bidi")) is None   # ltr removed the paragraph direction

    apply_ops(out, tmp_path / "off.docx", [{"set": {"block": 0, "bold": False, "underline": False}}])
    run = Document(str(tmp_path / "off.docx")).paragraphs[0].runs[0]
    assert (run.bold, run.underline) == (False, False)


def test_set_table_cell(tmp_path, examples_dir):
    src = build(tmp_path / "a.docx", {"type": "table", "rows": [["نام", "سن"], ["علی", "۳۲"]]})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"set": {"block": 0, "cell": [1, 0], "text": "**رضایی**"}}])
    assert result["results"] == [{"set": 0}]
    cell = Document(str(out)).tables[0].rows[1].cells[0].paragraphs[0]
    assert [(r.text, r.bold) for r in cell.runs] == [("رضایی", True)]
    assert outline(out, chars=0)["items"][0]["data"] == [["نام", "سن"], ["رضایی", "۳۲"]]

    for props, message in (({"block": 0, "text": "x"}, "needs 'cell'"),
                           ({"block": 0, "cell": [5, 0], "text": "x"}, "out of range"),
                           ({"block": 0, "cell": [1, 9], "text": "x"}, "out of range")):
        with pytest.raises(EditError, match=message):
            apply_ops(src, tmp_path / "x.docx", [{"set": props}])


# --- insert / append ---------------------------------------------------------


def test_insert_and_append_markdown(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "title", "text": "الف"},
                {"type": "paragraph", "text": "ب"})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [
        {"insert": {"after": "start", "md": "ابتدا"}},
        {"insert": {"after": 0, "md": "## عنوان\n\n- مورد اول\n- مورد دوم\n\n1. قدم"}},
        {"append": {"md": "پایان **سند**"}},
    ])
    assert result["results"] == [{"insert": 1}, {"insert": 4}, {"append": 1}]
    items = outline(out)["items"]
    assert [(item["type"], item.get("level"), item["text"]) for item in items] == [
        ("paragraph", None, "ابتدا"), ("title", None, "الف"), ("heading", 2, "عنوان"),
        ("list", 0, "• مورد اول"), ("list", 0, "• مورد دوم"), ("list", 0, "۱. قدم"),
        ("paragraph", None, "ب"), ("paragraph", None, "پایان سند")]
    assert runs_of(out, 7) == [("پایان ", None), ("سند", True)]

    # block numbers keep referring to the original file, whatever was inserted
    apply_ops(src, tmp_path / "b.docx", [{"insert": {"after": 0, "md": "جدید"}},
                                         {"delete": 1}])
    assert texts(tmp_path / "b.docx") == ["الف", "جدید"]


def test_insert_spec_blocks(tmp_path):
    src = bare(tmp_path / "bare.docx", "متن")
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, {"ops": [{"append": {"blocks": [
        {"type": "paragraph", "text": "از spec"},
        {"type": "bullets", "items": ["الف", "ب"]}]}}]})
    assert result["ops"] == 1 and result["results"] == [{"append": 3}]
    assert [item["type"] for item in outline(out)["items"]] == [
        "paragraph", "paragraph", "list", "list"]


def test_insert_native_lists_copies_the_numbering_definitions(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "الف"})
    out = tmp_path / "out.docx"
    apply_ops(src, out, [{"insert": {"after": 0, "md": "- یکی\n- دومی", "lists": "native"}}])
    source = Document(str(src)).part.numbering_part.element
    target = Document(str(out)).part.numbering_part.element

    def ids(part, tag):
        attr = qn("w:numId" if tag == "num" else "w:abstractNumId")
        return {el.get(attr) for el in part.findall(qn("w:" + tag))}

    new_nums = ids(target, "num") - ids(source, "num")
    assert len(new_nums) == 1
    used = {el.get(qn("w:val")) for el in Document(str(out)).element.body.iter(qn("w:numId"))}
    assert used == new_nums
    num = next(el for el in target.findall(qn("w:num")) if el.get(qn("w:numId")) in new_nums)
    abstract = num.find(qn("w:abstractNumId")).get(qn("w:val"))
    assert abstract in ids(target, "abstractNum") - ids(source, "abstractNum")
    items = outline(out)["items"]
    assert [(item["type"], item["list"], item["text"]) for item in items[1:]] == [
        ("list", "bullet", "یکی"), ("list", "bullet", "دومی")]


def test_insert_image_remaps_the_relationship(tmp_path, examples_dir):
    image = examples_dir / "assets" / "sample.png"
    src = bare(tmp_path / "bare.docx", "متن")
    out = tmp_path / "out.docx"
    apply_ops(src, out, [{"append": {"blocks": [
        {"type": "image", "path": str(image), "width_mm": 30}]}}])
    doc = Document(str(out))
    embeds = {blip.get(qn("r:embed")) for blip in doc.element.body.iter(qn("a:blip"))}
    image_rels = {rId for rId, rel in doc.part.rels.items() if rel.reltype == RT.IMAGE}
    assert len(embeds) == 1 and embeds <= image_rels
    last = outline(out)["items"][-1]
    assert last["type"] == "image" and last["width_mm"] == 30.0


# --- delete ------------------------------------------------------------------


def test_delete_blocks(tmp_path):
    src = build(tmp_path / "a.docx", *({"type": "paragraph", "text": t}
                                        for t in ("الف", "ب", "ج", "د", "ه")))
    out = tmp_path / "out.docx"
    for spec, count, left in ((1, 1, ["الف", "ج", "د", "ه"]),
                              ([1, 3], 2, ["الف", "ج", "ه"]),
                              ({"from": 1, "to": 3}, 3, ["الف", "ه"])):
        result = apply_ops(src, out, [{"delete": spec}])
        assert result["results"] == [{"delete": count}] and texts(out) == left

    # everything can go, but an empty paragraph must remain
    apply_ops(src, out, [{"delete": {"from": 0, "to": 4}}])
    assert texts(out) == [""]
    assert outline(out)["items"] == [{"i": 0, "type": "paragraph", "text": ""}]


def test_delete_refuses_a_section_break(tmp_path):
    doc = Document()
    doc.add_paragraph("one")
    doc.add_section()
    doc.add_paragraph("two")
    src, out = tmp_path / "multi.docx", tmp_path / "out.docx"
    doc.save(str(src))
    with pytest.raises(EditError, match="section break"):
        apply_ops(src, out, [{"delete": 1}])
    assert not out.exists()


# --- header / footer / meta / page -------------------------------------------


def test_header_footer_with_page_fields(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "متن"})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [{"header": {"text": "سربرگ **جدید**", "align": "center"}},
                                  {"footer": "صفحه {page} از {total}"}])
    assert result["results"] == [{"header": 1}, {"footer": 1}]
    section = Document(str(out)).sections[0]
    assert [(r.text, r.bold) for r in section.header.paragraphs[0].runs] == [
        ("سربرگ ", None), ("جدید", True)]
    assert section.header.paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
    fields = [field.get(qn("w:instr")).strip()
              for field in section.footer._element.iter(qn("w:fldSimple"))]
    assert fields == ["PAGE", "NUMPAGES"]
    shown = outline(out)
    assert shown["header"] == "سربرگ جدید"
    assert shown["footer"] == "صفحه {page} از {total}"

    apply_ops(out, tmp_path / "cleared.docx", [{"footer": ""}])
    assert "footer" not in outline(tmp_path / "cleared.docx")


def test_meta_and_page(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "متن"})
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [
        {"meta": {"title": "عنوان", "author": "نویسنده", "keywords": "الف، ب"}},
        {"page": {"size": "A5", "landscape": True, "margin": 15, "rtl": False}},
    ])
    assert result["results"] == [{"meta": 3}, {"page": 1}]
    core = Document(str(out)).core_properties
    assert (core.title, core.author, core.keywords) == ("عنوان", "نویسنده", "الف، ب")
    assert outline(out)["page"] == {"size": [210.0, 148.0], "margins_mm": [15.0] * 4}


# --- errors and atomicity ----------------------------------------------------


BAD_PATCHES = [
    ([{"frobnicate": 1}], "exactly one action key"),
    ([{"set": {"block": 0}, "fill": {"a": "b"}}], "exactly one action key"),
    ([{"fill": {"a": "x"}, "nope": 1}], "unknown key"),
    ([{"fill": {"a": "x"}, "if_missing": "maybe"}], "if_missing"),
    ([{"set": {"block": 99, "bold": True}}], "out of range"),
    ([{"set": {"block": 0, "typo": 1}}], "unknown set option"),
    ([{"replace": {"find": "nothing here", "with": "x"}}], "nothing matched"),
    ([{"replace": {"find": "الف", "typo": 1}}], "unknown replace option"),
    ([{"insert": {"md": "x", "after": 99}}], "out of range"),
    ([{"insert": {"md": "x", "typo": 1}}], "unknown insert option"),
    ([{"insert": {"md": "x", "blocks": []}}], "either 'md'"),
    ([{"delete": True}], "delete needs"),
    ([{"delete": {"from": 3, "to": 1}}], "from <= to"),
    ([{"fill": "name=1"}], "fill needs an object"),
    ([{"fill": {"a": ["x"]}}], "strings or numbers"),
    ([{"meta": {"colour": "red"}}], "unknown meta field"),
    ([{"header": {"text": "x", "size_pt": 9}}], "unknown header option"),
]


@pytest.mark.parametrize("ops, message", BAD_PATCHES, ids=[str(i) for i in range(len(BAD_PATCHES))])
def test_bad_patch_writes_no_file(tmp_path, ops, message):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "الف ب"})
    out = tmp_path / "out.docx"
    with pytest.raises(EditError, match=message):
        apply_ops(src, out, ops)
    assert not out.exists()


def test_failed_patch_leaves_an_existing_file_untouched(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "الف"})
    out = tmp_path / "out.docx"
    apply_ops(src, out, [{"set": {"block": 0, "text": "نسخهٔ اول"}}])
    before = out.read_bytes()
    with pytest.raises(EditError, match="operation 2"):
        apply_ops(out, out, [{"set": {"block": 0, "text": "تغییر یافته"}}, {"delete": 50}])
    assert out.read_bytes() == before
    assert texts(out) == ["نسخهٔ اول"]


def test_patch_must_be_a_list_of_operations(tmp_path):
    src = build(tmp_path / "a.docx", {"type": "paragraph", "text": "گزارش {{name}}"})
    for patch in ([], "fill", [{"fill": {"name": "x"}}, "delete"]):
        with pytest.raises(EditError, match="JSON array"):
            apply_ops(src, tmp_path / "x.docx", patch)
    assert apply_ops(src, tmp_path / "single.docx", {"fill": {"name": "x"}})["ops"] == 1


def test_input_that_is_not_a_docx(tmp_path):
    fake = tmp_path / "fake.docx"
    fake.write_bytes(b"not a word file")
    with pytest.raises(EditError, match="legacy .doc"):
        apply_ops(fake, tmp_path / "x.docx", [{"fill": {"a": "b"}}])
    with pytest.raises(EditError, match="no such file"):
        apply_ops(tmp_path / "missing.docx", tmp_path / "x.docx", [{"fill": {"a": "b"}}])


def test_set_text_keeps_an_inline_picture(tmp_path, examples_dir):
    doc = Document()
    paragraph = doc.add_paragraph()
    paragraph.add_run("before ")
    paragraph.add_run().add_picture(str(examples_dir / "assets" / "sample.png"),
                                    width=600000)
    paragraph.add_run(" after")
    src, out = tmp_path / "pic.docx", tmp_path / "out.docx"
    doc.save(str(src))
    apply_ops(src, out, [{"set": {"block": 0, "text": "متن **جدید**"}}])
    result = Document(str(out))
    assert result.paragraphs[0].text == "متن جدید"
    assert len(list(result.element.body.iter(qn("w:drawing")))) == 1
    assert outline(out)["items"][0] == {"i": 0, "type": "paragraph", "text": "متن جدید"}
