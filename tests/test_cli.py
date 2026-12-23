"""CLI behaviour: JSON output, exit codes, file side effects."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf
import pytest

import virasta.cli as cli
from virasta import pdf_tools
from virasta.cli import main

ROOT = Path(__file__).resolve().parent.parent


def run(args, capsys):
    code = main(list(args))
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    return code, data


def test_doctor(capsys):
    code, data = run(["doctor"], capsys)
    assert code == 0
    assert data["ok"] is True
    assert data["version"]
    assert "browser_ok" in data


def test_build_docx_and_read(tmp_path, examples_dir, capsys):
    out = tmp_path / "report.docx"
    code, data = run(["build", str(examples_dir / "fa_report.json"),
                      "-o", str(out)], capsys)
    assert code == 0
    assert data["ok"] is True and data["format"] == "docx"
    assert out.exists()

    spec_json = tmp_path / "report.json"
    code, data = run(["read-docx", str(out), "-o", str(spec_json)], capsys)
    assert code == 0
    assert data["format"] == "spec"
    spec = json.loads(spec_json.read_text(encoding="utf-8"))
    assert spec["page"]["rtl"] is True


def test_build_pdf_extension_routing(tmp_path, examples_dir, capsys):
    # An explicit --format with an unusual suffix still picks the writer.
    out = tmp_path / "report.bin"
    code, data = run(["build", str(examples_dir / "fa_report.json"),
                      "-o", str(out), "--format", "docx"], capsys)
    assert code == 0
    assert out.exists()
    from docx import Document
    Document(str(out))  # raises if it is not a valid docx


def test_bad_spec_exit_code(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text('{"blocks": []}', encoding="utf-8")
    code, data = run(["build", str(bad), "-o", str(tmp_path / "x.docx")],
                     capsys)
    assert code == 2
    assert data["ok"] is False
    assert "blocks" in data["message"]


def test_missing_spec(tmp_path, capsys):
    code, data = run(["build", str(tmp_path / "nope.json"),
                      "-o", str(tmp_path / "x.docx")], capsys)
    assert code == 2
    assert data["ok"] is False


def test_pdf_info_and_extract(tmp_path, capsys):
    src = tmp_path / "a.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hello PDF")
    doc.save(str(src))
    doc.close()

    code, data = run(["pdf", "info", str(src)], capsys)
    assert code == 0 and data["pages"] == 1

    text_path = tmp_path / "text.txt"
    code, data = run(["pdf", "extract", str(src), "-o", str(text_path)],
                     capsys)
    assert code == 0
    assert "Hello PDF" in text_path.read_text(encoding="utf-8")


def test_unknown_command_is_usage_error():
    with pytest.raises(SystemExit):
        main(["frobnicate"])


def _pdf(path, pages=3, label="Page"):
    doc = pymupdf.open()
    for i in range(1, pages + 1):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"{label} {i}")
    doc.save(str(path))
    doc.close()
    return path


def test_pdf_toolbox_cli(tmp_path, capsys):
    src = _pdf(tmp_path / "a.pdf")

    code, data = run(["pdf", "toc", str(src)], capsys)
    assert code == 0 and data["count"] == 0

    toc_file = tmp_path / "toc.json"
    toc_file.write_text(json.dumps({"toc": [[1, "A", 1], [2, "B", 3]]}),
                        encoding="utf-8")
    code, data = run(["pdf", "toc", str(src), "--set", str(toc_file),
                      "-o", str(tmp_path / "toc.pdf")], capsys)
    assert code == 0 and data["count"] == 2
    code, data = run(["pdf", "toc", str(tmp_path / "toc.pdf")], capsys)
    assert data["toc"][1] == [2, "B", 3]
    code, data = run(["pdf", "toc", str(src), "--set", str(toc_file)], capsys)
    assert code == 2 and "--set requires" in data["message"]

    code, data = run(["pdf", "crop", str(src), "-o", str(tmp_path / "crop.pdf"),
                      "--margins-mm", "10,20,30,40"], capsys)
    assert code == 0 and data["cropped"] == 3
    code, data = run(["pdf", "crop", str(src), "-o", str(tmp_path / "x.pdf"),
                      "--margins-mm", "1,2"], capsys)
    assert code == 2

    code, data = run(["pdf", "encrypt", str(src), "-o", str(tmp_path / "enc.pdf"),
                      "--user-password", "pw"], capsys)
    assert code == 0 and data["encrypted"] is True
    code, data = run(["pdf", "decrypt", str(tmp_path / "enc.pdf"),
                      "-o", str(tmp_path / "dec.pdf"), "--password", "pw"], capsys)
    assert code == 0 and data["encrypted"] is False
    code, data = run(["pdf", "decrypt", str(tmp_path / "enc.pdf"),
                      "-o", str(tmp_path / "no.pdf"), "--password", "bad"], capsys)
    assert code == 2 and data["error"] == "PdfError"

    code, data = run(["pdf", "redact", str(src), "-o", str(tmp_path / "red.pdf"),
                      "--text", "Page"], capsys)
    assert code == 0 and data["redacted"] == 3
    code, data = run(["pdf", "split", str(src), "-o", str(tmp_path / "parts"),
                      "--every", "2"], capsys)
    assert code == 0 and data["count"] == 2 and len(data["files"]) == 2


def test_pdf_watermark_cli(tmp_path, capsys):
    try:
        from virasta.pdf_writer import find_browser
        find_browser()
    except Exception:
        pytest.skip("no Chromium browser available")
    src = _pdf(tmp_path / "a.pdf", 2)
    out = tmp_path / "wm.pdf"
    code, data = run(["pdf", "watermark", str(src), "-o", str(out), "--text", "پیش‌نویس",
                      "--position", "tile", "--opacity", "0.3"], capsys)
    assert code == 0 and data["pages_touched"] == 2 and data["kind"] == "text"
    doc = pymupdf.open(str(out))
    assert "پیش‌نویس" in doc[1].get_text() and "Page 2" in doc[1].get_text()
    doc.close()

    code, data = run(["pdf", "watermark", str(src), "-o", str(tmp_path / "x.pdf")], capsys)
    assert code == 2 and "exactly one" in data["message"]
    code, data = run(["pdf", "watermark", str(src), "-o", str(tmp_path / "x.pdf"),
                      "--text", "x", "--opacity", "2"], capsys)
    assert code == 2


def test_cli_json_is_a_single_object(tmp_path, capsys, examples_dir):
    """Whatever happens, stdout carries exactly one JSON object."""
    code = main(["build", str(examples_dir / "fa_report.json"),
                 "-o", str(tmp_path / "r.docx")])
    out = capsys.readouterr().out
    assert code == 0
    assert json.loads(out)["ok"] is True
    assert out.count("{") == out.count("}")
    assert out.strip().startswith("{") and out.strip().endswith("}")


# ---------------------------------------------------------------------------
# Markdown build, docx outline/edit, guide/skill, stdin (the AI-first commands)
# ---------------------------------------------------------------------------

MD = "# گزارش {{name}}\n\nمتن **پررنگ**\n\n- مورد یک\n- مورد دوم\n"


def write_md(folder, text=MD):
    path = folder / "doc.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def run_stdin(args, capsys, monkeypatch, data: bytes):
    """Run with stdin replaced by raw *data* (what a shell pipe delivers)."""

    class Stdin:
        buffer = io.BytesIO(data)

    monkeypatch.setattr(cli.sys, "stdin", Stdin())
    return run(args, capsys)


def test_build_markdown_data_and_repeated_outputs(tmp_path, capsys):
    docx_a, docx_b = str(tmp_path / "a.docx"), str(tmp_path / "b.docx")
    spec_json = tmp_path / "spec.json"
    code, data = run(["build", write_md(tmp_path), "-o", docx_a, "-o", docx_b,
                      "--data", "name=سینا", "--save-spec", str(spec_json)], capsys)
    assert code == 0 and data["ok"] is True
    assert data["out"] == [docx_a, docx_b] and data["blocks"] == 4   # heading, paragraph, 2 items
    assert "format" not in data and "warnings" not in data   # two outputs: no single format
    assert Path(docx_a).exists() and Path(docx_b).exists()
    spec = json.loads(spec_json.read_text(encoding="utf-8"))
    assert spec["blocks"][0]["text"] == "گزارش سینا" and spec["page"]["rtl"] is True

    code, shown = run(["docx", "outline", docx_a], capsys)
    assert code == 0 and shown["blocks"] == 4 and shown["page"]["rtl"] is True
    assert [item["text"] for item in shown["items"]] == [
        "گزارش سینا", "متن پررنگ", "• مورد یک", "• مورد دوم"]
    assert "vars" not in shown

    target = tmp_path / "outline.json"
    code, data = run(["docx", "outline", docx_a, "-o", str(target)], capsys)
    assert data == {"ok": True, "path": docx_a, "outline": str(target),
                    "blocks": 4, "vars": []}
    assert json.loads(target.read_text(encoding="utf-8"))["items"][2]["list"] == "bullet"

    code, short = run(["docx", "outline", docx_a, "--chars", "5"], capsys)
    assert short["items"][0]["text"] == "گزار…"            # N characters, "…" included


def test_build_batch_from_stdin_and_placeholder_paths(tmp_path, capsys, monkeypatch):
    md = write_md(tmp_path)
    records = '[{"name":"الف"},{"name":"ب"}]'.encode("utf-8")
    code, data = run_stdin(["build", md, "-o", str(tmp_path / "{{name}}.docx"),
                            "--data", "-"], capsys, monkeypatch, records)
    assert code == 0 and data["documents"] == 2 and len(data["out"]) == 2
    assert (tmp_path / "الف.docx").exists() and (tmp_path / "ب.docx").exists()

    # one output name for two records cannot work
    code, data = run(["build", md, "-o", str(tmp_path / "x.docx"),
                      "--data", '[{"name":"a"},{"name":"b"}]'], capsys)
    assert code == 2 and "placeholder" in data["message"]
    # the saved spec cannot say which record it belongs to
    code, data = run(["build", md, "-o", str(tmp_path / "{{name}}.docx"), "--save-spec",
                      str(tmp_path / "y.json"), "--data", '[{"name":"a"},{"name":"b"}]'],
                     capsys)
    assert code == 2 and "--save-spec" in data["message"]
    assert not (tmp_path / "y.json").exists()


def test_build_from_stdin_reads_utf8_with_or_without_bom(tmp_path, capsys, monkeypatch):
    md = "# سلام\n\nمتن".encode("utf-8")
    for tag, prefix in (("plain", b""), ("bom", b"\xef\xbb\xbf")):
        out = str(tmp_path / f"{tag}.docx")
        code, data = run_stdin(["build", "-", "-o", out], capsys, monkeypatch, prefix + md)
        assert code == 0 and data["blocks"] == 2, data
        _, shown = run(["docx", "outline", out], capsys)
        assert shown["items"][0]["text"] == "سلام"

    # Persian that the pipe turned into '???' is refused with a way out
    lost = "# ???\n\n???".encode("ascii")
    code, data = run_stdin(["build", "-", "-o", str(tmp_path / "q.docx")],
                           capsys, monkeypatch, lost)
    assert code == 2 and "PowerShell" in data["message"]
    assert not (tmp_path / "q.docx").exists()
    with pytest.raises(ValueError, match="neither UTF-8"):
        cli._check_stdin("a \ufffd b", "input")


def test_docx_edit_shortcuts_and_ops(tmp_path, capsys):
    src = str(tmp_path / "in.docx")
    run(["build", write_md(tmp_path), "-o", src], capsys)
    out = str(tmp_path / "out.docx")

    code, data = run(["docx", "edit", src, "-o", out, "--fill", "name=علی",
                      "--find", "مورد یک", "--with", "مترین یک"], capsys)
    assert code == 0 and data["ok"] is True
    assert data["ops"] == 2 and data["results"] == [{"fill": 1}, {"replace": 1}]
    _, shown = run(["docx", "outline", out], capsys)
    assert [item["text"] for item in shown["items"]] == [
        "گزارش علی", "متن پررنگ", "• مترین یک", "• مورد دوم"]

    patch = [{"set": {"block": 1, "bold": True}}, {"delete": 3}]
    code, data = run(["docx", "edit", src, "-o", out, "--ops",
                      json.dumps(patch, ensure_ascii=False)], capsys)
    assert code == 0 and data["results"] == [{"set": 1}, {"delete": 1}]
    _, shown = run(["docx", "outline", out], capsys)
    assert len(shown["items"]) == 3 and shown["vars"] == ["name"]

    ops_file = tmp_path / "ops.json"                       # a single op object, in a file
    ops_file.write_text(json.dumps({"set": {"block": 0, "text": "عنوان **جدید**"}}),
                        encoding="utf-8")
    code, data = run(["docx", "edit", src, "-o", out, "--ops", str(ops_file)], capsys)
    assert code == 0 and data["ops"] == 1 and data["results"] == [{"set": 0}]   # block number
    assert run(["docx", "outline", out], capsys)[1]["items"][0]["text"] == "عنوان جدید"

    never = str(tmp_path / "never.docx")
    code, data = run(["docx", "edit", src, "-o", never, "--find", "nothing here",
                      "--with", "x"], capsys)
    assert code == 2 and data["error"] == "EditError" and not Path(never).exists()
    code, data = run(["docx", "edit", src, "-o", never, "--find", "nothing here",
                      "--with", "x", "--if-missing", "ignore"], capsys)
    assert code == 0 and data["results"] == [{"replace": 0}]
    for args, message in ((["--find", "x"], "--with"),
                          ([], "--ops"),
                          (["--ops", "{a:1}"], "quotes")):
        code, data = run(["docx", "edit", src, "-o", never, *args], capsys)
        assert code == 2 and message in data["message"], args


def test_build_errors(tmp_path, capsys):
    code, data = run(["build", write_md(tmp_path), "-o", str(tmp_path / "x.txt")], capsys)
    assert code == 2 and "output must end with" in data["message"]
    code, data = run(["build", str(tmp_path / "nope.md"), "-o",
                      str(tmp_path / "x.docx")], capsys)
    assert code == 2 and "input file not found" in data["message"]
    bad = tmp_path / "bad.md"
    bad.write_text("---\nfoo: 1\n---\nمتن", encoding="utf-8")
    code, data = run(["build", str(bad), "-o", str(tmp_path / "x.docx")], capsys)
    assert code == 2 and "unknown front-matter key" in data["message"]
    # a placeholder without a value is a warning, not an error
    code, data = run(["build", write_md(tmp_path), "-o", str(tmp_path / "y.docx")], capsys)
    assert code == 0 and data["warnings"] == [
        "placeholders without a value were left as is: name"]


def test_build_without_a_browser_falls_back_to_the_lite_engine(tmp_path, capsys, monkeypatch):
    """A chat agent's Python sandbox has no Chrome: the PDF is made by lite."""
    from virasta.pdf_writer import BrowserNotFound

    def no_pdf(*args, **kwargs):
        raise BrowserNotFound("no Chromium browser in this environment")

    monkeypatch.setattr(cli, "build_pdf", no_pdf)
    md = write_md(tmp_path)
    docx, pdf = str(tmp_path / "x.docx"), str(tmp_path / "x.pdf")

    code, data = run(["build", md, "-o", docx, "-o", pdf], capsys)
    assert code == 0 and data["ok"] is True and data["out"] == [docx, pdf]
    assert Path(docx).exists() and Path(pdf).exists()
    assert data["engine"] == "lite" and data["pages"] == 1
    assert any("lite" in w and "browser" in w for w in data["warnings"])

    # --engine lite asks for the browser-free engine directly, without a warning
    lite = str(tmp_path / "lite.pdf")
    code, data = run(["build", md, "-o", lite, "--engine", "lite"], capsys)
    assert code == 0 and data["engine"] == "lite" and Path(lite).exists()
    # only the unfilled-placeholder warning of MD remains, nothing about the engine
    assert not any("lite" in w or "browser" in w for w in data.get("warnings", []))

    # --engine native keeps the strict Chrome behaviour: no browser, no PDF
    native = str(tmp_path / "native.pdf")
    code, data = run(["build", md, "-o", docx, "-o", native, "--engine", "native"], capsys)
    assert code == 0 and data["out"] == [docx] and not Path(native).exists()
    assert data["skipped"] == [{"out": native,
                                "reason": "no Chromium browser in this environment"}]
    assert any("no PDF was built" in w for w in data["warnings"])
    code, data = run(["build", md, "-o", str(tmp_path / "only.pdf"),
                      "--engine", "native"], capsys)
    assert code == 2 and data["error"] == "BrowserNotFound"
    assert ".docx" in data["message"]


