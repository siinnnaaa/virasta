"""Markdown export: spec/DOCX -> Markdown, roundtrip and extracted images."""

from __future__ import annotations

import io
import json

from PIL import Image

from virasta.cli import main
from virasta.md import markdown_to_spec
from virasta.md_writer import spec_to_markdown


def run(args, capsys):
    code = main(list(args))
    data = json.loads(capsys.readouterr().out)
    return code, data


def _png(size=(120, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (210, 225, 235)).save(buf, format="PNG")
    return buf.getvalue()


def test_spec_to_markdown_roundtrip(tmp_path):
    (tmp_path / "sample.png").write_bytes(_png())
    source = """---
rtl: true
size: A4
title: "گزارش آزمایش"
authors: [{"name": "Sina"}]
---

# عنوان {#sec1}

متن **پررنگ** و *کج* و [پیوند](https://example.com) و `کد` و H<sub>2</sub>O و 10<sup>6</sup>.

- یک
- دو

1. اول
2. دوم

| نام | مقدار |
|:---|---:|
| الف | 1 |
: توضیح جدول {#tbl1}

![تصویر](sample.png){width=50mm #fig1 alt="متن جایگزین"}

> [!TIP] نکته
> متن نکته

$$ E = mc^2 $$ {#eq1}

```algorithm
{"caption": "روش", "lines": ["input x", "return x"], "label": "alg1"}
```
"""
    first, warnings = markdown_to_spec(source, source_dir=tmp_path)
    assert warnings == []
    markdown, export_warnings, assets = spec_to_markdown(
        first, out_dir=tmp_path, source_dir=tmp_path, asset_dir="assets")
    assert assets == []
    assert export_warnings == []
    assert "title: گزارش آزمایش" in markdown
    assert "authors: " in markdown

    second, second_warnings = markdown_to_spec(markdown, source_dir=tmp_path)
    assert second_warnings == []
    types = [b["type"] for b in second["blocks"]]
    assert types.count("bullets") == 1
    assert types.count("numbers") == 1
    assert types.count("table") == 1
    assert types.count("image") == 1
    assert types.count("callout") == 1
    assert types.count("equation") == 1
    assert types.count("algorithm") == 1

    heading = next(b for b in second["blocks"] if b["type"] == "heading")
    assert heading["label"] == "sec1"
    paragraph = next(b for b in second["blocks"]
                     if b["type"] == "paragraph" and not b.get("list"))
    assert any(r.get("bold") and r["text"] == "پررنگ" for r in paragraph["runs"])
    assert any(r.get("italic") and r["text"] == "کج" for r in paragraph["runs"])
    assert any(r.get("link") == "https://example.com" for r in paragraph["runs"])
    assert any(r.get("superscript") for r in paragraph["runs"])
    assert any(r.get("subscript") for r in paragraph["runs"])

    table = next(b for b in second["blocks"] if b["type"] == "table")
    assert table["caption"] == "توضیح جدول"
    assert table["label"] == "tbl1"
    assert table["col_aligns"] == ["left", "right"]

    image = next(b for b in second["blocks"] if b["type"] == "image")
    assert image["caption"] == "تصویر"
    assert image["label"] == "fig1"
    assert image["width_mm"] == 50
    assert image["alt"] == "متن جایگزین"

    callout = next(b for b in second["blocks"] if b["type"] == "callout")
    assert callout["variant"] == "tip" and callout["title"] == "نکته"

    equation = next(b for b in second["blocks"] if b["type"] == "equation")
    assert equation["latex"] == "E = mc^2" and equation["label"] == "eq1"

    algorithm = next(b for b in second["blocks"] if b["type"] == "algorithm")
    assert algorithm["label"] == "alg1"
    assert algorithm["lines"] == ["input x", "return x"]
    assert second["page"]["rtl"] is True
    assert second["meta"]["title"] == "گزارش آزمایش"


def test_read_docx_to_markdown_extracts_images(tmp_path, capsys):
    (tmp_path / "chart.png").write_bytes(_png())
    src = tmp_path / "doc.md"
    src.write_text("""---
rtl: true
title: "گزارش کوتاه"
---

# بخش اول

متن **مهم** و فهرست:

- یک
- دو

| نام | مقدار |
|---|---|
| الف | ۱ |
: جدول نمونه {#tbl1}

![نمودار نمونه](chart.png){width=40mm}
""", encoding="utf-8")
    docx = tmp_path / "doc.docx"
    code, data = run(["build", str(src), "-o", str(docx)], capsys)
    assert code == 0, data

    out_md = tmp_path / "exported.md"
    code, data = run(["read-docx", str(docx), "-o", str(out_md)], capsys)
    assert code == 0, data
    assert data["format"] == "md"
    assert data["assets"]
    asset = tmp_path / data["assets"][0]
    assert asset.exists() and asset.stat().st_size > 0
    text = out_md.read_text(encoding="utf-8")
    assert "![نمودار نمونه](" in text
    assert ": جدول نمونه" in text
    # The generated caption paragraph is folded into the image, not duplicated.
    assert text.count("نمودار نمونه") == 1

    rebuilt = tmp_path / "rebuilt.docx"
    code, data = run(["build", str(out_md), "-o", str(rebuilt)], capsys)
    assert code == 0, data
    spec, _ = markdown_to_spec(out_md.read_text(encoding="utf-8"),
                               source_dir=tmp_path)
    image = next(b for b in spec["blocks"] if b["type"] == "image")
    assert image["caption"] == "نمودار نمونه"
    table = next(b for b in spec["blocks"] if b["type"] == "table")
    assert table["caption"] == "جدول نمونه"


def test_read_json_spec_to_markdown(tmp_path, capsys):
    spec = {
        "page": {"rtl": True},
        "blocks": [
            {"type": "title", "text": "عنوان"},
            {"type": "heading", "level": 2, "text": "بخش"},
            {"type": "paragraph", "text": "سلام دنیا"},
        ],
    }
    src = tmp_path / "spec.json"
    src.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    out_md = tmp_path / "out.md"
    code, data = run(["read", str(src), "-o", str(out_md)], capsys)
    assert code == 0, data
    text = out_md.read_text(encoding="utf-8")
    assert "title: عنوان" in text
    assert "## بخش" in text
    assert "سلام دنیا" in text


def test_multiline_quoted_front_matter_value():
    spec, warnings = markdown_to_spec(
        '---\ntitle: "خط اول\\nخط دوم"\n---\n\nمتن\n')
    assert warnings == []
    assert spec["meta"]["title"] == "خط اول\nخط دوم"
