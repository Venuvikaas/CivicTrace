"""Security gate wrapper.

Runs trivy/semgrep/gitleaks/syft if installed. In CI (CI=true), missing
tools are failures. Locally, missing tools warn. Always generates a SBOM
when syft is available.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

IS_CI = os.environ.get("CI", "").lower() in ("1", "true", "yes")

TOOLS = [
    (["trivy", "fs", "--severity", "CRITICAL,HIGH", "."], "trivy"),
    (["semgrep", "--config", "auto", "--error", "."], "semgrep"),
    (["gitleaks", "detect", "-v", "--config", ".gitleaks.toml"], "gitleaks"),
]


def main() -> int:
    failures = []
    missing = []

    for cmd, name in TOOLS:
        if shutil.which(name) is None:
            missing.append(name)
            continue
        r = subprocess.run(cmd)  # noqa: S603 — fixed allowlisted scanner argv, no user input
        if r.returncode != 0:
            failures.append(name)

    if IS_CI and missing:
        failures.extend(missing)

    syft = shutil.which("syft")
    if syft is not None:
        sbom_path = "build/sbom.spdx.json"
        os.makedirs("build", exist_ok=True)
        r = subprocess.run(  # noqa: S603 - fixed allowlisted scanner argv, no user input
            [syft, ".", "-o", "spdx-json", "--file", sbom_path]
        )
        if r.returncode != 0:
            failures.append("syft")
        else:
            print(f"[security] SBOM written to {sbom_path}")
    elif IS_CI:
        failures.append("syft")

    if failures:
        print(f"[security] FAILING tools: {failures}")
        return 1

    if missing:
        print(f"[security] ok (missing locally: {missing}; required in CI).")
    else:
        print("[security] ok (all scanners passed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
