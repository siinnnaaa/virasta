#!/usr/bin/env python
"""Entry point: python wp.py <command> ..."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from virasta.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
