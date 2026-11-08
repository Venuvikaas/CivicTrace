"""Generate/check the trusted v2 schema copy; no application, DB or network boot."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from civictrace.domain.package_contract import SCHEMA_DOCUMENT  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    out = args.out.resolve()
    if out != ROOT / "packages/schemas/disclosure-v2.schema.json" or not out.parent.is_dir():
        parser.error("Output must be packages/schemas/disclosure-v2.schema.json in this checkout")
    rendered = json.dumps(SCHEMA_DOCUMENT, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    if args.check:
        if not out.is_file() or out.read_text(encoding="utf8") != rendered:
            print("Disclosure schema drift detected")
            return 1
        print("Disclosure schema drift check ok")
        return 0
    out.write_text(rendered, encoding="utf8")
    print("Disclosure v2 schema generated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
