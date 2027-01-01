"""Persian copy-editing linter and document statistics."""

from __future__ import annotations

from virasta.cli import main
from virasta.lint import RULES, fix_text, lint_text, stats_text


def _rules(issues):
    return {item["rule"] for item in issues}


def test_lint_detects_and_fixes_common_persian_errors():
    text = (
        "این يک متن آزمایشی است،و میکند ",
        "دو کلمه کلمه تکراری و عدد ۱2 و ...\n",
    )
    text = "\n".join(text)
    issues = lint_text(text)
    found = _rules(issues)
    assert {"arabic_letters", "missing_zwnj_prefix", "missing_space_after_punct",
            "repeated_word", "mixed_digits", "ellipsis", "trailing_space"} <= found
    assert all(item["line"] >= 1 and item["col"] >= 1 for item in issues)
    fixed, count = fix_text(text, issues)
    assert count > 0
    assert "یک" in fixed and "ي" not in fixed
    assert "، و می‌کند" in fixed
    assert "کلمه تکراری" in fixed
    assert "۱۲" in fixed and "…" in fixed
    assert lint_text(fixed) == [], lint_text(fixed)


def test_lint_missing_zwnj_plural_and_quotes():
    text = "مدرسهها و « سلام » و «متن» و ۱۲:۳۰ و ۱۴۰۴:۰۹\n"
    issues = lint_text(text)
    assert "missing_zwnj_suffix" in _rules(issues)
    assert "quote_spacing" in _rules(issues)
    # Time stamps are protected from punctuation spacing rules.
    assert not [i for i in issues if i["rule"] in (
        "space_before_punct", "missing_space_after_punct")]
    fixed, _ = fix_text(text, issues)
    assert "مدرسه‌ها" in fixed and "«سلام»" in fixed


def test_lint_protects_code_urls_and_front_matter():
    text = """---
title: میکند ...
---

متن سالم است.

```python
s = "میکند ... ,"
```

کد درونی `میکند ...` و لینک https://example.com/a... و [متن](https://x.com/a?b=1) دست نخورد.
"""
    issues = lint_text(text)
    assert issues == [], issues


def test_lint_missing_multiplication_sign():
    issues = lint_text("حاصل 3x5 برابر 6x7 است.")
    found = [i for i in issues if i["rule"] == "missing_multiplication"]
    assert len(found) == 2
    assert [i["fix"] for i in found] == ["×", "×"]
    fixed, count = fix_text("حاصل 3x5 برابر 6x7 است.", issues)
    assert count == 2 and "3×5" in fixed and "6×7" in fixed
    # Algebra (2x+3) and snake_case names are not multiplication.
    assert not [i for i in lint_text("عبارت (2x+3) و user_id را بنویس.")
                if i["rule"] == "missing_multiplication"]


def test_lint_fixes_persian_digits_attached_to_latin_tokens():
    text = "مقادیر `C۸`، SRC۱۰، Is=۱e−۱۵، ۰٫۳V، ۱۰MHz و ۲۲۰Ω و ۱۲ عدد.\n"
    issues = lint_text(text)
    found = [i for i in issues if i["rule"] == "latin_attached_digits"]
    assert len(found) == 7
    fixed, _ = fix_text(text, issues)
    assert "`C8`" in fixed
    assert "SRC10" in fixed and "Is=1e−15" in fixed
    assert "0.3V" in fixed and "10MHz" in fixed and "220Ω" in fixed
    assert "و ۱۲ عدد" in fixed
    assert lint_text(fixed) == [], lint_text(fixed)
    assert lint_text("C۸", ignore={"latin_attached_digits"}) == []


def test_lint_preserves_markdown_hard_line_break():
    assert lint_text("خط اول  \nخط دوم") == []
    assert lint_text("Sentence one.  Sentence two.") == []
    assert "double_space" in _rules(lint_text("دو  فاصله"))


def test_select_ignore_and_rule_names():
    assert set(RULES) >= {"arabic_letters", "missing_zwnj_prefix", "repeated_word"}
    text = "这会 not Persian but يکجا میکند ..."
    only = lint_text(text, select={"arabic_letters"})
    assert _rules(only) == {"arabic_letters"}
    without = lint_text(text, ignore={"arabic_letters"})
    assert "arabic_letters" not in _rules(without)


def _run(args, capsys):
    import json

    code = main(args)
    return code, json.loads(capsys.readouterr().out)


def test_cli_lint_fix_strict_and_stats(tmp_path, capsys):
    src = tmp_path / "bad.md"
    src.write_text("# عنوان\n\nمتن،بدون فاصله و يک\n", encoding="utf-8")
    code, data = _run(["lint", str(src)], capsys)
    assert code == 0 and data["issues"] >= 2 and data["items"]
    assert "line" in data["items"][0] and "rule" in data["items"][0]

    code, data = _run(["lint", str(src), "--strict"], capsys)
    assert code == 2 and "lint issues remain" in data["message"]

    out = tmp_path / "clean.md"
    code, data = _run(["lint", str(src), "--fix", "-o", str(out)], capsys)
    assert code == 0 and data["fixed"] > 0 and out.exists()
    code, data = _run(["lint", str(out), "--strict"], capsys)
    assert code == 0 and data["issues"] == 0

    code, data = _run(["lint", str(src), "--select", "unknown"], capsys)
    assert code == 2 and "unknown rule" in data["message"]
    code, data = _run(["lint", str(src), "--fix"], capsys)
    assert code == 2 and "--fix needs" in data["message"]

    code, data = _run(["stats", str(out)], capsys)
    assert code == 0 and data["words"] >= 4 and data["headings"] == 1


def test_stats_counts_document_parts():
    text = "# سرعنوان\n\n![شکل](a.png)\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n$$ x^2 $$\n[@a] @fig1\n"
    data = stats_text(text)
    assert data["headings"] == 1
    assert data["figures"] == 1
    assert data["tables"] == 3
    assert data["equations"] == 1
    assert data["citations"] == 1
    assert data["cross_references"] == 1
