"""Image alternative text across Markdown, DOCX, HTML and verify."""

from __future__ import annotations

import zipfile

from PIL import Image

from virasta.docx_writer import build_docx
from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import parse_spec


def _png(path) -> None:
    Image.new("RGB", (120, 80), (220, 230, 240)).save(path, format="PNG")


def _md(tmp_path, attrs: str) -> str:
    _png(tmp_path / "pic.png")
    return (
        "---\nrtl: true\n---\n\n"
        f"![نمودار فروش](pic.png){{{attrs}}}\n"
    )


def test_alt_text_is_parsed_from_markdown_attributes(tmp_path):
    spec_dict, _ = markdown_to_spec(
        _md(tmp_path, 'width=80mm alt="A chart of monthly sales"'),
        source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    image = next(b for b in spec.blocks if hasattr(b, "path"))
    assert image.alt == "A chart of monthly sales"
    assert image.caption == "نمودار فروش"
    assert image.width_mm == 80


def test_docx_sets_image_alt_descr(tmp_path):
    spec_dict, _ = markdown_to_spec(
        _md(tmp_path, 'alt="Sales chart for screen readers"'),
        source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    out = tmp_path / "alt.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert 'descr="Sales chart for screen readers"' in xml

    # Without alt the generated caption becomes the description.
    spec_dict, _ = markdown_to_spec(_md(tmp_path, "width=70mm"),
                                    source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    out2 = tmp_path / "caption.docx"
    build_docx(spec, out2, embed=False)
    with zipfile.ZipFile(out2) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "descr=" in xml and "نمودار فروش" in xml


def test_html_carries_alt_attribute(tmp_path):
    spec_dict, _ = markdown_to_spec(
        _md(tmp_path, 'alt="Sales chart for screen readers"'),
        source_dir=tmp_path)
    spec = parse_spec(spec_dict, source_dir=tmp_path)
    html = render_html(spec)
    assert 'alt="Sales chart for screen readers"' in html
