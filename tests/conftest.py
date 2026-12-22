"""Shared fixtures for the virasta test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EXAMPLES = ROOT / "examples"


@pytest.fixture(scope="session")
def examples_dir() -> Path:
    return EXAMPLES


@pytest.fixture()
def sample_spec(examples_dir: Path) -> dict:
    import json

    return json.loads((examples_dir / "fa_report.json").read_text(encoding="utf-8"))
