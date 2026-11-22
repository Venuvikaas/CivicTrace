"""Validate image-bound Trivy/CycloneDX inventories without hiding any findings.

Reads existing local JSON only; never pulls, starts or signs an image. Passing this
inventory/remediation check is not independent review or production acceptance.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


class InventoryError(ValueError):
    pass


def _name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def evaluate(
    report: dict[str, Any], sbom: dict[str, Any], image: str, required: dict[str, str]
) -> dict[str, Any]:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise InventoryError("immutable_image_required")
    identity = report.get("Metadata", {}).get("ImageID", "")
    if report.get("SchemaVersion") != 2 or identity.removeprefix("sha256:") != image[7:]:
        raise InventoryError("report_image_mismatch")
    if sbom.get("bomFormat") != "CycloneDX" or not sbom.get("components"):
        raise InventoryError("sbom_inventory_missing")
    sbom_ids = {
        item.get("value")
        for item in sbom.get("metadata", {}).get("component", {}).get("properties", [])
        if item.get("name") == "aquasecurity:trivy:ImageID"
    }
    if sbom_ids != {image}:
        raise InventoryError("sbom_image_mismatch")
    packages: set[tuple[str, str]] = set()
    types: Counter[str] = Counter()
    severities: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    fixable = 0
    results = report.get("Results", [])
    if not results:
        raise InventoryError("report_inventory_missing")
    for result in results:
        kind = result.get("Type", "unknown")
        for package in result.get("Packages", []) or []:
            packages.add((_name(package["Name"]), package["Version"]))
            types[kind] += 1
        for finding in result.get("Vulnerabilities", []) or []:
            severity = finding.get("Severity", "UNKNOWN")
            if severity not in {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"}:
                raise InventoryError("unknown_severity")
            severities[severity] += 1
            statuses[finding.get("Status", "unknown")] += 1
            if severity in {"HIGH", "CRITICAL"} and finding.get("FixedVersion"):
                fixable += 1
    if not packages:
        raise InventoryError("report_inventory_missing")
    components = {
        (_name(component["name"]), component["version"])
        for component in sbom["components"]
        if "name" in component and "version" in component
    }
    expected = {(_name(name), version) for name, version in required.items()}
    if not expected <= packages or not expected <= components:
        raise InventoryError("required_package_coverage_missing")
    return {
        "schema": "civictrace-image-inventory-v1",
        "image": image,
        "required_packages_present_in_report_and_sbom": True,
        "package_records_by_type": dict(sorted(types.items())),
        "sbom_components": len(sbom["components"]),
        "raw_severity_counts": dict(sorted(severities.items())),
        "raw_status_counts": dict(sorted(statuses.items())),
        "fixable_high_critical": fixable,
        "no_fixable_high_critical": fixable == 0,
        "raw_high_critical": severities["HIGH"] + severities["CRITICAL"],
        "findings_suppressed_by_this_validator": 0,
        "independent_security_review": False,
        "production_acceptance": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--sbom", type=Path, required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--required-package", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--require-no-fixable-high", action="store_true")
    parser.add_argument("--require-no-high", action="store_true")
    args = parser.parse_args()
    required = {}
    for item in args.required_package:
        name, separator, version = item.partition("=")
        if not name or not separator or not version or name in required:
            parser.error("Each required package must have a unique name=version")
        required[name] = version
    try:
        result = evaluate(
            json.loads(args.report.read_text(encoding="utf-8")),
            json.loads(args.sbom.read_text(encoding="utf-8")),
            args.image,
            required,
        )
    except (InventoryError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        parser.exit(2, "Image-bound inventory validation failed\n")
    # Exclusive output refuses overwrites, including existing symlinks and inputs.
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(json.dumps(result))
    return int(
        (args.require_no_fixable_high and result["fixable_high_critical"] > 0)
        or (args.require_no_high and result["raw_high_critical"] > 0)
    )


if __name__ == "__main__":
    raise SystemExit(main())
