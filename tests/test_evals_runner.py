"""End-to-end tests for evals/runner.py (canonical@v1, tmp copy)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema

REPO = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO / "evals" / "datasets" / "canonical" / "v1"
REPORT_SCHEMA = REPO / "evals" / "schema" / "report.schema.json"


def _run_runner(
    dataset_dir: Path,
    *,
    split: str = "dev",
    tasks: str = "exact,lexical,fusion,router,computation,adversarial",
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
        timeout=120,
    )


def test_runner_end_to_end_passes(tmp_path: Path) -> None:
    result = _run_runner(DATASET_DIR, report_dir=tmp_path)
    assert result.returncode == 0, f"stderr: {result.stderr}"
    assert "gates: PASS" in result.stdout

    reports = list(tmp_path.glob("*.json"))
    assert len(reports) >= 6

    schema = json.loads(REPORT_SCHEMA.read_text(encoding="utf-8"))
    for report_path in reports:
        if report_path.name.startswith("summary_"):
            continue
        report = json.loads(report_path.read_text(encoding="utf-8"))
        jsonschema.validate(report, schema)
        assert report["schema_version"] == "eval-report/v1"
        assert report["dataset"]["name"] == "canonical"
        assert report["dataset"]["version"] == "v1"
        assert len(report["dataset"]["hash"]) == 64
        assert report["git_sha"]
        assert report["metrics"] or report["extras"]


def test_runner_test_split_requires_release_mode(tmp_path: Path) -> None:
    result = _run_runner(DATASET_DIR, split="test", report_dir=tmp_path)
    assert result.returncode == 1
    assert "release" in result.stderr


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
            timeout=120,
        )
        assert result.returncode == 1
        combined = result.stdout + result.stderr
        assert "FAIL" in combined or "not one of" in combined or "invalid" in combined.lower()
    finally:
        shutil.rmtree(broken_root.parent, ignore_errors=True)
