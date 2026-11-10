"""End-to-end tests for evals/runner.py (canonical@v1, tmp copy)."""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import pytest

from evals.dataset import (
    DatasetError,
)
from evals.dataset import (
    check_test_split_allowance as ledger_allowance,
)
from evals.dataset import (
    claim_test_split_run as ledger_claim,
)
from evals.dataset import (
    complete_test_split_run as ledger_complete,
)
from evals.dataset import (
    read_test_split_ledger as ledger_read,
)
from evals.dataset import (
    record_test_split_run as ledger_record,
)
from evals.dataset import (
    test_split_ledger_path as ledger_path_for,
)

REPO = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO / "evals" / "datasets" / "canonical" / "v1"
REPORT_SCHEMA = REPO / "evals" / "schema" / "report.schema.json"

ALL_TASKS = "exact,lexical,table,semantic,fusion,rerank,router,computation,adversarial"
# Single-route arms: a query is eligible only when the arm is in its gold
# allowed_routes. fusion/rerank/router run every split query; semantic has
# no eligible queries while F-06 provides no embedding model.
ARM_TASKS = ("exact", "lexical", "table")
WHOLE_SPLIT_TASKS = ("fusion", "rerank", "router")


def _run_runner(
    dataset_dir: Path,
    *,
    split: str = "dev",
    tasks: str = ALL_TASKS,
    mode: str = "ci",
    report_dir: Path | None = None,
) -> subprocess.CompletedProcess:
    report_dir = report_dir or REPO / "evals" / "reports"
    return subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO / "evals" / "runner.py"),
            "--dataset",
            f"{dataset_dir.parent.name}@{dataset_dir.name}",
            "--unsafe-synthetic-fixtures",
            "--split",
            split,
            "--mode",
            mode,
            "--tasks",
            tasks,
            "--report-dir",
            str(report_dir),
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=180,
    )


def _dataset_queries() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    text = (DATASET_DIR / "queries.jsonl").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _eligible_ids(split: str, task: str) -> set[str]:
    """Gold eligible query ids for a retrieval arm (mirrors _task_arm)."""
    ids: set[str] = set()
    for q in _dataset_queries():
        if q["split"] != split:
            continue
        if task in WHOLE_SPLIT_TASKS:
            ids.add(q["id"])
        elif task in q.get("allowed_routes", []):
            ids.add(q["id"])
    return ids


