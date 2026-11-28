#!/bin/sh
# One command: set up the venv on first run, then benchmark.
set -e
cd "$(dirname "$0")"
[ -f .venv/.installed ] || { python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && touch .venv/.installed; }
.venv/bin/python bench.py
