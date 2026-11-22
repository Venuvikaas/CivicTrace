"""Owned CI fixture: frozen migrations, separated PG roles, live API read/write.

Uses existing local PostgreSQL binaries, never shared URLs or system services.
Fake identity is explicitly test-only; this is not production acceptance.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.disposable_postgres import create, guarded_admin, load_state, role_url  # noqa:E402
from scripts.migrate_postgres import migrate  # noqa:E402


def browser_environment(base: str, web_base: str) -> dict[str, str]:
    allowed = {
        "PATH",
        "HOME",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "TMP",
        "TEMP",
        "CI",
        "PLAYWRIGHT_BROWSERS_PATH",
    }
    result = {key: value for key, value in os.environ.items() if key in allowed}
    result.update(E2E_API_BASE=base, E2E_WEB_BASE=web_base, CIVICTRACE_ENV="development")
    return result


def run(bin_dir: Path, parent: Path, live_browser: bool) -> int:
    state_path = create(bin_dir, parent)
    state = load_state(state_path)
    root = Path(state["root"])
    api: subprocess.Popen[bytes] | None = None
    listener: socket.socket | None = None
    try:
        migration = migrate(state_path, apply=True)
        assert not migration["after"]["pending"]
        assert migrate(state_path)["schema_contract_version"] == 16
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        port = listener.getsockname()[1]
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("DATABASE_", "CIVICTRACE_", "OIDC_", "AUTH_"))
        }
        environment.update(
            CIVICTRACE_ENV="test",
            AUTH_MODE="fake",
            DATABASE_URL=role_url(state, "ct_runtime").render_as_string(hide_password=False),
            CIVICTRACE_AUTH_DATABASE_URL=role_url(state, "ct_identity").render_as_string(
                hide_password=False
            ),
            CIVICTRACE_STORE_PATH=str(root / "store"),
        )
        base = f"http://127.0.0.1:{port}/api/v1"
        with (root / "api.log").open("wb") as log:
            api = subprocess.Popen(  # noqa:S603 -- fixed local API, credentials in env only
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "uvicorn",
                    "apps.api.main:app",
                    "--fd",
                    str(listener.fileno()),
                ],
                cwd=ROOT,
                env=environment,
                stdout=log,
                stderr=log,
                pass_fds=(listener.fileno(),),
            )
            subprocess.run(  # noqa:S603 -- fixed probe against newly owned loopback API
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "scripts/deploy_probe.py"),
                    "--api-base",
                    base,
                    "--timeout",
                    "60",
                ],
                cwd=ROOT,
                check=True,
            )
            if live_browser:
                with socket.socket() as web_socket:
                    web_socket.bind(("127.0.0.1", 0))
                    web_port = web_socket.getsockname()[1]
                browser_env = browser_environment(base, f"http://127.0.0.1:{web_port}")
                subprocess.run(  # noqa:S603 -- pinned installed Playwright, owned fixture API
                    [
                        str(ROOT / "apps/web/node_modules/.bin/playwright"),
                        "test",
                        "--config",
                        "playwright.live.config.ts",
                    ],
                    cwd=ROOT / "apps/web",
                    env=browser_env,
                    check=True,
                )
        print(
            json.dumps(
                {
                    "scope": "disposable_ci_fixture",
                    "schema_contract": 16,
                    "runtime_role": "ct_runtime",
                    "identity_role": "ct_identity",
                    "live_browser": live_browser,
                    "production_acceptance": False,
                }
            )
        )
        return 0
    finally:
        if api is not None:
            api.terminate()
            try:
                api.wait(timeout=15)
            except subprocess.TimeoutExpired:
                api.kill()
                api.wait(timeout=10)
        if listener is not None:
            listener.close()
        # Recheck ownership before stopping only the freshly created cluster.
        with guarded_admin(load_state(state_path)):
            pass
        subprocess.run(  # noqa:S603 -- owned cluster pg_ctl, fixed stop arguments
            [
                str(Path(state["bin"]) / "pg_ctl"),
                "-D",
                str(root / "data"),
                "-m",
                "fast",
                "-w",
                "stop",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bin", type=Path, required=True)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--live-browser", action="store_true")
    args = parser.parse_args()
    try:
        return run(args.bin, args.parent, args.live_browser)
    except Exception as error:
        # Database exceptions can contain URLs/passwords: report only their class.
        diagnostic: dict[str, object] = {"ok": False, "error_type": type(error).__name__}
        if isinstance(error, subprocess.CalledProcessError):
            diagnostic.update(
                subprocess_program=Path(error.cmd[0]).name, exit_code=error.returncode
            )
        print(json.dumps(diagnostic))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
