"""Export (or drift-check) the OpenAPI contract for packages/api-client."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.api.main import app  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    spec = app.openapi()
    out = Path(args.out)
    rendered = json.dumps(spec, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not out.exists() or out.read_text() != rendered:
            print("OpenAPI drift detected: run make bootstrap to regenerate.")
            return 1
        print("OpenAPI drift check ok")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rendered)
    print(f"OpenAPI written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
