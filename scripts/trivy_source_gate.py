"""Fresh fixed-policy source scan, lockfile coverage and a real detection control.

No pre-existing report, inherited scanner options or repository ignore/config is
accepted as clearance. Source Python dependencies have no lockfile; their image
inventory/security gate is a separate required check.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
POLICY = [
    "--scanners",
    "vuln,secret",
    "--pkg-types",
    "os,library",
    "--severity",
    "HIGH,CRITICAL",
    "--ignore-unfixed=false",
    "--ignore-status",
    "",
    "--ignorefile",
    "",
    "--ignore-policy",
    "",
    "--secret-config",
    "",
    "--vex",
    "",
    "--sbom-sources",
    "",
    "--list-all-pkgs=true",
    "--parallel",
    "1",
    "--disable-telemetry",
    "--skip-version-check",
    "--no-progress",
    "--timeout",
    "10m",
]


def environment(home: Path) -> dict[str, str]:
    return {
        **{
            key: value
            for key, value in os.environ.items()
            if key in {"PATH", "SYSTEMROOT", "WINDIR", "SSL_CERT_FILE", "SSL_CERT_DIR"}
        },
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "TMPDIR": str(home),
        "NO_COLOR": "1",
    }


def check_report(report: dict[str, Any], lock: dict[str, Any]) -> int:
    if not isinstance(report.get("Results"), list):
        raise ValueError("Missing scan inventory")
    results = [
        item
        for item in report["Results"]
        if item.get("Target", "").replace("\\", "/") == "apps/web/package-lock.json"
    ]
    if len(results) != 1 or results[0].get("Class") != "lang-pkgs":
        raise ValueError("Expected web lockfile was not scanned")
    packages = {(p["Name"], p["Version"]) for p in results[0].get("Packages", [])}
    for name in ("next", "react", "react-dom", "pdfjs-dist"):
        version = lock["packages"]["node_modules/" + name]["version"]
        if (name, version) not in packages:
            raise ValueError("Required lockfile package missing")
    return sum(
        len(item.get("Vulnerabilities", [])) + len(item.get("Secrets", []))
        for item in report["Results"]
    )


def main() -> int:
    output = ROOT / "build"
    output.mkdir(exist_ok=True)
    raw = output / "trivy.json"
    raw.unlink(missing_ok=True)
    (output / "trivy-acquisition.json").unlink(missing_ok=True)
    scanner = shutil.which("trivy")
    if scanner is None:
        print("[trivy] FAIL: scanner unavailable")
        return 1
    try:
        with tempfile.TemporaryDirectory(prefix="ct-trivy-source-") as tmp:
            private = Path(tmp)
            env = environment(private)
            argv = [scanner, "--config", "", "--cache-dir", str(private / "cache"), "fs"]
            result = subprocess.run(  # noqa:S603 -- resolved scanner, fixed policy
                [*argv, *POLICY, "--exit-code", "1", "--format", "json", "--output", str(raw), "."],
                cwd=ROOT,
                env=env,
                check=False,
                timeout=660,
            )
            if result.returncode not in (0, 1):
                raise ValueError("Scanner execution failed")
            report = json.loads(raw.read_text())
            findings = check_report(
                report, json.loads((ROOT / "apps/web/package-lock.json").read_text())
            )
            # A known vulnerable manifest is scanned, never installed or executed.
            control = private / "control"
            control.mkdir()
            (control / "requirements.txt").write_text("PyJWT==1.7.1\n")
            control_report = private / "control.json"
            proof = subprocess.run(  # noqa:S603 -- fixed scanner and inert manifest
                [
                    *argv,
                    *POLICY,
                    "--skip-db-update",
                    "--exit-code",
                    "1",
                    "--format",
                    "json",
                    "--output",
                    str(control_report),
                    str(control),
                ],
                cwd=private,
                env=env,
                check=False,
                timeout=120,
            )
            detected = proof.returncode == 1 and any(
                vulnerability.get("PkgName", "").lower() == "pyjwt"
                for item in json.loads(control_report.read_text()).get("Results", [])
                for vulnerability in item.get("Vulnerabilities", [])
            )
            if not detected:
                raise ValueError("Known vulnerability detection control failed")
            (output / "trivy-acquisition.json").write_text(
                json.dumps(
                    {
                        "scope": "fresh_source_scan",
                        "scanners": ["vuln", "secret"],
                        "web_lockfile_coverage": True,
                        "known_vulnerability_detected": True,
                        "findings": findings,
                        "scanner_exit": result.returncode,
                        "python_source_lockfile": False,
                        "production_acceptance": False,
                    },
                    indent=2,
                )
                + "\n"
            )
            print(f"[trivy] lockfile coverage/control verified; {findings} blocking findings")
            return 0 if result.returncode == 0 and findings == 0 else 1
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        print("[trivy] FAIL: acquisition, coverage or positive control failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
