"""Ready-made document style presets (academic article / thesis standards).

A preset is a bundle of page geometry, typography, numbering and citation
defaults.  Use ``style: ieee`` in Markdown front matter or ``"style": "ieee"``
in a JSON spec; any explicit key in the document overrides the preset.
"""

from __future__ import annotations

import copy
from typing import Any

from .model import SpecError

STYLES: dict[str, dict[str, Any]] = {
    "ieee": {
        "page": {"size": "letter", "margins_mm": {"top": 20, "bottom": 20,
                                                   "left": 20, "right": 20},
                 "rtl": False},
        "defaults": {"font": "Times New Roman", "size_pt": 10,
                     "line_spacing": 1.0},
        "labels": {"figure": "Fig. {n}", "table": "TABLE {n}",
                   "equation": "({n})", "references": "References"},
        "citation_style": "numeric",
        "heading_numbers": True,
        "bookmarks": True,
    },
    "persian-journal": {
        "page": {"size": "A4", "margins_mm": {"top": 22, "bottom": 22,
                                               "left": 25, "right": 25},
                 "rtl": True},
        "defaults": {"size_pt": 12, "line_spacing": 1.4},
        "labels": {"figure": "شکل {n}", "table": "جدول {n}",
                   "equation": "معادله {n}", "references": "مراجع"},
        "citation_style": "numeric",
        "heading_numbers": True,
        "bookmarks": True,
    },
    "journal": {
        "page": {"size": "A4", "margins_mm": {"top": 18, "bottom": 18,
                                               "left": 18, "right": 18},
                 "rtl": True, "columns": 2, "column_gap_mm": 6},
        "defaults": {"size_pt": 10, "line_spacing": 1.25},
        "labels": {"figure": "شکل {n}", "table": "جدول {n}",
                   "equation": "معادله {n}", "references": "مراجع"},
        "citation_style": "numeric",
        "heading_numbers": True,
        "bookmarks": True,
    },
    "thesis": {
        "page": {"size": "A4", "margins_mm": {"top": 25, "bottom": 25,
                                               "left": 25, "right": 25},
                 "rtl": True},
        "defaults": {"size_pt": 12, "line_spacing": 1.5},
        "labels": {"figure": "شکل {n}", "table": "جدول {n}",
                   "equation": "معادله {n}", "references": "مراجع"},
        "citation_style": "numeric",
        "page_numbers": {"enabled": True, "format": "صفحه {page} از {total}",
                         "digits": "fa"},
        "toc": True,
        "heading_numbers": True,
        "list_of_figures": True,
        "list_of_tables": True,
        "bookmarks": True,
    },
}


def apply_style(spec: dict, name: str) -> None:
    """Merge preset *name* into *spec* in place; explicit keys win."""
    key = str(name).strip().lower()
    if key not in STYLES:
        raise SpecError(f"unknown style {name!r}; choose from "
                        f"{', '.join(sorted(STYLES))}", "style")
    preset = copy.deepcopy(STYLES[key])
    for group in ("page", "defaults", "labels"):
        if group in preset:
            spec[group] = {**preset[group], **(spec.get(group) or {})}
    for key, value in preset.items():
        if key not in ("page", "defaults", "labels"):
            spec.setdefault(key, value)
