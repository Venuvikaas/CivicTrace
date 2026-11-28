"""Prevent clean-image relabeling, silent coverage gaps and finding suppression."""

from __future__ import annotations

import copy

import pytest

from scripts.verify_image_inventory import InventoryError, evaluate

IMAGE = "sha256:" + "1" * 64


@pytest.fixture
def documents():
    return (
        {
            "SchemaVersion": 2,
            "Metadata": {"ImageID": IMAGE},
            "Results": [{"Type": "node-pkg", "Packages": [{"Name": "next", "Version": "16.4.6"}]}],
        },
        {
            "bomFormat": "CycloneDX",
            "metadata": {
                "component": {
                    "properties": [{"name": "aquasecurity:trivy:ImageID", "value": IMAGE}]
                }
            },
            "components": [{"name": "next", "version": "16.4.6"}],
        },
    )


def test_report_for_a_different_image_cannot_be_relabelled(documents):
    report, sbom = documents
    with pytest.raises(InventoryError, match="report_image_mismatch"):
        evaluate(report, sbom, "sha256:" + "2" * 64, {"next": "16.4.6"})


@pytest.mark.parametrize("target", ["report", "sbom"])
def test_required_runtime_package_must_appear_in_both_inventories(documents, target):
    report, sbom = documents
    if target == "report":
        report["Results"][0]["Packages"][0]["Name"] = "unrelated"
    else:
        sbom["components"][0]["version"] = "16.0.0"
    with pytest.raises(InventoryError, match="required_package_coverage_missing"):
        evaluate(report, sbom, IMAGE, {"next": "16.4.6"})


@pytest.mark.parametrize("epoch, prefix", [(0, ""), (1, "1:")])
def test_debian_revision_and_epoch_match_the_exact_sbom_version(documents, epoch, prefix):
    report, sbom = documents
    package = {"Name": "libpam0g", "Version": "1.5.2", "Release": "6+deb12u3"}
    if epoch:
        package["Epoch"] = epoch
    report["Results"][0] = {"Type": "debian", "Packages": [package]}
    version = prefix + "1.5.2-6+deb12u3"
    sbom["components"][0] = {"name": "libpam0g", "version": version}

    result = evaluate(report, sbom, IMAGE, {"libpam0g": version})
    assert result["required_packages_present_in_report_and_sbom"] is True

    package["Release"] = "6+deb12u2"
    with pytest.raises(InventoryError, match="required_package_coverage_missing"):
        evaluate(report, sbom, IMAGE, {"libpam0g": version})


def test_empty_detection_is_not_a_clean_scan(documents):
    report, sbom = documents
    report["Results"] = []
    with pytest.raises(InventoryError, match="report_inventory_missing"):
        evaluate(report, sbom, IMAGE, {})


def test_unrelated_sbom_is_refused_even_with_matching_package_names(documents):
    report, sbom = documents
    sbom["metadata"]["component"]["properties"][0]["value"] = "sha256:" + "2" * 64
    with pytest.raises(InventoryError, match="sbom_image_mismatch"):
        evaluate(report, sbom, IMAGE, {"next": "16.4.6"})


def test_unfixed_and_vendor_ignored_findings_remain_visible(documents):
    report, sbom = documents
    report["Results"][0]["Vulnerabilities"] = [
        {"Severity": "CRITICAL", "Status": "will_not_fix"},
        {"Severity": "HIGH", "Status": "affected"},
        {"Severity": "HIGH", "Status": "fixed", "FixedVersion": "16.4.7"},
        {"Severity": "UNKNOWN"},
    ]
    before = copy.deepcopy(report)
    result = evaluate(report, sbom, IMAGE, {"next": "16.4.6"})
    assert result["raw_severity_counts"] == {"CRITICAL": 1, "HIGH": 2, "UNKNOWN": 1}
    assert result["fixable_high_critical_reported"] == 1
    assert result["raw_high_critical_reported"] == 3
    assert result["vulnerability_acquisition_verified"] is False
    assert result["findings_suppressed_by_this_validator"] == 0
    assert result["production_acceptance"] is False
    assert report == before