def test_pairs_and_json_helpers(tmp_path):
    assert cli._pairs("name=سینا,n=3,f=1.5,t=true,b=false") == {
        "name": "سینا", "n": 3, "f": 1.5, "t": True, "b": False}
    assert cli._pairs('q="x y",s=\'a\'') == {"q": "x y", "s": "a"}
    for not_pairs in ('{"a": 1}', "", "-", "a b", "=x"):
        assert cli._pairs(not_pairs) is None
    existing = tmp_path / "data.json"                       # a file name wins over pairs
    existing.write_text('{"a": 1}', encoding="utf-8")
    assert cli._pairs(str(existing)) is None
    assert cli._load_data(str(existing), "--data") == {"a": 1}
    assert cli._load_data("a=1", "--data") == {"a": 1}
    with pytest.raises(ValueError, match="no such file"):
        cli._load_data(str(tmp_path / "missing.json"), "--data")
    with pytest.raises(ValueError, match="invalid JSON"):
        cli._load_data("[1,", "--data")


def test_guide_and_skill(capsys, tmp_path):
    code = main(["guide"])
    out = capsys.readouterr().out
    assert code == 0 and out.startswith("# virasta")
    assert "## md" in out and "## docx" in out and "## pdf" in out
    assert not out.lstrip().startswith("{")                # plain Markdown, not JSON

    code = main(["guide", "docx"])
    section = capsys.readouterr().out
    assert section.startswith("## docx") and "docx outline" in section
    assert "## pdf" not in section

    code = main(["guide", "spec"])
    assert "runs" in capsys.readouterr().out

    code = main(["guide", "--brief"])
    brief = capsys.readouterr().out
    assert code == 0 and "## Rules" in brief and "## Markdown" in brief
    assert len(brief.splitlines()) < 60

    code, data = run(["guide", "nope"], capsys)
    assert code == 2 and "no guide topic" in data["message"] and "docx" in data["message"]

    skill = Path(cli.__file__).with_name("SKILL.md").read_text(encoding="utf-8")
    code = main(["skill"])
    assert code == 0 and capsys.readouterr().out == skill
    target = tmp_path / "agent" / "skills" / "virasta"
    code, data = run(["skill", "--dir", str(target)], capsys)
    assert code == 0 and str(target / "SKILL.md") in data["installed"]
    assert (target / "SKILL.md").read_text(encoding="utf-8") == skill
    assert (target / "references" / "md.md").exists()
    assert (target / "references" / "spec.md").exists()
    assert (target / "references" / "md.md").read_text(encoding="utf-8").startswith("## md")

    code, data = run(["skill", "--format", "unknown"], capsys)
    assert code == 2 and "unknown skill format" in data["message"]
    assert [p.name for p in cli._skill_targets("claude,codex")] == ["virasta", "virasta"]


