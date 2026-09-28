"""Committed baseline validation (F-01 D-5 durability).

Validates the committed canonical@v1 DEV baseline reports under
evals/reports/ for self-consistency:

- schema conformance and the value/ci95/n metric contract;
- filename SHA agreement with report["git_sha"];
- a single shared git_sha across every report;
- task verdicts agreeing with the summary verdict;
- measured values satisfying the current evals/gates.yaml floors;
- the expected canonical@v1 DEV task set;
- absence of stale baseline artifacts.

Discovery is dynamic (glob) and no commit SHA is hardcoded, so this keeps
passing after future regenerations. It deliberately does NOT compare
reports against the current git HEAD: reports cite the code commit that
generated them, and an artifact-only follow-up commit may legitimately
advance HEAD beyond it. This suite never executes the official test split.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import jsonschema
import yaml

REPO = Path(__file__).resolve().parents[1]
REPORTS_DIR = REPO / "evals" / "reports"
REPORT_SCHEMA_PATH = REPO / "evals" / "schema" / "report.schema.json"
GATES_PATH = REPO / "evals" / "gates.yaml"

REPORT_GLOB = "*_canonical@v1_dev_*.json"
FILENAME_MARKER = "_canonical@v1_dev_"
SUMMARY_PREFIX = "summary_"
STALE_GLOB = "*_33a5dd0e.json"

EXPECTED_TASKS = frozenset(
    {
        "exact",
        "lexical",
        "table",
        "semantic",
        "fusion",
        "rerank",
        "router",
        "computation",
        "adversarial",
    }
)
EXPECTED_DATASET = "canonical@v1"
EXPECTED_SPLIT = "dev"

_SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
_SHA8_RE = re.compile(r"^[0-9a-f]{8}$")
_SLICE_SUFFIX = ".recall_at_5"


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{path.name} must be a JSON object"
    return data


def _discover_reports(reports_dir: Path = REPORTS_DIR) -> list[Path]:
    paths = sorted(reports_dir.glob(REPORT_GLOB))
    assert paths, f"no committed canonical dev reports in {reports_dir}"
    return paths


def _partition(paths: list[Path]) -> tuple[list[Path], Path]:
    summaries = [p for p in paths if p.name.startswith(SUMMARY_PREFIX)]
    assert len(summaries) == 1, f"expected one summary report, found {len(summaries)}"
    tasks = [p for p in paths if not p.name.startswith(SUMMARY_PREFIX)]
    return tasks, summaries[0]


def _parse_filename(path: Path) -> tuple[str, str]:
    """Split '<task>_canonical@v1_dev_<sha8>.json' into (task, short_sha)."""
    assert path.name.endswith(".json"), f"unexpected report name: {path.name}"
    stem = path.name[: -len(".json")]
    assert FILENAME_MARKER in stem, f"unexpected report name: {path.name}"
    head, _, short_sha = stem.rpartition(FILENAME_MARKER)
    assert head, f"unexpected report name: {path.name}"
    assert _SHA8_RE.match(short_sha), f"bad short SHA in filename: {path.name}"
    return head, short_sha


def _check_metric_entry(entry: Any, *, name: str) -> None:
    assert isinstance(entry, dict), f"{name} metric must be an object"
    assert {"value", "ci95", "n"} <= set(entry), f"{name} metric lacks value/ci95/n"
    ci = entry["ci95"]
    assert isinstance(ci, list) and len(ci) == 2, f"{name} ci95 must be [lo, hi]"
    low, high = ci
    assert isinstance(low, (int, float)) and isinstance(high, (int, float)), name
    assert low <= high, f"{name} ci95 inverted"
    assert low - 1e-3 <= entry["value"] <= high + 1e-3, f"{name} value outside ci95"


def _check_task_report(report: dict[str, Any], *, path: Path, schema: dict[str, Any]) -> None:
    name = path.name
    jsonschema.validate(report, schema)
    assert report["dataset"]["name"] == "canonical", name
    assert report["dataset"]["version"] == "v1", name
    assert report["split"] == EXPECTED_SPLIT, name
    filename_task, short_sha = _parse_filename(path)
    assert report["task"] == filename_task, name
    assert _SHA40_RE.match(report["git_sha"]), f"{name} git_sha must be 40 hex chars"
    assert report["git_sha"][:8] == short_sha, f"{name} filename SHA != git_sha"
    metrics = report["metrics"]
    assert isinstance(metrics, dict), f"{name} metrics must be an object"
    if metrics:
        for metric_name, entry in metrics.items():
            _check_metric_entry(entry, name=f"{name}.{metric_name}")
        for row in report["per_example"]:
            assert isinstance(row, dict) and "recall_at_5" in row, name
            assert "recall_at_k" not in row, f"{name} uses stale recall_at_k rows"


def _load_reports(
    reports_dir: Path = REPORTS_DIR,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    paths = _discover_reports(reports_dir)
    task_paths, summary_path = _partition(paths)
    schema = _read_json(REPORT_SCHEMA_PATH)
    reports: dict[str, dict[str, Any]] = {}
    for path in task_paths:
        report = _read_json(path)
        _check_task_report(report, path=path, schema=schema)
        task, _ = _parse_filename(path)
        assert task not in reports, f"duplicate task report: {task}"
        reports[task] = report
    return reports, _read_json(summary_path)


def test_committed_reports_are_expected_dev_set() -> None:
    reports, summary = _load_reports()
    assert set(reports) == EXPECTED_TASKS
    assert summary["dataset"] == EXPECTED_DATASET
    assert summary["split"] == EXPECTED_SPLIT
    assert _SHA40_RE.match(summary["git_sha"])


def test_report_shas_agree_with_filenames() -> None:
    reports, summary = _load_reports()
    shas = {report["git_sha"] for report in reports.values()} | {summary["git_sha"]}
    assert len(shas) == 1, f"reports disagree on git_sha: {sorted(shas)}"


def _check_verdicts(
    reports: dict[str, dict[str, Any]], summary: dict[str, Any]
) -> None:
    assert summary["gates"]["passed"] in (True, False)
    for task, report in reports.items():
        assert report["gates"]["passed"] == summary["gates"]["passed"], task
        assert report["gates"]["failures"] == summary["gates"]["failures"], task


def _check_floors(
    reports: dict[str, dict[str, Any]], gates: dict[str, Any]
) -> None:
    fusion = reports["fusion"]
    retrieval = gates["retrieval"]
    recall_floor = float(retrieval["recall_at_5_floor"])
    mrr_floor = float(retrieval["mrr_floor"])
    assert fusion["metrics"]["recall_at_5"]["value"] >= recall_floor
    assert fusion["metrics"]["mrr"]["value"] >= mrr_floor
    for key, floor in gates["slices_floor"].items():
        slice_name = key[: -len(_SLICE_SUFFIX)] if key.endswith(_SLICE_SUFFIX) else key
        entry = fusion["slices"][slice_name]["recall_at_5"]
        assert entry["value"] >= float(floor), key


def test_task_verdicts_match_summary() -> None:
    reports, summary = _load_reports()
    _check_verdicts(reports, summary)


def test_baseline_satisfies_current_floors() -> None:
    reports, _ = _load_reports()
    gates = yaml.safe_load(GATES_PATH.read_text(encoding="utf-8"))
    _check_floors(reports, gates)


def test_no_stale_baseline_artifacts() -> None:
    stale = sorted(REPORTS_DIR.glob(STALE_GLOB))
    assert stale == [], [path.name for path in stale]
