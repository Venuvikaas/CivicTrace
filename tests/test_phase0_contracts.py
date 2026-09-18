"""Config/file-convention tests (Phase 0): compose services, fixture manifest, schemas."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_compose_has_required_services():
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    services = set(compose["services"])
    for required in ["db", "redis", "minio", "keycloak", "clamav", "api", "worker", "web"]:
        assert required in services, f"missing service {required}"


def test_fixture_manifest_has_six_entries():
    manifest = json.loads((ROOT / "fixtures" / "canonical_case" / "manifest.json").read_text())
    assert len(manifest["documents"]) == 6
    assert "synthetic" in manifest["license"]
    assert manifest["documents"][5]["alias"] == "06_acceptance_record"


def test_eval_schema_validates_empty_dataset():
    schema = json.loads((ROOT / "evals" / "schema" / "dataset.schema.json").read_text())
    assert "required" in schema


def test_openapi_contract_exists():
    spec = json.loads((ROOT / "packages" / "api-client" / "openapi.json").read_text())
    assert spec["info"]["title"] == "CivicTrace Cases API"