def _load_reports(report_dir: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    reports: dict[str, dict[str, Any]] = {}
    summary: dict[str, Any] = {}
    for path in report_dir.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        if path.name.startswith("summary_"):
            summary = data
        else:
            reports[data["task"]] = data
    return reports, summary


def _assert_ci95(entry: dict[str, Any], *, name: str) -> None:
    assert {"value", "ci95", "n"} <= set(entry), name
    ci = entry["ci95"]
    assert isinstance(ci, list) and len(ci) == 2, name
    low, high = ci
    assert isinstance(low, (int, float)) and isinstance(high, (int, float)), name
    assert low <= high, name
    # Point estimate must sit inside its own interval (1e-3 rounding slack).
    assert low - 1e-3 <= entry["value"] <= high + 1e-3, name
    assert entry["n"] > 0, name


def test_runner_end_to_end_passes(tmp_path: Path) -> None:
    result = _run_runner(DATASET_DIR, report_dir=tmp_path)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "gates: PASS" in result.stdout

    reports, summary = _load_reports(tmp_path)
    assert set(reports) == set(ALL_TASKS.split(","))
    assert summary["gates"]["passed"] is True

    schema = json.loads(REPORT_SCHEMA.read_text(encoding="utf-8"))
    for _task, report in reports.items():
        jsonschema.validate(report, schema)
        assert report["schema_version"] == "eval-report/v1"
        assert report["dataset"]["name"] == "canonical"
        assert report["dataset"]["version"] == "v1"
        assert len(report["dataset"]["hash"]) == 64
        assert report["git_sha"]
        assert report["metrics"] or report["extras"]

    # Semantic has no model (F-06): skipped explicitly, never faked.
    semantic = reports["semantic"]
    assert semantic["metrics"] == {}
    assert semantic["extras"] == {"skipped": "no model"}
    assert semantic["per_example"] == []

    # Every other task publishes full metric entries with CIs over exactly
    # its eligible rows — no duplicated fused numbers, no slice buckets.
    for task, report in reports.items():
        if task in ("semantic", "computation", "adversarial"):
            continue
        expected = _eligible_ids("dev", task)
        assert expected, task
        assert set(report["metrics"]) == {"recall_at_5", "mrr", "ndcg", "route_f1"}, task
        for name, entry in report["metrics"].items():
            _assert_ci95(entry, name=f"{task}.{name}")
            assert entry["n"] == len(expected), f"{task}.{name}"
        got_ids = {row["query_id"] for row in report["per_example"]}
        assert got_ids == expected, task

    # Arm filtering is real: single-route arms cover strict subsets of dev,
    # except lexical, which every dev query allows — lexical still runs its
    # own arm (routes_requested=["lexical"]), so its values differ from the
    # fused union deterministically.
    dev_ids = {q["id"] for q in _dataset_queries() if q["split"] == "dev"}
    assert len(dev_ids) == 30
    for task in ("exact", "table"):
        arm_ids = _eligible_ids("dev", task)
        assert 0 < len(arm_ids) < len(dev_ids), task
    assert _eligible_ids("dev", "lexical") == dev_ids
    assert _eligible_ids("dev", "fusion") == dev_ids
    assert (
        reports["lexical"]["metrics"]["recall_at_5"]["value"]
        != reports["fusion"]["metrics"]["recall_at_5"]["value"]
    )


def test_runner_semantic_task_skipped_without_model(tmp_path: Path) -> None:
    result = _run_runner(DATASET_DIR, tasks="semantic", report_dir=tmp_path)
    # Fail-closed: fusion/adversarial/computation reports are missing, but
    # the semantic report is still written with its skip marker.
    assert result.returncode == 1
    reports, summary = _load_reports(tmp_path)
    assert set(reports) == {"semantic"}
    assert reports["semantic"]["metrics"] == {}
    assert reports["semantic"]["extras"] == {"skipped": "no model"}
    assert reports["semantic"]["gates"]["passed"] is False
    assert summary["gates"]["passed"] is False


def test_runner_failing_gates_match_summary(tmp_path: Path) -> None:
    result = _run_runner(DATASET_DIR, tasks="exact", report_dir=tmp_path)
    assert result.returncode == 1
    assert "FAIL" in result.stdout
    reports, summary = _load_reports(tmp_path)
    assert set(reports) == {"exact"}
    assert reports["exact"]["gates"]["passed"] is False
    assert reports["exact"]["gates"]["failures"] == summary["gates"]["failures"]
    assert summary["gates"]["passed"] is False


def test_runner_single_task_reports_whole_dev_split(tmp_path: Path) -> None:
    # Whole-split reporting (not a slice bucket) is verified on the dev
    # split: the locked official test split must never run in the normal
    # suite (EXECUTION.md §9.1 "test once per release"), so the same code
    # path is exercised with dev fixtures instead.
    result = _run_runner(DATASET_DIR, split="dev", mode="ci", tasks="fusion", report_dir=tmp_path)
    # A fusion-only run omits other tasks, so gates fail closed — but the
    # fusion report itself must still cover the whole dev split.
    assert result.returncode == 1
    reports, _ = _load_reports(tmp_path)
    dev_ids = {q["id"] for q in _dataset_queries() if q["split"] == "dev"}
    assert len(dev_ids) == 30
    for name, entry in reports["fusion"]["metrics"].items():
        _assert_ci95(entry, name=f"fusion.{name}")
        assert entry["n"] == len(dev_ids), name
    got_ids = {row["query_id"] for row in reports["fusion"]["per_example"]}
    assert got_ids == dev_ids


def test_release_workflow_preserved_without_running_test_split() -> None:
    # The explicit release workflow for the official test split must keep
    # existing (Makefile eval-release); this pins it without executing it.
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    release_block = makefile[makefile.index("eval-release") :]
    assert "--split test" in release_block.split("\n\n")[0]
    assert "--mode release" in release_block.split("\n\n")[0]
    assert "--release-tag" in release_block.split("\n\n")[0]


def _strip_volatile(report: dict[str, Any]) -> dict[str, Any]:
    """Remove wall-clock/timing fields so runs can be compared byte-wise."""

    def _strip_extras(extras: Any) -> None:
        if isinstance(extras, dict):
            extras.pop("latency_p50_ms", None)
            extras.pop("latency_p95_ms", None)

    report.pop("generated_at", None)
    for row in report.get("per_example", []):
        if isinstance(row, dict):
            row.pop("latency_ms", None)
    _strip_extras(report.get("extras"))
    tasks = report.get("tasks", {})
    if isinstance(tasks, dict):
        for task_block in tasks.values():
            if isinstance(task_block, dict):
                _strip_extras(task_block.get("extras"))
    return report


def test_runner_reports_reproducible(tmp_path: Path) -> None:
    first = tmp_path / "a"
    second = tmp_path / "b"
    first.mkdir()
    second.mkdir()
    r1 = _run_runner(DATASET_DIR, report_dir=first)
    r2 = _run_runner(DATASET_DIR, report_dir=second)
    assert r1.returncode == 0, f"stderr: {r1.stderr}"
    assert r2.returncode == 0, f"stderr: {r2.stderr}"
    names1 = sorted(p.name for p in first.glob("*.json"))
    names2 = sorted(p.name for p in second.glob("*.json"))
    assert names1 == names2
    for name in names1:
        a = _strip_volatile(json.loads((first / name).read_text(encoding="utf-8")))
        b = _strip_volatile(json.loads((second / name).read_text(encoding="utf-8")))
        assert a == b, name


def test_runner_sets_deterministic_ocr_profile_by_default() -> None:
    # The evals runner must default to heuristic OCR so the canonical corpus
    # extracts identically with or without PaddleOCR installed (gate floors
    # were calibrated on this path). An explicit CIVICTRACE_OCR=auto opts
    # back into the real substrate.
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            "import evals.runner, os; print(os.environ.get('CIVICTRACE_OCR'))",
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=180,
    )
    assert result.returncode == 0, f"stderr: {result.stderr}"
    # Last line: importing the runner may print unrelated banners (e.g. a
    # PyMuPDF deprecation notice) to stdout on some installations.
    assert result.stdout.strip().splitlines()[-1] == "heuristic"


