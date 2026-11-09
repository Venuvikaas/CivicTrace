"""Offline disclosure-v2 verifier. Exit 0 trusted, 3 consistent/untrusted, 1 invalid."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from civictrace.domain.package_integrity import (
    DISCLAIMER,
    load_trust_policy,
    read_package,
    verify_package_bytes,
)
from civictrace.infrastructure.processing_runner import package_inflate


def main() -> int:
    ap = argparse.ArgumentParser(prog="civictrace verify")
    ap.add_argument("--package", required=True)
    ap.add_argument("--trust-policy", help="external operator trust-policy JSON file")
    ap.add_argument("--json", action="store_true", help="structured verdict")
    args = ap.parse_args()
    try:
        policy = load_trust_policy(args.trust_policy) if args.trust_policy else None
        result = verify_package_bytes(
            read_package(args.package), trust_policy=policy, inflate=package_inflate
        )
    except ValueError as exc:
        result = {
            "ok": False,
            "status": "invalid",
            "trusted": False,
            "signer": {"signer_id": "", "key_id": "", "fingerprint": ""},
            "checks": [],
            "errors": [str(exc)],
            "warnings": [],
            "disclaimer": DISCLAIMER,
        }
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(result["status"])
        for check in result["checks"]:
            print(f"  [{'ok' if check['pass'] else 'FAIL'}] {check['name']}")
        for code in result["errors"] + result["warnings"]:
            print(f"  {code}")
        print(result["disclaimer"])
    return {"trusted_signer": 0, "cryptographically_consistent": 3, "invalid": 1}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
