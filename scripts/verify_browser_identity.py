"""Actual local HTTPS issuer/TLS Redis gate; fixtures do not accept a real provider."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.disposable_browser_identity import action, load  # noqa:E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    state = load(args.state)
    node = shutil.which("node")
    if sys.platform != "linux" or os.getuid() == 0 or node is None:
        raise ValueError("Non-root Linux and reviewed native Node required")
    root = Path(state["root"])
    subprocess.run(  # noqa:S603 -- fixed local fixture executable and guarded paths
        [node, "scripts/prepare-identity-fixture.mjs", str(root)],
        cwd=ROOT / "apps/web",
        check=True,
    )  # noqa:S603
    action(args.state, "resume")
    environment = os.environ.copy()
    environment["CIVICTRACE_BROWSER_FIXTURE_STATE"] = str(args.state.resolve())
    report = root / "browser-identity-acceptance.xml"
    result = subprocess.run(  # noqa:S603 -- fixed local fixture executable and guarded paths
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "tests/test_browser_identity_linux.py",
            "--tb=short",
            "--show-capture=no",
            "--junitxml",
            str(report),
        ],
        cwd=ROOT,
        env=environment,
        check=False,
    ).returncode  # noqa:S603
    if result:
        return result
    # Fixed local pytest output under a guarded root; never parses uploaded XML.
    # Only pytest-generated XML under the guarded owned fixture root.
    # nosemgrep: use-defused-xml-parse
    suites = ET.parse(report).getroot().findall("testsuite")  # noqa:S314
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    print(json.dumps(counts))
    return 0 if counts == {"tests": 23, "failures": 0, "errors": 0, "skipped": 0} else 1


if __name__ == "__main__":
    raise SystemExit(main())
