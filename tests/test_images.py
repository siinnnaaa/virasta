"""Image sizing, alignment and caption standards across DOCX and PDF."""

from __future__ import annotations

import io
import zipfile

import pymupdf
import pytest
from lxml import etree
from PIL import Image, ImageDraw

from virasta.docx_writer import build_docx
from virasta.html_render import _image_html, _Direction
from virasta.images import image_align, image_size_mm
from virasta.md import markdown_to_spec
from virasta.model import ImageBlock, Margins, PageSpec, parse_spec
from virasta.pdf_lite import _image_html as _lite_image_html
from virasta.pdf_lite import build_pdf_lite
from virasta.pdf_tools import extract_text

WP = {"wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"}
W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
EMU_PER_MM = 36000


def _png(size: tuple[int, int], dpi: tuple[int, int] | None = None) -> bytes:
    im = Image.new("RGB", size, (220, 230, 240))
    ImageDraw.Draw(im).rectangle((0, 0, size[0] - 1, size[1] - 1),
                                 outline="black", width=4)
    buf = io.BytesIO()
    im.save(buf, format="PNG", dpi=dpi)
    return buf.getvalue()


def _spec(tmp_path, md: str):
    (tmp_path / "wide.png").write_bytes(_png((1600, 600), dpi=(96, 96)))
    (tmp_path / "tall.png").write_bytes(_png((500, 1500), dpi=(96, 96)))
    raw, _ = markdown_to_spec(md, source_dir=tmp_path)
    return parse_spec(raw, source_dir=tmp_path)


def test_image_size_preserves_ratio_and_fits_page(tmp_path):
    (tmp_path / "wide.png").write_bytes(_png((1600, 600), dpi=(96, 96)))
    (tmp_path / "tall.png").write_bytes(_png((500, 1500), dpi=(96, 96)))
    page = PageSpec(width_mm=210, height_mm=297,
                    margins=Margins(25, 25, 25, 25))
    wide = ImageBlock(path=str(tmp_path / "wide.png"))
    tall = ImageBlock(path=str(tmp_path / "tall.png"))

    w, h = image_size_mm(wide, page)
    assert w == pytest.approx(160.0, abs=0.1)
    assert h == pytest.approx(160 * 600 / 1600, abs=0.1)

    # Tall natural image is shrunk to fit the printable height (with caption).
    w, h = image_size_mm(tall, page, reserve_mm=14)
    assert h <= 297 - 50 - 14 - 6 + 0.01
    assert w / h == pytest.approx(500 / 1500, abs=0.01)

    # Oversized explicit width is clamped; contained (width, height) never stretches.
    w, h = image_size_mm(ImageBlock(path=str(tmp_path / "wide.png"),
                                    width_mm=300), page)
    assert w <= 160.01 and w / h == pytest.approx(1600 / 600, abs=0.01)
    w, h = image_size_mm(ImageBlock(path=str(tmp_path / "tall.png"),
                                    width_mm=80, height_mm=20), page)
    assert h == pytest.approx(20, abs=0.01)
    assert w / h == pytest.approx(500 / 1500, abs=0.01)

    # Embedded bytes work just like a file path.
    w, h = image_size_mm(ImageBlock(data=_png((400, 200), dpi=(96, 96))), page)
    assert w / h == pytest.approx(2.0, abs=0.01)


def test_image_align_is_logical_in_rtl():
    assert image_align("auto", True) == "center"
    assert image_align("start", True) == "right"
    assert image_align("end", True) == "left"
    assert image_align("start", False) == "left"
    assert image_align("left", True) == "left"


def test_docx_image_fits_margins_and_stays_with_caption(tmp_path):
    spec = _spec(tmp_path, """---
rtl: true
---

![تصویر بلند](tall.png){#fig-tall}

![عرض زیاد](wide.png){width=300mm align=end}
""")
    out = tmp_path / "images.docx"
    build_docx(spec, out, embed=False)
    with zipfile.ZipFile(out) as zf:
        root = etree.fromstring(zf.read("word/document.xml"))
    extents = root.xpath("//wp:extent", namespaces=WP)
    assert len(extents) == 2
    avail_w = spec.page.width_mm - spec.page.margins.left - spec.page.margins.right
    avail_h = spec.page.height_mm - spec.page.margins.top - spec.page.margins.bottom
    for ext in extents:
        assert int(ext.get("cx")) / EMU_PER_MM <= avail_w + 0.1
        assert int(ext.get("cy")) / EMU_PER_MM <= avail_h + 0.1
    paras = root.xpath("//w:body/w:p", namespaces=W)
    img_paras = [p for p in paras if p.xpath(".//wp:extent", namespaces=WP)]
    assert all(p.find("w:pPr/w:keepNext", W) is not None for p in img_paras)
    # Logical end -> physical left in an RTL document.
    assert img_paras[1].find("w:pPr/w:jc", W).get(f"{{{W['w']}}}val") == "left"


def test_html_and_lite_image_markup(tmp_path):
    spec = _spec(tmp_path, """---
rtl: true
---

![نمودار ۱۲۰ مگابایت بر ثانیه](wide.png){width=300mm #fig-wide}
""")
    block = spec.blocks[0]
    ctx = _Direction(spec)
    for markup in (_image_html(block, spec),
                   _lite_image_html(block, "image.png", ctx)):
        assert "</img>" not in markup
        assert markup.index("<img") < markup.index("شکل ۱")
        assert "break-inside:avoid" in markup
        assert "width:160mm" in markup or "width:159." in markup
        assert "height:" in markup
    assert "max-width:100%" in _image_html(block, spec)


def test_rendered_image_never_leaks_outside_margins(tmp_path):
    spec = _spec(tmp_path, """---
rtl: true
---

![تصویر بلند](tall.png)

![عرض زیاد](wide.png){width=300mm}
""")
    out = tmp_path / "images.pdf"
    build_pdf_lite(spec, out)
    doc = pymupdf.open(out)
    avail_w = spec.page.width_mm - spec.page.margins.left - spec.page.margins.right
    avail_h = spec.page.height_mm - spec.page.margins.top - spec.page.margins.bottom
    rects = []
    for page in doc:
        for img in page.get_images(full=True):
            for rect in page.get_image_rects(img[0]):
                rects.append(rect)
                assert rect.width / 72 * 25.4 <= avail_w + 1.0
                assert rect.height / 72 * 25.4 <= avail_h + 1.0
    assert len(rects) == 2
    text = extract_text(out)["text"]
    assert "شکل ۱:" in text and "شکل ۲: عرض زیاد" in text