def _read_summary(report_dir: Path) -> dict[str, Any]:
    summaries = sorted(report_dir.glob("summary_*.json"))
    assert len(summaries) == 1
    return json.loads(summaries[0].read_text(encoding="utf-8"))


def test_runner_summary_records_heuristic_profile(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.delenv("CIVICTRACE_OCR", raising=False)
    before = os.environ.get("CIVICTRACE_OCR")
    # Partial task list: the gates verdict fails by design (other tasks
    # absent), but the summary artifact is still written - that is what
    # this test inspects.
    result = _run_runner(DATASET_DIR, split="dev", tasks="exact", report_dir=tmp_path)
    assert result.returncode == 1
    summary = _read_summary(tmp_path)
    assert summary["extraction_profile"] == "heuristic"
    # Existing report contract unchanged.
    assert summary["dataset"] == "canonical@v1"
    assert summary["split"] == "dev"
    assert summary["mode"] == "ci"
    assert set(summary["tasks"]) == {"exact"}
    # Report generation must not leak the profile into the parent process.
    assert os.environ.get("CIVICTRACE_OCR") == before


def test_runner_summary_distinguishes_requested_auto_from_effective_profile(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("CIVICTRACE_OCR", "auto")
    result = _run_runner(DATASET_DIR, split="dev", tasks="exact", report_dir=tmp_path)
    assert result.returncode == 1
    summary = _read_summary(tmp_path)
    assert summary["requested_extraction_profile"] == "auto"
    assert summary["extraction_profile"] == "heuristic"
    assert summary["processing_isolation"] == "unsafe-synthetic"


def test_runner_test_split_requires_release_mode(tmp_path: Path) -> None:
    result = _run_runner(DATASET_DIR, split="test", report_dir=tmp_path)
    assert result.returncode == 1
    assert "release" in result.stderr
    # The lock trips before any query executes: no report artifacts consumed
    # or produced from the official test split.
    assert list(tmp_path.glob("*.json")) == []


def test_test_split_ledger_missing_means_zero_runs(tmp_path: Path) -> None:
    ledger = tmp_path / "test_split_runs.json"
    assert ledger_read(ledger) == []
    assert ledger_allowance(DATASET_DIR, "v9.9", ledger_path=ledger) is None


def test_test_split_ledger_default_path_and_env_override(tmp_path: Path, monkeypatch: Any) -> None:
    assert ledger_path_for(DATASET_DIR) == DATASET_DIR / "test_split_runs.json"
    override = tmp_path / "custom-ledger.json"
    monkeypatch.setenv("CIVICTRACE_TEST_SPLIT_LEDGER", str(override))
    assert ledger_path_for(DATASET_DIR) == override


def test_test_split_ledger_records_then_denies_same_tag(tmp_path: Path) -> None:
    ledger = tmp_path / "test_split_runs.json"
    ledger_record(
        DATASET_DIR,
        "v9.9",
        {"git_sha": "abc123", "mode": "release", "result": "pass"},
        ledger_path=ledger,
    )
    runs = ledger_read(ledger)
    assert len(runs) == 1
    assert runs[0]["release_tag"] == "v9.9"
    assert runs[0]["git_sha"] == "abc123"
    assert runs[0]["finished_at"]
    # Same tag is now denied; a different tag is still allowed.
    denial = ledger_allowance(DATASET_DIR, "v9.9", ledger_path=ledger)
    assert denial is not None and "v9.9" in denial
    assert ledger_allowance(DATASET_DIR, "v9.10", ledger_path=ledger) is None
    # No stray temp files left behind by the atomic write.
    assert list(tmp_path.glob("*.tmp")) == []


def test_test_split_ledger_corrupt_fails_closed(tmp_path: Path) -> None:
    ledger = tmp_path / "test_split_runs.json"
    ledger.write_text("not json{{{", encoding="utf-8")
    denial = ledger_allowance(DATASET_DIR, "v9.9", ledger_path=ledger)
    assert denial is not None and "unreadable" in denial
    ledger.write_text(json.dumps({"runs": "nope"}), encoding="utf-8")
    denial = ledger_allowance(DATASET_DIR, "v9.9", ledger_path=ledger)
    assert denial is not None


def test_test_split_claim_consumes_allowance_before_completion(tmp_path: Path) -> None:
    ledger = tmp_path / "test_split_runs.json"
    ledger_claim(DATASET_DIR, "v9.9", {"git_sha": "abc123", "mode": "release"}, ledger_path=ledger)
    runs = ledger_read(ledger)
    assert len(runs) == 1
    assert runs[0]["status"] == "started"
    assert "result" not in runs[0]
    # A crash between claim and completion must still deny a rerun.
    denial = ledger_allowance(DATASET_DIR, "v9.9", ledger_path=ledger)
    assert denial is not None and "no" in denial and "override" in denial
    assert ledger_allowance(DATASET_DIR, "v9.10", ledger_path=ledger) is None


def test_test_split_double_claim_and_completion_without_claim_fail_closed(tmp_path: Path) -> None:
    ledger = tmp_path / "test_split_runs.json"
    entry = {"git_sha": "abc123", "mode": "release"}
    ledger_claim(DATASET_DIR, "v9.9", entry, ledger_path=ledger)
    with pytest.raises(DatasetError, match="already has a ledger entry"):
        ledger_claim(DATASET_DIR, "v9.9", entry, ledger_path=ledger)
    with pytest.raises(DatasetError, match="no open claim"):
        ledger_complete(DATASET_DIR, "v9.10", {"result": "pass"}, ledger_path=ledger)
    # The failed claim/complete attempts left exactly the one opened entry.
    assert len(ledger_read(ledger)) == 1


def test_test_split_complete_closes_claim_with_outcome(tmp_path: Path) -> None:
    ledger = tmp_path / "test_split_runs.json"
    ledger_claim(DATASET_DIR, "v9.9", {"git_sha": "abc123", "mode": "release"}, ledger_path=ledger)
    ledger_complete(
        DATASET_DIR, "v9.9", {"result": "fail", "summary": "s.json"}, ledger_path=ledger
    )
    runs = ledger_read(ledger)
    assert len(runs) == 1
    assert runs[0]["status"] == "completed"
    assert runs[0]["result"] == "fail"
    assert runs[0]["finished_at"]
    denial = ledger_allowance(DATASET_DIR, "v9.9", ledger_path=ledger)
    assert denial is not None and "already executed" in denial


def test_runner_test_split_second_run_same_tag_fails_closed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    # A recorded run for the tag denies a repeat BEFORE any query executes:
    # the locked test split itself is never touched by this test.
    ledger = tmp_path / "test_split_runs.json"
    ledger.write_text(
        json.dumps({"runs": [{"release_tag": "v9.9", "git_sha": "abc", "result": "pass"}]}),
        encoding="utf-8",
    )
    monkeypatch.setenv("CIVICTRACE_TEST_SPLIT_LEDGER", str(ledger))
    report_dir = tmp_path / "reports"
    report_dir.mkdir()
    env = dict(os.environ)
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO / "evals" / "runner.py"),
            "--dataset",
            "canonical@v1",
            "--split",
            "test",
            "--mode",
            "release",
            "--release-tag",
            "v9.9",
            "--tasks",
            "exact",
            "--report-dir",
            str(report_dir),
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=180,
        env=env,
    )
    assert result.returncode == 1
    assert "already executed" in result.stderr
    assert list(report_dir.glob("*.json")) == []
    # The denial must not mutate the ledger.
    assert len(ledger_read(ledger)) == 1


