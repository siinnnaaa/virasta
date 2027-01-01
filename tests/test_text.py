"""Unit tests for bidi helpers and PDF visual→logical reconstruction."""

from __future__ import annotations

import pytest

from virasta import text as textlib
from virasta.text import (
    detect_direction,
    format_list_number,
    normalize_persian,
    repair_extracted_text,
    segment_runs,
    to_latin_digits,
    to_persian_digits,
    visual_to_logical,
)


class TestListNumbers:
    def test_decimal(self):
        assert format_list_number(3) == "3"
        assert format_list_number(3, "decimal") == "3"
        assert format_list_number(3, "unknown-format") == "3"

    def test_letters(self):
        assert format_list_number(1, "lowerLetter") == "a"
        assert format_list_number(26, "lowerLetter") == "z"
        assert format_list_number(27, "lowerLetter") == "aa"
        assert format_list_number(53, "lowerLetter") == "ba"
        assert format_list_number(3, "upperLetter") == "C"
        assert format_list_number(28, "upperLetter") == "AB"

    def test_roman(self):
        assert format_list_number(4, "lowerRoman") == "iv"
        assert format_list_number(9, "lowerRoman") == "ix"
        assert format_list_number(40, "upperRoman") == "XL"
        assert format_list_number(1994, "upperRoman") == "MCMXCIV"
        assert format_list_number(2024, "lowerRoman") == "mmxxiv"

    def test_numbers_are_one_based(self):
        with pytest.raises(ValueError):
            format_list_number(0)


def visual_chars(text: str, x0: float = 0.0, step: float = 10.0,
                 end: float | None = None):
    """Turn a line written in visual order into glyph-box tuples."""
    chars = [(ch, x0 + i * step, x0 + (i + 1) * step)
             for i, ch in enumerate(text)]
    if end is not None and chars:
        # Stretch the last box to the content edge without moving the glyph.
        ch, cx0, _ = chars[-1]
        chars[-1] = (ch, cx0, end)
    return chars


class TestDirection:
    def test_persian_is_rtl(self):
        assert detect_direction("سلام دنیا") == "rtl"

    def test_english_is_ltr(self):
        assert detect_direction("Hello world") == "ltr"

    def test_default_for_numbers(self):
        assert detect_direction("123 456", default="ltr") == "ltr"
        assert detect_direction("123 456", default="rtl") == "rtl"

    def test_first_strong_wins(self):
        assert detect_direction("123 سلام hello") == "rtl"
        assert detect_direction("123 hello سلام") == "ltr"


class TestSegments:
    def test_mixed_line_splits_at_boundaries(self):
        segs = segment_runs("سلام hello دنیا", base="rtl")
        assert [(s.text, s.rtl) for s in segs] == [
            ("سلام ", True), ("hello", False), (" دنیا", True)
        ]

    def test_empty(self):
        assert segment_runs("") == []


