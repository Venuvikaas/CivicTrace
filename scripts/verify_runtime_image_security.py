"""Fresh offline vulnerability acquisition from a verified image archive.

Requires independently pinned scanner and advisory-record hashes. Existing report
JSON is never accepted as scan input. Exit 0 means the fixed live scan reported no
HIGH/CRITICAL finding; it grants neither independent nor production approval.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.verify_image_inventory import InventoryError, evaluate  # noqa:E402


class ScanError(ValueError):
    pass


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_file(path: Path, expected: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", expected) or path.is_symlink() or not path.is_file():
        raise ScanError("regular_pinned_file_required")
    if digest(path) != expected:
        raise ScanError("pinned_file_digest_mismatch")
    return path.resolve(strict=True)


def archive_identity(path: Path, image: str) -> None:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ScanError("immutable_image_required")
    with tarfile.open(path, "r:") as package:
        names = [member.name for member in package.getmembers()]
        if len(names) != len(set(names)):
            raise ScanError("duplicate_archive_members")

        def member(name: str) -> Any:
            reference = PurePosixPath(name)
            if reference.is_absolute() or ".." in reference.parts:
                raise ScanError("invalid_archive_reference")
            entry = package.getmember(name)
            if not entry.isfile():
                raise ScanError("regular_archive_member_required")
            return entry

        def metadata(name: str) -> Any:
            entry = member(name)
            if entry.size > 262144:
                raise ScanError("oversized_archive_metadata")
            stream = package.extractfile(entry)
            assert stream is not None
            return stream.read()

        manifest = json.loads(metadata("manifest.json"))
        if len(manifest) != 1:
            raise ScanError("single_image_archive_required")
        config = metadata(manifest[0]["Config"])
        if hashlib.sha256(config).hexdigest() != image[7:]:
            raise ScanError("archive_image_mismatch")
        expected = json.loads(config)["rootfs"]["diff_ids"]
        layers = manifest[0]["Layers"]
        if not layers or len(layers) != len(expected):
            raise ScanError("archive_layers_missing")
        for name, difference in zip(layers, expected, strict=True):
            stream = package.extractfile(member(name))
            assert stream is not None
            layer_hash = hashlib.sha256()
            while block := stream.read(1024 * 1024):
                layer_hash.update(block)
            if "sha256:" + layer_hash.hexdigest() != difference:
                raise ScanError("archive_layer_digest_mismatch")


def database(cache: Path, record: Path, expected: str) -> dict[str, Any]:
    record = checked_file(record, expected)
    value = json.loads(record.read_text(encoding="utf-8"))
    checked_file(cache / "db/trivy.db", value["sha256"])
    metadata = cache / "db/metadata.json"
    if metadata.is_symlink() or json.loads(metadata.read_text()) != value["metadata"]:
        raise ScanError("database_metadata_mismatch")
    updated = dt.datetime.fromisoformat(value["metadata"]["UpdatedAt"].replace("Z", "+00:00"))
    age = (dt.datetime.now(dt.UTC) - updated).total_seconds() / 3600
    if value["metadata"]["Version"] != 2 or not -1 <= age <= 72:
        raise ScanError("current_advisory_database_required")
    return dict(value)


def acquire(args: argparse.Namespace) -> int:
    scanner = checked_file(args.scanner, args.scanner_sha256)
    archive = checked_file(args.archive, args.archive_sha256)
    archive_identity(archive, args.image)
    cache = args.cache.resolve(strict=True)
    db = database(cache, args.database_record, args.database_record_sha256)
    required = dict(item.split("=", 1) for item in args.required_package)
    if args.output.is_symlink() or args.output.exists():
        raise ScanError("fresh_output_directory_required")
    output = args.output.resolve()
    output.mkdir(mode=0o700)  # Exclusive: never reuse existing reports/config/HOME.
    for name in ("home", "tmp", "xdg"):
        (output / name).mkdir(mode=0o700)
    # Copy only pinned advisory data. Never trust supplied image-analysis caches.
    scan_cache = output / "cache"
    scan_database = scan_cache / "db"
    scan_database.mkdir(mode=0o700, parents=True)
    shutil.copyfile(cache / "db/trivy.db", scan_database / "trivy.db")
    (scan_database / "trivy.db").chmod(0o600)
    (scan_database / "metadata.json").write_text(json.dumps(db["metadata"]), encoding="utf-8")
    (scan_database / "metadata.json").chmod(0o600)
    database(scan_cache, args.database_record, args.database_record_sha256)
    environment = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(output / "home"),
        "XDG_CONFIG_HOME": str(output / "xdg"),
        "TMPDIR": str(output / "tmp"),
        "LANG": "C.UTF-8",
        "GOMAXPROCS": "2",
    }
    report = output / "scan.json"
    sbom = output / "sbom.cdx.json"
    policy = [
        "--scanners",
        "vuln",
        "--pkg-types",
        "os,library",
        "--severity",
        "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL",
        "--ignore-unfixed=false",
        "--ignore-status",
        "",
        "--ignorefile",
        "",
        "--ignore-policy",
        "",
        "--vex",
        "",
        "--sbom-sources",
        "",
        "--list-all-pkgs=true",
        "--skip-db-update",
        "--skip-java-db-update",
        "--offline-scan",
        "--skip-version-check",
        "--disable-telemetry",
        "--parallel",
        "1",
        "--timeout",
        "10m",
        "--no-progress",
    ]
    command = [
        str(scanner),
        "--config",
        "",
        "--cache-dir",
        str(scan_cache),
        "image",
        "--input",
        str(archive),
        "--format",
        "json",
        "--output",
        str(report),
        *policy,
    ]
    with (output / "acquisition.log").open("x", encoding="utf-8") as log:
        subprocess.run(  # noqa:S603 -- pinned scanner/fixed policy
            command,
            cwd=output,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=650,
            check=True,
        )
        subprocess.run(  # noqa:S603 -- pinned converter
            [
                str(scanner),
                "--config",
                "",
                "convert",
                "--format",
                "cyclonedx",
                "--output",
                str(sbom),
                str(report),
            ],
            cwd=output,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=90,
            check=True,
        )
    scanned = json.loads(report.read_text(encoding="utf-8"))
    result = evaluate(scanned, json.loads(sbom.read_text(encoding="utf-8")), args.image, required)
    observed = {kind for kind, count in result["package_records_by_type"].items() if count}
    if not set(args.required_type) <= observed:
        raise ScanError("required_package_type_coverage_missing")
    # Check both pinned inputs again; the scanner is forbidden to update the advisory DB.
    checked_file(scanner, args.scanner_sha256)
    database(scan_cache, args.database_record, args.database_record_sha256)
    result.update(
        schema="civictrace-fresh-image-vulnerability-gate-v1",
        scope="fresh_fixed_policy_vulnerability_acquisition",
        vulnerability_acquisition_verified=True,
        scanner_sha256=args.scanner_sha256,
        archive_sha256=args.archive_sha256,
        archive_layers_verified=True,
        fresh_private_analysis_cache=True,
        advisory_database_sha256=db["sha256"],
        advisory_record_sha256=args.database_record_sha256,
        fixed_policy=policy,
        report_sha256=digest(report),
        sbom_sha256=digest(sbom),
        local_no_high_critical_passed=result["raw_high_critical_reported"] == 0,
        receipt_is_offline_approval=False,
    )
    (output / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
    return int(result["raw_high_critical_reported"] > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("scanner", "archive", "cache", "database-record", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("scanner-sha256", "archive-sha256", "database-record-sha256", "image"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--required-type", action="append", required=True)
    parser.add_argument("--required-package", action="append", default=[])
    args = parser.parse_args()
    if sys.platform != "linux" or os.getuid() == 0:
        parser.exit(2, "Reviewed non-root Linux scanner runtime required\n")
    try:
        return acquire(args)
    except (
        ScanError,
        InventoryError,
        OSError,
        KeyError,
        TypeError,
        AttributeError,
        ValueError,
        tarfile.TarError,
        subprocess.SubprocessError,
    ):
        parser.exit(2, "Fresh vulnerability acquisition failed; no security pass granted\n")


if __name__ == "__main__":
    raise SystemExit(main())
