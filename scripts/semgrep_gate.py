"""Fresh pinned source scan with coverage and known-detection controls."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = ROOT / "docs/security/semgrep-reviewed-migrations.json"
POLICY = ROOT / "tools/security/semgrep-default.yaml"
MANIFEST = ROOT / "tools/security/semgrep-policy.json"
GCM_RULE = "javascript.node-crypto.security.gcm-no-tag-length.gcm-no-tag-length"
CRITICAL_PATHS = {
    "apps/web/lib/auth/store.ts",
    "apps/api/main.py",
    "civictrace/infrastructure/auth_config.py",
    "civictrace/infrastructure/postgres_context.py",
    "scripts/semgrep_gate.py",
    "scripts/trivy_source_gate.py",
    "scripts/security.py",
    "scripts/verify_runtime_image_security.py",
    "scripts/verify_ci_postgres_probe.py",
    "migrations/versions/0013_evidence_review_integrity.py",
    "migrations/versions/0014_secure_disclosure.py",
    "migrations/versions/0015_postgres_tenant_security.py",
    "migrations/versions/0016_audit_context_integrity.py",
}


def validate_coverage(report: dict[str, Any], required: set[str]) -> None:
    scanned = report.get("paths", {}).get("scanned", [])
    if not scanned or not required <= {Path(p).as_posix() for p in scanned}:
        raise ValueError("Required security-critical source coverage missing")


def validate_errors(report: dict[str, Any], root: Path) -> None:
    # Raw Go templates are not YAML before rendering. Only reviewed hash-bound
    # diagnostics are recognized; deploy CI separately checks rendered syntax.
    allowed_path = root / "tools/security/semgrep-template-diagnostics.json"
    allowed = json.loads(allowed_path.read_text()) if allowed_path.exists() else []
    for error in report.get("errors", []):
        matches = [
            item
            for item in allowed
            if all(error.get(key) == item[key] for key in ("path", "code", "level", "type"))
            and hashlib.sha256((root / item["path"]).read_bytes()).hexdigest() == item["sha256"]
            and dt.date.fromisoformat(item["expires"]) >= dt.datetime.now(dt.UTC).date()
        ]
        if len(matches) != 1:
            raise ValueError("Unreviewed scanner parse/error diagnostic")


def evaluate(
    report: dict[str, Any], exceptions: list[dict[str, Any]], root: Path, today: dt.date
) -> tuple[int, int]:
    validate_coverage(report, set())
    validate_errors(report, root)
    if not isinstance(report.get("results"), list):
        raise ValueError("Missing findings inventory")
    reviewed = 0
    blocked = 0
    for finding in report["results"]:
        path = (root / finding["path"]).resolve()
        relative = path.relative_to(root.resolve()).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        matches = [
            item
            for item in exceptions
            if item["path"] == relative
            and item["rule"] == finding["check_id"]
            and item["start_line"] == finding["start"]["line"]
            and item["end_line"] == finding["end"]["line"]
            and item["sha256"] == digest
            and dt.date.fromisoformat(item["expires"]) >= today
            and item["reason"].strip()
        ]
        if len(matches) == 1:
            reviewed += 1
        else:
            blocked += 1
    return reviewed, blocked


def validate_frozen_controls(report: dict[str, Any], exceptions: list[dict[str, Any]]) -> None:
    expected = {(e["path"], e["rule"], e["start_line"], e["end_line"]) for e in exceptions}
    observed = [
        (f["path"], f["check_id"], f["start"]["line"], f["end"]["line"]) for f in report["results"]
    ]
    if not expected or any(observed.count(identity) != 1 for identity in expected):
        raise ValueError("Distinct frozen SQL detection controls missing or duplicated")


def checked_policy() -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads(MANIFEST.read_text())
    data = POLICY.read_bytes()
    rules = yaml.safe_load(data)["rules"]
    if hashlib.sha256(data).hexdigest() != manifest["sha256"] or not rules:
        raise ValueError("Pinned policy changed or empty")
    if sorted(rule["id"] for rule in rules) != manifest["rule_ids"]:
        raise ValueError("Pinned rule inventory mismatch")
    return manifest


def main() -> int:
    raw = ROOT / "build/semgrep.json"
    raw.parent.mkdir(exist_ok=True)
    raw.unlink(missing_ok=True)
    (raw.parent / "semgrep-acquisition.json").unlink(missing_ok=True)
    scanner = shutil.which("semgrep")
    if scanner is None:
        print("[semgrep] FAIL: scanner unavailable")
        return 1
    try:
        manifest = checked_policy()
        with tempfile.TemporaryDirectory(prefix="ct-semgrep-") as tmp:
            home = Path(tmp)
            env = {
                key: value
                for key, value in os.environ.items()
                if key in {"PATH", "SYSTEMROOT", "WINDIR", "SSL_CERT_FILE", "SSL_CERT_DIR"}
            }
            env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / "config"), TMPDIR=str(home))
            argv = [
                scanner,
                "scan",
                "--config",
                str(POLICY),
                "--no-rewrite-rule-ids",
                "--disable-version-check",
                "--metrics",
                "off",
                "--strict",
                "--json",
            ]
            result = subprocess.run(  # noqa:S603 -- resolved scanner, pinned policy, fixed argv
                [*argv, "--output", str(raw), "."],
                cwd=ROOT,
                env=env,
                check=False,
                timeout=300,
            )
            if result.returncode not in (0, 2):
                raise ValueError("Scan acquisition failed")
            report = json.loads(raw.read_text())
            validate_coverage(report, CRITICAL_PATHS)
            if result.returncode != 0 and not report.get("errors"):
                raise ValueError("Unexplained nonzero scanner exit")
            exceptions = json.loads(EXCEPTIONS.read_text())
            reviewed, blocked = evaluate(report, exceptions, ROOT, dt.datetime.now(dt.UTC).date())
            validate_frozen_controls(report, exceptions)
            if reviewed != len(exceptions):
                raise ValueError("Frozen SQL detection controls missing")
            canary = home / "control.js"
            canary.write_text(
                "const crypto = require('crypto');\n"
                "crypto.createDecipheriv('aes-256-gcm', Buffer.alloc(32), Buffer.alloc(12));\n"
            )
            control_report = home / "control.json"
            subprocess.run(  # noqa:S603 -- inert detection sample, never executed
                [*argv, "--no-git-ignore", "--output", str(control_report), str(canary)],
                cwd=home,
                env=env,
                check=True,
                timeout=90,
            )
            control = json.loads(control_report.read_text())
            if control.get("errors") or GCM_RULE not in {f["check_id"] for f in control["results"]}:
                raise ValueError("GCM detection control failed")
            (ROOT / "build/semgrep-acquisition.json").write_text(
                json.dumps(
                    {
                        "policy_sha256": manifest["sha256"],
                        "pinned_rules": len(manifest["rule_ids"]),
                        "critical_paths_scanned": sorted(CRITICAL_PATHS),
                        "frozen_controls": reviewed,
                        "gcm_detection_control": True,
                        "blocking_findings": blocked,
                        "recognized_template_diagnostics": len(report.get("errors", [])),
                        "scanner_exit": result.returncode,
                        "production_acceptance": False,
                    },
                    indent=2,
                )
                + "\n"
            )
            print(
                f"[semgrep] pinned policy/coverage/controls verified; {blocked} blocking findings"
            )
            return 1 if blocked else 0
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        print(
            "[semgrep] FAIL: policy, acquisition, coverage, findings or controls; inspect raw JSON"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