def test_runner_missing_dataset_fails(tmp_path: Path) -> None:
    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            str(REPO / "evals" / "runner.py"),
            "--dataset",
            "nonexistent@v1",
            "--report-dir",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        cwd=REPO,
        timeout=30,
    )
    assert result.returncode == 1
    assert "not found" in result.stderr


def test_runner_broken_retriever_fails_gates(tmp_path: Path) -> None:
    broken_root = REPO / "evals" / "datasets" / "broken" / "v1"
    if broken_root.exists():
        shutil.rmtree(broken_root)
    broken_root.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(DATASET_DIR, broken_root)
    queries_path = broken_root / "queries.jsonl"
    lines = queries_path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        row = json.loads(line)
        row["allowed_routes"] = ["nonexistent_route"]
        lines[i] = json.dumps(row, sort_keys=True)
    queries_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    try:
        result = subprocess.run(  # noqa: S603
            [
                sys.executable,
                str(REPO / "evals" / "runner.py"),
                "--dataset",
                "broken@v1",
                "--split",
                "dev",
                "--mode",
                "ci",
                "--tasks",
                "exact,lexical,fusion,router,computation,adversarial",
                "--report-dir",
                str(tmp_path),
            ],
            capture_output=True,
            text=True,
            cwd=REPO,
            timeout=180,
        )
        assert result.returncode == 1
        combined = result.stdout + result.stderr
        assert "FAIL" in combined or "not one of" in combined or "invalid" in combined.lower()
    finally:
        shutil.rmtree(broken_root.parent, ignore_errors=True)


