r"""Opt-in real secure-disclosure browser journey; installed dependencies only.

    .venv-local\Scripts\python.exe scripts/secure_export_browser.py

Creates a NEW SQLite schema, filesystem store and native PDFs under the approved
temp parent. No local_dev environment loading, existing DB access or migrations.
The ephemeral signing secret reaches only this process and its API child.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web"
TEMP_PARENT = Path(r"C:\Users\VENUVI~1\AppData\Local\Temp\opencode")
sys.path.insert(0, str(ROOT))
MEMBERS = {
    "manifest.json",
    "signature.json",
    "snapshot.json",
    "report.html",
    "report.pdf",
    "schemas/disclosure-v2.json",
}


def launch_helpers() -> Any:
    """Reuse the established port/readiness/runner-owned process-tree helpers."""
    spec = importlib.util.spec_from_file_location(
        "p1_browser_launch", ROOT / "scripts/p1-browser.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def native_pdfs(run_dir: Path) -> dict[str, str]:
    import fitz  # type: ignore[import-untyped]  # Installed PyMuPDF has no fitz stubs.

    paths = {}
    for role, quantity in (("original", "1000 m"), ("amendment", "1200 m"), ("invoice", "1260 m")):
        path = run_dir / f"synthetic-{role}.pdf"
        with fitz.open() as doc:
            page = doc.new_page(width=612, height=792)
            page.insert_text(
                (50, 60), "Disposable secure disclosure fixture; no legal authority", fontsize=11
            )
            page.insert_text((50, 90), f"CT-SYN-001 / M-04 / {role}", fontsize=12)
            if role == "amendment":
                page.insert_text(
                    (50, 115),
                    "A2 effective 2024-06-01 replaces original LI-042 quantity only.",
                    fontsize=10,
                )
            xs, ys = (50, 185, 320, 405, 550), (150, 180, 210)
            for x in xs:
                page.draw_line((x, ys[0]), (x, ys[-1]))
            for y in ys:
                page.draw_line((xs[0], y), (xs[-1], y))
            rows = (
                ("Line item", "Quantity", "Unit", "Rate INR/m"),
                ("LI-042", quantity, "m", "2500"),
            )
            for row, values in enumerate(rows):
                for column, value in enumerate(values):
                    page.insert_text(
                        (xs[column] + 8, ys[row] + 20), value, fontsize=11, fontname="cour"
                    )
            page.insert_text(
                (50, 250),
                "Fixture tolerance: 10 m absolute; ROUND_HALF_UP; unit metres.",
                fontsize=10,
            )
            page.insert_text(
                (50, 275),
                "Acceptance certificate not present in the collected corpus.",
                fontsize=10,
            )
            doc.save(path, deflate=True)
        with fitz.open(path) as check:
            assert quantity in check[0].get_text()
            extracted = [row for table in check[0].find_tables().tables for row in table.extract()]
            assert any(quantity in row and "LI-042" in row for row in extracted), extracted
        paths[role] = str(path)
    return paths


def inspect_package(run_dir: Path) -> dict[str, Any]:
    """Inspect only this runner's fixed downloaded artifact, entirely in memory.

    No archive member is ever extracted to a path. The CLI cannot be used to read
    arbitrary supplied files; its only input is a direct child of TEMP_PARENT.
    """
    import fitz

    run_dir = run_dir.resolve()
    if run_dir.parent != TEMP_PARENT.resolve() or not run_dir.name.startswith(
        "secure-export-browser-"
    ):
        raise ValueError("Expected the runner-created disposable directory")
    content = (run_dir / "disclosure.zip").read_bytes()
    assert len(content) <= 32 * 1024 * 1024
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert len(archive.infolist()) == 6 and set(archive.namelist()) == MEMBERS
        assert sum(member.file_size for member in archive.infolist()) <= 64 * 1024 * 1024
        for member in archive.infolist():
            assert not member.flag_bits & 1
            assert member.file_size <= 32 * 1024 * 1024
            assert member.file_size <= max(member.compress_size, 1) * 200
        entries = {name: archive.read(name) for name in MEMBERS}
    snapshot = json.loads(entries["snapshot.json"])
    manifest = json.loads(entries["manifest.json"])
    assert len(manifest["files"]) == 4
    for item in manifest["files"]:
        assert item["bytes"] == len(entries[item["path"]])
        assert item["sha256"] == hashlib.sha256(entries[item["path"]]).hexdigest()
    pii = "engineer@example.test"
    for name, payload in entries.items():
        if name.endswith((".json", ".html")):
            assert pii not in payload.decode("utf8").casefold(), name
    with fitz.open(stream=entries["report.pdf"], filetype="pdf") as pdf:
        text = "\n".join(page.get_text() for page in pdf)
        assert pii not in (text + json.dumps(pdf.metadata)).casefold()
        assert pdf.embfile_count() == 0
        assert all(not page.get_links() for page in pdf)
        assert "[REDACTED]" in text
        assert "1260 m" in text and "1200 m" in text
        pages = len(pdf)
    assert "[REDACTED]" in json.dumps(snapshot)
    assert "[REDACTED]" in entries["report.html"].decode("utf8")
    assert snapshot["case"]["purpose"] == "[REDACTED]"
    assert snapshot["claims"][0]["title"] == "[REDACTED]"
    assert snapshot["claims"][0]["wording"] == "[REDACTED]"
    assert len(snapshot["corpus_manifest"]) == 3
    assert all(
        source["original_filename"] == "[REDACTED]" for source in snapshot["corpus_manifest"]
    )
    assert snapshot["claims"][0]["state"] == "approved_for_export"
    assert any("not present in the collected corpus" in value for value in snapshot["limitations"])
    result = {
        "members": sorted(MEMBERS),
        "package_sha256": hashlib.sha256(content).hexdigest(),
        "pii_absent_json_html_pdf_text_metadata": True,
        "pdf_pages": pages,
        "pdf_attachments": 0,
        "pdf_links": 0,
        "snapshot": snapshot,
        "manifest": manifest,
    }
    (run_dir / "package-inspection.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return result


def main() -> int:
    if not TEMP_PARENT.is_dir():
        raise RuntimeError(f"Preapproved temp parent does not exist: {TEMP_PARENT}")
    node = shutil.which("node")
    next_cli = WEB / "node_modules/next/dist/bin/next"
    playwright_cli = WEB / "node_modules/@playwright/test/cli.js"
    if not node or not next_cli.is_file() or not playwright_cli.is_file():
        raise RuntimeError("Installed Node/Next/Playwright required; no installations performed")
    helpers = launch_helpers()
    helpers.require_free_ports()
    run_dir = Path(tempfile.mkdtemp(prefix="secure-export-browser-", dir=TEMP_PARENT)).resolve()
    print(f"SECURE_EXPORT_RUN_DIR={run_dir}", flush=True)
    database = run_dir / "secure-export.sqlite3"
    with database.open("xb"):
        pass
    store = run_dir / "store"
    store.mkdir()
    policy = run_dir / "external-trust.json"
    with policy.open("x", encoding="utf8") as output:
        json.dump({"schema": "civictrace-trust-policy-v1", "keys": []}, output)
    environment = os.environ.copy()
    # Do not propagate an inherited deployment secret/policy to any child.
    environment.pop("CIVICTRACE_EXPORT_PRIVATE_KEY", None)
    environment.update(
        {
            "DATABASE_URL": f"sqlite:///{database.as_posix()}",
            "CIVICTRACE_STORE": "filesystem",
            "CIVICTRACE_STORE_PATH": str(store),
            "AUTH_MODE": "fake",
            "CIVICTRACE_ENV": "test",
            "CIVICTRACE_OCR": "heuristic",
            "CIVICTRACE_EXPORT_TRUST_POLICY_FILE": str(policy),
            "NEXT_PUBLIC_API_BASE_URL": "http://127.0.0.1:8000/api/v1",
            "NEXT_TELEMETRY_DISABLED": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "SECURE_EXPORT_RUN_DIR": str(run_dir),
            "SECURE_EXPORT_PYTHON": sys.executable,
            "SECURE_EXPORT_SUBJECT_A": f"lead-{uuid4()}",
            "SECURE_EXPORT_SUBJECT_B": f"reviewer-{uuid4()}",
            "SECURE_EXPORT_SUBJECT_C": f"disclosure-{uuid4()}",
        }
    )
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from sqlalchemy import create_engine

    from scripts.local_dev import register_models

    engine = create_engine(environment["DATABASE_URL"])
    try:
        base = register_models()
        assert "disclosure_bindings" in base.metadata.tables
        base.metadata.create_all(engine)
    finally:
        engine.dispose()
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes_raw()
    fixture = {
        "public_key_hex": public.hex(),
        "fingerprint": hashlib.sha256(public).hexdigest(),
        "documents": native_pdfs(run_dir),
    }
    with (run_dir / "fixture.json").open("x", encoding="utf8") as output:
        json.dump(fixture, output, indent=2)
    processes: list[subprocess.Popen[Any]] = []
    teardown: dict[str, Any] = {"started": [], "stopped": [], "errors": []}
    result = 1
    with ExitStack() as stack:

        def launch(
            argv: list[str], cwd: Path, name: str, *, api: bool = False
        ) -> subprocess.Popen[Any]:
            child_env = environment.copy()
            if api:
                child_env["CIVICTRACE_EXPORT_PRIVATE_KEY"] = private.private_bytes_raw().hex()
            log = stack.enter_context((run_dir / name).open("xb"))
            process = subprocess.Popen(  # noqa: S603 -- fixed installed CLI, no shell
                argv,
                cwd=cwd,
                env=child_env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )
            processes.append(process)
            teardown["started"].append({"pid": process.pid, "argv": argv})
            return process

        try:
            api = launch(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "apps.api.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8000",
                ],
                ROOT,
                "api.log",
                api=True,
            )
            helpers.wait_ready("http://127.0.0.1:8000/api/v1/health/ready", api)
            web = launch(
                [node, str(next_cli), "dev", "--hostname", "127.0.0.1", "--port", "3000"],
                WEB,
                "next.log",
            )
            helpers.wait_ready("http://127.0.0.1:3000/api/v1/health/ready", web)
            browser = launch(
                [node, str(playwright_cli), "test", "--config=playwright.secure-export.config.ts"],
                WEB,
                "playwright.log",
            )
            result = browser.wait(timeout=600)
        finally:
            for process in reversed(processes):
                try:
                    helpers.stop_tree(process)
                    teardown["stopped"].append(
                        {"pid": process.pid, "returncode": process.returncode}
                    )
                except Exception as error:
                    teardown["errors"].append({"pid": process.pid, "error": type(error).__name__})
                    result = 1
            deadline = time.monotonic() + 15
            while True:
                try:
                    helpers.require_free_ports()
                    teardown["ports_3000_8000_free"] = True
                    break
                except (OSError, RuntimeError):
                    if time.monotonic() >= deadline:
                        teardown["ports_3000_8000_free"] = False
                        result = 1
                        break
                    time.sleep(0.3)
            teardown["exit_code"] = result
            (run_dir / "teardown.json").write_text(json.dumps(teardown, indent=2), encoding="utf8")
            print(f"Service teardown: {json.dumps(teardown)}", flush=True)
            print(f"Retained results/logs/traces: {run_dir}", flush=True)
    return result


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--inspect-package":
        print(json.dumps(inspect_package(Path(sys.argv[2]))))
    elif len(sys.argv) == 1:
        raise SystemExit(main())
    else:
        raise SystemExit("Usage: secure_export_browser.py [--inspect-package RUN_DIR]")
