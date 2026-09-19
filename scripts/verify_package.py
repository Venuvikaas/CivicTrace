"""Offline evidence-package verifier: `python scripts/verify_package.py
--package build/canonical.zip`.

No database, no network, no model. Checks ZIP safety, manifest hashes,
snapshot digest, schema, Ed25519 signature, citation-target existence,
source lineage, computation digest replay, correction linkage and redaction
rescan. Asserts integrity only — never claim truth.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from civictrace.application.export import verify_package_bytes


def main() -> int:
    ap = argparse.ArgumentParser(prog="civictrace verify")
    ap.add_argument("--package", required=True)
    args = ap.parse_args()
    path = Path(args.package)
    if not path.exists():
        print(f"package not found: {path}")
        return 2
    result = verify_package_bytes(path.read_bytes())
    print(f"civictrace verify {path}")
    for check in result["checks"]:
        mark = "ok  " if check["pass"] else "FAIL"
        detail = f" — {check['detail']}" if check.get("detail") else ""
        print(f"  [{mark}] {check['name']}{detail}")
    for warning in result.get("warnings", []):
        print(f"  [warn] {warning}")
    print(f"  {result['disclaimer']}")
    if result["ok"]:
        print("VERIFIED: package integrity holds")
        return 0
    print("FAILED: " + "; ".join(result["errors"]))
    return 1


if __name__ == "__main__":
    sys.exit(main())
