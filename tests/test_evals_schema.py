"""Dataset schema tests (pure, no DB) for canonical@v1."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from evals.dataset import DatasetError, load_dataset, validate_manifest

REPO = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO / "evals" / "datasets" / "canonical" / "v1"
SCHEMA_PATH = REPO / "evals" / "schema" / "dataset.schema.json"

DATA_FILES = (
    "corpus",
    "queries",
    "relevance",
    "extraction",
    "claims",
    "amendments",
    "computations",
    "adversarial",
)


def _manifest() -> tuple[dict, dict]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    import yaml

    info = yaml.safe_load((DATASET_DIR / "dataset.yaml").read_text(encoding="utf-8"))
    files = {}
    for name in DATA_FILES:
        files[name] = [
            json.loads(line)
            for line in (DATASET_DIR / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    files["splits"] = json.loads((DATASET_DIR / "splits.json").read_text(encoding="utf-8"))
    return {"dataset": info, "files": files}, schema


def test_manifest_validates() -> None:
    manifest, schema = _manifest()
    validate_manifest(manifest, schema)


def test_manifest_missing_splits_fails() -> None:
    manifest, schema = _manifest()
    bad = copy.deepcopy(manifest)
    del bad["files"]["splits"]
    with pytest.raises(DatasetError, match="splits"):
        validate_manifest(bad, schema)


def test_relevance_grade_3_rejected() -> None:
    manifest, schema = _manifest()
    bad = copy.deepcopy(manifest)
    bad["files"]["relevance"][0]["grade"] = 3
    with pytest.raises(DatasetError, match="relevance"):
        validate_manifest(bad, schema)


def test_query_missing_split_rejected() -> None:
    manifest, schema = _manifest()
    bad = copy.deepcopy(manifest)
    del bad["files"]["queries"][0]["split"]
    with pytest.raises(DatasetError, match="split"):
        validate_manifest(bad, schema)


def test_corpus_malformed_handle_rejected() -> None:
    manifest, schema = _manifest()
    bad = copy.deepcopy(manifest)
    bad["files"]["corpus"][0]["handle"] = "not-a-handle"
    with pytest.raises(DatasetError, match="[Hh]andle"):
        validate_manifest(bad, schema)


def test_claims_smoke_row_validates() -> None:
    manifest, schema = _manifest()
    validate_manifest(manifest, schema)
    assert manifest["files"]["claims"][0]["id"] == "c-quantity-variance-li042"


def test_load_dataset_happy_path_and_seed_determinism() -> None:
    first = load_dataset(DATASET_DIR, schema_path=SCHEMA_PATH)
    second = load_dataset(DATASET_DIR, schema_path=SCHEMA_PATH)
    assert first.dataset_hash == second.dataset_hash
    assert first.seed == second.seed
    assert first.info["dataset_hash"] == first.dataset_hash
    assert first.splits["dataset_hash"] == first.dataset_hash
    assert len(first.queries) >= 42
