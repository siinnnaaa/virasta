"""DOCX review tools: comments, accept/reject tracked changes and comparison."""

from __future__ import annotations

import json

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from virasta.cli import main
from virasta.docx_edit import apply_ops, outline
from virasta.docx_review import (
    accept_changes,
    compare,
    count_changes,
    list_comments,
    reject_changes,
)
from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import parse_spec

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def run(args, capsys):
    code = main(list(args))
    data = json.loads(capsys.readouterr().out)
    return code, data


def _simple_docx(path) -> None:
    doc = Document()
    doc.add_heading("Title", level=1)
    doc.add_paragraph("Hello world here")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "A"
    table.cell(1, 1).text = "1"
    doc.save(str(path))


def _tracked_docx(path) -> None:
    doc = Document()
    p = doc.add_paragraph("A ")
    added = p.add_run("NEW")
    ins = OxmlElement("w:ins")
    ins.set(qn("w:id"), "1")
    ins.set(qn("w:author"), "Editor")
    added._r.addprevious(ins)
    ins.append(added._r)

    p2 = doc.add_paragraph("B ")
    dele = OxmlElement("w:del")
    dele.set(qn("w:id"), "2")
    dele.set(qn("w:author"), "Editor")
    r = OxmlElement("w:r")
    dt = OxmlElement("w:delText")
    dt.text = "OLD"
    r.append(dt)
    dele.append(r)
    p2._p.append(dele)

    p3 = doc.add_paragraph("C")
    pPr = p3._p.get_or_add_pPr()
    jc = OxmlElement("w:jc")
    jc.set(qn("w:val"), "center")
    pPr.append(jc)
    change = OxmlElement("w:pPrChange")
    change.set(qn("w:id"), "3")
    change.set(qn("w:author"), "Editor")
    old = OxmlElement("w:pPr")
    old_jc = OxmlElement("w:jc")
    old_jc.set(qn("w:val"), "left")
    old.append(old_jc)
    change.append(old)
    pPr.append(change)

    # A table with one inserted and one deleted row.
    table = doc.add_table(rows=3, cols=1)
    table.cell(0, 0).text = "header"
    table.cell(1, 0).text = "INSERTED ROW"
    table.cell(2, 0).text = "DELETED ROW"
    for tr, tag, cid in ((table.rows[1]._tr, "w:ins", "4"),
                         (table.rows[2]._tr, "w:del", "5")):
        trPr = tr.get_or_add_trPr()
        el = OxmlElement(tag)
        el.set(qn("w:id"), cid)
        el.set(qn("w:author"), "Editor")
        trPr.append(el)

    # A paragraph whose mark is deleted (it must join the next paragraph).
    p4 = doc.add_paragraph("First part ")
    pPr4 = p4._p.get_or_add_pPr()
    rPr4 = OxmlElement("w:rPr")
    mark = OxmlElement("w:del")
    mark.set(qn("w:id"), "6")
    mark.set(qn("w:author"), "Editor")
    rPr4.append(mark)
    pPr4.append(rPr4)
    doc.add_paragraph("second part")
    doc.save(str(path))


def _paragraph_texts(path) -> list[str]:
    doc = Document(str(path))
    return [p.text for p in doc.paragraphs]


def test_comment_ops_and_listing(tmp_path, capsys):
    src = tmp_path / "in.docx"
    out = tmp_path / "out.docx"
    _simple_docx(src)
    result = apply_ops(src, out, [
        {"comment": {"block": 1, "text": "Check this", "author": "Ali",
                     "initials": "A", "find": "world"}},
        {"comment": {"block": 0, "text": "Title note"}},
    ])
    assert result["ops"] == 2
    assert result["results"][0]["anchor"] == "world"
    assert result["results"][0]["author"] == "Ali"

    listed = list_comments(out)
    assert listed["count"] == 2
    by_text = {c["text"]: c for c in listed["comments"]}
    assert by_text["Check this"]["anchor"] == "world"
    assert by_text["Check this"]["block"] == 1
    assert by_text["Title note"]["block"] == 0
    # The visible paragraph text is unchanged by anchoring.
    assert _paragraph_texts(out)[1] == "Hello world here"

    code, data = run(["docx", "comments", str(out)], capsys)
    assert code == 0 and data["count"] == 2

    # Remove one comment.
    removed = apply_ops(out, tmp_path / "rm.docx",
                        [{"comment": {"remove": by_text["Check this"]["id"]}}])
    assert removed["results"][0]["removed_comment"] == by_text["Check this"]["id"]
    listed = list_comments(tmp_path / "rm.docx")
    assert listed["count"] == 1 and listed["comments"][0]["text"] == "Title note"


def test_comment_errors(tmp_path):
    from virasta.docx_edit import EditError

    src = tmp_path / "in.docx"
    _simple_docx(src)
    cases = [
        {"comment": {"block": 1, "text": "  "}},
        {"comment": {"block": 2, "text": "table"}},
        {"comment": {"block": 1, "text": "x", "find": "missing"}},
        {"comment": {"block": 1, "text": "x", "bogus": 1}},
        {"comment": {"remove": 99}},
    ]
    for op in cases:
        try:
            apply_ops(src, tmp_path / "x.docx", [op])
        except EditError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"expected an error for {op}")


