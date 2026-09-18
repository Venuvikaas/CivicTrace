"""Canonical demo placeholder (full workflow lands Phase 12)."""

from __future__ import annotations

import argparse


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--profile", default="core")
    args = ap.parse_args()
    print(f"demo Phase 0: profile={args.profile} offline={args.offline}")
    print("canonical quantity-variance workflow: NOT IMPLEMENTED until Phases 1-12.")


if __name__ == "__main__":
    main()
