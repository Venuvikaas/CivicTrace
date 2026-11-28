"""Regressions for the independent review's coverage and fixture-isolation findings."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest

from scripts import semgrep_gate, trivy_source_gate, verify_ci_postgres_probe


@pytest.mark.parametrize("paths", [[], ["unrelated.py"]])
def test_empty_or_incomplete_source_coverage_blocks(paths: list[str]) -> None:
    with pytest.raises(ValueError):
        semgrep_gate.validate_coverage({"paths": {"scanned": paths}}, {"auth.py"})


def test_duplicate_control_cannot_replace_missing_statement() -> None:
    exceptions = [
        {"path": "frozen.py", "rule": "sql", "start_line": line, "end_line": line}
        for line in (1, 2)
    ]
    finding = {"path": "frozen.py", "check_id": "sql", "start": {"line": 1}, "end": {"line": 1}}
    with pytest.raises(ValueError):
        semgrep_gate.validate_frozen_controls({"results": [finding, finding.copy()]}, exceptions)


def test_changed_template_diagnostic_needs_review(tmp_path: Path) -> None:
    policy_dir = tmp_path / "tools/security"
    policy_dir.mkdir(parents=True)
    source = tmp_path / "template.yaml"
    source.write_text("{{ .Values.fixture }}\n")
    error = {"path": "template.yaml", "code": 2, "level": "warn", "type": "Other syntax error"}
    entry = {
        **error,
        "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "expires": (dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1)).isoformat(),
    }
    (policy_dir / "semgrep-template-diagnostics.json").write_text(json.dumps([entry]))
    semgrep_gate.validate_errors({"errors": [error]}, tmp_path)
    source.write_text("{{ changed }}\n")
    with pytest.raises(ValueError):
        semgrep_gate.validate_errors({"errors": [error]}, tmp_path)


def test_policy_substitution_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    policy = tmp_path / "policy.yaml"
    policy.write_text("rules: []\n")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sha256": "0" * 64, "rule_ids": []}))
    monkeypatch.setattr(semgrep_gate, "POLICY", policy)
    monkeypatch.setattr(semgrep_gate, "MANIFEST", manifest)
    with pytest.raises(ValueError):
        semgrep_gate.checked_policy()


def test_browser_process_never_receives_database_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "synthetic-runtime-credential")
    monkeypatch.setenv("CIVICTRACE_AUTH_DATABASE_URL", "synthetic-identity-credential")
    monkeypatch.setenv("PGPASSWORD", "synthetic-admin-credential")
    monkeypatch.setenv("OIDC_CLIENT_SECRET", "synthetic-provider-credential")
    env = verify_ci_postgres_probe.browser_environment(
        "http://127.0.0.1:12345/api/v1", "http://127.0.0.1:23456"
    )
    assert (
        not {"DATABASE_URL", "CIVICTRACE_AUTH_DATABASE_URL", "PGPASSWORD", "OIDC_CLIENT_SECRET"}
        & env.keys()
    )
    assert env["E2E_API_BASE"] == "http://127.0.0.1:12345/api/v1"
    assert env["E2E_WEB_BASE"] == "http://127.0.0.1:23456"


def test_trivy_filter_environment_is_not_inherited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIVY_SCANNERS", "license")
    monkeypatch.setenv("TRIVY_SKIP_FILES", "**/package-lock.json")
    monkeypatch.setenv("TRIVY_IGNORE_UNFIXED", "true")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "synthetic-never-forwarded")
    env = trivy_source_gate.environment(tmp_path)
    assert not any(key.startswith(("TRIVY_", "AWS_")) for key in env)


@pytest.mark.parametrize(
    "report", [{}, {"Results": []}, {"Results": [{"Target": "other-lock.json"}]}]
)
def test_clean_report_without_lockfile_coverage_is_rejected(report: dict) -> None:
    with pytest.raises(ValueError):
        trivy_source_gate.check_report(report, {})