class TestNormalisation:
    def test_arabic_letters_to_persian(self):
        assert normalize_persian("يك") == "یک"
        assert normalize_persian("كتاب") == "کتاب"

    def test_tatweel_removed(self):
        assert normalize_persian("ســـلام") == "سلام"

    def test_persian_digits(self):
        assert normalize_persian("سال 1400", digits="fa") == "سال ۱۴۰۰"
        assert normalize_persian("سال ۱۴۰۰", digits="en") == "سال 1400"

    def test_digits_glued_to_latin_words_stay_latin(self):
        # In a right-to-left line Word would read "۱/M/M" for "M/M/1" and "۳-NS"
        # for "NS-3": digits that belong to a Latin token must not be Persian.
        text = normalize_persian(
            "صف M/M/1، نسخه NS-3، شبکه ۵G و IPv6، آدرس 192.168.1.1. سال 1400 و ساعت 12:30",
            digits="fa")
        assert text == ("صف M/M/1، نسخه NS-3، شبکه 5G و IPv6، آدرس 192.168.1.1. "
                        "سال ۱۴۰۰ و ساعت ۱۲:۳۰")
        assert normalize_persian("فصل 2 و 3GPP", digits="en") == "فصل 2 و 3GPP"

    def test_numbers_next_to_latin_letters_and_units_stay_ascii(self):
        source = ("C۸، SRC۱۰، C۷، C۱۰، Is=۱e−۱۵، ۰٫۳V، ۱۰MHz، "
                  "۱۰۰pF، ۵V، ۲۲۰Ω و ۱۲")
        expected = ("C8، SRC10، C7، C10، Is=1e−15، 0.3V، 10MHz، "
                    "100pF، 5V، 220Ω و ۱۲")
        # Even with no digit policy, mixed Latin/unit tokens go Latin while
        # bare Persian numbers stay untouched.
        assert normalize_persian(source) == expected
        assert normalize_persian(source, digits="fa") == expected
        assert normalize_persian(source, digits="en").endswith(" و 12")
        assert ("\u202a220Ω\u202c"
                in textlib.isolate_rtl_ltr_tokens("۲۲۰Ω"))

    def test_digit_helpers(self):
        assert to_persian_digits("0123456789") == "۰۱۲۳۴۵۶۷۸۹"
        assert to_latin_digits("۰۱۲۳٤٥") == "012345"

    def test_repair_folds_presentation_forms(self):
        # Lam-alef presentation form -> base letters
        assert repair_extracted_text("ﻻ") == "لا"


class TestVisualToLogical:
    def test_pure_rtl(self):
        # "سلام" laid out right-to-left appears as "مالس" left-to-right.
        assert visual_to_logical(visual_chars("مالس"), base="rtl") == "سلام"

    def test_mixed_runs(self):
        # Logical: "این ABC است"; visual: "تسا ABC نیا".
        assert visual_to_logical(visual_chars("تسا ABC نیا"), base="rtl") == \
            "این ABC است"

    def test_ltr_line_untouched(self):
        assert visual_to_logical(visual_chars("Hello world"), base="ltr") == \
            "Hello world"

    def test_zwnj_survives(self):
        # Logical "می‌شود" -> visual "دوش‌یم".
        assert visual_to_logical(visual_chars("دوش‌یم"), base="rtl") == "می‌شود"

    def test_digits_keep_internal_order(self):
        # Logical "اعداد ۱۲۳" -> visual "۱۲۳ دادعا".
        assert visual_to_logical(visual_chars("۱۲۳ دادعا"), base="rtl") == \
            "اعداد ۱۲۳"

    def test_punctuation_is_not_mirrored(self):
        # MuPDF reports logical code points; only the order is visual.
        logical = "پرانتز (داخل پرانتز)"
        assert visual_to_logical(visual_chars("".join(reversed(logical))),
                                 base="rtl") == logical

    def test_alignment_reveals_base_direction(self):
        # A line hugging the left edge is LTR even if it contains Persian.
        chars = visual_chars("Hello", x0=0, step=10)
        assert visual_to_logical(chars, left=0, right=100) == "Hello"

    def test_empty(self):
        assert visual_to_logical([]) == ""


# ---------------------------------------------------------------------------
# Glyph clusters, printed lines and search folding (used by pdf extract / search)
# ---------------------------------------------------------------------------


def box_chars(text, x0=0.0, step=10.0, y0=100.0, y1=112.0):
    """Five-tuples ``(char, x0, y0, x1, y1)``, the shape MuPDF reports."""
    return [(ch, x0 + i * step, y0, x0 + (i + 1) * step, y1)
            for i, ch in enumerate(text)]


def line_text(row):
    return "".join(cl["text"] for cl in row)


