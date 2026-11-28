"""Check the existing standalone build; no real issuer, Redis, DB or credentials."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    web = ROOT / "apps/web"
    server = web / ".next/standalone/start.cjs"
    node = shutil.which("node")
    if not node or not server.is_file():
        raise RuntimeError("Build the standalone web artifact first")
    environment = os.environ.copy()
    # Fixed synthetic settings only. Nothing is read from .env or a secret file.
    for key in list(environment):
        if key.startswith("CIVICTRACE_OIDC_") or key.startswith("CIVICTRACE_SESSION_"):
            environment.pop(key)
    marker = "synthetic-not-a-real-secret-" + secrets.token_hex(16)
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        port = reserve.getsockname()[1]
    environment.update(
        NODE_ENV="production",
        NEXT_TELEMETRY_DISABLED="1",
        HOSTNAME="127.0.0.1",
        PORT=str(port),
        CIVICTRACE_BROWSER_AUTH="oidc",
        CIVICTRACE_APP_ORIGIN="https://civictrace.test",
        CIVICTRACE_API_BASE_URL="http://127.0.0.1:8000/api/v1",
        CIVICTRACE_OIDC_CLIENT_SECRET=marker,
    )
    process = subprocess.Popen(  # noqa: S603 -- fixed installed Node and existing artifact
        [node, str(server)],
        cwd=web,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    try:
        output, _ = process.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate(timeout=5)
        raise RuntimeError("Standalone server accepted incomplete OIDC configuration") from None
    if (
        process.returncode == 0
        or b"configuration is incomplete" not in output
        or marker.encode() in output
    ):
        raise RuntimeError("Standalone runtime configuration refusal did not match the contract")
    leaked = []
    for path in (web / ".next/static").rglob("*.js"):
        contents = path.read_bytes()
        if any(
            name in contents
            for name in (b"CIVICTRACE_OIDC_CLIENT_SECRET", b"CIVICTRACE_SESSION_ENCRYPTION_KEY")
        ):
            leaked.append(path.name)
    if leaked:
        raise RuntimeError("Server-only secret access entered a browser bundle")
    print(
        json.dumps(
            {
                "standalone_entrypoint": "passed",
                "missing_oidc_config": "refused",
                "secret_error_echo": False,
                "browser_secret_access": False,
                "actual_issuer_redis_tls_integration": "not executed",
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