_runner_module: Any | None = None


def _runner_module_loaded() -> Any:
    """Import evals/runner.py in-process for pure-function unit tests.

    The module disables logging and defaults evaluation environment
    (AUTH_MODE, CIVICTRACE_OCR) at import time; restore both immediately so
    the test session is unaffected.
    """
    global _runner_module
    if _runner_module is None:
        spec = importlib.util.spec_from_file_location(
            "civictrace_eval_runner", REPO / "evals" / "runner.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        saved_environ = dict(os.environ)
        saved_level = logging.root.manager.disable
        try:
            spec.loader.exec_module(module)
        finally:
            os.environ.clear()
            os.environ.update(saved_environ)
            logging.disable(saved_level)
        _runner_module = module
    return _runner_module


def _metric_row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "query_id": "q-unit",
        "query": "unit",
        "task": "fusion",
        "required_route": "lexical",
        "allowed_routes": ["lexical"],
        "routes_requested": ["lexical"],
        "top_k": 10,
        "handles": [],
        "relevant": set(),
        "graded": {},
        "slices": {"language": "en"},
        "latency_ms": 1.0,
        "routes_used": ["lexical"],
    }
    row.update(overrides)
    return row


def _unit_bundle(seed: int = 12345) -> Any:
    return SimpleNamespace(seed=seed)