class TestVisualClusters:
    def test_five_tuples_carry_their_boxes(self):
        clusters = textlib.visual_clusters(box_chars("مالس"))
        assert line_text(clusters) == "سلام"
        assert [(c["x0"], c["x1"]) for c in clusters] == [
            (30.0, 40.0), (20.0, 30.0), (10.0, 20.0), (0.0, 10.0)]
        assert all(c["y0"] == 100.0 and c["y1"] == 112.0 for c in clusters)
        assert line_text(textlib.visual_clusters(box_chars("۱۲۳ دادعا"))) == "اعداد ۱۲۳"

    def test_lam_alef_ligature_is_one_cluster(self):
        # MuPDF reports the second letter of the ligature with a zero-width box.
        clusters = textlib.visual_clusters([("ا", 40.0, 40.0), ("ل", 40.0, 52.0)])
        assert [(c["text"], c["x0"], c["x1"]) for c in clusters] == [("لا", 40.0, 52.0)]

    def test_lam_alef_whose_halves_both_have_a_box(self):
        # Chrome with a legacy font (B Nazanin) reports both halves with a box,
        # the alef's inside the lam's, in the order alef, lam.  Taken from a
        # real PDF: "لازم بلا" (extraction order = logical order).
        chars = [("ا", 401.5, 100.0, 404.5, 112.0), ("ل", 395.7, 100.0, 404.5, 112.0),
                 ("ز", 391.9, 100.0, 398.7, 112.0), ("م", 387.1, 100.0, 394.9, 112.0),
                 (" ", 384.1, 100.0, 387.1, 112.0),
                 ("ب", 378.9, 100.0, 384.1, 112.0),
                 ("ا", 375.1, 100.0, 378.1, 112.0), ("ل", 369.5, 100.0, 378.1, 112.0)]
        clusters = textlib.visual_clusters(chars)
        assert "".join(c["text"] for c in clusters) == "لازم بلا"
        first = clusters[0]                                  # the rightmost word
        assert (first["text"], first["x0"], first["x1"]) == ("لا", 395.7, 404.5)

    def test_an_alef_next_to_a_lam_is_not_merged(self):
        # "مالی": the alef and the lam are separate letters, side by side.
        chars = [("م", 471.8, 100.0, 475.7, 112.0), ("ا", 469.0, 100.0, 471.8, 112.0),
                 ("ل", 467.1, 100.0, 469.0, 112.0), ("ی", 459.6, 100.0, 467.1, 112.0)]
        assert [c["text"] for c in textlib.visual_clusters(chars)] == list("مالی")

    def test_combining_mark_joins_its_letter(self):
        # Chrome lists a mark right before the letter it belongs to.
        clusters = textlib.visual_clusters([("ً", 2.0, 2.0), ("ا", 0.0, 8.0)])
        assert [(c["text"], c["x0"], c["x1"]) for c in clusters] == [("اً", 0.0, 8.0)]

    def test_empty(self):
        assert textlib.visual_clusters([("", 0.0, 1.0)]) == []


class TestVisualLines:
    def test_objects_on_one_baseline_form_one_line(self):
        # Word writes every change of script as its own text object.
        lines = textlib.visual_lines([box_chars("abc "), box_chars("مالس", x0=40.0)])
        assert [line_text(row) for row in lines] == ["سلام abc"]

    def test_rows_come_top_to_bottom_whatever_the_object_order(self):
        lines = textlib.visual_lines([box_chars("second", y0=140.0, y1=152.0),
                                      box_chars("first")])
        assert [line_text(row) for row in lines] == ["first", "second"]

    def test_mark_in_its_own_object_finds_its_letter(self):
        # Word writes a combining mark as a separate text object, after the base.
        mark = [("ُ", 3.0, 100.0, 3.0, 112.0)]
        assert [line_text(r) for r in textlib.visual_lines([box_chars("ب"), mark])] == ["بُ"]
        # ... and only on the row it sits on.
        lines = textlib.visual_lines(
            [box_chars("ب"), box_chars("ج", y0=140.0, y1=152.0), mark])
        assert [line_text(r) for r in lines] == ["بُ", "ج"]

    def test_space_drawn_under_another_glyph_is_dropped(self):
        dropped = [[(".", 0.0, 100.0, 10.0, 112.0), (" ", 0.0, 100.0, 10.0, 112.0)]]
        assert [line_text(r) for r in textlib.visual_lines(dropped)] == ["."]
        # Mere overlap with a wide (bold) glyph box is not enough.
        kept = [[(".", 4.0, 100.0, 14.0, 112.0), (" ", -2.0, 100.0, 8.0, 112.0)]]
        assert [line_text(r) for r in textlib.visual_lines(kept)] == [" ."]

    def test_nothing(self):
        assert textlib.visual_lines([[], [("", 0.0, 0.0, 0.0, 0.0)]]) == []


