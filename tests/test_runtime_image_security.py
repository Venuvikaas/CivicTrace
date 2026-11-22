"""Adversarial provenance checks; fake scanner tests are not actual image acceptance."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import sys
import tarfile

import pytest

from scripts.verify_image_inventory import main as inventory_main
from scripts.verify_runtime_image_security import ScanError, acquire, archive_identity, digest


def image_archive(path, *, substituted=False):
    layer = b"a fixed owned test layer"
    config = json.dumps(
        {"rootfs": {"diff_ids": ["sha256:" + hashlib.sha256(layer).hexdigest()]}}
    ).encode()
    image = "sha256:" + hashlib.sha256(config).hexdigest()
    manifest = [{"Config": "config.json", "Layers": ["layer.tar"]}]
    with tarfile.open(path, "w") as archive:
        for name, content in [
            ("manifest.json", json.dumps(manifest).encode()),
            ("config.json", config),
            ("layer.tar", b"different bytes" if substituted else layer),
        ]:
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return image


def test_replacing_a_layer_cannot_keep_the_original_image_identity(tmp_path):
    archive = tmp_path / "image.tar"
    image = image_archive(archive, substituted=True)
    with pytest.raises(ScanError, match="archive_layer_digest_mismatch"):
        archive_identity(archive, image)


def test_a_valid_archive_is_bound_through_config_and_layer_bytes(tmp_path):
    archive = tmp_path / "image.tar"
    image = image_archive(archive)
    archive_identity(archive, image)
    with pytest.raises(ScanError, match="archive_image_mismatch"):
        archive_identity(archive, "sha256:" + "0" * 64)


@pytest.mark.parametrize("flag", ["--require-no-high", "--require-no-fixable-high"])
def test_inventory_only_reader_cannot_grant_former_security_clearance(monkeypatch, flag):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "inventory",
            "--report",
            "unused",
            "--sbom",
            "unused",
            "--image",
            "sha256:" + "1" * 64,
            "--output",
            "unused",
            flag,
        ],
    )
    with pytest.raises(SystemExit) as error:
        inventory_main()
    assert error.value.code == 2


@pytest.fixture
def acquisition(tmp_path):
    archive = tmp_path / "image.tar"
    image = image_archive(archive)
    cache = tmp_path / "cache"
    folder = cache / "db"
    folder.mkdir(parents=True)
    db = folder / "trivy.db"
    db.write_bytes(b"owned fake advisory data")
    metadata = {"Version": 2, "UpdatedAt": dt.datetime.now(dt.UTC).isoformat()}
    (folder / "metadata.json").write_text(json.dumps(metadata))
    record = tmp_path / "advisory.json"
    record.write_text(json.dumps({"sha256": digest(db), "metadata": metadata}))
    scanner = tmp_path / "scanner"
    scanner.write_text(
        """#!/usr/bin/python3
import json,os,sys
from pathlib import Path
args=sys.argv[1:]
output=Path(args[args.index('--output')+1])
image="""
        + repr(image)
        + """
if 'image' in args:
    Path('observed.json').write_text(json.dumps({'argv':args,'environment':dict(os.environ)}))
    report={'SchemaVersion':2,'Metadata':{'ImageID':image},'Results':[{'Type':'debian','Packages':[{'Name':'libc6','Version':'1'}],'Vulnerabilities':[]}]}
    output.write_text(json.dumps(report))
else:
    sbom={'bomFormat':'CycloneDX','metadata':{'component':{'properties':[{'name':'aquasecurity:trivy:ImageID','value':image}]}},'components':[{'name':'libc6','version':'1'}]}
    output.write_text(json.dumps(sbom))
"""
    )
    scanner.chmod(0o700)
    return argparse.Namespace(
        scanner=scanner,
        scanner_sha256=digest(scanner),
        archive=archive,
        archive_sha256=digest(archive),
        cache=cache,
        database_record=record,
        database_record_sha256=digest(record),
        image=image,
        required_package=[],
        required_type=["debian"],
        output=tmp_path / "output",
    )


@pytest.mark.skipif(sys.platform != "linux", reason="Native scanner subprocess fixture")
def test_fresh_scan_cannot_inherit_hostile_filter_settings(acquisition, monkeypatch):
    (acquisition.cache / "untrusted-image-analysis.json").write_text("{}")
    monkeypatch.setenv("TRIVY_SCANNERS", "license")
    monkeypatch.setenv("TRIVY_IGNORE_UNFIXED", "true")
    monkeypatch.setenv("TRIVY_SEVERITY", "LOW")
    monkeypatch.setenv("TRIVY_CONFIG", "/untrusted/config.yaml")
    monkeypatch.setenv("SYNTHETIC_PRIVATE_TOKEN", "do-not-forward")
    assert acquire(acquisition) == 0
    observed = json.loads((acquisition.output / "observed.json").read_text())
    assert not any(k.startswith("TRIVY_") for k in observed["environment"])
    assert "SYNTHETIC_PRIVATE_TOKEN" not in observed["environment"]
    argv = observed["argv"]
    assert argv[argv.index("--scanners") + 1] == "vuln"
    assert argv[argv.index("--config") + 1] == ""
    assert argv[argv.index("--severity") + 1] == "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL"
    assert "--ignore-unfixed=false" in argv
    assert argv[argv.index("--cache-dir") + 1] == str(acquisition.output / "cache")
    assert not (acquisition.output / "cache/untrusted-image-analysis.json").exists()
    for flag in ["--ignorefile", "--ignore-policy", "--ignore-status", "--vex", "--sbom-sources"]:
        assert argv[argv.index(flag) + 1] == ""
    receipt = json.loads((acquisition.output / "result.json").read_text())
    assert receipt["vulnerability_acquisition_verified"] is True
    assert receipt["production_acceptance"] is False
    assert receipt["receipt_is_offline_approval"] is False


def test_substituted_scanner_is_refused_before_any_output(acquisition):
    acquisition.scanner.write_text(acquisition.scanner.read_text() + "\n# replaced\n")
    with pytest.raises(ScanError, match="pinned_file_digest_mismatch"):
        acquire(acquisition)
    assert not acquisition.output.exists()


def test_substituted_database_is_refused_before_any_output(acquisition):
    (acquisition.cache / "db/trivy.db").write_bytes(b"different database")
    with pytest.raises(ScanError, match="pinned_file_digest_mismatch"):
        acquire(acquisition)
    assert not acquisition.output.exists()


def test_stale_metadata_cannot_be_made_current_without_repinning(acquisition):
    record = json.loads(acquisition.database_record.read_text())
    record["metadata"]["UpdatedAt"] = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=73)).isoformat()
    acquisition.database_record.write_text(json.dumps(record))
    (acquisition.cache / "db/metadata.json").write_text(json.dumps(record["metadata"]))
    acquisition.database_record_sha256 = digest(acquisition.database_record)
    with pytest.raises(ScanError, match="current_advisory_database_required"):
        acquire(acquisition)
    assert not acquisition.output.exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Native scanner subprocess fixture")
def test_missing_inventory_type_is_not_a_clean_acquisition(acquisition):
    acquisition.required_type.append("python-pkg")
    with pytest.raises(ScanError, match="required_package_type_coverage_missing"):
        acquire(acquisition)


def test_existing_output_symlink_is_never_followed(acquisition):
    other = acquisition.output.parent / "other"
    acquisition.output.symlink_to(other, target_is_directory=True)
    with pytest.raises(ScanError, match="fresh_output_directory_required"):
        acquire(acquisition)
    assert not other.exists()
