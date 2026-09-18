"""Evaluation harness entrypoint (Phase 0: validates empty dataset + schemas)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="")
    ap.add_argument("--split", default="dev")
    args = ap.parse_args()
    schema = json.loads((HERE / "schema" / "dataset.schema.json").read_text())
    if "required" not in schema:
        print("dataset schema must declare required fields", file=sys.stderr)
        return 1
    print(f"evals baseline ok: tasks=[{args.tasks}] split={args.split} datasets=0 (Phase 0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
