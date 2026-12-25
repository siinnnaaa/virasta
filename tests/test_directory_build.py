"""Directory builds and ``--watch``."""

from __future__ import annotations

import json

import pytest

from virasta.cli import _watch_build, build_parser, main


def run(args, capsys):
    code = main(list(args))
    data = json.loads(capsys.readouterr().out)
    return code, data


def _tree(tmp_path):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "a.md").write_text("# الف\n\nمتن اول.\n", encoding="utf-8")
    (src / "sub" / "b.md").write_text("# ب\n\nمتن دوم.\n", encoding="utf-8")
    return src


def test_build_directory_default_both_formats(tmp_path, capsys):
    src = _tree(tmp_path)
    out = tmp_path / "out"
    code, data = run(["build", str(src), "-o", str(out), "--engine", "lite"], capsys)
    assert code == 0, data
    assert data["documents"] == 2 and data["built"] == 2
    assert (out / "a.docx").exists() and (out / "a.pdf").exists()
    # Relative layout is preserved.
    assert (out / "sub" / "b.docx").exists() and (out / "sub" / "b.pdf").exists()
    sources = [r["src"] for r in data["results"]]
    assert sources == ["a.md", "sub/b.md"]
    assert data["results"][0]["pages"] >= 1


def test_build_directory_single_format(tmp_path, capsys):
    src = _tree(tmp_path)
    out = tmp_path / "only_pdf"
    code, data = run(["build", str(src), "-o", str(out),
                      "--format", "pdf", "--engine", "lite"], capsys)
    assert code == 0, data
    assert (out / "a.pdf").exists() and not (out / "a.docx").exists()
    assert all(str(p).endswith(".pdf") for p in data["out"])

    out_docx = tmp_path / "only_docx"
    code, data = run(["build", str(src), "-o", str(out_docx),
                      "--format", "docx"], capsys)
    assert code == 0, data
    assert (out_docx / "a.docx").exists() and not (out_docx / "a.pdf").exists()


def test_build_directory_errors_are_reported(tmp_path, capsys):
    src = tmp_path / "src"
    src.mkdir()
    (src / "good.md").write_text("# Good\n\nBody.\n", encoding="utf-8")
    (src / "bad.md").write_text("---\nunknown_key: 1\n---\n\n# Bad\n",
                                encoding="utf-8")
    code, data = run(["build", str(src), "-o", str(tmp_path / "out"),
                      "--format", "docx"], capsys)
    assert code == 2
    assert data["ok"] is False and data["error"] == "BuildFailed"
    # The good file was still built and the failure names the bad one.
    assert data["built"] == 1
    assert data["errors"][0]["src"] == "bad.md"
    assert "unknown" in data["errors"][0]["message"].lower()


def test_build_directory_validation(tmp_path, capsys):
    src = _tree(tmp_path)
    code, data = run(["build", str(src), "-o", str(tmp_path / "o1"),
                      "-o", str(tmp_path / "o2")], capsys)
    assert code == 2 and "exactly one -o" in data["message"]
    code, data = run(["build", str(src), "-o", str(tmp_path / "o"),
                      "--data", "a=1"], capsys)
    assert code == 2 and "--data" in data["message"]
    empty = tmp_path / "empty"
    empty.mkdir()
    code, data = run(["build", str(empty), "-o", str(tmp_path / "o")], capsys)
    assert code == 2 and "no Markdown" in data["message"]


def test_build_parser_accepts_watch_options():
    args = build_parser().parse_args(["build", "docs", "-o", "out", "--watch",
                                      "--interval", "0.5"])
    assert args.watch is True and args.interval == 0.5


def test_watch_rebuilds_on_change(tmp_path):
    src = _tree(tmp_path)
    out = tmp_path / "out"
    args = build_parser().parse_args(["build", str(src), "-o", str(out),
                                      "--format", "docx"])
    args.func = None
    gen = _watch_build(src, out, args, interval=0.01, max_cycles=2)
    first = next(gen)
    assert first["cycle"] == 1 and first["built"] == 2
    assert "changed" not in first
    (src / "a.md").write_text("# الف\n\nمتن تازه.\n", encoding="utf-8")
    second = next(gen)
    assert second["cycle"] == 2
    assert "a.md" in second["changed"]
    with pytest.raises(StopIteration):
        next(gen)
    # The rebuilt docx contains the updated text.
    from virasta.docx_edit import outline

    text = " ".join(item.get("text", "") for item in outline(out / "a.docx")["items"])
    assert "تازه" in text
