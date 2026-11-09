"""Strict OS gate: unavailable runtime is a failure, not a successful skipped suite."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from civictrace.infrastructure.processing_contract import BoundaryError  # noqa:E402
from civictrace.infrastructure.processing_runner import _preflight  # noqa:E402


def main() -> int:
    try:
        _preflight()
    except BoundaryError as error:
        print(f"BLOCKED: {error.code}; no actual Linux containment result")
        return 1
    environment = {**os.environ, "CIVICTRACE_LINUX_SANDBOX_TESTS": "1"}
    return subprocess.run(  # noqa:S603 -- fixed test module, actual runtime preflight
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "tests/test_linux_processing_isolation.py",
            "--tb=short",
            "--show-capture=no",
        ],
        cwd=ROOT,
        env=environment,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
