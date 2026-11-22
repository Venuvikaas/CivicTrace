"""Owned, rootless, loopback PostgreSQL/Redis fixtures; never production provisioning.

Images must already exist locally and be selected by immutable image ID. Secrets
stay in mode-600 state/config files below a new mode-700 temporary directory.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from psycopg import sql
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from civictrace.infrastructure.processing_runner import _environment  # noqa:E402
from scripts.disposable_postgres import MARKER, ROLES, guarded_admin, load_state  # noqa:E402

SCHEMA = "civictrace-disposable-services-v1"
LABEL = "io.civictrace.disposable-root"


def control(arguments: list[str], *, timeout: int = 30) -> str:
    engine = shutil.which("podman")
    if sys.platform != "linux" or os.getuid() == 0 or not engine:
        raise ValueError("Local non-root Linux Podman required")
    result = subprocess.run(  # noqa:S603 -- fixed local engine and operator-owned fixture arguments
        [engine, "--remote=false", *arguments],
        env=_environment(engine=True),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("Disposable service runtime operation failed: " + result.stderr[:1024])
    return result.stdout


def private_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2), encoding="utf-8")
    path.chmod(0o600)


def available_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def load(path: Path) -> dict[str, Any]:
    path = path.resolve(strict=True)
    state = json.loads(path.read_text(encoding="utf-8"))
    root = Path(state.get("root", "")).resolve()
    if (
        state.get("schema") != SCHEMA
        or root != path.parent
        or not root.name.startswith("civictrace-services-")
        or not (root / ".owned").is_file()
        or str(root).startswith("/mnt/")
    ):
        raise ValueError("Unrecognized disposable services state")
    parsed = urlsplit(state.get("redis_url", ""))
    if (
        parsed.scheme != "redis"
        or parsed.hostname != "127.0.0.1"
        or parsed.port != state["redis"]["port"]
        or parsed.path != "/0"
        or parsed.query
        or parsed.fragment
        or Path(state["postgres_state"]).resolve() != root / "postgres/state.json"
    ):
        raise ValueError("Disposable service endpoint or state path mismatch")
    for kind in ("postgres", "redis"):
        container = state[kind]
        inspected = json.loads(control(["inspect", container["id"]]))[0]
        host = inspected["HostConfig"]
        binding = host["PortBindings"].get(f"{5432 if kind == 'postgres' else 6379}/tcp", [])
        if (
            inspected["Id"] != container["id"]
            or inspected["Image"].removeprefix("sha256:")
            != container["image"].removeprefix("sha256:")
            or inspected["Config"]["Labels"].get(LABEL) != str(root)
            or host["Privileged"]
            or binding != [{"HostIp": "127.0.0.1", "HostPort": str(container["port"])}]
        ):
            raise ValueError("Disposable service ownership or loopback binding mismatch")
    return dict(state)


def _unit_name(identity: str) -> str:
    return "civictrace-fixture-" + identity[:24] + ".service"


def _systemd(arguments: list[str], *, required: bool = True) -> str:
    result = subprocess.run(  # noqa:S603 -- fixed user-manager commands, owned fixture unit only
        arguments,
        env=_environment(engine=True),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if required and result.returncode:
        raise RuntimeError("Owned fixture user-service operation failed")
    return result.stdout.strip()


def _stop_unit(identity: str) -> None:
    unit = _unit_name(identity)
    loaded = _systemd(
        ["/usr/bin/systemctl", "--user", "show", unit, "-p", "LoadState", "--value"], required=False
    )
    if loaded == "loaded":
        _systemd(["/usr/bin/systemctl", "--user", "stop", unit])
        deadline = time.monotonic() + 5
        while (
            _systemd(
                ["/usr/bin/systemctl", "--user", "show", unit, "-p", "LoadState", "--value"],
                required=False,
            )
            == "loaded"
        ):
            if time.monotonic() >= deadline:
                raise RuntimeError("Owned fixture unit was not collected")
            time.sleep(0.1)


def _start_owned(identity: str) -> None:
    # Keep the rootless network helper outside a transient test runner's cgroup.
    # Normal systemd control-group cleanup remains enabled for every unit.
    unit = _unit_name(identity)
    active = _systemd(
        ["/usr/bin/systemctl", "--user", "show", unit, "-p", "ActiveState", "--value"],
        required=False,
    )
    inspected = json.loads(control(["inspect", identity]))[0]
    if inspected["State"]["Running"] and active == "active":
        return
    if inspected["State"]["Running"]:
        control(["stop", "--time=5", identity])
    _stop_unit(identity)
    engine = shutil.which("podman")
    if engine is None:
        raise ValueError("Local rootless engine required")
    environment = [
        "--setenv=" + key + "=" + value for key, value in _environment(engine=True).items()
    ]
    _systemd(
        [
            "/usr/bin/systemd-run",
            "--user",
            "--unit=" + unit,
            "--collect",
            "--property=Type=oneshot",
            "--property=RemainAfterExit=yes",
            *environment,
            engine,
            "--remote=false",
            "start",
            identity,
        ]
    )


def action(path: Path, kind: str, operation: str) -> None:
    if kind not in {"postgres", "redis"} or operation not in {"start", "stop", "kill"}:
        raise ValueError("Unsupported disposable service action")
    state = load(path)
    args = [operation]
    if operation == "stop":
        args += ["--time=5"]
    if operation == "start":
        _start_owned(state[kind]["id"])
    else:
        control([*args, state[kind]["id"]])
        _stop_unit(state[kind]["id"])


def create(parent: Path, postgres_image: str, redis_image: str) -> Path:
    info = json.loads(control(["info", "--format=json"]))
    if not info["host"]["security"]["rootless"]:
        raise ValueError("Rootless runtime required")
    parent = parent.resolve(strict=True)
    if not parent.is_dir() or str(parent).startswith("/mnt/"):
        raise ValueError("Linux-native existing temporary parent required")
    for image in (postgres_image, redis_image):
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            raise ValueError("Existing immutable local image IDs required")
        inspected = json.loads(control(["image", "inspect", image.removeprefix("sha256:")]))[0]
        if "sha256:" + inspected["Id"].removeprefix("sha256:") != image:
            raise ValueError("Local image identity mismatch")
    root = Path(tempfile.mkdtemp(prefix="civictrace-services-", dir=parent)).resolve()
    root.chmod(0o700)
    (root / ".owned").touch(mode=0o600)
    pgroot = root / "postgres"
    pgroot.mkdir(mode=0o700)
    data = pgroot / "data"
    data.mkdir(mode=0o700)
    password = secrets.token_urlsafe(32)
    pgpassword = pgroot / "admin-password.txt"
    pgpassword.write_text(password + "\n", encoding="utf-8")
    pgpassword.chmod(0o400)
    # Only these two freshly created, resolved paths change subordinate ownership.
    assert data.parent == pgroot and pgpassword.parent == pgroot and pgroot.parent == root
    control(["unshare", "chown", "999:999", str(data), str(pgpassword)])
    redisroot = root / "redis"
    redisroot.mkdir(mode=0o700)
    redisdata = redisroot / "data"
    redisdata.mkdir(mode=0o700)
    redis_password = secrets.token_urlsafe(32)
    redisconfig = redisroot / "redis.conf"
    redisconfig.write_text(
        "bind 0.0.0.0\nprotected-mode yes\nport 6379\n"
        f"requirepass {redis_password}\ndir /data\nappendonly yes\n"
        'appendfsync always\nsave ""\nmaxmemory 128mb\nmaxmemory-policy noeviction\n',
        encoding="utf-8",
    )
    redisconfig.chmod(0o600)
    pgport, redisport = available_port(), available_port()
    while pgport == redisport:
        redisport = available_port()
    common = [
        "--pull=never",
        "--network=slirp4netns:port_handler=slirp4netns",
        "--label=" + LABEL + "=" + str(root),
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--cpus=1",
        "--read-only",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=134217728,mode=1777",
    ]
    state: dict[str, Any] = {"schema": SCHEMA, "root": str(root)}
    created = []
    try:
        for kind, image, port, inside, extra in [
            (
                "postgres",
                postgres_image,
                pgport,
                5432,
                [
                    "--user=999:999",
                    "--memory=1073741824",
                    "--memory-swap=1073741824",
                    f"--volume={data}:{data}:rw",
                    f"--volume={pgpassword}:/run/secrets/pg-admin:ro",
                    f"--env=PGDATA={data}",
                    "--env=POSTGRES_USER=ct_test_admin",
                    "--env=POSTGRES_PASSWORD_FILE=/run/secrets/pg-admin",
                    "--tmpfs=/var/run/postgresql:rw,noexec,nosuid,nodev,size=1048576,mode=1777",
                    (
                        "--env=POSTGRES_INITDB_ARGS="
                        "--auth-host=scram-sha-256 --auth-local=scram-sha-256"
                    ),
                    postgres_image.removeprefix("sha256:"),
                    "postgres",
                    "-c",
                    "unix_socket_directories=/var/run/postgresql",
                    "-c",
                    "max_connections=40",
                ],
            ),
            (
                "redis",
                redis_image,
                redisport,
                6379,
                [
                    "--user=0:0",
                    "--memory=268435456",
                    "--memory-swap=268435456",
                    f"--volume={redisdata}:/data:rw",
                    f"--volume={redisconfig}:/run/redis-test.conf:ro",
                    "--entrypoint=/usr/local/bin/redis-server",
                    redis_image.removeprefix("sha256:"),
                    "/run/redis-test.conf",
                ],
            ),
        ]:
            name = "ct-services-" + kind + "-" + secrets.token_hex(6)
            identity = control(
                [
                    "create",
                    "--name=" + name,
                    *common,
                    f"--publish=127.0.0.1:{port}:{inside}",
                    *extra,
                ]
            ).strip()
            created.append(identity)
            actual = json.loads(control(["inspect", identity]))[0]
            if actual["Image"].removeprefix("sha256:") != image.removeprefix("sha256:") or actual[
                "Config"
            ]["Labels"].get(LABEL) != str(root):
                raise ValueError("Created fixture image or ownership mismatch")
            state[kind] = {"id": identity, "name": name, "image": image, "port": port}
            private_json(root / "created-containers.json", {"root": str(root), "containers": state})
            _start_owned(identity)
        pgstate: dict[str, Any] = {
            "schema": MARKER,
            "root": str(pgroot),
            "bin": "",
            "host": "127.0.0.1",
            "port": pgport,
            "admin_user": "ct_test_admin",
            "admin_password": password,
            "database": "ct_test_" + secrets.token_hex(8),
            "passwords": {role: secrets.token_urlsafe(32) for role in ROLES},
            "container_id": state["postgres"]["id"],
        }
        pgpath = pgroot / "state.json"
        private_json(pgpath, pgstate)
        deadline = time.monotonic() + 40
        while True:
            try:
                with guarded_admin(pgstate) as admin:
                    admin.execute("SELECT 1")
                break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Disposable PostgreSQL did not become ready") from None
                time.sleep(0.25)
        with guarded_admin(pgstate) as admin:
            admin.execute("CREATE ROLE ct_owner NOLOGIN NOSUPERUSER NOBYPASSRLS")
            for role in ROLES:
                # psycopg composable SQL: Identifier/Literal quotes every substituted value.
                # nosemgrep: sqlalchemy-execute-raw-query
                admin.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER "
                        "NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                    ).format(sql.Identifier(role), sql.Literal(pgstate["passwords"][role]))
                )
            admin.execute("GRANT ct_owner TO ct_migrator")
            # psycopg composable SQL: Identifier/Literal quotes every substituted value.
            # nosemgrep: sqlalchemy-execute-raw-query
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(
                    sql.Identifier(pgstate["database"])
                )
            )
            version = admin.execute("SELECT version()").fetchone()
            if version is None:
                raise ValueError("Disposable PostgreSQL version unavailable")
            pgstate["server_version"] = version[0]
        private_json(pgpath, pgstate)
        state["postgres_state"] = str(pgpath)
        state["redis_url"] = f"redis://:{redis_password}@127.0.0.1:{redisport}/0"
        client = Redis.from_url(state["redis_url"], socket_connect_timeout=2, socket_timeout=3)
        try:
            assert client.ping()
            state["redis_version"] = client.info("server")["redis_version"]
        finally:
            client.close()
        path = root / "state.json"
        private_json(path, state)
        load(path)
        return path
    except BaseException:
        for identity in reversed(created):
            control(["stop", "--time=3", identity])
            _stop_unit(identity)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "resume", "status", "stop"])
    parser.add_argument("--parent", type=Path)
    parser.add_argument("--postgres-image")
    parser.add_argument("--redis-image")
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.command == "start":
        if not all([args.parent, args.postgres_image, args.redis_image]):
            parser.error("start requires --parent and both immutable image IDs")
        path = create(args.parent, args.postgres_image, args.redis_image)
    else:
        if args.state is None:
            parser.error("--state required")
        path = args.state
    state = load(path)
    if args.command == "resume":
        for kind in ("postgres", "redis"):
            action(path, kind, "start")
        deadline = time.monotonic() + 30
        client = Redis.from_url(state["redis_url"], socket_connect_timeout=2, socket_timeout=3)
        try:
            while True:
                try:
                    with guarded_admin(load_state(Path(state["postgres_state"]))):
                        pass
                    if client.ping():
                        break
                except (psycopg.OperationalError, RedisConnectionError):
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned services did not become ready")
                time.sleep(0.2)
        finally:
            client.close()
    if args.command == "stop":
        for kind in ("redis", "postgres"):
            action(path, kind, "stop")
    print(
        json.dumps(
            {
                "state": str(path),
                "postgres_state": state["postgres_state"],
                "redis_version": state["redis_version"],
                "profile": "disposable-loopback-only",
            }
        )
    )


if __name__ == "__main__":
    main()
