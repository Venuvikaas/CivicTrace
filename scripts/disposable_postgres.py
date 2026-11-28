"""Create/status/stop an owned loopback PostgreSQL cluster using existing binaries.

Test-only credentials and data stay under the selected temporary parent. No system
service, shared database, SQLite file or existing cluster is modified.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy.engine import URL

MARKER = "civictrace-disposable-postgres-v2"
ROLES = ("ct_runtime", "ct_identity", "ct_maintenance", "ct_migrator")


def load_state(path: Path) -> dict[str, Any]:
    state = json.loads(path.read_text(encoding="utf8"))
    if state.get("schema") != MARKER or Path(state["root"]).resolve() != path.parent.resolve():
        raise ValueError("Unrecognized disposable cluster state")
    if state["host"] != "127.0.0.1" or not state["database"].startswith("ct_test_"):
        raise ValueError("Only guarded disposable loopback databases are supported")
    return dict(state)


def guarded_admin(state: dict[str, Any]) -> psycopg.Connection[Any]:
    connection = psycopg.connect(
        host=state["host"],
        port=state["port"],
        user=state["admin_user"],
        password=state["admin_password"],
        dbname="postgres",
        autocommit=True,
    )
    directory = connection.execute("SHOW data_directory").fetchone()
    if (
        directory is None
        or Path(directory[0]).resolve() != (Path(state["root"]) / "data").resolve()
    ):
        connection.close()
        raise ValueError("Server does not belong to this disposable state")
    return connection


def create(bin_dir: Path, parent: Path) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    initdb, ctl = bin_dir / ("initdb" + suffix), bin_dir / ("pg_ctl" + suffix)
    if not initdb.is_file() or not ctl.is_file() or not parent.is_dir():
        raise ValueError("Existing PostgreSQL binaries and temporary parent are required")
    root = Path(tempfile.mkdtemp(prefix="civictrace-pg-test-", dir=parent)).resolve()
    password = secrets.token_urlsafe(32)
    pwfile = root / "admin-password.txt"
    pwfile.write_text(password + "\n", encoding="utf8")
    pwfile.chmod(0o600)
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    subprocess.run(  # noqa:S603 -- operator-selected existing executable, fixed arguments, no shell
        [
            str(initdb),
            "-D",
            str(root / "data"),
            "-U",
            "ct_test_admin",
            "--pwfile",
            str(pwfile),
            "--auth-host=scram-sha-256",
            "--auth-local=scram-sha-256",
            "--encoding=UTF8",
            "--locale=C",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # noqa: S603
    subprocess.run(  # noqa:S603 -- operator-selected existing executable, fixed arguments, no shell
        [
            str(ctl),
            "-D",
            str(root / "data"),
            "-l",
            str(root / "postgres.log"),
            "-o",
            f"-h 127.0.0.1 -p {port} -c max_connections=40 -c unix_socket_directories=",
            "-w",
            "start",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # noqa: S603
    state: dict[str, Any] = {
        "schema": MARKER,
        "root": str(root),
        "bin": str(bin_dir.resolve()),
        "host": "127.0.0.1",
        "port": port,
        "admin_user": "ct_test_admin",
        "admin_password": password,
        "database": "ct_test_" + secrets.token_hex(8),
        "passwords": {r: secrets.token_urlsafe(32) for r in ROLES},
    }
    path = root / "state.json"
    path.write_text(json.dumps(state, indent=2), encoding="utf8")
    path.chmod(0o600)
    with guarded_admin(state) as admin:
        admin.execute("CREATE ROLE ct_owner NOLOGIN NOSUPERUSER NOBYPASSRLS")
        for name in ROLES:
            # psycopg composable SQL: Identifier/Literal quotes every substituted value.
            # nosemgrep: sqlalchemy-execute-raw-query
            admin.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB "
                    "NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                ).format(sql.Identifier(name), sql.Literal(state["passwords"][name]))
            )
        admin.execute("GRANT ct_owner TO ct_migrator")
        # psycopg composable SQL: Identifier/Literal quotes every substituted value.
        # nosemgrep: sqlalchemy-execute-raw-query
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(sql.Identifier(state["database"]))
        )
        state["server_version"] = admin.execute("SELECT version()").fetchone()[0]
    path.write_text(json.dumps(state, indent=2), encoding="utf8")
    return path


def role_url(state: dict[str, Any], role: str) -> URL:
    if role not in ROLES:
        raise ValueError("Unsupported disposable role")
    return URL.create(
        "postgresql+psycopg",
        username=role,
        password=state["passwords"][role],
        host=state["host"],
        port=state["port"],
        database=state["database"],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "status", "stop"])
    parser.add_argument("--bin", type=Path)
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.command == "start":
        if args.bin is None or args.parent is None:
            parser.error("start requires --bin and --parent")
        path = create(args.bin, args.parent)
        state = load_state(path)
        print(
            json.dumps(
                {
                    "state": str(path),
                    "version": state["server_version"],
                    "port": state["port"],
                    "database": state["database"],
                }
            )
        )
    else:
        if args.state is None:
            parser.error("--state is required")
        state = load_state(args.state)
        if args.command == "stop":
            suffix = ".exe" if os.name == "nt" else ""
            subprocess.run(  # noqa:S603 -- owned cluster's pg_ctl and fixed stop arguments
                [
                    str(Path(state["bin"]) / ("pg_ctl" + suffix)),
                    "-D",
                    str(Path(state["root"]) / "data"),
                    "-m",
                    "fast",
                    "-w",
                    "stop",
                ],
                check=True,
            )  # noqa: S603
            print("Owned disposable PostgreSQL stopped; files retained")
        else:
            with guarded_admin(state) as admin:
                print(
                    json.dumps(
                        {
                            "ready": True,
                            "version": admin.execute("SELECT version()").fetchone()[0],
                            "database": state["database"],
                        }
                    )
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
