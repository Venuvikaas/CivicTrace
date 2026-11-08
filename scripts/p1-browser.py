r"""Run opt-in P1 Chromium verification with NEW disposable SQLite/store only.

From the repository root:
    .venv-local\Scripts\python.exe scripts/p1-browser.py

Uses installed dependencies, real loopback FastAPI/Next and native PyMuPDF PDFs.
Keeps logs, PDFs, schema, store, JSON results and traces in the printed temp path.
Never loads local_dev.configure_environment/init_database or applies migrations.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "apps" / "web"
TEMP_PARENT = Path(r"C:\Users\VENUVI~1\AppData\Local\Temp\opencode")
sys.path.insert(0, str(ROOT))


def require_free_ports() -> None:
    for port in (3000, 8000):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"Port {port} is occupied; no existing service was stopped.")
        with socket.socket() as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", port))


def wait_ready(url: str, process: subprocess.Popen[Any], timeout: float = 100) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Service PID {process.pid} exited with {process.returncode}: {url}")
        try:
            with opener.open(url, timeout=3) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Service readiness timed out: {url}; inspect the retained service log.")


def stop_tree(process: subprocess.Popen[Any]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        # Only PIDs returned by this runner's own Popen calls, never port owners.
        taskkill = str(Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe")
        subprocess.run(  # noqa: S603 -- fixed system tool; runner-owned Popen PID only
            [taskkill, "/PID", str(process.pid), "/T", "/F"],
            check=False,
            capture_output=True,
        )
    else:
        import signal

        os.killpg(process.pid, signal.SIGTERM)
    process.wait(timeout=15)


def native_pdfs(run_dir: Path) -> dict[str, Any]:
    import fitz

    documents = {}
    for role, value in (("permitted", "1200 m"), ("invoiced", "1260 m")):
        path = run_dir / f"p1-synthetic-{role}.pdf"
        with fitz.open() as doc:
            page = doc.new_page(width=612, height=792)
            for y, text in (
                (72, "P1 disposable browser fixture - synthetic, not legal authority"),
                (108, f"LI-042 / {role} quantity"),
                (150, value),
                (194, "Native PDF text; exact quantity region must be inspected by a human."),
            ):
                page.insert_text((50, y), text, fontsize=12)
            doc.save(path, deflate=True)
        with fitz.open(path) as check:
            assert value in check[0].get_text().splitlines()
        documents[role] = {
            "path": str(path),
            "raw": value,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    return documents


def main() -> int:
    if not TEMP_PARENT.is_dir():
        raise RuntimeError(f"Preapproved temp parent does not exist: {TEMP_PARENT}")
    node = shutil.which("node")
    next_cli = WEB / "node_modules" / "next" / "dist" / "bin" / "next"
    playwright_cli = WEB / "node_modules" / "@playwright" / "test" / "cli.js"
    if not node or not next_cli.is_file() or not playwright_cli.is_file():
        raise RuntimeError("Installed Node/Next/Playwright required; this runner installs nothing.")
    require_free_ports()
    print("Confirmed no listeners at loopback ports 3000/8000.", flush=True)

    run_dir = Path(tempfile.mkdtemp(prefix="p1-browser-", dir=TEMP_PARENT)).resolve()
    database = run_dir / "p1-browser.sqlite3"
    # Exclusive creation and a generated child directory prohibit existing DB reuse.
    with database.open("xb"):
        pass
    store = run_dir / "store"
    store.mkdir()
    subject = f"case-lead-{uuid4()}"
    environment = {
        "DATABASE_URL": f"sqlite:///{database.as_posix()}",
        "CIVICTRACE_STORE": "filesystem",
        "CIVICTRACE_STORE_PATH": str(store),
        "AUTH_MODE": "fake",
        "CIVICTRACE_ENV": "test",
        "CIVICTRACE_OCR": "heuristic",
        "NEXT_PUBLIC_API_BASE_URL": "http://127.0.0.1:8000/api/v1",
        "NEXT_TELEMETRY_DISABLED": "1",
        "P1_BROWSER_RUN_DIR": str(run_dir),
        "P1_BROWSER_SUBJECT": subject,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    os.environ.update(environment)
    from sqlalchemy import create_engine

    from scripts.local_dev import register_models

    engine = create_engine(environment["DATABASE_URL"])
    try:
        register_models().metadata.create_all(engine)
    finally:
        engine.dispose()
    manifest = {
        "profile": "p1-browser-new-disposable-v1",
        "database": str(database),
        "store": str(store),
        "issuer": "p1-browser-disposable",
        "subject": subject,
        "documents": native_pdfs(run_dir),
    }
    (run_dir / "fixture.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")
    print(f"P1_BROWSER_RUN_DIR={run_dir}", flush=True)
    print(f"NEW database={database}; NEW store={store}", flush=True)
    processes: list[subprocess.Popen[Any]] = []
    teardown: dict[str, Any] = {"started": [], "stopped": []}
    result = 1
    with ExitStack() as stack:

        def launch(
            argv: list[str], cwd: Path, log_name: str | None = None
        ) -> subprocess.Popen[Any]:
            log = stack.enter_context((run_dir / log_name).open("wb")) if log_name else None
            process = subprocess.Popen(  # noqa: S603 -- fixed local CLIs, shell=False
                argv,
                cwd=cwd,
                env=os.environ.copy(),
                stdout=log,
                stderr=subprocess.STDOUT if log else None,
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
            )
            wait_ready("http://127.0.0.1:8000/api/v1/health/ready", api)
            web = launch(
                [node, str(next_cli), "dev", "--hostname", "127.0.0.1", "--port", "3000"],
                WEB,
                "next.log",
            )
            wait_ready("http://127.0.0.1:3000/api/v1/health/ready", web)
            command = [node, str(playwright_cli), "test", "--config=playwright.p1.config.ts"]
            print(f"Playwright command (cwd apps/web): {' '.join(command)}", flush=True)
            browser = launch(command, WEB)
            result = browser.wait(timeout=300)
        finally:
            for process in reversed(processes):
                stop_tree(process)
                teardown["stopped"].append({"pid": process.pid, "returncode": process.returncode})
            # A failed teardown is itself a failed verification.
            deadline = time.monotonic() + 15
            while True:
                try:
                    require_free_ports()
                    teardown["ports_3000_8000_free"] = True
                    break
                except (OSError, RuntimeError):
                    if time.monotonic() >= deadline:
                        teardown["ports_3000_8000_free"] = False
                        result = 1
                        break
                    time.sleep(0.3)
            (run_dir / "teardown.json").write_text(json.dumps(teardown, indent=2), encoding="utf8")
            print(f"Service teardown: {json.dumps(teardown)}", flush=True)
            print(f"Retained disposable evidence/results: {run_dir}", flush=True)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
