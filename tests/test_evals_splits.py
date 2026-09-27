"""Split-integrity tests (pure, tmp_path copies) for canonical@v1."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from evals.dataset import (
    DatasetError,
    _splits_integrity_hash,
    dataset_content_hash,
    load_dataset,
)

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


def _copy_dataset(tmp_path: Path) -> Path:
    dest = tmp_path / "v1"
    shutil.copytree(DATASET_DIR, dest)
    return dest


def _read_splits(dest: Path) -> dict[str, Any]:
    return json.loads((dest / "splits.json").read_text(encoding="utf-8"))


def _write_splits(dest: Path, splits: dict[str, Any]) -> None:
    (dest / "splits.json").write_text(
        json.dumps(splits, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def test_flip_group_without_integrity_recompute_fails(tmp_path: Path) -> None:
    dest = _copy_dataset(tmp_path)
    splits = _read_splits(dest)
    splits["groups"]["measurement"]["split"] = "dev"
    _write_splits(dest, splits)  # integrity_sha256 now stale
    with pytest.raises(DatasetError, match="integrity_sha256"):
        load_dataset(dest, schema_path=SCHEMA_PATH)


def test_flip_group_with_recomputed_integrity_fails_on_consistency(tmp_path: Path) -> None:
    dest = _copy_dataset(tmp_path)
    splits = _read_splits(dest)
    splits["groups"]["measurement"]["split"] = "dev"
    splits["integrity_sha256"] = _splits_integrity_hash(splits)
    _write_splits(dest, splits)
    with pytest.raises(DatasetError, match="measurement"):
        load_dataset(dest, schema_path=SCHEMA_PATH)


def test_relevance_grade_mutation_detected(tmp_path: Path) -> None:
    dest = _copy_dataset(tmp_path)
    path = dest / "relevance.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    row["grade"] = 0 if row["grade"] != 0 else 2
    lines[0] = json.dumps(row, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(DatasetError, match="dataset_hash"):
        load_dataset(dest, schema_path=SCHEMA_PATH)


def _synthetic_two_group_dataset(dest: Path) -> None:
    """Minimal valid two-group dataset with one query spanning both groups."""
    dest.mkdir(parents=True, exist_ok=True)
    corpus = [
        {
            "handle": "01_doc_a#region:0",
            "doc_alias": "01_doc_a",
            "kind": "region",
            "ordinal": 0,
            "content_sha256": "0" * 64,
            "text": "alpha contract scope",
        },
        {
            "handle": "02_doc_b#region:0",
            "doc_alias": "02_doc_b",
            "kind": "region",
            "ordinal": 0,
            "content_sha256": "1" * 64,
            "text": "beta invoice scope",
        },
    ]
    queries = [
        {
            "id": "q-span",
            "query": "alpha beta",
            "case_scope": "synthetic",
            "allowed_routes": ["lexical"],
            "required_route": "lexical",
            "top_k": 5,
            "slices": {"claim_type": "identity", "language": "en"},
            "group": "group_a",
            "split": "dev",
        }
    ]
    relevance = [
        {
            "query_id": "q-span",
            "handle": handle,
            "grade": 2,
            "annotator": "test",
            "guideline_version": "test-v1",
            "labeled_at": "2026-09-26T00:00:00Z",
            "adjudicated": True,
            "rationale": "span fixture",
            "disagreement": False,
        }
        for handle in ("01_doc_a#region:0", "02_doc_b#region:0")
    ]
    files: dict[str, Any] = {
        "corpus": corpus,
        "queries": queries,
        "relevance": relevance,
        "extraction": [],
        "claims": [],
        "amendments": [],
        "computations": [],
        "adversarial": [],
    }
    digest = dataset_content_hash(files)
    info = {
        "name": "synthetic",
        "version": "v1",
        "purpose": "group-span negative test fixture",
        "license": "synthetic",
        "provenance": "test",
        "languages": ["en"],
        "document_types": ["pdf"],
        "limitations": ["test only"],
        "slices": ["claim_type"],
        "dataset_hash": digest,
    }
    splits: dict[str, Any] = {
        "dataset": "synthetic@v1",
        "dataset_hash": digest,
        "group_key": "source_lineage",
        "groups": {
            "group_a": {"split": "dev", "docs": ["01_doc_a"]},
            "group_b": {"split": "test", "docs": ["02_doc_b"]},
        },
        "train": None,
        "locked": {"test": True},
        "created": {"git_sha": "0" * 40, "author": "test", "date": "2026-09-26"},
    }
    splits["integrity_sha256"] = _splits_integrity_hash(splits)
    (dest / "dataset.yaml").write_text(yaml.safe_dump(info, sort_keys=True), encoding="utf-8")
    for name in DATA_FILES:
        (dest / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True) + "\n" for row in files[name]),
            encoding="utf-8",
        )
    (dest / "splits.json").write_text(
        json.dumps(splits, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def test_query_spanning_two_groups_rejected(tmp_path: Path) -> None:
    dest = tmp_path / "synthetic"
    _synthetic_two_group_dataset(dest)
    with pytest.raises(DatasetError, match="span groups"):
        load_dataset(dest, schema_path=SCHEMA_PATH)


def test_real_splits_train_null_and_test_locked() -> None:
    bundle = load_dataset(DATASET_DIR, schema_path=SCHEMA_PATH)
    assert bundle.splits["train"] is None
    assert bundle.splits["locked"] == {"test": True}
