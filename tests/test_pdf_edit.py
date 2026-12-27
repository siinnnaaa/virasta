"""``virasta pdf edit``: chain several PDF ops in one atomic command."""

from __future__ import annotations

import io
import json

import pymupdf
import pytest

from virasta import cli, pdf_tools
from virasta.pdf_edit import apply_pdf_ops, validate_ops
from virasta.pdf_tools import PdfError


def make_pdf(path, pages=3, word="Secret"):
    doc = pymupdf.open()
    for i in range(1, pages + 1):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 72), f"Page {i} {word}", fontsize=14)
    doc.save(str(path))
    doc.close()
    return path


def run_cli(args, capsys):
    code = cli.main(list(args))
    return code, json.loads(capsys.readouterr().out)


def test_chain_matches_sequential_ops(tmp_path):
    src = make_pdf(tmp_path / "in.pdf")
    ops = [
        {"op": "redact", "text": "Secret", "fill": "none"},
        {"op": "rotate", "angle": 90, "pages": "1-2"},
        {"op": "delete", "pages": "3"},
        {"op": "metadata", "title": "Edited", "author": "Tester"},
        {"op": "stamp", "text": "DONE\\nline2", "page": 1, "y_mm": 20},
    ]
    out = tmp_path / "out.pdf"
    result = apply_pdf_ops(src, out, ops)
    assert result["ops"] == 5 and result["pages"] == 2
    assert result["path"] == str(out)
    assert [r["op"] for r in result["results"]] == [
        "redact", "rotate", "delete", "metadata", "stamp"]
    assert all("path" not in r for r in result["results"])

    t1, t2, t3, t4 = (tmp_path / f"t{i}.pdf" for i in range(1, 5))
    pdf_tools.redact(src, t1, text="Secret", fill="none")
    pdf_tools.rotate(t1, 90, t2, pages="1-2")
    pdf_tools.delete_pages(t2, "3", t3)
    pdf_tools.set_metadata(t3, t4, title="Edited", author="Tester")
    pdf_tools.stamp_text(t4, tmp_path / "seq.pdf", "DONE\nline2", page=1, y_mm=20)

    doc, seq = pymupdf.open(str(out)), pymupdf.open(str(tmp_path / "seq.pdf"))
    try:
        assert doc.page_count == seq.page_count == 2
        for a, b in zip(doc, seq):
            assert a.rotation == b.rotation == 90
            assert a.get_text() == b.get_text()
        assert doc.metadata["title"] == "Edited"
        assert doc.metadata["author"] == "Tester"
    finally:
        doc.close()
        seq.close()
    assert "Secret" not in pdf_tools.extract_text(out, repair=False)["text"]


def test_chain_keeps_original_and_supports_in_place(tmp_path):
    src = make_pdf(tmp_path / "in.pdf")
    before = src.read_bytes()
    out = tmp_path / "out.pdf"
    apply_pdf_ops(src, out, [{"op": "reorder", "order": "3,1"}, {"op": "crop", "margins_mm": 5}])
    assert src.read_bytes() == before
    text = pdf_tools.extract_text(out, repair=False)["text"]
    assert text.index("Page 3") < text.index("Page 1")
    assert pdf_tools.info(out)["pages"] == 2

    # -o may equal the input: the temp copy keeps the source safe.
    apply_pdf_ops(src, src, [{"op": "metadata", "title": "Same path"}])
    assert pdf_tools.info(src)["metadata"]["title"] == "Same path"


def test_encrypt_last_and_decrypt_first(tmp_path):
    src = make_pdf(tmp_path / "in.pdf", 2)
    locked = tmp_path / "locked.pdf"
    result = apply_pdf_ops(src, locked, [
        {"op": "metadata", "title": "Locked"},
        {"op": "encrypt", "user_password": "pw", "permissions": "print"},
    ])
    assert result["results"][-1]["encrypted"] is True
    info = pdf_tools.info(locked)
    assert info["encrypted"] and info["locked"]

    opened = tmp_path / "opened.pdf"
    apply_pdf_ops(locked, opened, [
        {"op": "decrypt", "password": "pw"},
        {"op": "metadata", "title": "Open again"},
    ])
    info = pdf_tools.info(opened)
    assert not info["encrypted"] and info["metadata"]["title"] == "Open again"


def test_failure_leaves_no_output_and_keeps_old_file(tmp_path):
    src = make_pdf(tmp_path / "in.pdf")
    out = tmp_path / "out.pdf"
    # First op is valid, the second cannot match any text at runtime.
    with pytest.raises(PdfError, match="op 2 \\(highlight\\)"):
        apply_pdf_ops(src, out, [
            {"op": "redact", "text": "Secret"},
            {"op": "highlight", "text": "NotInThisDocument"},
        ])
    assert not out.exists()

    out.write_text("old content", encoding="utf-8")
    with pytest.raises(PdfError, match="op 1 \\(rotate\\)"):
        apply_pdf_ops(src, out, [{"op": "rotate", "angle": 45}])
    assert out.read_text(encoding="utf-8") == "old content"


