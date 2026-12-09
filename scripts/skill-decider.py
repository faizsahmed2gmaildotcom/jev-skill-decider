#!/usr/bin/env python3
"""CLI wrapper for the plugin's importable decider."""
from _skill_common import ensure_hermes

ensure_hermes()  # settings live in Hermes; re-exec under its python or explain why not

from skill_decider import main

if __name__ == "__main__":
    raise SystemExit(main())