def test_compute_task_metrics_recall_is_recall_at_5() -> None:
    runner = _runner_module_loaded()
    ranked = [f"h{i}" for i in range(10)]
    # Relevant handle at rank 7: visible at k=10, invisible at k=5.
    rows = [_metric_row(handles=ranked, relevant={"h6"}, graded={"h6": 2})]
    res = runner._compute_task_metrics("fusion", rows, _unit_bundle())
    assert res["metrics"]["recall_at_5"]["value"] == 0.0
    assert res["metrics"]["recall_at_5"]["n"] == 1
    rows = [_metric_row(handles=ranked, relevant={"h2"}, graded={"h2": 2})]
    res = runner._compute_task_metrics("fusion", rows, _unit_bundle())
    assert res["metrics"]["recall_at_5"]["value"] == 1.0


def test_compute_task_metrics_exact_target_is_deterministic() -> None:
    runner = _runner_module_loaded()
    # No grade-2 handle: the deterministically smallest handle wins,
    # regardless of set iteration order. Rank-1 "b" misses target "a".
    rows = [_metric_row(handles=["b", "a"], relevant={"a", "b"}, graded={"a": 1, "b": 1}, top_k=5)]
    res = runner._compute_task_metrics("fusion", rows, _unit_bundle())
    assert res["extras"]["exact_target_rate"] == 0.0
    # Grade-2 authoritative handle is preferred even when not smallest.
    rows = [_metric_row(handles=["b", "x"], relevant={"a", "b"}, graded={"a": 1, "b": 2}, top_k=5)]
    res = runner._compute_task_metrics("fusion", rows, _unit_bundle())
    assert res["extras"]["exact_target_rate"] == 1.0


def test_compute_task_metrics_publishes_full_entries() -> None:
    runner = _runner_module_loaded()
    rows = [
        _metric_row(
            query_id="q1",
            handles=["h1", "h2"],
            relevant={"h1"},
            graded={"h1": 2},
            top_k=5,
        ),
        _metric_row(
            query_id="q2",
            handles=["h9", "h1"],
            relevant={"h1"},
            graded={"h1": 2},
            top_k=5,
        ),
    ]
    res = runner._compute_task_metrics("fusion", rows, _unit_bundle())
    assert set(res["metrics"]) == {"recall_at_5", "mrr", "ndcg", "route_f1"}
    for name, entry in res["metrics"].items():
        _assert_ci95(entry, name=name)
        assert entry["n"] == len(rows), name
    assert {row["query_id"] for row in res["per_example"]} == {"q1", "q2"}
