"""Documentation site and README link sanity checks."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_mkdocs_nav_targets_exist():
    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    targets = re.findall(r"^\s*-\s+\S[^:]*:\s+([A-Za-z0-9_./-]+\.md)\s*$",
                         config, re.M)
    assert {"index.md", "quickstart.md", "gallery.md", "LAUNCH.md"} <= set(targets)
    for target in targets:
        assert (ROOT / "docs" / target).exists(), target


def test_gallery_images_exist():
    gallery = (ROOT / "docs" / "gallery.md").read_text(encoding="utf-8")
    images = re.findall(r"!\[[^\]]*\]\(([^)]+)\)", gallery)
    assert len(images) >= 4
    for image in images:
        path = ROOT / "docs" / image
        assert path.exists(), image
        assert path.stat().st_size > 1000, image


def test_readme_relative_links_exist():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    missing = []
    for target in re.findall(r"\]\(([^)]+)\)", readme):
        if (target.startswith(("http", "#", "mailto:"))
                or "{{" in target or target in ("url", "path", "img.png")):
            continue
        if not (ROOT / target).exists():
            missing.append(target)
    assert not missing, missing
