"""Display equations keep aspect ratio when constrained by a narrow column."""

from __future__ import annotations

import importlib.util

import pytest

from virasta.html_render import render_html
from virasta.md import markdown_to_spec
from virasta.model import parse_spec

requires_math = pytest.mark.skipif(
    importlib.util.find_spec("matplotlib") is None,
    reason="matplotlib is optional (virasta[math]); without it equations fall "
           "back to plain text")


@requires_math
def test_display_equation_uses_auto_height_when_width_is_set():
    raw, warnings = markdown_to_spec(
        "---\nrtl: true\n---\n\n$$ y = \\frac{a}{b} $$ {#eq-ratio}\n")
    assert not warnings
    spec = parse_spec(raw)
    html = render_html(spec)
    assert "width:" in html and "height:auto" in html
    assert "max-width:100%" in html
    # The old fixed height forced a stretched image in narrow columns.
    assert "width:" in html and "mm;height:" not in html.split("max-width:100%")[0]
