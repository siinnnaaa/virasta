"""Spec parsing and validation tests."""

from __future__ import annotations

import pytest

from virasta.model import (
    SpecError,
    load_spec,
    parse_spec,
)
from virasta.model import TableBlock, TextBlock


def _spec(*blocks):
    return {"blocks": list(blocks)}


def test_minimal_spec():
    spec = parse_spec(_spec({"type": "paragraph", "text": "hello"}))
    assert len(spec.blocks) == 1
    assert isinstance(spec.blocks[0], TextBlock)
    assert spec.blocks[0].text == "hello"


def test_blocks_required():
    with pytest.raises(SpecError, match="blocks"):
        parse_spec({})
    with pytest.raises(SpecError, match="no content"):
        parse_spec({"blocks": []})


def test_block_shorthand_string():
    spec = parse_spec(_spec("یک خط ساده"))
    assert spec.blocks[0].text == "یک خط ساده"


def test_heading_level_and_style_defaults():
    spec = parse_spec(_spec({"type": "heading", "level": 3, "text": "Title"}))
    block = spec.blocks[0]
    assert block.kind == "heading"
    assert block.level == 3


def test_bad_alignment_rejected():
    with pytest.raises(SpecError, match="align"):
        parse_spec(_spec({"type": "paragraph", "text": "x", "align": "middle"}))


def test_bad_colour_rejected():
    with pytest.raises(SpecError, match="colour"):
        parse_spec(_spec({"type": "paragraph", "text": "x", "color": "red"}))


def test_unknown_block_type_rejected():
    with pytest.raises(SpecError, match="type"):
        parse_spec(_spec({"type": "video"}))


def test_list_expansion():
    spec = parse_spec(_spec({
        "type": "numbers",
        "items": ["one", "two", {"text": "three", "bold": True}],
        "start": 3,
    }))
    assert [b.list_index for b in spec.blocks] == [0, 1, 2]
    assert all(b.list_kind == "number" for b in spec.blocks)
    assert all(b.list_start == 3 for b in spec.blocks)
    assert spec.blocks[2].bold is True
    # Persian list direction is detected from all items together.
    assert spec.blocks[0].direction == "ltr"


def test_persian_list_direction():
    spec = parse_spec(_spec({"type": "bullets", "items": ["یک", "دو"]}))
    assert spec.blocks[0].direction == "rtl"


def test_list_direction_with_formatted_items():
    items = [{"runs": [{"text": "مورد ", "bold": True}, {"text": "مهم"}]},
             {"runs": [{"text": "لینک", "link": "https://x.ir"}]}]
    spec = parse_spec(_spec({"type": "bullets", "items": items}))
    assert [b.direction for b in spec.blocks] == ["rtl", "rtl"]
    spec = parse_spec(_spec({"type": "bullets", "direction": "ltr", "items": items}))
    assert [b.direction for b in spec.blocks] == ["ltr", "ltr"]
    spec = parse_spec(_spec({"type": "bullets",
                             "items": [items[0], {**items[1], "direction": "ltr"}]}))
    assert [b.direction for b in spec.blocks] == ["rtl", "ltr"]


def test_table_widths_and_shape():
    spec = parse_spec(_spec({
        "type": "table",
        "widths_pct": [1, 2, 1],
        "rows": [["a", "b", "c"], ["d", "e", "f"]],
    }))
    table = spec.blocks[0]
    assert isinstance(table, TableBlock)
    assert table.widths_pct == [25.0, 50.0, 25.0]


def test_table_row_width_mismatch():
    with pytest.raises(SpecError, match="expected 2 cells"):
        parse_spec(_spec({"type": "table", "rows": [["a", "b"], ["c"]]}))


def test_table_cell_objects():
    spec = parse_spec(_spec({
        "type": "table",
        "rows": [[{"text": "a"}, {"text": "b"}]],
    }))
    assert spec.blocks[0].rows == [["a", "b"]]


def test_page_size_and_orientation():
    spec = parse_spec({
        "page": {"size": "A4", "orientation": "landscape"},
        "blocks": [{"type": "paragraph", "text": "x"}],
    })
    assert spec.page.width_mm > spec.page.height_mm
    assert (round(spec.page.width_mm), round(spec.page.height_mm)) == (297, 210)


def test_page_margins_number_and_object():
    spec = parse_spec({
        "page": {"margins_mm": 10},
        "blocks": [{"type": "paragraph", "text": "x"}],
    })
    assert spec.page.margins.top == 10
    spec = parse_spec({
        "page": {"margins_mm": {"top": 1, "bottom": 2}},
        "blocks": [{"type": "paragraph", "text": "x"}],
    })
    assert (spec.page.margins.top, spec.page.margins.bottom) == (1, 2)


