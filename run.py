#!/usr/bin/env python3
"""Convenience entry point: `python3 run.py --case ... --out ...`.

Exists so the skill can be invoked without knowing the internal layout: the real entry
point is scripts/viz_pipeline.py, and run.py only forwards to it. Works from any working
directory because it resolves the package relative to this file, not to os.getcwd().

    python3 /skills/weekly-skill/run.py --case /input/case.json --out /app/output
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from scripts.viz_pipeline import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