def test_prompt_command(capsys):
    code = main(["prompt"])
    en = capsys.readouterr().out
    assert code == 0 and "virasta guide" in en and "pip install" in en
    assert "github.com/siinnnaaa/virasta" in en
    assert not en.lstrip().startswith("{")               # plain text, not JSON
    code = main(["prompt", "--lang", "fa"])
    fa = capsys.readouterr().out
    assert code == 0 and "ویراستا" in fa and "virasta guide" in fa
    code = main(["prompt", "--task", "lab-report"])
    task = capsys.readouterr().out
    assert code == 0 and "lab report" in task and "Task-specific" in task


def test_project_skill_copy_matches_the_package():
    """When the local project skill exists, it must not drift from the package.

    `.opencode/` is a local-only folder (ignored by git), so a fresh clone or
    a CI checkout has no copy to compare against.
    """
    packaged = Path(cli.__file__).with_name("SKILL.md")
    project = ROOT / ".opencode" / "skills" / "virasta" / "SKILL.md"
    if project.exists():
        assert project.read_text(encoding="utf-8") == packaged.read_text(encoding="utf-8")
    assert "virasta guide" in packaged.read_text(encoding="utf-8")


def test_pdf_commands_for_agents(tmp_path, capsys):
    src = str(_pdf(tmp_path / "a.pdf", 3, "Needle"))
    code, data = run(["pdf", "search", src, "--text", "needle", "--limit", "2"], capsys)
    assert code == 0 and data["count"] == 2 and data["truncated"] is True
    assert [hit["page"] for hit in data["hits"]] == [1, 2]
    code, data = run(["pdf", "search", src, "--text", "Needle 2", "--context", "10"], capsys)
    assert data["count"] == 1 and data["hits"][0]["context"] == "[Needle 2]"

    highlighted = str(tmp_path / "hl.pdf")
    code, data = run(["pdf", "highlight", src, "-o", highlighted, "--text", "needle",
                      "--pages", "1"], capsys)
    assert code == 0 and data["count"] == 1 and data["pages"] == 1
    code, data = run(["pdf", "highlight", src, "-o", str(tmp_path / "x.pdf"),
                      "--text", "absent"], capsys)
    assert code == 2 and data["error"] == "PdfError"

    code, data = run(["pdf", "redact", src, "-o", str(tmp_path / "red.pdf"),
                      "--text", "needle", "--fill", "none"], capsys)
    assert code == 0 and data["redacted"] == 3

    folder = tmp_path / "pages"
    code, data = run(["pdf", "render", src, "-o", str(folder), "--dpi", "40"], capsys)
    assert code == 0 and data["count"] == 3 and len(data["files"]) == 3
    assert data["files"][0].endswith("a_p1.png") and Path(data["files"][0]).exists()
    code, data = run(["pdf", "render", src, "-o", str(tmp_path / "z.png"), "--pages", "1",
                      "--zoom", "2"], capsys)
    assert code == 0 and data["px"] == pytest.approx([1190, 1684], abs=2)
    code, data = run(["pdf", "render", src, "-o", str(tmp_path / "many.png")], capsys)
    assert code == 2 and "single file" in data["message"]

    blank = str(_pdf(tmp_path / "blank.pdf", 1, "bg"))
    stamped = str(tmp_path / "stamped.pdf")
    code, data = run(["pdf", "stamp", blank, "-o", stamped, "--text", "line1\\nline2",
                      "--y-mm", "200"], capsys)
    assert code == 0 and data["pages_touched"] == 1 and data["height_mm"] > 10
    assert data["font"] == "Vazirmatn"                      # no Persian letter: real Latin digits
    assert pdf_page_text(stamped).count("line1") == 1


