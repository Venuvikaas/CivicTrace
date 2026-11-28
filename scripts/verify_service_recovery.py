"""Strict actual-service gate: no missing runtime or skipped acceptance is success."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from civictrace.infrastructure.processing_runner import _preflight  # noqa:E402
from scripts.disposable_postgres import guarded_admin, load_state  # noqa:E402
from scripts.disposable_services import load  # noqa:E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    state = load(args.state)
    with guarded_admin(load_state(Path(state["postgres_state"]))):
        pass
    _preflight()
    environment = os.environ.copy()
    environment["CIVICTRACE_SERVICE_TEST_STATE"] = str(args.state.resolve())
    environment["CIVICTRACE_LINUX_SANDBOX_TESTS"] = "1"
    report = Path(state["root"]) / "live-service-acceptance.xml"
    result = subprocess.run(  # noqa:S603 -- fixed test module and actual guarded service state
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "tests/test_real_service_recovery.py",
            "--tb=short",
            "--show-capture=no",
            "--junitxml",
            str(report),
        ],
        cwd=ROOT,
        env=environment,
        check=False,
    ).returncode
    if result:
        return result
    # This fixed local pytest command writes the report inside the guarded owned root.
    # Only pytest-generated XML under the guarded owned fixture root.
    # nosemgrep: use-defused-xml-parse
    suites = ET.parse(report).getroot().findall("testsuite")  # noqa:S314
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    print(json.dumps(counts))
    return 0 if counts == {"tests": 9, "failures": 0, "errors": 0, "skipped": 0} else 1


if __name__ == "__main__":
    raise SystemExit(main())
