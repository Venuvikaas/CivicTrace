"""Portable export/filesystem restore drill using fresh targets and read-only sources.

This does not restore a database or prove row-to-object links. Use the guarded
PostgreSQL drill for those checks. Stores must be passed explicitly; no runtime
environment or default store is selected for backup.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from civictrace.application.export import verify_package_bytes  # noqa: E402
from civictrace.infrastructure.recovery_files import (  # noqa: E402
    copy_objects,
    file_hash,
    inventory,
)


def run(package: Path, *, store: Path | None = None) -> dict[str, Any]:
    if not package.is_file():
        return {
            "pass": False,
            "steps": {"package_present": {"pass": False}},
            "hint": "Build a disposable canonical export first.",
        }
    if not verify_package_bytes(package.read_bytes())["ok"]:
        return {"pass": False, "steps": {"verify_before_backup": {"pass": False}}}
    original_hash = file_hash(package)
    original_store = inventory(store) if store is not None else None
    evidence = Path(tempfile.mkdtemp(prefix="civictrace-portable-restore-"))
    backup = evidence / "backup"
    backup.mkdir()
    import shutil

    backed_package = backup / "canonical.zip"
    shutil.copyfile(package, backed_package)
    if original_store is not None and store is not None:
        copy_objects(store, backup / "store", original_store)
    restored = evidence / "restored"
    restored.mkdir()  # Fresh empty target, never delete the source to simulate loss.
    restored_package = restored / "canonical.zip"
    shutil.copyfile(backed_package, restored_package)
    if original_store is not None:
        copy_objects(backup / "store", restored / "store", original_store)
    restored_hash = file_hash(restored_package)
    steps = {
        "package_present": {"pass": True},
        "verify_before_backup": {"pass": True},
        "restore_byte_identical": {"pass": restored_hash == original_hash},
        "verify_after_restore": {
            "pass": bool(verify_package_bytes(restored_package.read_bytes())["ok"])
        },
        "source_package_unchanged": {"pass": file_hash(package) == original_hash},
    }
    if original_store is not None and store is not None:
        steps["restored_store_identical"] = {
            "pass": inventory(restored / "store") == original_store
        }
        steps["source_store_unchanged"] = {"pass": inventory(store) == original_store}
    result = {
        "steps": steps,
        "pass": all(step["pass"] for step in steps.values()),
        "mode": "export_and_explicit_filesystem" if store is not None else "export_only",
        "package_sha256": restored_hash,
        "restored_package": str(restored_package),
        "objects": len(original_store) if original_store is not None else 0,
        "evidence": str(evidence),
        "limitations": [
            "no database restore or row-to-object proof",
            "not production PITR/S3/KMS acceptance",
            "signature consistency does not establish external signer trust",
        ],
    }
    (evidence / "report.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=ROOT / "build/canonical.zip")
    parser.add_argument(
        "--store", type=Path, help="Explicit source store; source remains read-only"
    )
    parser.add_argument("--json-out", type=Path, default=ROOT / "build/restore.json")
    parser.add_argument("--rebuild-demo", action="store_true")
    parser.add_argument(
        "--unsafe-synthetic-fixtures",
        action="store_true",
        help="Explicitly opt into the demo's frozen unconfined fixture profile",
    )
    args = parser.parse_args()
    report_path = args.json_out.resolve()
    source_store = args.store.resolve() if args.store is not None else None
    if report_path == args.package.resolve() or (
        source_store is not None
        and (report_path == source_store or source_store in report_path.parents)
    ):
        print(json.dumps({"pass": False, "detail": "Report must be separate from source files."}))
        return 1
    try:
        if not args.package.exists() and args.rebuild_demo:
            built = subprocess.run(  # noqa: S603 -- fixed local demo and literal arguments, no shell
                [
                    sys.executable,
                    str(ROOT / "scripts/demo.py"),
                    "--offline",
                    "--profile",
                    "core",
                    "--package",
                    str(args.package),
                    *(["--unsafe-synthetic-fixtures"] if args.unsafe_synthetic_fixtures else []),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
            if built.returncode:
                raise ValueError("disposable_demo_failed")
            if args.store is None:
                args.store = Path(
                    next(
                        line.removeprefix("demo store=")
                        for line in built.stdout.splitlines()
                        if line.startswith("demo store=")
                    )
                )
        summary = run(args.package, store=args.store)
    except Exception:
        summary = {"pass": False, "detail": "Portable restore refused; source files retained."}
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
