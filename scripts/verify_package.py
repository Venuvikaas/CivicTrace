"""Offline package verifier skeleton (full checks Phase 11)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", required=True)
    args = ap.parse_args()
    p = Path(args.package)
    if not p.exists():
        print(f"package not found: {p} (expected until Phase 11)")
        return 2
    print(f"verify {p}: NOT IMPLEMENTED until Phase 11")
    return 0


if __name__ == "__main__":
    sys.exit(main())
