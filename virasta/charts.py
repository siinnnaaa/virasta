"""Data charts (bar / line / pie) rendered with optional matplotlib.

Charts are data-driven figures: Markdown fenced ``chart`` blocks or JSON
``{"type": "chart", "chart": "bar", "labels": [...], "series": [...]}`` blocks
are rendered to a cached PNG before the normal image pipeline numbers them
and places captions/alt text.  matplotlib is an optional dependency (the
``virasta[math]`` extra); without it the caller falls back to a data table
with a warning.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path


def _chart_dir() -> Path:
    directory = Path(tempfile.gettempdir()) / "virasta-charts"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def render_chart_png(chart_type: str, labels: list[str],
                     series: list[dict], *, title: str | None = None,
                     x_label: str | None = None, y_label: str | None = None,
                     width_in: float = 6.2, height_in: float = 3.7,
                     dpi: int = 200) -> tuple[str, float, float]:
    """Render a chart PNG; return ``(path, width_mm, height_mm)``.

    Raises ``ImportError`` when matplotlib is not installed.
    """
    key_data = {
        "type": chart_type, "labels": labels, "series": series,
        "title": title, "x": x_label, "y": y_label,
        "w": width_in, "h": height_in, "dpi": dpi,
    }
    key = hashlib.sha256(
        json.dumps(key_data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:24]
    out = _chart_dir() / f"chart-{key}.png"
    if not out.exists():
        import matplotlib
        matplotlib.use("Agg", force=False)
        from matplotlib import font_manager
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        # Use the bundled Persian font when matplotlib can find it.  (B Nazanin
        # lacks Latin glyphs, so charts keep Vazirmatn for mixed labels.)
        font_path = Path(__file__).parent / "fonts" / "Vazirmatn-Regular.ttf"
        if font_path.exists():
            try:
                font_manager.fontManager.addfont(str(font_path))
                matplotlib.rcParams["font.family"] = "Vazirmatn"
            except Exception:  # pragma: no cover - font manager quirks
                pass
        matplotlib.rcParams["axes.unicode_minus"] = False

        fig = Figure(figsize=(width_in, height_in), dpi=dpi)
        FigureCanvasAgg(fig)
        fig.patch.set_facecolor("white")
        ax = fig.add_subplot(111)
        colors = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed",
                  "#0891b2", "#be185d", "#4b5563"]
        names = [s.get("name") or "" for s in series]
        if chart_type == "pie":
            values = [float(v) for v in series[0]["values"]]
            ax.pie(values, labels=labels, autopct="%1.0f%%",
                   colors=colors[:len(labels)], startangle=90)
            ax.axis("equal")
        elif chart_type == "line":
            xs = list(range(len(labels)))
            for i, s in enumerate(series):
                ax.plot(xs, [float(v) for v in s["values"]], marker="o",
                        linewidth=2.0, color=colors[i % len(colors)],
                        label=names[i] or None)
            ax.set_xticks(xs)
            ax.set_xticklabels(labels)
            ax.grid(True, axis="y", alpha=0.3)
        else:  # bar
            n = max(len(series), 1)
            width = 0.8 / n
            xs = list(range(len(labels)))
            for i, s in enumerate(series):
                offsets = [x - 0.4 + width * (i + 0.5) for x in xs]
                ax.bar(offsets, [float(v) for v in s["values"]], width=width,
                       color=colors[i % len(colors)],
                       label=names[i] or None)
            ax.set_xticks(xs)
            ax.set_xticklabels(labels)
            ax.grid(True, axis="y", alpha=0.3)
        if any(names) and chart_type != "pie":
            ax.legend(frameon=False)
        if y_label and chart_type != "pie":
            ax.set_ylabel(y_label)
        if x_label and chart_type != "pie":
            ax.set_xlabel(x_label)
        if title:
            ax.set_title(title)
        fig.tight_layout()
        tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp.png")
        try:
            fig.savefig(str(tmp), dpi=dpi, facecolor="white", bbox_inches="tight",
                        pad_inches=0.08)
            os.replace(tmp, out)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
    from PIL import Image

    with Image.open(out) as im:
        width_px, height_px = im.size
        dpi_x = im.info.get("dpi", (dpi, dpi))[0] or dpi
        dpi_y = im.info.get("dpi", (dpi, dpi))[1] or dpi
    return (str(out), width_px / float(dpi_x) * 25.4,
            height_px / float(dpi_y) * 25.4)


def chart_table_rows(labels: list[str], series: list[dict]) -> list[list[str]]:
    """Tabular fallback when matplotlib is unavailable."""
    def num(value) -> str:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        return str(int(number)) if number == int(number) else f"{number:g}"

    rows = [[""] + [str(label) for label in labels]]
    for s in series:
        name = str(s.get("name") or "مقدار")
        rows.append([name] + [num(v) for v in s["values"]])
    return rows
