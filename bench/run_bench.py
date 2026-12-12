#!/usr/bin/env python3
"""Thin benchmark wrapper: forwards to ``mycelium bench``.

Usage:
    python3 bench/run_bench.py            # print averaged JSON (3 x 5 seeds)
    python3 bench/run_bench.py --write    # also write bench/results.json

All logic (including refusing with exit 2 if the core is absent, rather
than fabricating numbers) lives in ``mycelium/cli.py``.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mycelium.cli import main

if __name__ == "__main__":
    sys.exit(main(["bench", *sys.argv[1:]]))
