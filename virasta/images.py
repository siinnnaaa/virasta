"""Shared image geometry and alignment for DOCX, Chrome PDF and lite PDF.

A single resolver keeps pictures proportional and inside the printable area in
every output format: aspect ratio is preserved, a ``width_mm`` × ``height_mm``
pair acts as a *box* (never a stretch), automatic sizing respects the image's
natural DPI without blurry upscaling, and nothing spills past the margins or
detaches from its caption.
"""

from __future__ import annotations

import io

from .model import ImageBlock, PageSpec

_MM_PER_INCH = 25.4
_BREATHING_MM = 6.0


def _intrinsic_size_mm(block: ImageBlock) -> tuple[float, float] | None:
    """Natural (width, height) in mm from pixel dimensions and DPI."""
    try:
        from PIL import Image, ImageOps

        src = io.BytesIO(block.data) if block.data is not None else block.path
        if src is None:
            return None
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            w_px, h_px = im.size
            if not w_px or not h_px:
                return None
            dpi = im.info.get("dpi", (96, 96))
            dpi_x = dpi[0] if isinstance(dpi, (tuple, list)) else dpi
            try:
                dpi_x = float(dpi_x)
            except (TypeError, ValueError):
                dpi_x = 96.0
            if dpi_x <= 0:
                dpi_x = 96.0
            return (w_px / dpi_x * _MM_PER_INCH, h_px / dpi_x * _MM_PER_INCH)
    except Exception:
        return None


def image_size_mm(block: ImageBlock, page: PageSpec, *,
                  reserve_mm: float = 0.0) -> tuple[float, float]:
    """Final ``(width_mm, height_mm)`` fitted to the printable text area."""
    avail_w = max(10.0, page.width_mm - page.margins.left - page.margins.right)
    avail_h = max(10.0, page.height_mm - page.margins.top - page.margins.bottom
                  - reserve_mm - _BREATHING_MM)
    natural = _intrinsic_size_mm(block)
    ratio = natural[0] / natural[1] if natural else None

    req_w, req_h = block.width_mm, block.height_mm
    if req_w and req_h:
        # Contain inside the requested box, never distort.
        req_ratio = req_w / req_h
        if ratio and req_ratio > ratio:
            req_w = req_h * ratio
        elif ratio:
            req_h = req_w / ratio
    elif req_w and ratio:
        req_h = req_w / ratio
    elif req_h and ratio:
        req_w = req_h * ratio
    elif not req_w and not req_h:
        if natural:
            req_w, req_h = natural
        else:
            req_w = min(120.0, avail_w)
            req_h = min(80.0, avail_h)
    else:
        req_w = req_w or (req_h * ratio if ratio else min(120.0, avail_w))
        req_h = req_h or (req_w / ratio if ratio else req_w * 0.6)

    # Auto sizing never upscales a small raster beyond its natural size.
    if natural and block.width_mm is None and block.height_mm is None:
        cap = min(1.0, natural[0] / req_w, natural[1] / req_h)
        req_w *= cap
        req_h *= cap

    # Always fit the printable area (shrink only).
    scale = min(1.0, avail_w / req_w, avail_h / req_h)
    return (round(req_w * scale, 3), round(req_h * scale, 3))


def image_align(align: str, rtl_doc: bool = False) -> str:
    """Resolve an image's alignment to physical ``left``/``center``/``right``."""
    if align in ("auto", "center"):
        return "center"
    if align == "start":
        return "right" if rtl_doc else "left"
    if align == "end":
        return "left" if rtl_doc else "right"
    return align if align in ("left", "right") else "center"