def pdf_page_text(path):
    doc = pymupdf.open(str(path))
    text = "".join(page.get_text() for page in doc)
    doc.close()
    return text


def test_saved_spec_rebuilds_from_another_folder(tmp_path, capsys, examples_dir):
    (tmp_path / "src" / "assets").mkdir(parents=True)
    (tmp_path / "out").mkdir()
    image = tmp_path / "src" / "assets" / "img.png"
    image.write_bytes((examples_dir / "assets" / "sample.png").read_bytes())
    md = tmp_path / "src" / "doc.md"
    md.write_text("# عنوان\n\n![تصویر](assets/img.png){width=40mm}\n", encoding="utf-8")

    spec = tmp_path / "out" / "spec.json"                   # another folder
    out = tmp_path / "out"
    code, data = run(["build", str(md), "-o", str(out / "a.docx"),
                      "--save-spec", str(spec)], capsys)
    assert code == 0
    saved = json.loads(spec.read_text(encoding="utf-8"))
    assert saved["blocks"][1]["type"] == "image"
    assert saved["blocks"][1]["path"] == "../src/assets/img.png"
    code, data = run(["build", str(spec), "-o", str(out / "b.docx")], capsys)
    assert code == 0 and data["ok"] is True

    beside = tmp_path / "src" / "spec.json"                  # next to the Markdown
    run(["build", str(md), "-o", str(out / "c.docx"), "--save-spec", str(beside)], capsys)
    assert json.loads(beside.read_text(encoding="utf-8"))["blocks"][1]["path"] == "assets/img.png"


@pytest.mark.slow
def test_build_markdown_to_pdf(tmp_path, capsys, examples_dir):
    out = str(tmp_path / "report.pdf")
    code, data = run(["build", str(examples_dir / "fa_report.md"), "-o", out,
                      "--data", "name=سینا,date=۱۴۰۴"], capsys)
    assert code == 0 and data["format"] == "pdf" and data["pages"] >= 2
    assert pdf_tools.search(out, "جدول اطلاعات")["count"] >= 1   # Persian text is in the file
    assert pdf_tools.search(out, "سینا")["count"] >= 1           # and the placeholder was filled
