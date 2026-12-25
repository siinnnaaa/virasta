"""PDF forms: list fields, fill them and flatten."""

from __future__ import annotations

import json

import pymupdf
import pytest

from virasta.cli import main
from virasta.pdf_tools import PdfError, fill_form, list_forms


def run(args, capsys):
    code = main(list(args))
    data = json.loads(capsys.readouterr().out)
    return code, data


def _make_form(path) -> None:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 50), "Registration form", fontsize=14)
    fields = [
        ("full_name", pymupdf.PDF_WIDGET_TYPE_TEXT,
         pymupdf.Rect(72, 80, 300, 104), "", None),
        ("agree", pymupdf.PDF_WIDGET_TYPE_CHECKBOX,
         pymupdf.Rect(72, 120, 88, 136), "Off", None),
        ("plan", pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
         pymupdf.Rect(72, 160, 200, 184), "Basic",
         ["Basic", "Pro", "Enterprise"]),
    ]
    for name, ftype, rect, value, choices in fields:
        widget = pymupdf.Widget()
        widget.field_name = name
        widget.field_type = ftype
        widget.rect = rect
        widget.field_value = value
        if choices:
            widget.choice_values = choices
        if ftype == pymupdf.PDF_WIDGET_TYPE_TEXT:
            widget.text_maxlen = 20
        page.add_widget(widget)
    doc.save(str(path))
    doc.close()


def test_list_form_fields(tmp_path, capsys):
    pdf = tmp_path / "form.pdf"
    _make_form(pdf)
    info = list_forms(pdf)
    assert info["is_form"] is True
    assert info["count"] == 3
    assert info["names"] == ["agree", "full_name", "plan"]
    by_name = {f["name"]: f for f in info["fields"]}
    assert by_name["full_name"]["type"] == "text"
    assert by_name["full_name"]["max_length"] == 20
    assert by_name["full_name"]["value"] == ""
    assert by_name["agree"]["type"] == "checkbox"
    assert by_name["agree"]["value"] is False
    assert by_name["agree"]["on_state"] == "Yes"
    assert "Off" in by_name["agree"]["states"]
    assert by_name["plan"]["type"] == "choice"
    assert by_name["plan"]["choices"] == ["Basic", "Pro", "Enterprise"]
    assert by_name["plan"]["editable"] is False
    assert by_name["plan"]["page"] == 1
    assert len(by_name["plan"]["rect_mm"]) == 4

    out = tmp_path / "fields.json"
    code, data = run(["pdf", "forms", str(pdf), "-o", str(out)], capsys)
    assert code == 0 and data["count"] == 3 and data["out"] == str(out)
    assert json.loads(out.read_text(encoding="utf-8"))["names"] == info["names"]


def test_fill_and_flatten(tmp_path, capsys):
    pdf = tmp_path / "form.pdf"
    _make_form(pdf)
    out = tmp_path / "filled.pdf"
    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps({
        "full_name": "Ali Rezaei", "agree": True, "plan": "Pro",
    }), encoding="utf-8")
    code, data = run(["pdf", "fill", str(pdf), "-o", str(out),
                      "--data", str(data_file)], capsys)
    assert code == 0, data
    assert data["filled"] == 3
    assert data["remaining"] == 3
    assert data["flattened"] is False
    fields = {f["name"]: f for f in list_forms(out)["fields"]}
    assert fields["full_name"]["value"] == "Ali Rezaei"
    assert fields["agree"]["value"] is True
    assert fields["plan"]["value"] == "Pro"
    # The original is untouched.
    assert {f["name"]: f for f in list_forms(pdf)["fields"]}["full_name"]["value"] == ""

    flat = tmp_path / "flat.pdf"
    result = fill_form(out, flat, {"agree": False, "plan": "Enterprise",
                                   "full_name": "Sara"}, flatten=True)
    assert result["flattened"] is True and result["remaining"] == 0
    assert result["filled"] == 3
    info = list_forms(flat)
    assert info["is_form"] is False and info["count"] == 0
    text = "".join(page.get_text() for page in pymupdf.open(str(flat)))
    assert "Registration form" in text
    assert "Enterprise" in text

    # key=value data works from the CLI, and text can be overwritten.
    out2 = tmp_path / "filled2.pdf"
    code, data = run(["pdf", "fill", str(pdf), "-o", str(out2),
                      "--data", "full_name=Sara,agree=yes,plan=Basic"], capsys)
    assert code == 0, data
    fields = {f["name"]: f for f in list_forms(out2)["fields"]}
    assert fields["full_name"]["value"] == "Sara"
    assert fields["agree"]["value"] is True
    assert fields["plan"]["value"] == "Basic"


def test_fill_validation_errors(tmp_path):
    pdf = tmp_path / "form.pdf"
    _make_form(pdf)
    with pytest.raises(PdfError, match="unknown form field"):
        fill_form(pdf, tmp_path / "x.pdf", {"nope": "1"})
    with pytest.raises(PdfError, match="not an option"):
        fill_form(pdf, tmp_path / "x.pdf", {"plan": "Gold"})
    with pytest.raises(PdfError, match="at most 20"):
        fill_form(pdf, tmp_path / "x.pdf", {"full_name": "x" * 30})
    with pytest.raises(PdfError, match="checkbox"):
        fill_form(pdf, tmp_path / "x.pdf", {"agree": "maybe"})
    with pytest.raises(PdfError, match="text field"):
        fill_form(pdf, tmp_path / "x.pdf", {"full_name": ["a"]})
    # Nothing is written on failure.
    assert not (tmp_path / "x.pdf").exists()


def test_forms_on_plain_pdf(tmp_path, capsys):
    pdf = tmp_path / "plain.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(str(pdf))
    doc.close()
    info = list_forms(pdf)
    assert info["count"] == 0 and info["is_form"] is False
    code, data = run(["pdf", "fill", str(pdf), "-o", str(tmp_path / "o.pdf"),
                      "--data", "a=1"], capsys)
    assert code == 2 and "no form fields" in data["message"]