def test_validation_errors_are_actionable(tmp_path):
    with pytest.raises(PdfError, match="non-empty JSON array"):
        validate_ops([])
    with pytest.raises(PdfError, match="unknown op"):
        validate_ops([{"op": "explode"}])
    with pytest.raises(PdfError, match="cannot be chained"):
        validate_ops([{"op": "merge"}])
    with pytest.raises(PdfError, match="unknown parameter"):
        validate_ops([{"op": "rotate", "angel": 90}])
    with pytest.raises(PdfError, match="'angle' is required"):
        validate_ops([{"op": "rotate"}])
    with pytest.raises(PdfError, match="redact needs 'text' or 'rect_mm'"):
        validate_ops([{"op": "redact"}])
    with pytest.raises(PdfError, match="exactly one of 'text' or 'image'"):
        validate_ops([{"op": "watermark", "text": "x", "image": "y.png"}])
    with pytest.raises(PdfError, match="encrypt must be the last op"):
        validate_ops([{"op": "encrypt"}, {"op": "rotate", "angle": 90}])
    with pytest.raises(PdfError, match="'data' is required"):
        validate_ops([{"op": "fill", "data": "nope"}])
    with pytest.raises(PdfError, match="'order' must contain only page numbers"):
        validate_ops([{"op": "reorder", "order": ["a"]}])
    with pytest.raises(PdfError, match="must be \\[x0, y0, x1, y1\\]"):
        validate_ops([{"op": "redact", "rect_mm": [1, 2, 3]}])

    with pytest.raises(PdfError, match="valid ops"):
        validate_ops([{"not_op": 1}])


def test_cli_ops_file_and_stdin(tmp_path, capsys, monkeypatch):
    src = make_pdf(tmp_path / "in.pdf")
    ops_file = tmp_path / "ops.json"
    ops_file.write_text(json.dumps([
        {"op": "redact", "text": "Secret", "fill": "none"},
        {"op": "pages", "pages": "1-2"},
    ]), encoding="utf-8")
    out = tmp_path / "out.pdf"
    code, data = run_cli(["pdf", "edit", str(src), "-o", str(out),
                          "--ops", str(ops_file)], capsys)
    assert code == 0 and data["ok"] and data["ops"] == 2 and data["pages"] == 2

    class Stdin:
        buffer = io.BytesIO(json.dumps(
            [{"op": "rotate", "angle": 180}]).encode("utf-8"))

    monkeypatch.setattr(cli.sys, "stdin", Stdin())
    out2 = tmp_path / "out2.pdf"
    code, data = run_cli(["pdf", "edit", str(src), "-o", str(out2),
                          "--ops", "-"], capsys)
    assert code == 0 and data["results"][0]["rotated"] == 3
    doc = pymupdf.open(str(out2))
    assert doc[0].rotation == 180
    doc.close()

    # An invalid op is exit 2 with the op number in the message.
    bad = tmp_path / "bad.json"
    bad.write_text('[{"op": "rotate", "angle": 90}, {"op": "nope"}]',
                   encoding="utf-8")
    code, data = run_cli(["pdf", "edit", str(src), "-o",
                          str(tmp_path / "never.pdf"), "--ops", str(bad)], capsys)
    assert code == 2 and data["ok"] is False
    assert "op 2" in data["message"] and "rotate" in data["message"]
    assert not (tmp_path / "never.pdf").exists()


def test_mcp_pdf_edit(tmp_path):
    from virasta import mcp
    src = make_pdf(tmp_path / "in.pdf", 2)
    out = tmp_path / "mcp.pdf"
    response = mcp.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "pdf_edit", "arguments": {
            "input": str(src), "out": str(out),
            "ops": [{"op": "metadata", "title": "From MCP"},
                    {"op": "rotate", "angle": 90}],
        }}}, cwd=tmp_path)
    assert response["result"]["isError"] is False
    data = json.loads(response["result"]["content"][0]["text"])
    assert data["ok"] and data["ops"] == 2
    assert pdf_tools.info(out)["metadata"]["title"] == "From MCP"
    missing = mcp.handle({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "pdf_edit", "arguments": {
            "input": str(src), "out": str(out)}}}, cwd=tmp_path)
    assert missing["result"]["isError"] is True
    assert "'ops' or 'ops_file' is required" in missing["result"]["content"][0]["text"]


def test_numbers_and_watermark_ops_need_a_browser(tmp_path):
    try:
        from virasta.pdf_writer import find_browser
        browser = find_browser()
    except Exception:
        pytest.skip("no Chromium browser available")
    src = make_pdf(tmp_path / "in.pdf", 2)
    out = tmp_path / "out.pdf"
    result = apply_pdf_ops(src, out, [
        {"op": "watermark", "text": "DRAFT", "opacity": 0.2},
        {"op": "numbers", "format": "{page} / {total}", "digits": "en",
         "skip_first": True},
    ], browser=browser)
    assert result["ops"] == 2 and result["pages"] == 2
    assert result["results"][0]["pages_touched"] == 2
    doc = pymupdf.open(str(out))
    text = "".join(page.get_text() for page in doc)
    doc.close()
    assert "DRAFT" in text and "2 / 2" in text
