"""``virasta new``: starter project templates."""

from __future__ import annotations

import importlib.util
import json

from PIL import Image

from virasta.cli import main
from virasta.templates import TEMPLATES, create_project, list_templates
from virasta.verify import verify_source


def run(args, capsys):
    code = main(list(args))
    data = json.loads(capsys.readouterr().out)
    return code, data


def test_list_templates(capsys):
    code, data = run(["new", "--list"], capsys)
    assert code == 0
    names = {item["name"] for item in data["templates"]}
    assert {"thesis", "article", "letter", "cv", "report", "invoice"} <= names
    assert any("thesis.md" in item["files"] for item in data["templates"])


def test_create_template_and_force(tmp_path, capsys):
    target = tmp_path / "my-thesis"
    code, data = run(["new", "thesis", "-o", str(target)], capsys)
    assert code == 0, data
    assert data["template"] == "thesis"
    assert data["next"].startswith("virasta build ")
    assert (target / "thesis.md").exists()
    assert (target / "refs.bib").exists()
    with Image.open(target / "assets" / "sample.png") as im:
        assert im.width > 100 and im.height > 100
    assert len(data["files"]) == 3

    # Refuses to overwrite without --force.
    code, data = run(["new", "thesis", "-o", str(target)], capsys)
    assert code == 2 and data["ok"] is False
    assert "--force" in data["message"]

    # Unknown template lists the available ones.
    code, data = run(["new", "nope", "-o", str(tmp_path / "x")], capsys)
    assert code == 2
    assert "thesis" in data["message"] and "invoice" in data["message"]

    # --force overwrites.
    (target / "thesis.md").write_text("changed", encoding="utf-8")
    code, data = run(["new", "thesis", "-o", str(target), "--force"], capsys)
    assert code == 0
    assert "عنوان پایان‌نامه" in (target / "thesis.md").read_text(encoding="utf-8")


def test_every_template_is_valid_and_builds(tmp_path):
    assert set(TEMPLATES) == {
        "thesis", "article", "ml-paper", "ml-paper-fa", "letter", "cv", "report",
        "invoice", "proforma", "memo", "proposal", "minutes", "sop"}
    # Without the optional matplotlib extra the article's equation is written
    # as text with the documented ``equation_fallback`` warning.
    allowed = (set() if importlib.util.find_spec("matplotlib")
               else {"equation_fallback"})
    for name in sorted(TEMPLATES):
        folder = tmp_path / name
        info = create_project(name, folder)
        assert len(info["files"]) >= 1
        main_file = folder / TEMPLATES[name]["file"]
        source = main_file.read_text(encoding="utf-8")
        assert "subtitle" not in source
        report = verify_source(main_file, dest_pdf=folder / "out.pdf",
                               engine="lite")
        assert report["errors"] == 0, (name, report["items"])
        unexpected = [i for i in report["items"]
                      if i["severity"] == "warning"
                      and i["rule"] not in allowed]
        assert not unexpected, (name, report["items"])


def test_create_project_default_listing(tmp_path):
    result = list_templates()
    assert result["hint"].startswith("virasta new")
    folder = tmp_path / "letter"
    info = create_project("letter", folder)
    assert len(info["files"]) == 1
    assert info["files"][0].replace("\\", "/").endswith("/letter.md")
