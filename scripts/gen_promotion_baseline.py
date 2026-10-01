"""Package the committed F-01 fusion DEV report as the F-06 semantic promotion baseline.

Background
----------
``evaluate_promotion`` (evals/gates.py) compares a semantic candidate arm against a
*measured* baseline arm: ``{"recall_at_5": {"value", "ci95", "n"},
"unsupported_claim_rate": ...}``. The ``baselines.semantic`` pointer in
evals/gates.yaml names that baseline. It historically pointed at
``semantic_baseline_v1.json``, a legacy Phase-6 comparison artifact that carries
no ``recall_at_5`` value/CI/n in promotion-arm shape, so every real-model
comparison fails closed on "baseline ... is missing" instead of measuring recall
gain. The committed F-01 deterministic fusion DEV report *is* the measured
retrieval baseline (recall_at_5 with bootstrap CI on canonical@v1 dev); this
script packages it -- without modifying it -- as
``evals/reports/semantic_promotion_baseline.json``.

This script changes no thresholds, no promotion logic, no dataset, and no
committed F-01 reports. It never runs the official test split
(``--split test``); it only reads the committed dev reports and dataset.yaml.

Fail-closed packaging: the build raises PromotionBaselineError when the source
report is missing or ambiguous, its SHA is malformed or disagrees with its
filename, its dataset/split/task is not canonical@v1 dev fusion, its dataset
hash disagrees with evals/datasets/canonical/v1/dataset.yaml, or the required
recall_at_5 value/CI/n is missing, inverted, or non-finite.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[1]
REPORTS_DIR = REPO / "evals" / "reports"
GATES_PATH = REPO / "evals" / "gates.yaml"
DATASET_YAML = REPO / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"

SOURCE_GLOB = "fusion_canonical@v1_dev_*.json"
SOURCE_MARKER = "_canonical@v1_dev_"
ARTIFACT_FILENAME = "semantic_promotion_baseline.json"

EXPECTED_DATASET = "canonical"
EXPECTED_VERSION = "v1"
EXPECTED_SPLIT = "dev"
EXPECTED_TASK = "fusion"
BASELINE_ARM = "fusion"

_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA8_RE = re.compile(r"^[0-9a-f]{8}$")
_RATE_RE = re.compile(r"rate\s*=\s*([0-9.]+)")


class PromotionBaselineError(ValueError):
    """Fail-closed packaging error: source evidence is missing or inconsistent."""


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PromotionBaselineError(f"source report not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise PromotionBaselineError(f"source report is not valid JSON: {path}") from exc


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise PromotionBaselineError(f"required YAML file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise PromotionBaselineError(f"YAML file did not parse to a mapping: {path}")
    return data


def find_source_report(reports_dir: Path = REPORTS_DIR) -> Path:
    """Locate the single committed fusion canonical@v1 DEV report (fail-closed)."""
    if not reports_dir.is_dir():
        raise PromotionBaselineError(f"reports directory not found: {reports_dir}")
    matches = sorted(reports_dir.glob(SOURCE_GLOB))
    if not matches:
        raise PromotionBaselineError(f"no source report matching {SOURCE_GLOB} in {reports_dir}")
    if len(matches) > 1:
        names = [p.name for p in matches]
        raise PromotionBaselineError(f"ambiguous source reports: {names}")
    return matches[0]


def expected_dataset_hash(dataset_yaml: Path = DATASET_YAML) -> str:
    """Read the authoritative dataset hash from dataset.yaml (never hardcoded)."""
    data = _read_yaml_mapping(dataset_yaml)
    digest = data.get("dataset_hash")
    if not isinstance(digest, str) or not digest:
        raise PromotionBaselineError(f"{dataset_yaml} lacks a dataset_hash string")
    return digest


def _require_finite_number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PromotionBaselineError(f"{what} must be a number, got {value!r}")
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        raise PromotionBaselineError(f"{what} must be finite, got {value!r}")
    return result


def validate_source_report(path: Path, expected_hash: str) -> dict[str, Any]:
    """Validate the fusion DEV source report; return it on success (fail-closed)."""
    data = _read_json(path)
    if not isinstance(data, dict):
        raise PromotionBaselineError(f"{path.name} must be a JSON object")
    name = path.name

    dataset = data.get("dataset")
    if not isinstance(dataset, dict):
        raise PromotionBaselineError(f"{name} lacks a dataset mapping")
    if dataset.get("name") != EXPECTED_DATASET or dataset.get("version") != EXPECTED_VERSION:
        raise PromotionBaselineError(
            f"{name} is not {EXPECTED_DATASET}@{EXPECTED_VERSION}: {dataset!r}"
        )
    if dataset.get("hash") != expected_hash:
        raise PromotionBaselineError(
            f"{name} dataset hash {dataset.get('hash')!r} != dataset.yaml {expected_hash!r}"
        )
    if data.get("split") != EXPECTED_SPLIT:
        raise PromotionBaselineError(f"{name} split must be {EXPECTED_SPLIT!r}")
    if data.get("task") != EXPECTED_TASK:
        raise PromotionBaselineError(f"{name} task must be {EXPECTED_TASK!r}")

    sha = data.get("git_sha")
    if not isinstance(sha, str) or not _SHA40_RE.match(sha):
        raise PromotionBaselineError(f"{name} git_sha must be 40 hex chars, got {sha!r}")
    stem = path.stem
    if SOURCE_MARKER not in stem:
        raise PromotionBaselineError(f"unexpected source filename: {name}")
    short_sha = stem.rpartition(SOURCE_MARKER)[2]
    if not _SHA8_RE.match(short_sha) or short_sha != sha[:8]:
        raise PromotionBaselineError(
            f"{name} filename SHA {short_sha!r} != git_sha prefix {sha[:8]!r}"
        )

    metrics = data.get("metrics")
    recall = metrics.get("recall_at_5") if isinstance(metrics, dict) else None
    if not isinstance(recall, dict):
        raise PromotionBaselineError(f"{name} lacks metrics.recall_at_5")
    value = _require_finite_number(recall.get("value"), f"{name} recall_at_5.value")
    ci = recall.get("ci95")
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        raise PromotionBaselineError(f"{name} recall_at_5.ci95 must be [lo, hi]")
    low = _require_finite_number(ci[0], f"{name} recall_at_5.ci95[0]")
    high = _require_finite_number(ci[1], f"{name} recall_at_5.ci95[1]")
    if low > high:
        raise PromotionBaselineError(f"{name} recall_at_5.ci95 inverted: [{low}, {high}]")
    if not low - 1e-3 <= value <= high + 1e-3:
        raise PromotionBaselineError(f"{name} recall_at_5 value {value} outside ci95")
    n = recall.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        raise PromotionBaselineError(f"{name} recall_at_5.n must be a positive int")
    return data


def _adversarial_corroboration(
    reports_dir: Path, sha: str, dataset_hash: str
) -> dict[str, Any]:
    """Corroborate unsupported_claim_rate=0.0 from the same-commit adversarial report.

    Returns derivation evidence; falls back to the structural justification when
    the sibling report (or its check) is absent. The 0.0 value itself is
    structural -- the deterministic fusion arm generates no claims -- while the
    sibling provides a measured corroboration on the same dataset and commit.
    """
    short = sha[:8]
    candidates = sorted(reports_dir.glob(f"adversarial_canonical@v1_dev_{short}.json"))
    if len(candidates) != 1:
        return {
            "kind": "structural",
            "adversarial_report": None,
            "detail": "no same-commit adversarial DEV report; 0.0 is structural",
        }
    sibling = candidates[0]
    try:
        data = json.loads(sibling.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {
            "kind": "structural",
            "adversarial_report": sibling.name,
            "detail": "sibling unreadable; 0.0 is structural",
        }
    if not isinstance(data, dict) or data.get("git_sha") != sha:
        return {
            "kind": "structural",
            "adversarial_report": sibling.name,
            "detail": "sibling SHA disagrees; 0.0 is structural",
        }
    rows = data.get("per_example")
    rows = rows if isinstance(rows, list) else []
    for row in rows:
        if not isinstance(row, dict) or row.get("name") != "unsupported_claim_rate_zero":
            continue
        if row.get("pass") is not True:
            continue
        match = _RATE_RE.search(str(row.get("detail", "")))
        if match and float(match.group(1)) == 0.0:
            return {
                "kind": "measured",
                "adversarial_report": sibling.name,
                "detail": (
                    f"sibling {sibling.name} records unsupported_claim_rate_zero "
                    f"passing with rate=0.0 on dataset {dataset_hash[:8]}..."
                ),
            }
    return {
        "kind": "structural",
        "adversarial_report": sibling.name,
        "detail": "sibling lacks a passing rate=0.0 check; 0.0 is structural",
    }


def _repo_root_for_reports_dir(reports_dir: Path) -> Path:
    """Infer the repository root from an injected --reports-dir.

    The injected path is the source of truth: ``<repo>/evals/reports``
    implies ``<repo>``. Default invocation (no explicit ``--reports-dir``,
    i.e. ``reports_dir == REPORTS_DIR``) continues using the module-global
    REPO. Any other explicitly supplied layout fails closed instead of
    silently consulting the module-global REPO.
    """
    if Path(reports_dir) == REPORTS_DIR:
        return REPO
    parent = getattr(reports_dir, "parent", None)
    parent_name = getattr(parent, "name", None)
    if getattr(reports_dir, "name", None) == "reports" and parent_name == "evals":
        try:
            return reports_dir.parents[1]
        except IndexError as exc:
            raise PromotionBaselineError(
                f"reports dir must be <repo>/evals/reports, got {reports_dir!r}"
            ) from exc
    raise PromotionBaselineError(
        f"reports dir must be <repo>/evals/reports, got {reports_dir!r}"
    )


def build_promotion_baseline(
    reports_dir: Path = REPORTS_DIR,
    dataset_yaml: Path = DATASET_YAML,
) -> dict[str, Any]:
    """Derive the promotion-baseline artifact from the committed fusion DEV report."""
    source_path = find_source_report(reports_dir)
    dataset_hash = expected_dataset_hash(dataset_yaml)
    source = validate_source_report(source_path, dataset_hash)
    recall = source["metrics"]["recall_at_5"]
    sha: str = source["git_sha"]
    # Lenient repo inference for the relative source path only: shaped
    # <repo>/evals/reports implies <repo>; any other unit-test layout falls
    # back to the bare filename. Explicit CLI shape enforcement lives in
    # _repo_root_for_reports_dir() as consumed by main().
    try:
        repo_for_rel: Path | None = _repo_root_for_reports_dir(reports_dir)
    except PromotionBaselineError:
        repo_for_rel = None
    if repo_for_rel is not None:
        try:
            rel_source = source_path.relative_to(repo_for_rel).as_posix()
        except ValueError:
            rel_source = source_path.name
    else:
        rel_source = source_path.name

    evidence = _adversarial_corroboration(reports_dir, sha, dataset_hash)
    if evidence["kind"] == "measured":
        derivation = (
            "unsupported_claim_rate=0.0 for the fusion baseline arm is corroborated by "
            f"measurement: {evidence['detail']} Structurally, the fusion arm is "
            "deterministic retrieval (source report model:{}) and generates no claims, "
            "so it cannot produce unsupported claims."
        )
    else:
        derivation = (
            "unsupported_claim_rate=0.0 for the fusion baseline arm is structural: the "
            "fusion arm is deterministic retrieval (source report model:{}) and "
            f"generates no claims, so it cannot produce unsupported claims. "
            f"({evidence['detail']})"
        )

    return {
        "artifact": "semantic_promotion_baseline",
        "artifact_version": "v1",
        "baseline_arm": BASELINE_ARM,
        "recall_at_5": {
            "value": float(recall["value"]),
            "ci95": [float(recall["ci95"][0]), float(recall["ci95"][1])],
            "n": int(recall["n"]),
        },
        "unsupported_claim_rate": 0.0,
        "unsupported_claim_rate_derivation": derivation,
        "derivation_evidence": evidence,
        "source_report": rel_source,
        "dataset": {
            "name": EXPECTED_DATASET,
            "version": EXPECTED_VERSION,
            "hash": dataset_hash,
        },
        "split": EXPECTED_SPLIT,
        "git_sha": sha,
        "model": {
            "kind": "deterministic",
            "is_real_model": False,
            "note": (
                "F-01 fusion arm: exact/lexical/table routes fused with rrf-v1-k60; "
                "no embedding model configured (source model:{}); deterministic/no model."
            ),
        },
        "generated_by": "scripts/gen_promotion_baseline.py",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def load_promotion_baseline(path: Path) -> dict[str, Any]:
    """Load and validate a promotion-baseline artifact (fail-closed)."""
    data = _read_json(path)
    if not isinstance(data, dict):
        raise PromotionBaselineError(f"{path.name} must be a JSON object")
    name = path.name
    if data.get("artifact") != "semantic_promotion_baseline":
        raise PromotionBaselineError(f"{name} is not a semantic_promotion_baseline artifact")
    if data.get("artifact_version") != "v1":
        raise PromotionBaselineError(
            f"{name} artifact_version must be 'v1', got {data.get('artifact_version')!r}"
        )
    if data.get("baseline_arm") != BASELINE_ARM:
        raise PromotionBaselineError(f"{name} baseline_arm must be {BASELINE_ARM!r}")
    if data.get("split") != EXPECTED_SPLIT:
        raise PromotionBaselineError(
            f"{name} split must be {EXPECTED_SPLIT!r}, got {data.get('split')!r}"
        )
    recall = data.get("recall_at_5")
    if not isinstance(recall, dict):
        raise PromotionBaselineError(f"{name} lacks recall_at_5")
    value = _require_finite_number(recall.get("value"), f"{name} recall_at_5.value")
    ci = recall.get("ci95")
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        raise PromotionBaselineError(f"{name} recall_at_5.ci95 must be [lo, hi]")
    low = _require_finite_number(ci[0], f"{name} recall_at_5.ci95[0]")
    high = _require_finite_number(ci[1], f"{name} recall_at_5.ci95[1]")
    if low > high or not low - 1e-3 <= value <= high + 1e-3:
        raise PromotionBaselineError(f"{name} recall_at_5 value/CI inconsistent")
    if not 0.0 < value <= 1.0:
        raise PromotionBaselineError(f"{name} recall_at_5.value {value} out of range (0, 1]")
    if not 0.0 < low <= 1.0 or not 0.0 < high <= 1.0:
        raise PromotionBaselineError(f"{name} recall_at_5.ci95 {ci!r} out of range (0, 1]")
    n = recall.get("n")
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        raise PromotionBaselineError(f"{name} recall_at_5.n must be a positive int")
    unsupported = data.get("unsupported_claim_rate")
    if _require_finite_number(unsupported, f"{name} unsupported_claim_rate") != 0.0:
        raise PromotionBaselineError(f"{name} unsupported_claim_rate must be 0.0")
    if not isinstance(data.get("unsupported_claim_rate_derivation"), str):
        raise PromotionBaselineError(f"{name} lacks an unsupported_claim_rate derivation note")
    if not data["unsupported_claim_rate_derivation"].strip():
        raise PromotionBaselineError(f"{name} derivation note must not be empty")
    sha = data.get("git_sha")
    if not isinstance(sha, str) or not _SHA40_RE.match(sha):
        raise PromotionBaselineError(f"{name} git_sha must be 40 hex chars")
    dataset = data.get("dataset")
    if not isinstance(dataset, dict) or not dataset.get("hash"):
        raise PromotionBaselineError(f"{name} lacks a dataset hash")
    if dataset.get("name") != EXPECTED_DATASET or dataset.get("version") != EXPECTED_VERSION:
        raise PromotionBaselineError(
            f"{name} dataset must be {EXPECTED_DATASET}@{EXPECTED_VERSION}, "
            f"got {dataset!r}"
        )
    if not isinstance(data.get("source_report"), str) or not data["source_report"]:
        raise PromotionBaselineError(f"{name} lacks a source_report path")
    generated_by = data.get("generated_by")
    if not isinstance(generated_by, str) or not generated_by.strip():
        raise PromotionBaselineError(f"{name} lacks a generated_by provenance note")
    model = data.get("model")
    if not isinstance(model, dict):
        raise PromotionBaselineError(f"{name} lacks a model provenance mapping")
    if model.get("kind") != "deterministic":
        raise PromotionBaselineError(
            f"{name} model.kind must be 'deterministic', got {model.get('kind')!r}"
        )
    if model.get("is_real_model") is not False:
        raise PromotionBaselineError(f"{name} model.is_real_model must be False")
    return data


def promotion_arm(artifact: dict[str, Any]) -> dict[str, Any]:
    """Return the evaluate_promotion-ready baseline arm for a validated artifact."""
    return {
        "recall_at_5": {
            "value": float(artifact["recall_at_5"]["value"]),
            "ci95": [float(artifact["recall_at_5"]["ci95"][0]),
                     float(artifact["recall_at_5"]["ci95"][1])],
            "n": int(artifact["recall_at_5"]["n"]),
        },
        "unsupported_claim_rate": 0.0,
    }


def resolve_promotion_baseline(repo_root: Path = REPO) -> dict[str, Any]:
    """Resolve the configured baselines.semantic pointer and return its artifact.

    After loading the artifact, revalidate it against the current repository
    source (fail-closed): the source report must exist, its git SHA and
    dataset hash must match the artifact, its recall_at_5 value/CI/n must
    match the artifact, and the current dataset.yaml hash must match the
    artifact dataset hash. Reuses the build-time validators instead of
    duplicating their logic.
    """
    gates = _read_yaml_mapping(repo_root / "evals" / "gates.yaml")
    baselines = gates.get("baselines")
    if not isinstance(baselines, dict):
        raise PromotionBaselineError("gates.yaml lacks a baselines mapping")
    pointer = baselines.get("semantic")
    if not isinstance(pointer, str) or not pointer.strip():
        raise PromotionBaselineError("gates.yaml baselines.semantic pointer is missing")
    filename = pointer if pointer.endswith(".json") else pointer + ".json"
    artifact = load_promotion_baseline(repo_root / "evals" / "reports" / filename)

    dataset_yaml = repo_root / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"
    current_hash = expected_dataset_hash(dataset_yaml)
    artifact_hash = artifact["dataset"]["hash"]
    if current_hash != artifact_hash:
        raise PromotionBaselineError(
            f"artifact dataset hash {artifact_hash!r} != dataset.yaml {current_hash!r}; "
            "artifact is stale"
        )

    source_rel = artifact["source_report"]
    source_path = repo_root / source_rel
    if not source_path.is_file():
        raise PromotionBaselineError(
            f"artifact source_report {source_rel!r} not found under {repo_root}; "
            "artifact is stale"
        )
    source = validate_source_report(source_path, current_hash)

    if source.get("git_sha") != artifact.get("git_sha"):
        raise PromotionBaselineError(
            f"source report git_sha {source.get('git_sha')!r} != artifact "
            f"git_sha {artifact.get('git_sha')!r}; artifact is stale"
        )
    source_hash = source.get("dataset", {}).get("hash") if isinstance(
        source.get("dataset"), dict
    ) else None
    if source_hash != artifact_hash:
        raise PromotionBaselineError(
            f"source report dataset hash {source_hash!r} != artifact dataset hash "
            f"{artifact_hash!r}; artifact is stale"
        )
    source_metrics = source.get("metrics")
    source_recall = (
        source_metrics.get("recall_at_5") if isinstance(source_metrics, dict) else None
    )
    artifact_recall = artifact.get("recall_at_5")
    if not _recalls_match(source_recall, artifact_recall):
        raise PromotionBaselineError(
            f"source report recall_at_5 {source_recall!r} != artifact "
            f"recall_at_5 {artifact_recall!r}; artifact is stale"
        )
    return artifact


def _recalls_match(source_recall: Any, artifact_recall: Any) -> bool:
    """Return True when source and artifact recall_at_5 value/CI/n agree."""
    if not isinstance(source_recall, dict) or not isinstance(artifact_recall, dict):
        return False
    try:
        source_value = float(source_recall["value"])
        artifact_value = float(artifact_recall["value"])
        source_ci = source_recall["ci95"]
        artifact_ci = artifact_recall["ci95"]
        if (
            not isinstance(source_ci, (list, tuple))
            or not isinstance(artifact_ci, (list, tuple))
            or len(source_ci) != 2
            or len(artifact_ci) != 2
        ):
            return False
        source_pair = [float(source_ci[0]), float(source_ci[1])]
        artifact_pair = [float(artifact_ci[0]), float(artifact_ci[1])]
    except (KeyError, TypeError, ValueError):
        return False
    return (
        source_value == artifact_value
        and source_pair == artifact_pair
        and source_recall.get("n") == artifact_recall.get("n")
    )


def _artifacts_equal(generated: dict[str, Any], on_disk: dict[str, Any]) -> bool:
    """Compare artifacts ignoring the generation timestamp."""
    left = {k: v for k, v in generated.items() if k != "generated_at"}
    right = {k: v for k, v in on_disk.items() if k != "generated_at"}
    return left == right


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="verify the on-disk artifact matches the committed source")
    parser.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    parser.add_argument("--dataset-yaml", type=Path, default=DATASET_YAML)
    args = parser.parse_args(argv)

    reports_dir: Path = args.reports_dir
    out_path = reports_dir / ARTIFACT_FILENAME
    # The injected --reports-dir is the source of truth for the repository
    # context: both artifact construction and pointer resolution derive from
    # it, never from the module-global REPO. Defaults resolve to REPO so
    # default behavior is unchanged. Explicit odd-shaped values fail closed
    # inside the try block below.
    try:
        repo_root = _repo_root_for_reports_dir(reports_dir)
        if args.check:
            if not out_path.is_file():
                print(f"FAIL: artifact missing: {out_path}")
                return 1
            on_disk = load_promotion_baseline(out_path)
            fresh = build_promotion_baseline(reports_dir, args.dataset_yaml)
            if not _artifacts_equal(fresh, on_disk):
                print(f"FAIL: {out_path.name} is stale relative to its source report")
                return 1
            gates = _read_yaml_mapping(repo_root / "evals" / "gates.yaml")
            baselines = gates.get("baselines")
            pointer = baselines.get("semantic") if isinstance(baselines, dict) else None
            if isinstance(pointer, str) and pointer.endswith(".json"):
                stem: Any = pointer[:-5]
            else:
                stem = pointer
            if stem != out_path.stem:
                print(f"FAIL: gates.yaml baselines.semantic={pointer!r} "
                      f"does not point at {out_path.name}")
                return 1
            print(f"OK: {out_path.name} matches {fresh['source_report']}; pointer resolves")
            return 0
        artifact = build_promotion_baseline(reports_dir, args.dataset_yaml)
        out_path.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")
        print(f"wrote {out_path} from {artifact['source_report']}")
        return 0
    except PromotionBaselineError as exc:
        print(f"FAIL: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