class TestEdgeMarker:
    def test_bullet_or_list_number_at_either_end(self):
        def marker(*texts):
            return textlib._edge_marker([{"text": t} for t in texts])
        assert marker("•", "متن") and marker("۱", ")", "متن")
        assert marker("12", ".", "item") and marker("متن", "▪")
        assert not marker("1", "2", "x")          # a number inside the line
        assert not marker("x", "10", ".", "y")
        assert not marker(" ", " ") and not marker("متن", "سطر")


class TestFoldForMatch:
    def test_needles_and_page_text_compare_equal(self):
        fold = textlib.fold_for_match
        assert fold("سال ۱۴۰۰") == fold("سال 1400") == "سال 1400"
        assert fold("كتاب\u200f") == "کتاب"          # Arabic kaf; RLM dropped
        assert fold("a\u202bb") == "ab"              # embedding control dropped
        assert fold("ﻻ") == "لا"                     # presentation form
        assert fold("ســـلام") == "سلام"             # tatweel
        assert fold("Hello\n\tWorld") == "hello world"
        assert fold("a\u200cb") == "a\u200cb"        # ZWNJ is a real character


class TestSmartQuotes:
    def test_english_and_persian_quotes(self):
        assert textlib.smart_quotes('He said "hi" to me') == "He said “hi” to me"
        assert textlib.smart_quotes("'hello' there") == "‘hello’ there"
        assert textlib.smart_quotes('گفت "سلام"') == "گفت «سلام»"

    def test_apostrophe_inside_a_word(self):
        assert textlib.smart_quotes("don't") == "don’t"
        assert textlib.smart_quotes("it's 'so' good") == "it’s ‘so’ good"
        assert textlib.smart_quotes("wasn't 'x' \"y\"") == "wasn’t ‘x’ “y”"

    def test_unbalanced_quotes_are_left_alone(self):
        assert textlib.smart_quotes('one " quote') == 'one " quote'
        assert textlib.smart_quotes("it's 'one") == "it’s 'one"
        assert textlib.smart_quotes("no quotes") == "no quotes"
        assert textlib.smart_quotes("") == ""