def test_accept_changes(tmp_path, capsys):
    src = tmp_path / "tracked.docx"
    out = tmp_path / "accepted.docx"
    _tracked_docx(src)
    assert count_changes(Document(str(src))) >= 6

    code, data = run(["docx", "accept", str(src), "-o", str(out)], capsys)
    assert code == 0, data
    assert data["mode"] == "accept"
    assert data["changes"] >= 5
    assert data["remaining"] == 0

    paragraphs = _paragraph_texts(out)
    assert "A NEW" in paragraphs[0]
    assert paragraphs[1] == "B "
    assert "OLD" not in "".join(paragraphs)
    # Deleted-mark paragraph joined with the next one.
    assert any("First part second part" in p for p in paragraphs)

    doc = Document(str(out))
    rows = [cell.text for cell in doc.tables[0].columns[0].cells]
    assert "INSERTED ROW" in rows and "DELETED ROW" not in rows
    xml = doc.element.xml
    assert "pPrChange" not in xml and "w:ins" not in xml and "w:del" not in xml
    # Accepting kept the target (center) paragraph alignment.
    p3 = next(p for p in doc.paragraphs if p.text == "C")
    assert p3.alignment is not None

    # Accepting an already-clean document changes nothing.
    again = accept_changes(out, tmp_path / "again.docx")
    assert again["changes"] == 0 and again["remaining"] == 0


def test_reject_changes(tmp_path):
    src = tmp_path / "tracked.docx"
    out = tmp_path / "rejected.docx"
    _tracked_docx(src)
    info = reject_changes(src, out)
    assert info["mode"] == "reject"
    assert info["remaining"] == 0

    paragraphs = _paragraph_texts(out)
    assert "NEW" not in "".join(paragraphs)
    assert "A " in paragraphs[0]
    assert "B OLD" in paragraphs[1]
    doc = Document(str(out))
    rows = [cell.text for cell in doc.tables[0].columns[0].cells]
    assert "DELETED ROW" in rows and "INSERTED ROW" not in rows
    # Rejecting a property change restores the old alignment (left).
    p3 = next(p for p in doc.paragraphs if p.text == "C")
    assert p3._p.pPr.find(qn("w:jc")).get(qn("w:val")) == "left"


def test_compare_semantic_diff(tmp_path, capsys):
    before = tmp_path / "before.docx"
    after = tmp_path / "after.docx"

    doc = Document()
    doc.add_heading("Old Title", level=1)
    doc.add_paragraph("A paragraph that moves down.")
    doc.add_paragraph("Unchanged paragraph.")
    doc.add_paragraph("This paragraph will be removed entirely.")
    t1 = doc.add_table(rows=2, cols=2)
    t1.cell(0, 0).text = "Name"
    t1.cell(0, 1).text = "Value"
    t1.cell(1, 0).text = "A"
    t1.cell(1, 1).text = "1"
    doc.save(str(before))

    doc2 = Document()
    doc2.add_heading("New Title", level=1)
    doc2.add_paragraph("Unchanged paragraph.")
    doc2.add_paragraph("A brand new paragraph.")
    t2 = doc2.add_table(rows=2, cols=2)
    t2.cell(0, 0).text = "Name"
    t2.cell(0, 1).text = "Value"
    t2.cell(1, 0).text = "A"
    t2.cell(1, 1).text = "2"
    doc2.add_paragraph("A paragraph that moves down.")
    doc2.save(str(after))

    diff = compare(before, after)
    assert diff["identical"] is False
    kinds = {(item["kind"], item["type"]) for item in diff["changed"]}
    assert ("heading_retitled", "heading") in kinds
    assert any(item["type"] == "table" and item["changes"][0]["row"] == 1
               for item in diff["changed"])
    assert any("removed entirely" in item["text"] for item in diff["removed"])
    assert any("brand new" in item["text"] for item in diff["added"])
    # The moved paragraph appears as moved, not removed + added.
    assert any("moves down" in item["text"] for item in diff["moved"])

    out = tmp_path / "diff.json"
    code, data = run(["docx", "compare", str(before), str(after),
                      "-o", str(out)], capsys)
    assert code == 0, data
    assert data["out"] == str(out)
    assert "changed" not in data
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["summary"]["changed"] >= 2

    same = compare(before, before)
    assert same["identical"] is True


def test_compare_docx_written_by_virasta(tmp_path):
    md_text = "# عنوان\n\nمتن اول.\n\n| الف | ب |\n|---|---|\n| ۱ | ۲ |\n"
    spec_dict, _ = markdown_to_spec(md_text, source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    a = tmp_path / "a.docx"
    b = tmp_path / "b.docx"
    build_docx(spec, a)
    build_docx(spec, b)
    assert compare(a, b)["identical"] is True
    items = outline(a)["items"]
    assert [item["type"] for item in items][:2] == ["heading", "paragraph"]
