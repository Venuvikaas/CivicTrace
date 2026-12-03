"""Explicit Windows-friendly local setup/startup; never upgrades existing databases.

setup installs dependencies; init-db creates only NEW SQLite files under var/local;
smoke --confirm-write creates real API records. No environment files are written.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import venv
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "var" / "local"
WEB = ROOT / "apps" / "web"
VENV = ROOT / ".venv-local"
sys.path.insert(0, str(ROOT))
RUNTIME_MODULES = ("fastapi", "pydantic_settings", "sqlalchemy", "uvicorn", "dotenv", "yaml", "jwt")
MODEL_MODULES = (
    "disclosure",
    "integrity",
    "identity",
    "ai",
    "claims",
    "control",
    "corpus",
    "export",
    "processing",
    "reconcile",
    "retrieval",
    "review",
    "semantic",
)


class LocalDevError(RuntimeError):
    pass


def require_dependencies() -> None:
    missing = [name for name in RUNTIME_MODULES if importlib.util.find_spec(name) is None]
    if missing:
        raise LocalDevError(
            f"Missing Python dependencies: {', '.join(missing)}. "
            "Run python scripts/local_dev.py setup, then use "
            ".venv-local\\Scripts\\python.exe scripts/local_dev.py <command>."
        )


def configure_environment(env_file: Path) -> None:
    require_dependencies()
    from dotenv import load_dotenv
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    load_dotenv(env_file, override=False)
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{(LOCAL / 'civictrace.db').as_posix()}")
    os.environ.setdefault("CIVICTRACE_STORE", "filesystem")
    os.environ.setdefault("CIVICTRACE_STORE_PATH", str(LOCAL / "store"))
    os.environ.setdefault("CIVICTRACE_OCR", "heuristic")
    os.environ.setdefault("CIVICTRACE_ENV", "development")
    if os.environ["CIVICTRACE_ENV"] not in {"development", "test"}:
        raise LocalDevError(
            "local_dev requires an explicit non-production development/test profile"
        )
    os.environ.setdefault("AUTH_MODE", "fake")
    os.environ.setdefault("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/api/v1")
    try:
        make_url(os.environ["DATABASE_URL"])
    except ArgumentError as exc:
        raise LocalDevError(
            "DATABASE_URL is invalid. Check its SQLAlchemy URL syntax; its value was withheld."
        ) from exc


def check_node() -> str:
    node = shutil.which("node")
    if node is None:
        raise LocalDevError("Node.js is missing. Install Node 24 LTS (24.15+), then rerun setup.")
    result = subprocess.run(  # noqa: S603 -- fixed argv, executable resolved from operator PATH
        [node, "--version"], capture_output=True, text=True, check=True
    )
    parts = result.stdout.strip().lstrip("v").split(".")
    major, minor = int(parts[0]), int(parts[1])
    if not ((major == 24 and minor >= 15) or major >= 26):
        raise LocalDevError("Use Node 24 LTS (24.15+) or 26+ for the web dependencies.")
    return node


def setup() -> None:
    check_node()
    python = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if VENV.exists() and not python.is_file():
        raise LocalDevError(
            ".venv-local exists without Python; inspect it. It was not overwritten."
        )
    if not VENV.exists():
        venv.EnvBuilder(with_pip=True).create(VENV)
    subprocess.run(  # noqa: S603 -- fixed local interpreter/argv; setup authorizes installation
        [str(python), "-m", "pip", "install", "-e", ".[dev]"], cwd=ROOT, check=True
    )
    if not (WEB / "node_modules/next/dist/bin/next").is_file():
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if npm is None:
            raise LocalDevError("npm is missing. Install Node with npm, then rerun setup.")
        subprocess.run([npm, "ci"], cwd=WEB, check=True)  # noqa: S603 -- fixed npm argv
    print(
        "Dependencies installed; no database/environment file created. "
        "Next: init-db, doctor, api, web."
    )


def register_models() -> Any:
    for name in MODEL_MODULES:
        # MODEL_MODULES is a source-defined constant tuple, never user input.
        # nosemgrep: non-literal-import
        importlib.import_module(f"civictrace.infrastructure.models_{name}")
    from civictrace.infrastructure.models_identity import Base

    return Base


def init_database() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    url = make_url(os.environ["DATABASE_URL"])
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise LocalDevError(
            "init-db only creates NEW local SQLite files. PostgreSQL initialization/migrations "
            "require separate authorization."
        )
    path = Path(url.database).resolve()
    if not path.is_relative_to(LOCAL.resolve()):
        raise LocalDevError("init-db is restricted to var/local. No existing database was changed.")
    if os.environ["CIVICTRACE_STORE"] not in ("filesystem", "fs"):
        raise LocalDevError(
            "Local init requires filesystem storage; existing S3 config was preserved."
        )
    store = Path(os.environ["CIVICTRACE_STORE_PATH"]).resolve()
    if not store.is_relative_to(LOCAL.resolve()) and not store.is_dir():
        raise LocalDevError(
            "init-db only creates storage under var/local. Provision external paths separately."
        )
    base = register_models()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb"):
            pass
    except FileExistsError as exc:
        raise LocalDevError(
            "Database already exists; it was NOT initialized, upgraded, or overwritten. "
            "Run doctor and reuse it, or choose a new path."
        ) from exc
    engine = create_engine(url)
    try:
        base.metadata.create_all(engine)
    finally:
        engine.dispose()
    store.mkdir(parents=True, exist_ok=True)
    print(f"Created NEW development database: {path}")
    print(f"Filesystem store: {store}")
    print("SQLite/create_all development profile only; no PostgreSQL migrations or RLS validation.")


def backend_check() -> None:
    importlib.import_module("apps.api.main")
    from sqlalchemy.exc import SQLAlchemyError

    from apps.api.readiness import core_readiness
    from civictrace.infrastructure.db import session_factory

    try:
        with session_factory()() as session:
            ok, checks, detail = core_readiness(session)
    except SQLAlchemyError as exc:
        raise LocalDevError(
            "Cannot configure the database connection. Check DATABASE_URL and its driver; "
            "values were withheld."
        ) from exc
    print(json.dumps({"checks": checks, "detail": detail}))
    if not ok:
        raise LocalDevError(
            "Backend prerequisites failed. No schema/data changed. Correct the checks above."
        )


def web_check() -> str:
    node = check_node()
    if not (WEB / "node_modules/next/dist/bin/next").is_file():
        raise LocalDevError(
            "Web dependencies missing. Run python scripts/local_dev.py setup (npm ci)."
        )
    return node


def local_base(value: str, *, api: bool = False) -> str:
    url = urllib.parse.urlsplit(value)
    if (
        url.scheme not in ("http", "https")
        or url.hostname not in ("localhost", "127.0.0.1", "::1")
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path.rstrip("/") != ("/api/v1" if api else "")
    ):
        raise LocalDevError(
            "Local commands require a loopback http(s) URL without credentials/query/fragment; "
            "the API base must end in /api/v1."
        )
    return value.rstrip("/")


def http_json(method: str, url: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(  # noqa: S310 -- callers validate loopback bases
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=15) as response:  # noqa: S310 -- loopback only
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, {"detail": "Inspect the API terminal and run local_dev.py doctor."}
    except (OSError, ValueError) as exc:
        raise LocalDevError(
            "API/proxy connection failed or returned non-JSON. Start API first, "
            "check NEXT_PUBLIC_API_BASE_URL, and run doctor."
        ) from exc


def smoke(api_base: str, web_base: str, *, confirm_write: bool) -> None:
    if not confirm_write:
        raise LocalDevError(
            "Smoke creates API data. Re-run with --confirm-write for local development only."
        )
    if os.environ["AUTH_MODE"] != "fake":
        raise LocalDevError(
            "Smoke uses existing fake-dev auth. Real OIDC requires an authenticated test."
        )
    api_base = local_base(api_base, api=True)
    proxy = local_base(web_base) + "/api/v1"
    results: dict[str, int] = {}

    def request(
        label: str,
        method: str,
        base: str,
        path: str,
        expected: int,
        body: dict[str, Any] | None = None,
    ) -> Any:
        status, payload = http_json(method, base + path, body)
        results[label] = status
        if status != expected:
            raise LocalDevError(
                f"{label}: expected HTTP {expected}, got {status}. Run doctor and inspect logs."
            )
        return payload

    for name, base in (("direct", api_base), ("proxy", proxy)):
        request(f"{name}_live", "GET", base, "/health/live", 200)
        request(f"{name}_ready", "GET", base, "/health/ready", 200)
    workspace = request(
        "workspace_create",
        "POST",
        api_base,
        "/workspaces",
        201,
        {"name": "P0 local smoke workspace"},
    )
    workspace_id = workspace["id"]
    path = f"/workspaces/{workspace_id}/cases"
    before = request("case_list_before", "GET", api_base, path, 200)
    if before["items"]:
        raise LocalDevError("A newly created workspace unexpectedly contained cases.")
    case = request(
        "proxy_case_create",
        "POST",
        proxy,
        path,
        201,
        {"title": "P0 local smoke case", "access_basis": "local development smoke test"},
    )
    case_id = case["id"]
    for name, base in (("direct", api_base), ("proxy", proxy)):
        listing = request(f"{name}_case_list_after", "GET", base, path, 200)
        if case_id not in [row["id"] for row in listing["items"]]:
            raise LocalDevError(f"{name}: created case was absent from the authorized list.")
    readback = request(
        "direct_case_read", "GET", api_base, f"/cases/{case_id}?workspace_id={workspace_id}", 200
    )
    if readback["id"] != case_id:
        raise LocalDevError("Case readback did not match the API-created case.")
    print(
        json.dumps(
            {
                "ok": True,
                "identity_mode": "existing fake development auth (no identity headers)",
                "workspace_id": workspace_id,
                "case_id": case_id,
                "checks": results,
            },
            indent=2,
        )
    )


def require_free_port(port: int) -> None:
    try:
        with socket.socket() as probe:
            if os.name != "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
    except OSError as exc:
        raise LocalDevError(
            f"Port {port} unavailable. Inspect its owner; no service was stopped."
        ) from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("setup", "init-db", "doctor", "api", "web", "smoke"))
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--confirm-write", action="store_true")
    parser.add_argument("--web-base", default="http://127.0.0.1:3000")
    args = parser.parse_args()
    try:
        if sys.version_info < (3, 12):  # noqa: UP036 -- bootstrap may start on older Python
            raise LocalDevError("Python 3.12+ required. Install it before setup.")
        if args.command == "setup":
            setup()
            return 0
        if args.env_file is not None and not args.env_file.is_file():
            raise LocalDevError(
                "Selected environment file does not exist. Correct --env-file; "
                "no fallback configuration or data changes were applied."
            )
        configure_environment(args.env_file or ROOT / ".env")
        api_base = local_base(os.environ["NEXT_PUBLIC_API_BASE_URL"], api=True)
        if args.command == "init-db":
            init_database()
        elif args.command == "doctor":
            backend_check()
            web_check()
            print(f"Local prerequisites OK. API proxy: {api_base}. No services started.")
        elif args.command == "api":
            backend_check()
            port = urllib.parse.urlsplit(api_base).port or 8000
            require_free_port(port)
            import uvicorn

            print(f"Local API: 127.0.0.1:{port}; AUTH_MODE={os.environ['AUTH_MODE']}. Dev only.")
            uvicorn.run("apps.api.main:app", host="127.0.0.1", port=port)
        elif args.command == "web":
            node = web_check()
            status, _ = http_json("GET", api_base + "/health/ready")
            if status != 200:
                raise LocalDevError("API not ready. Run doctor and start API before the frontend.")
            require_free_port(3000)
            subprocess.run(  # noqa: S603 -- fixed project-local CLI and loopback binding
                [
                    node,
                    str(WEB / "node_modules/next/dist/bin/next"),
                    "dev",
                    "--hostname",
                    "127.0.0.1",
                    "--port",
                    "3000",
                ],
                cwd=WEB,
                check=True,
            )
        else:
            smoke(api_base, args.web_base, confirm_write=args.confirm_write)
        return 0
    except (LocalDevError, ModuleNotFoundError) as exc:
        print(f"[local-dev] {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        print(
            f"[local-dev] Command failed (exit {exc.returncode}); inspect output.", file=sys.stderr
        )
        return 1
    except (ValueError, OSError):
        print(
            "[local-dev] Invalid config/path. Check env file, DATABASE_URL, storage and Node; "
            "values withheld.",
            file=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