def test_page_numbers_format_requires_page_token():
    with pytest.raises(SpecError, match="page"):
        parse_spec({
            "page_numbers": {"format": "page {total}"},
            "blocks": [{"type": "paragraph", "text": "x"}],
        })


def test_normalization_digits():
    spec = parse_spec({
        "normalize": {"digits": "fa"},
        "blocks": [{"type": "paragraph", "text": "year 1400"}],
    })
    assert "۱۴۰۰" in spec.blocks[0].text


def test_image_requires_path_or_data():
    with pytest.raises(SpecError, match="path"):
        parse_spec(_spec({"type": "image"}))
    with pytest.raises(SpecError, match="not found"):
        parse_spec(_spec({"type": "image", "path": "does-not-exist.png"}))


def test_image_relative_to_spec_dir(examples_dir):
    spec = parse_spec(
        {"blocks": [{"type": "image", "path": "assets/sample.png"}]},
        source_dir=examples_dir,
    )
    assert spec.blocks[0].path.endswith("sample.png")


def test_load_example(examples_dir):
    spec = load_spec(examples_dir / "fa_report.json")
    assert spec.page.rtl is True
    assert spec.page_numbers is not None
    assert spec.page_numbers.enabled is True
    assert spec.header is not None and spec.footer is not None
    assert any(isinstance(b, TableBlock) for b in spec.blocks)
    assert "گزارش" in spec.meta["title"]


def test_load_spec_missing_file(tmp_path):
    with pytest.raises(SpecError, match="no such file"):
        load_spec(tmp_path / "nope.json")


# ---------------------------------------------------------------------------
# Lists, headers and page numbers
# ---------------------------------------------------------------------------


def test_list_first_flag_marks_the_first_item():
    spec = parse_spec(_spec({"type": "numbers", "items": ["a", "b"], "start": 3}))
    assert [b.list_first for b in spec.blocks] == [True, False]
    assert [b.list_start for b in spec.blocks] == [3, 3]


@pytest.mark.parametrize("value,expected", [
    ("lowerLetter", "lowerLetter"), ("lower-letter", "lowerLetter"),
    ("UPPER_ROMAN", "upperRoman"), ("decimal", "decimal"),
])
def test_list_number_formats(value, expected):
    spec = parse_spec(_spec({"type": "numbers", "items": ["x"], "format": value}))
    assert spec.blocks[0].list_format == expected
    spec = parse_spec(_spec({"type": "paragraph", "text": "x",
                             "list": {"kind": "number", "format": value}}))
    assert spec.blocks[0].list_format == expected


def test_bad_list_format_rejected():
    with pytest.raises(SpecError, match="format"):
        parse_spec(_spec({"type": "numbers", "items": ["x"], "format": "decimalDash"}))


def test_list_first_on_paragraph_items():
    spec = parse_spec({"blocks": [
        {"type": "paragraph", "text": "one", "list": {"kind": "number", "first": True}},
        {"type": "paragraph", "text": "two", "list": {"kind": "number"}},
    ]})
    assert [b.list_first for b in spec.blocks] == [True, False]


def test_page_numbers_direction():
    spec = parse_spec({
        "page_numbers": {"format": "{page}", "direction": "rtl"},
        "blocks": [{"type": "paragraph", "text": "x"}],
    })
    assert spec.page_numbers.direction == "rtl"
    with pytest.raises(SpecError, match="direction"):
        parse_spec({
            "page_numbers": {"format": "{page}", "direction": "sideways"},
            "blocks": [{"type": "paragraph", "text": "x"}],
        })


def test_header_lines_with_formatting():
    spec = parse_spec({
        "header": {"lines": [
            "plain",
            {"text": "left", "align": "left", "size_pt": 7, "color": "#ff0000",
             "bold": True},
            {"runs": [{"text": "a"}, {"text": "b", "italic": True}], "underline": True},
        ]},
        "footer": {"text": "whole footer is bold", "bold": True},
        "blocks": [{"type": "paragraph", "text": "x"}],
    })
    lines = spec.header.resolved_lines()
    assert [line.text for line in lines] == ["plain", "left", "ab"]
    assert lines[1].align == "left"
    assert lines[1].size_pt == 7.0
    assert lines[1].color == "ff0000"
    # Line-level flags reach the runs instead of being dropped.
    assert lines[1].runs[0].bold is True
    assert [r.italic for r in lines[2].runs] == [False, True]
    assert all(r.underline for r in lines[2].runs)
    assert spec.footer.resolved_lines()[0].runs[0].bold is True


def test_defaults_list_numbering_mode():
    spec = parse_spec({"defaults": {"list_numbering": "native"},
                       "blocks": [{"type": "paragraph", "text": "x"}]})
    assert spec.defaults.list_numbering == "native"
    with pytest.raises(SpecError, match="list_numbering"):
        parse_spec({"defaults": {"list_numbering": "magic"},
                    "blocks": [{"type": "paragraph", "text": "x"}]})