class TestSmallHelpers:
    def test_whitespace_and_counts(self):
        assert textlib.collapse_spaces("a\t b\n  c") == "a b\n c"
        assert textlib.word_count(" یک دو \n سه ") == 3
        assert textlib.word_count("") == 0

    def test_direction_helpers(self):
        assert textlib.rtl_ratio("") == 0.0
        assert textlib.rtl_ratio("ab سلام") == pytest.approx(2 / 3)
        assert not textlib.has_rtl("123") and not textlib.has_rtl("۱۲۳")
        assert textlib.has_rtl("س")
        assert textlib.first_strong_direction("123 …") is None
        assert textlib.detect_direction("123", default="rtl") == "rtl"
        assert textlib.detect_direction("123", default="bogus") == "ltr"

    def test_join_latin_units(self):
        join = textlib.join_latin_units
        assert join("۱۰۰ m") == "100m"
        assert join("۱ Gbps") == "1Gbps"
        assert join("۱۰ Mbps–۱ Gbps") == "10Mbps–1Gbps"
        assert join("۱۰–۵۰ m") == "10–50m"
        assert join("تا ۹٫۶ Gbps") == "تا 9.6Gbps"
        assert join("m ۱۰۰") == "100m"
        assert join("802.11 PHY") == "802.11 PHY"
        assert join("RFC ۷۹۱") == "RFC ۷۹۱"
        assert join("ده‌ها km") == "ده‌ها km"
        # Latin-letter tokens keep ASCII digits even in Persian prose.
        assert join("نسل ۶G و ۵G") == "نسل 6G و 5G"
        assert join("شبکه‌های ۶G و 5G-Advanced") == "شبکه‌های 6G و 5G-Advanced"
        assert join("چگالی ۱۰km") == "چگالی 10km"
        assert join("۴G") == "4G"
        assert textlib.to_latin_digits("۹٫۶") == "9.6"

    def test_unicode_superscript_helpers(self):
        assert textlib.to_superscript("6") == "⁶"
        assert textlib.to_superscript("۱۰") == "¹⁰"
        assert textlib.to_subscript("2") == "₂"
        assert textlib.script_segments("10⁶ H₂O") == [
            ("10", "normal"), ("6", "superscript"),
            (" H", "normal"), ("2", "subscript"), ("O", "normal")]
        assert textlib.is_mixed_script("متن English") is True
        assert textlib.is_mixed_script("English only") is False
        assert textlib.latin_script_size(16, 0.9) == 14.5
        assert textlib.latin_script_size(16, 1) == 16

    def test_isolate_rtl_ltr_tokens(self):
        iso = textlib.isolate_rtl_ltr_tokens
        LRE, PDF = "\u202a", "\u202c"
        assert iso("۴۶–۱۵۰۰") == f"{LRE}46–1500{PDF}"
        assert iso("۲۵۵.۲۵۵.۲۵۵.۲۵۲") == f"{LRE}255.255.255.252{PDF}"
        assert iso("/30") == f"{LRE}/30{PDF}"
        assert iso("FCS (CRC-32)") == f"{LRE}FCS (CRC-32){PDF}"
        assert iso("RFC ۷۹۱") == f"{LRE}RFC 791{PDF}"
        assert iso("۱۰۰ m") == f"{LRE}100m{PDF}"
        assert iso("جدول ۱") == "جدول ۱"
        assert iso("گزارش {{name}}") == "گزارش {{name}}"
        assert iso("Sara Smith") == "Sara Smith"

    def test_auto_column_widths(self):
        widths = textlib.auto_column_widths_pct([
            ["معیار", "تعریف", "واحد"],
            ["پهنای باند (Bandwidth)", "بیشترین نرخ انتقال نظری روی رسانه", "bps"],
            ["تأخیر (Latency)", "زمان رسیدن بسته", "ms"],
        ])
        assert len(widths) == 3
        assert sum(widths) == pytest.approx(100.0)
        assert widths[1] > widths[0] > widths[2]
        assert all(w >= 8.0 for w in widths)
        assert textlib.auto_column_widths_pct([]) == []

    def test_character_classes(self):
        assert textlib.is_zwnj("\u200c") and not textlib.is_zwnj("ا")
        assert textlib.is_rtl_char("ش") and not textlib.is_rtl_char("1")
        assert textlib.in_rtl_block("۱") and not textlib.in_rtl_block("1")
        assert textlib.is_persian_letter("پ") and not textlib.is_persian_letter("a")

    def test_controls(self):
        # Bidi controls go; ZWNJ and ZWJ carry meaning in Persian and stay.
        assert textlib.strip_bidi_controls("a\u200fb") == "ab"
        assert textlib.strip_bidi_controls("a\u200cb\u200dc") == "a\u200cb\u200dc"
        with pytest.raises(ValueError):
            textlib.normalize_persian("1", digits="ar")
