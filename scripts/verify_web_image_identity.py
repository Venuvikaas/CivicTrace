"""Verify an already-built immutable web image; never pull, deploy or use real credentials."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.disposable_browser_identity import load  # noqa:E402
from scripts.disposable_services import control  # noqa:E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--web-image", required=True)
    parser.add_argument("--browser-runtime", type=Path, required=True)
    args = parser.parse_args()
    state = load(args.state)
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", args.web_image):
        raise ValueError("Already-local immutable web image required")
    image = json.loads(control(["image", "inspect", args.web_image]))[0]
    if image["Id"].removeprefix("sha256:") != args.web_image.removeprefix("sha256:"):
        raise ValueError("Immutable web image mismatch")
    node = shutil.which("node")
    if node is None or sys.platform != "linux" or os.getuid() == 0:
        raise ValueError("Reviewed native Node and non-root Linux required")
    subprocess.run(  # noqa:S603 -- fixed one-shot store-probe compiler, private fixture output
        [node, "scripts/prepare-identity-fixture.mjs", state["root"]],
        cwd=ROOT / "apps/web",
        check=True,
        timeout=30,
    )
    environment = os.environ.copy()
    environment.update(
        CIVICTRACE_WEB_IMAGE_TEST_STATE=str(args.state.resolve()),
        CIVICTRACE_WEB_TEST_IMAGE=args.web_image,
        CIVICTRACE_PACKAGED_BROWSER_RUNTIME=str(args.browser_runtime.resolve(strict=True)),
    )
    report = Path(state["root"]) / "web-image-acceptance.xml"
    result = subprocess.run(  # noqa:S603 -- fixed actual image/browser acceptance selection
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "tests/test_web_image_identity_linux.py",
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
    # Fixed local pytest report inside the guarded root, never an uploaded document.
    # Only pytest-generated XML under the guarded owned fixture root.
    # nosemgrep: use-defused-xml-parse
    suites = ET.parse(report).getroot().findall("testsuite")  # noqa:S314
    counts = {
        key: sum(int(suite.get(key, "0")) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    }
    print(json.dumps(counts))
    return 0 if counts == {"tests": 34, "failures": 0, "errors": 0, "skipped": 0} else 1


if __name__ == "__main__":
    raise SystemExit(main())
