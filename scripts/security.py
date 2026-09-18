"""Security gate wrapper.

Runs trivy/semgrep/gitleaks/syft if installed, else warns (Phase 0).
"""

from __future__ import annotations

import shutil
import subprocess
import sys

TOOLS = [
    (["trivy", "fs", "--severity", "CRITICAL,HIGH", "."], "trivy"),
    (["semgrep", "--config", "auto", "--error", "."], "semgrep"),
    (["gitleaks", "detect", "--no-git", "-v"], "gitleaks"),
]


def main() -> int:
    failures = []
    for cmd, name in TOOLS:
        if shutil.which(name) is None:
            print(f"[security] {name} not installed — skipping (install in CI).")
            continue
        r = subprocess.run(cmd)  # noqa: S603 — fixed allowlisted scanner argv, no user input
        if r.returncode != 0:
            failures.append(name)
    if failures:
        print(f"[security] FAILING tools: {failures}")
        return 1
    print("[security] ok (available scanners passed, missing ones warned).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
