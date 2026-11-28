"""Real sandboxed Chromium, private NSS trust and the actual packaged web application."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.test_browser_identity_linux import ROOT
from tests.test_packaged_browser_identity_linux import live  # noqa:F401 -- real packaged fixture

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("CIVICTRACE_PACKAGED_BROWSER_RUNTIME"),
        reason="Explicit reviewed native Chromium runtime and owned fixture required",
    ),
]


def test_real_chromium_login_csrf_upload_logout_and_certificate_validation(live):  # noqa:F811
    supplied = Path(os.environ["CIVICTRACE_PACKAGED_BROWSER_RUNTIME"]).resolve(strict=True)
    runtime = json.loads(supplied.read_text())
    root = supplied.parent
    assert runtime["schema"] == "civictrace-packaged-browser-runtime-v1"
    assert not str(root).startswith("/mnt/")
    assert (root / ".civictrace-packaged-web-owned").is_file()
    for name in ("browser_cache", "library_path", "certutil"):
        assert Path(runtime[name]).resolve(strict=True).is_relative_to(root)
    trusted = Path(tempfile.mkdtemp(prefix="chromium-trusted-", dir=root))
    untrusted = Path(tempfile.mkdtemp(prefix="chromium-untrusted-", dir=root))
    database = trusted / ".local/share/pki/nssdb"
    database.mkdir(parents=True, mode=0o700)
    environment = {**live.environment, "LD_LIBRARY_PATH": runtime["library_path"]}
    for arguments in (
        ["-N", "--empty-password"],
        ["-A", "-t", "C,,", "-n", "CivicTrace-local-fixture", "-i", str(live.root / "ca.pem")],
    ):
        subprocess.run(  # noqa:S603 -- reviewed local NSS binary, private fixture-only trust DB
            [runtime["certutil"], *arguments, "-d", "sql:" + str(database)],
            env=environment,
            capture_output=True,
            check=True,
            timeout=10,
        )
    runtime.update(trusted_home=str(trusted), untrusted_home=str(untrusted))
    settings = live.root / "browser-runtime.json"
    settings.write_text(json.dumps(runtime, indent=2))
    settings.chmod(0o600)
    output = live.root / "browser-output"
    output.mkdir(mode=0o700, exist_ok=True)
    environment["PLAYWRIGHT_BROWSERS_PATH"] = runtime["browser_cache"]
    result = subprocess.run(  # noqa:S603 -- fixed trusted browser journey, no secret arguments
        [
            live.node,
            str(ROOT / "apps/web/scripts/verify-packaged-browser.mjs"),
            live.origin,
            str(settings),
            str(output),
        ],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )
    (output / "browser.log").write_text(result.stdout + result.stderr)
    assert result.returncode == 0, (
        "Real Chromium journey failed; private browser.log retains details"
    )
    report = json.loads(result.stdout)
    assert report["authenticated"] and report["untrusted_ca_denied"]
    assert report["chromium_sandbox_enabled"] and not report["ignored_certificate_errors"]
    assert report["javascript_errors"] == 0 and report["logout_replay_denied"]
    (output / "browser-report.json").write_text(json.dumps(report, indent=2) + "\n")
