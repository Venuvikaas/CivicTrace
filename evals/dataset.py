"""Shared dataset loading + validation (Ticket 2; runner in Ticket 3 imports this).

Strictly typed (mypy strict). Dataset-file logic only: no civictrace imports.
jsonschema + yaml are the only third-party imports.

The manifest validated here covers all nine EXECUTION.md §9.1 files:
the eight data lists plus splits.json. dataset_hash trust comes from
recomputation (dataset_content_hash), never from the stored value.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped]
import yaml  # type: ignore[import-untyped]

from evals.metrics import ci_seed

DATA_FILES: tuple[str, ...] = (
    "corpus",
    "queries",
    "relevance",
    "extraction",
    "claims",
    "amendments",
    "computations",
    "adversarial",
)

MANIFEST_FILES: tuple[str, ...] = DATA_FILES + ("splits",)


class DatasetError(ValueError):
    """Raised with a file/row-specific message on any dataset violation."""


@dataclass(frozen=True)
class DatasetBundle:
    dir: Path
    info: dict[str, Any]
    corpus_rows: list[dict[str, Any]]
    queries: list[dict[str, Any]]
    relevance: list[dict[str, Any]]
    extraction: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    amendments: list[dict[str, Any]]
    computations: list[dict[str, Any]]
    adversarial: list[dict[str, Any]]
    splits: dict[str, Any]
    dataset_hash: str
    seed: int


def dataset_content_hash(files: Mapping[str, Sequence[Mapping[str, Any]]]) -> str:
    """SHA-256 over canonical JSON of the eight data files.

    MUST stay in sync with build_canonical.dataset_content_hash: sort_keys,
    separators=(",", ":"), utf-8. Covers the eight data files only —
    never splits.json or dataset.yaml.
    """
    canonical = json.dumps(dict(files), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _splits_integrity_hash(splits: Mapping[str, Any]) -> str:
    """Recompute integrity_sha256 over splits content minus created/hash."""
    payload = {k: v for k, v in splits.items() if k not in ("created", "integrity_sha256")}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise DatasetError(f"{path.name}: cannot read file: {e}") from e
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise DatasetError(f"{path.name} line {lineno}: invalid JSON: {e}") from e
        if not isinstance(row, dict):
            raise DatasetError(f"{path.name} line {lineno}: row must be an object")
        rows.append(row)
    return rows


def validate_manifest(manifest: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    """Validate the nine-file manifest against the dataset schema.

    Raises DatasetError naming the violation. All nine files must be present
    in files (including splits); row shapes are enforced by the schema.
    """
    files = manifest.get("files")
    if not isinstance(files, Mapping):
        raise DatasetError("manifest: 'files' must be a mapping")
    for name in MANIFEST_FILES:
        if name not in files:
            raise DatasetError(f"manifest: missing required file entry: {name!r}")
    try:
        jsonschema.validate(dict(manifest), dict(schema))
    except jsonschema.ValidationError as e:
        location = "/" + "/".join(str(p) for p in e.absolute_path)
        raise DatasetError(f"manifest: schema violation at {location}: {e.message}") from e


def _validate_splits_object(splits: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    defs = schema.get("$defs")
    if not isinstance(defs, Mapping):
        raise DatasetError("dataset schema: missing $defs for splits_file validation")
    sub_schema = {"$ref": "#/$defs/splits_file", "$defs": dict(defs)}
    try:
        jsonschema.validate(dict(splits), sub_schema)
    except jsonschema.ValidationError as e:
        location = "/" + "/".join(str(p) for p in e.absolute_path)
        raise DatasetError(f"splits.json: schema violation at {location}: {e.message}") from e


def load_dataset(dataset_dir: Path, *, schema_path: Path) -> DatasetBundle:
    """Parse, schema-validate, and integrity-check a dataset directory."""
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except OSError as e:
        raise DatasetError(f"cannot read dataset schema {schema_path}: {e}") from e
    if not isinstance(schema, dict):
        raise DatasetError(f"dataset schema {schema_path} did not parse to a mapping")

    info_path = dataset_dir / "dataset.yaml"
    try:
        info = yaml.safe_load(info_path.read_text(encoding="utf-8"))
    except OSError as e:
        raise DatasetError(f"cannot read {info_path.name}: {e}") from e
    if not isinstance(info, dict):
        raise DatasetError(f"{info_path.name} did not parse to a mapping")

    loaded: dict[str, list[dict[str, Any]]] = {}
    for name in DATA_FILES:
        loaded[name] = _read_jsonl(dataset_dir / f"{name}.jsonl")

    splits_path = dataset_dir / "splits.json"
    try:
        splits = json.loads(splits_path.read_text(encoding="utf-8"))
    except OSError as e:
        raise DatasetError(f"cannot read splits.json: {e}") from e
    except json.JSONDecodeError as e:
        raise DatasetError(f"splits.json: invalid JSON: {e}") from e
    if not isinstance(splits, dict):
        raise DatasetError("splits.json must be a single object")

    manifest = {"dataset": dict(info), "files": {**loaded, "splits": splits}}
    validate_manifest(manifest, schema)
    _validate_splits_object(splits, schema)

    recomputed = dataset_content_hash(loaded)
    yaml_hash = info.get("dataset_hash")
    if yaml_hash != recomputed:
        raise DatasetError(
            f"dataset.yaml: dataset_hash {yaml_hash!r} != recomputed {recomputed!r}; "
            "regenerate with build_canonical.py (never hand-edit generated files)"
        )
    if splits.get("dataset_hash") != recomputed:
        raise DatasetError(
            f"splits.json: dataset_hash {splits.get('dataset_hash')!r} != recomputed "
            f"{recomputed!r}; regenerate with build_canonical.py"
        )

    integrity = _splits_integrity_hash(splits)
    if splits.get("integrity_sha256") != integrity:
        raise DatasetError(
            "splits.json: integrity_sha256 mismatch — split assignments were modified "
            "outside build_canonical.py; regenerate (new version) instead of editing"
        )

    corpus_handles = {row.get("handle") for row in loaded["corpus"]}
    query_ids = {row.get("id") for row in loaded["queries"]}
    query_by_id = {row.get("id"): row for row in loaded["queries"]}

    groups = splits.get("groups")
    if not isinstance(groups, Mapping):
        raise DatasetError("splits.json: 'groups' must be a mapping")
    doc_to_group: dict[str, str] = {}
    doc_to_split: dict[str, str] = {}
    for group_name, spec in groups.items():
        if not isinstance(spec, Mapping):
            raise DatasetError(f"splits.json: group {group_name!r} must be a mapping")
        for doc in spec.get("docs", []):
            if doc in doc_to_group:
                raise DatasetError(f"splits.json: doc {doc!r} listed in two groups")
            doc_to_group[str(doc)] = str(group_name)
            doc_to_split[str(doc)] = str(spec.get("split"))

    handle_docs: dict[str, str] = {}
    for row in loaded["corpus"]:
        handle = row.get("handle")
        if isinstance(handle, str) and "#" in handle:
            handle_docs[handle] = handle.split("#", 1)[0]

    for i, row in enumerate(loaded["relevance"]):
        handle = row.get("handle")
        if handle not in corpus_handles:
            raise DatasetError(f"relevance.jsonl row {i}: unknown corpus handle {handle!r}")
        qid = row.get("query_id")
        if qid not in query_ids:
            raise DatasetError(f"relevance.jsonl row {i}: unknown query id {qid!r}")

    labels_by_query: dict[str, list[str]] = {}
    for row in loaded["relevance"]:
        qid = str(row.get("query_id"))
        labels_by_query.setdefault(qid, []).append(str(row.get("handle")))
    for qid, handles in labels_by_query.items():
        query = query_by_id[qid]
        label_groups = set()
        for handle in handles:
            doc = handle_docs.get(handle)
            if doc is None or doc not in doc_to_group:
                raise DatasetError(
                    f"relevance for query {qid!r}: handle {handle!r} has no split group"
                )
            label_groups.add(doc_to_group[doc])
        if len(label_groups) > 1:
            raise DatasetError(
                f"query {qid!r}: labeled handles span groups {sorted(label_groups)} — "
                "one query must live in a single split"
            )
        (only_group,) = label_groups
        if query.get("group") != only_group:
            raise DatasetError(
                f"query {qid!r}: group {query.get('group')!r} != label group {only_group!r}"
            )
        group_split = groups[only_group].get("split")
        if query.get("split") != group_split:
            raise DatasetError(
                f"query {qid!r}: split {query.get('split')!r} != group "
                f"{only_group!r} split {group_split!r}"
            )

    train = splits.get("train", None)
    if train is not None and train not in ("dev", "test"):
        raise DatasetError(f"splits.json: illegal train value {train!r}")
    locked = splits.get("locked", {})
    if not isinstance(locked, Mapping) or locked.get("test") is not True:
        raise DatasetError("splits.json: locked.test must be true for a released dataset")

    return DatasetBundle(
        dir=dataset_dir,
        info=dict(info),
        corpus_rows=loaded["corpus"],
        queries=loaded["queries"],
        relevance=loaded["relevance"],
        extraction=loaded["extraction"],
        claims=loaded["claims"],
        amendments=loaded["amendments"],
        computations=loaded["computations"],
        adversarial=loaded["adversarial"],
        splits=dict(splits),
        dataset_hash=recomputed,
        seed=ci_seed(recomputed),
    )


def resolve_handle(bundle: DatasetBundle, handle: str) -> tuple[str, str]:
    """Return (kind, text) for a corpus handle; KeyError if unknown."""
    for row in bundle.corpus_rows:
        if row.get("handle") == handle:
            return str(row.get("kind")), str(row.get("text", ""))
    raise KeyError(f"unknown corpus handle: {handle}")
