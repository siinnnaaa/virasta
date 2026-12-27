"""Phase 7 polish: multi-section edits, merged table cells, unsupported structures."""

from __future__ import annotations

import zipfile

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from virasta.docx_edit import EditError, apply_ops, outline
from virasta.docx_reader import read_docx
from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.model import SpecError, parse_spec
from virasta.pdf_lite import build_pdf_lite


def _multi_section_doc(path):
    doc = Document()
    doc.add_paragraph("one")
    doc.add_section()
    doc.add_paragraph("two")
    doc.save(str(path))
    return path


def test_header_footer_and_page_ops_cover_every_section(tmp_path):
    src = _multi_section_doc(tmp_path / "multi.docx")
    out = tmp_path / "out.docx"
    result = apply_ops(src, out, [
        {"header": "Header text"},
        {"footer": "Page {page} of {total}"},
        {"page": {"size": "A5", "margin": 18}},
    ])
    assert result["results"] == [{"header": 2}, {"footer": 2}, {"page": 2}]
    doc = Document(str(out))
    assert len(doc.sections) == 2
    for section in doc.sections:
        assert [p.text for p in section.header.paragraphs] == ["Header text"]
        fields = [f.get(qn("w:instr")).strip()
                  for f in section.footer._element.iter(qn("w:fldSimple"))]
        assert fields == ["PAGE", "NUMPAGES"]
        assert round(section.page_width.mm) == 148
        assert round(section.top_margin.mm) == 18
    shown = outline(out)
    assert shown["header"] == "Header text"


def _merged_table_doc(path):
    doc = Document()
    table = doc.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(1, 0).merge(table.cell(2, 0))
    table.cell(0, 0).text = "H"
    table.cell(0, 2).text = "H3"
    table.cell(1, 1).text = "B"
    table.cell(1, 2).text = "C"
    table.cell(2, 1).text = "D"
    table.cell(2, 2).text = "E"
    doc.save(str(path))
    return path


def test_read_docx_reads_merged_cells_into_logical_grid(tmp_path):
    src = _merged_table_doc(tmp_path / "merged.docx")
    spec = read_docx(src)
    table = spec["blocks"][0]
    assert table["rows"] == [
        ["H", "", "H3"],
        ["", "B", "C"],
        ["", "D", "E"],
    ]
    assert table["merges"] == [
        {"row": 0, "col": 0, "rowspan": 1, "colspan": 2},
        {"row": 1, "col": 0, "rowspan": 2, "colspan": 1},
    ]
    # Round-trip through build_docx keeps gridSpan / vMerge and text.
    out = tmp_path / "rebuilt.docx"
    build_docx(parse_spec(spec), out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert 'w:gridSpan w:val="2"' in xml
    assert 'w:vMerge w:val="restart"' in xml
    assert "w:vMerge" in xml
    table_out = Document(str(out)).tables[0]
    assert table_out.cell(0, 0).text == "H" and table_out.cell(0, 1).text == "H"
    assert table_out.cell(1, 0).text == "" and table_out.cell(2, 0).text == ""
    assert table_out.cell(1, 1).text == "B"
    assert table_out.cell(2, 2).text == "E"


def test_merged_table_spec_renders_in_html_and_lite(tmp_path):
    spec = parse_spec({
        "blocks": [{
            "type": "table", "header": True,
            "rows": [["H", "", "H3"], ["", "B", "C"], ["", "D", "E"]],
            "merges": [
                {"row": 0, "col": 0, "colspan": 2},
                {"row": 1, "col": 0, "rowspan": 2},
            ],
        }],
    })
    html = render_html(spec)
    assert 'colspan="2"' in html and 'rowspan="2"' in html
    report = build_pdf_lite(spec, tmp_path / "merged.pdf")
    assert report["pages"] >= 1


def test_merged_cell_validation():
    base = {"type": "table", "rows": [["a", "b"], ["c", "d"]]}
    with pytest.raises(SpecError, match="outside the table"):
        parse_spec({"blocks": [{**base, "merges": [
            {"row": 5, "col": 0, "colspan": 2}]}]})
    with pytest.raises(SpecError, match="extends past"):
        parse_spec({"blocks": [{**base, "merges": [
            {"row": 1, "col": 1, "rowspan": 2}]}]})
    with pytest.raises(SpecError, match="overlap"):
        parse_spec({"blocks": [{**base, "merges": [
            {"row": 0, "col": 0, "colspan": 2},
            {"row": 0, "col": 1, "colspan": 1}]}]})


def test_set_cell_uses_logical_grid_with_merges(tmp_path):
    src = _merged_table_doc(tmp_path / "merged.docx")
    out = tmp_path / "out.docx"
    # [1,1] is logical B even though row 0 has a horizontally merged cell.
    apply_ops(src, out, [{"set": {"block": 0, "cell": [1, 1], "text": "BB"}}])
    table = Document(str(out)).tables[0]
    assert table.cell(1, 1).text == "BB"
    # [2,0] is covered by the vertical merge: update its owning cell.
    out2 = tmp_path / "out2.docx"
    apply_ops(out, out2, [{"set": {"block": 0, "cell": [2, 0], "text": "MERGED"}}])
    table = Document(str(out2)).tables[0]
    assert table.cell(1, 0).text == "MERGED"
    assert table.cell(2, 0).text == "MERGED"
    # [0,1] is covered by the horizontal merge: updates the top-left cell.
    out3 = tmp_path / "out3.docx"
    apply_ops(out2, out3, [{"set": {"block": 0, "cell": [0, 1], "text": "HEAD"}}])
    table = Document(str(out3)).tables[0]
    assert table.cell(0, 0).text == "HEAD"
    with pytest.raises(EditError, match="out of range"):
        apply_ops(src, tmp_path / "bad.docx",
                  [{"set": {"block": 0, "cell": [1, 9], "text": "x"}}])


def test_text_box_document_is_rejected_safely(tmp_path):
    path = tmp_path / "textbox.docx"
    doc = Document()
    body = doc.element.body
    body.append(parse_xml(
        f'<w:p {nsdecls("w")} xmlns:v="urn:schemas-microsoft-com:vml">'
        '<w:r><w:pict><v:shape style="width:100pt;height:30pt">'
        '<v:textbox><w:txbxContent><w:p><w:r><w:t>Inside box</w:t></w:r>'
        '</w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p>'))
    doc.save(str(path))
    out = tmp_path / "out.docx"
    with pytest.raises(EditError, match="text boxes"):
        apply_ops(path, out, [{"replace": {"find": "Inside", "with": "X"}}])
    assert not out.exists()


def test_content_control_document_is_rejected_safely(tmp_path):
    path = tmp_path / "control.docx"
    doc = Document()
    doc.element.body.append(parse_xml(
        '<w:sdt %s><w:sdtPr><w:alias w:val="Name"/></w:sdtPr><w:sdtContent>'
        '<w:p><w:r><w:t>Controlled text</w:t></w:r></w:p>'
        '</w:sdtContent></w:sdt>' % nsdecls("w")))
    doc.save(str(path))
    out = tmp_path / "out.docx"
    with pytest.raises(EditError, match="content controls"):
        apply_ops(path, out, [{"replace": {"find": "Controlled", "with": "X"}}])
    assert not out.exists()
