"""Regressions for real scanner failure propagation and narrow frozen SQL triage."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import deploy_probe, security, semgrep_gate


def fixture(tmp_path: Path):  # type: ignore[no-untyped-def]
    path = tmp_path / "frozen.py"
    path.write_text("safe constant SQL\n")
    finding = {
        "path": "frozen.py",
        "check_id": "sql-rule",
        "start": {"line": 1},
        "end": {"line": 1},
    }
    entry = {
        "path": "frozen.py",
        "rule": "sql-rule",
        "start_line": 1,
        "end_line": 1,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "expires": "2026-12-22",
        "reason": "Reviewed constant only",
    }
    return {"results": [finding], "errors": [], "paths": {"scanned": ["frozen.py"]}}, [entry]


def test_exact_reviewed_statement_only(tmp_path: Path) -> None:
    report, entries = fixture(tmp_path)
    assert semgrep_gate.evaluate(report, entries, tmp_path, dt.date(2026, 11, 22)) == (1, 0)
    (tmp_path / "frozen.py").write_text("changed SQL\n")
    assert semgrep_gate.evaluate(report, entries, tmp_path, dt.date(2026, 11, 22)) == (0, 1)


@pytest.mark.parametrize("change", ["new-rule", "new-line", "expired", "duplicate", "unknown"])
def test_other_findings_remain_blocking(tmp_path: Path, change: str) -> None:
    report, entries = fixture(tmp_path)
    if change == "new-rule":
        report["results"][0]["check_id"] = "other-rule"
    elif change == "new-line":
        report["results"][0]["end"]["line"] = 2
    elif change == "expired":
        entries[0]["expires"] = "2026-11-21"
    elif change == "duplicate":
        entries.append(entries[0].copy())
    else:
        entries.clear()
    assert semgrep_gate.evaluate(report, entries, tmp_path, dt.date(2026, 11, 22)) == (0, 1)


@pytest.mark.parametrize("report", [{"results": [], "errors": ["parser failed"]}, {}])
def test_scanner_errors_never_pass(tmp_path: Path, report: dict) -> None:
    with pytest.raises(ValueError):
        semgrep_gate.evaluate(report, [], tmp_path, dt.date(2026, 11, 22))


def test_trivy_findings_fail_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security.shutil, "which", lambda name: name)
    monkeypatch.setattr(security.os, "makedirs", lambda *a, **kw: None)

    def scanner(argv, **kwargs):  # type: ignore[no-untyped-def]
        # Trivy defaults to zero for findings; only the requested policy fails.
        rc = 1 if "scripts/trivy_source_gate.py" in argv else 0
        return SimpleNamespace(returncode=rc)

    monkeypatch.setattr(security.subprocess, "run", scanner)
    assert security.main() == 1


@pytest.mark.parametrize(
    "status,code,expected",
    [
        (503, "postgresql_control_required", 0),
        (503, "other_error", 1),
        (201, "", 1),
    ],
)
def test_negative_probe_requires_exact_refusal(
    monkeypatch: pytest.MonkeyPatch, status: int, code: str, expected: int
) -> None:
    monkeypatch.setattr("sys.argv", ["probe", "--expect-control-role-refusal"])
    monkeypatch.setattr(
        deploy_probe,
        "_request",
        lambda method, *a: (
            (status, json.dumps({"code": code})) if method == "POST" else (200, "{}")
        ),
    )
    assert deploy_probe.main() == expected
