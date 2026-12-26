"""Data-driven charts from JSON / fenced ``chart`` blocks."""

from __future__ import annotations

import importlib.util
import json
import zipfile

import pytest

from virasta.docx_writer import build_docx
from virasta.md import markdown_to_spec
from virasta.model import ImageBlock, TableBlock, parse_spec
from virasta.pdf_lite import build_pdf_lite

CHART_MD = """---
rtl: true
---

```chart
{
  "chart": "bar",
  "title": "فروش فصلی",
  "labels": ["بهار", "تابستان", "پاییز"],
  "series": [
    {"name": "۱۴۰۴", "values": [120, 150, 90]},
    {"name": "۱۴۰۵", "values": [130, 170, 110]}
  ],
  "y_label": "میلیون تومان"
}
```
"""


needs_matplotlib = pytest.mark.skipif(
    importlib.util.find_spec("matplotlib") is None,
    reason="matplotlib extra is not installed")


@needs_matplotlib
def test_bar_chart_becomes_figure(tmp_path):
    spec = parse_spec({"page": {"rtl": True},
                       "blocks": [json.loads("""{
                         "type": "chart", "chart": "bar",
                         "title": "Sales", "labels": ["Q1", "Q2"],
                         "values": [10, 20]
                       }""")]})
    image = next(b for b in spec.blocks if isinstance(b, ImageBlock))
    assert image.caption == "Sales" and image.alt == "Sales"
    assert image.number == 1
    assert image.path and image.path.endswith(".png")
    assert image.width_mm and image.width_mm > 50

    out = tmp_path / "chart.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
    assert media and "شکل ۱" in xml and "Sales" in xml
    assert build_pdf_lite(spec, tmp_path / "chart.pdf")["pages"] >= 1


@needs_matplotlib
def test_fenced_chart_markdown(tmp_path):
    raw, warnings = markdown_to_spec(CHART_MD, source_dir=tmp_path)
    assert not warnings
    spec = parse_spec(raw, source_dir=tmp_path)
    image = next(b for b in spec.blocks if isinstance(b, ImageBlock))
    assert image.caption == "فروش فصلی"
    assert image.number == 1
    assert image.label == "fig-1"


def test_chart_falls_back_to_table_without_matplotlib(monkeypatch):
    import virasta.charts as charts

    def boom(*args, **kwargs):
        raise ImportError("no matplotlib")
    monkeypatch.setattr(charts, "render_chart_png", boom)
    spec = parse_spec({
        "page": {"rtl": True},
        "blocks": [{"type": "chart", "chart": "line", "labels": ["الف", "ب"],
                    "values": [1, 2]}],
    })
    tables = [b for b in spec.blocks if isinstance(b, TableBlock)]
    assert tables and tables[0].rows == [["", "الف", "ب"], ["مقدار", "1", "2"]]
    assert any("matplotlib" in w for w in spec.warnings)
    assert not any(isinstance(b, ImageBlock) for b in spec.blocks)


def test_chart_validation():
    from virasta.model import SpecError
    with pytest.raises(SpecError, match="labels"):
        parse_spec({"blocks": [{"type": "chart", "values": [1, 2]}]})
    with pytest.raises(SpecError, match="match labels"):
        parse_spec({"blocks": [{"type": "chart", "labels": ["a", "b"],
                                "values": [1]}]})
    with pytest.raises(SpecError, match="pie"):
        parse_spec({"blocks": [{"type": "chart", "chart": "pie",
                                "labels": ["a", "b"],
                                "series": [{"values": [1, 2]},
                                           {"values": [3, 4]}]}]})
