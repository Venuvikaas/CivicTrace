"""Build and verify actual standalone Next behind private TLS ingress and owned Redis."""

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
    parser.add_argument("--browser-runtime", type=Path)
    args = parser.parse_args()
    state = load(args.state)
    node, npm = shutil.which("node"), shutil.which("npm")
    if (
        sys.platform != "linux"
        or os.getuid() == 0
        or node is None
        or npm is None
        or str(Path(node).resolve()).startswith("/mnt/")
    ):
        raise ValueError("Reviewed native Linux Node/npm and non-root account required")
    root = Path(state["root"])
    web = ROOT / "apps/web"
    environment = {key: os.environ[key] for key in ("HOME", "PATH")}
    environment.update(
        LANG="C.UTF-8",
        NEXT_TELEMETRY_DISABLED="1",
        CIVICTRACE_BROWSER_AUTH="disabled",
        CIVICTRACE_API_BASE_URL="http://127.0.0.1:8000/api/v1",
    )
    with (root / "standalone-build.log").open("w") as log:
        subprocess.run(  # noqa:S603 -- fixed trusted local build, no issuer/session secrets
            [npm, "run", "build"],
            cwd=web,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=180,
        )
    # Two direct store-refusal probes share the existing one-shot test adapter.
    subprocess.run(  # noqa:S603 -- guarded fixture destination, fixed local compiler
        [node, "scripts/prepare-identity-fixture.mjs", str(root)],
        cwd=web,
        env=environment,
        check=True,
        timeout=30,
    )
    action(args.state, "resume")
    pytest_environment = os.environ.copy()
    pytest_environment["CIVICTRACE_PACKAGED_WEB_TEST_STATE"] = str(args.state.resolve())
    selections = ["tests/test_packaged_browser_identity_linux.py"]
    if args.browser_runtime:
        pytest_environment["CIVICTRACE_PACKAGED_BROWSER_RUNTIME"] = str(
            args.browser_runtime.resolve(strict=True)
        )
        selections.append("tests/test_packaged_browser_journey_linux.py")
    report = root / "packaged-identity-acceptance.xml"
    result = subprocess.run(  # noqa:S603 -- fixed explicit actual-service test selection
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            *selections,
            "--tb=short",
            "--show-capture=no",
            "--junitxml",
            str(report),
        ],
        cwd=ROOT,
        env=pytest_environment,
        check=False,
    ).returncode
    if result:
        return result
    # Generated only by this fixed pytest invocation under a guarded local root.
    # Only pytest-generated XML under the guarded owned fixture root.
    # nosemgrep: use-defused-xml-parse
    suites = ET.parse(report).getroot().findall("testsuite")  # noqa:S314
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    print(json.dumps(counts))
    return (
        0
        if counts
        == {"tests": 32 if args.browser_runtime else 31, "failures": 0, "errors": 0, "skipped": 0}
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
