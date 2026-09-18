"""Validate required config + file conventions (Phase 0 gate)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_FILES = [
    "compose.yaml",
    "Makefile",
    "pyproject.toml",
    ".env.example",
    "packages/api-client/openapi.json",
]


def main() -> int:
    missing = [f for f in REQUIRED_FILES if not (ROOT / f).exists()]
    if missing:
        print(f"config validation FAILED, missing: {missing}")
        return 1
    if not os.environ.get("DATABASE_URL") and not (ROOT / ".env").exists():
        print("config ok (.env optional, .env.example present)")
    print("config validation ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
