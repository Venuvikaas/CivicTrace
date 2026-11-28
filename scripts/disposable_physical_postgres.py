"""Owned PostgreSQL physical/WAL fixtures; never a production restore/provisioning tool."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from civictrace.infrastructure.processing_runner import _environment  # noqa:E402
from scripts.disposable_postgres import MARKER, ROLES, guarded_admin, load_state  # noqa:E402
from scripts.disposable_services import (  # noqa:E402
    _start_owned,
    _stop_unit,
    available_port,
    control,
    private_json,
)

SCHEMA = "civictrace-physical-fixture-v1"
LABEL = "io.civictrace.physical-fixture-root"


def native_root(path: Path) -> Path:
    root = path.resolve(strict=True)
    if (
        not root.name.startswith("civictrace-pitr-")
        or str(root).startswith("/mnt/")
        or (root / ".owned").read_text() != SCHEMA
        or root.stat().st_mode & 0o077
    ):
        raise ValueError("Owned native physical fixture required")
    return root


def selected_user(item: dict[str, Any], image: str, expected: str | None = None) -> str:
    user = item.get("Config", {}).get("User")
    if (
        not re.fullmatch(r"sha256:[0-9a-f]{64}", image)
        or item.get("Id", "").removeprefix("sha256:") != image.removeprefix("sha256:")
        or user not in {"999:999", "70:70"}
        or (expected is not None and user != expected)
    ):
        raise ValueError("PostgreSQL fixture image/default identity mismatch")
    return str(user)


def state_user(state: dict[str, Any]) -> str:
    image = state["image"]
    expected = state.get("postgres_user", "999:999")
    if expected not in ("999:999", "70:70"):
        raise ValueError("Invalid PostgreSQL fixture state identity")
    try:
        item = json.loads(control(["image", "inspect", image]))[0]
    except RuntimeError as error:
        raise ValueError("Cannot validate the pinned PostgreSQL fixture image") from error
    return selected_user(item, image, expected)


def inspected(state: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    user = state_user(state)
    item = json.loads(control(["inspect", node["id"]]))[0]
    host = item["HostConfig"]
    if (
        item["Id"] != node["id"]
        or item["Image"].removeprefix("sha256:") != state["image"].removeprefix("sha256:")
        or item["Config"]["Labels"].get(LABEL) != state["root"]
        or item["Config"]["User"] != user
        or host["Privileged"]
        or not host["ReadonlyRootfs"]
        or host["PortBindings"]
        != {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(node["port"])}]}
    ):
        raise ValueError("Physical fixture container/ownership/binding mismatch")
    mounts = {mount["Destination"]: mount["Source"] for mount in item["Mounts"]}
    data = str(Path(node["state"]).parent / "data")
    if mounts.get(data) != data:
        raise ValueError("Physical fixture data mount mismatch")
    return dict(item)


def load(path: Path) -> dict[str, Any]:
    path = path.resolve(strict=True)
    state = json.loads(path.read_text())
    root = native_root(Path(state.get("root", "")))
    if state.get("schema") != SCHEMA or path != root / "state.json":
        raise ValueError("Unrecognized physical fixture state")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", state["image"]):
        raise ValueError("Immutable local PostgreSQL image required")
    state_user(state)  # Validate image default before any lifecycle mutation.
    for node in [state["source"], *state["targets"]]:
        nodepath = Path(node["state"]).resolve(strict=True)
        pg = load_state(nodepath)
        if (
            not nodepath.is_relative_to(root)
            or pg["container_id"] != node["id"]
            or pg["port"] != node["port"]
        ):
            raise ValueError("Foreign physical fixture database state")
        inspected(state, node)
    return dict(state)


def container_logs(state: dict[str, Any], node: dict[str, Any]) -> str:
    inspected(state, node)
    engine = shutil.which("podman")
    if engine is None:
        raise ValueError("Local rootless runtime required")
    result = subprocess.run(  # noqa:S603 -- inspected owned fixture and fixed local engine
        [engine, "--remote=false", "logs", node["id"]],
        env=_environment(engine=True),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise RuntimeError("Owned physical fixture logs unavailable")
    return result.stdout


def lifecycle(path: Path, which: str, operation: str) -> None:
    state = load(path)
    nodes = [state["source"], *state["targets"]] if which == "all" else [state["source"]]
    if which not in {"all", "source"} or operation not in {"start", "stop"}:
        raise ValueError("Unsupported owned physical fixture operation")
    for node in nodes:
        inspected(state, node)
        if operation == "start":
            _start_owned(node["id"])
        else:
            control(["stop", "--time=5", node["id"]])
            _stop_unit(node["id"])


def wait_database(pg: dict[str, Any], timeout: int = 40) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            with guarded_admin(pg) as admin:
                admin.execute("SELECT 1")
            return
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise RuntimeError("Owned physical fixture database did not become ready") from None
            time.sleep(0.1)


def _new_container(
    state: dict[str, Any],
    pg: dict[str, Any],
    *,
    target: bool,
    archive: Path | None = None,
    point: str | None = None,
) -> dict[str, Any]:
    root = native_root(Path(state["root"]))
    user = state_user(state)
    data = Path(pg["root"]) / "data"
    arguments = [
        "create",
        "--pull=never",
        "--name=ct-pitr-" + secrets.token_hex(6),
        "--label=" + LABEL + "=" + str(root),
        "--network=slirp4netns:port_handler=slirp4netns",
        "--user=" + user,
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--pids-limit=128",
        "--memory=1073741824",
        "--memory-swap=1073741824",
        "--cpus=1",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=67108864,mode=1777",
        "--tmpfs=/var/run/postgresql:rw,noexec,nosuid,nodev,size=1048576,mode=1777",
        f"--publish=127.0.0.1:{pg['port']}:5432",
        f"--volume={data}:{data}:rw",
        "--env=PGDATA=" + str(data),
    ]
    if target:
        if archive is None or not archive.resolve(strict=True).is_relative_to(root):
            raise ValueError("Owned recovery archive required")
        if point is None or not re.fullmatch(r"ct_pitr_[a-f0-9]{24}", point):
            raise ValueError("Fixed fixture recovery point required")
        arguments += [
            f"--volume={archive}:/recovery-wal:ro",
            state["image"],
            "postgres",
            "-c",
            "archive_mode=off",
            "-c",
            "primary_conninfo=",
            "-c",
            "restore_command=cp /recovery-wal/%f %p",
            "-c",
            "recovery_target_name=" + point,
            "-c",
            "recovery_target_action=promote",
            "-c",
            "hot_standby=off",
        ]
    else:
        arguments += [
            f"--volume={root / 'archive'}:/recovery-wal:rw",
            f"--volume={root / 'backup'}:/recovery-backup:rw",
            f"--volume={root / 'source/admin-password'}:/run/init-password:ro",
            f"--volume={root / 'source/backup.pgpass'}:/run/backup.pgpass:ro",
            "--env=POSTGRES_USER=ct_test_admin",
            "--env=POSTGRES_PASSWORD_FILE=/run/init-password",
            (
                "--env=POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256 "
                "--auth-local=scram-sha-256 --data-checksums"
            ),
            state["image"],
            "postgres",
            "-c",
            "archive_mode=on",
            "-c",
            "wal_level=replica",
            "-c",
            "max_wal_senders=4",
            "-c",
            "archive_command=test ! -f /recovery-wal/%f && cp %p /recovery-wal/%f",
        ]
    arguments += ["-c", "unix_socket_directories=/var/run/postgresql", "-c", "max_connections=40"]
    identity = control(arguments).strip()
    pg["container_id"] = identity
    path = Path(pg["root"]) / "state.json"
    private_json(path, pg)
    node = {"id": identity, "port": pg["port"], "state": str(path)}
    if target:
        state["targets"].append(node)
    else:
        state["source"] = node
    private_json(root / "state.json", state)
    inspected(state, node)
    _start_owned(identity)
    return node


def create(parent: Path, image: str) -> Path:
    parent = parent.resolve(strict=True)
    if not parent.is_dir() or str(parent).startswith("/mnt/"):
        raise ValueError("Existing native parent required")
    info = json.loads(control(["info", "--format=json"]))
    if not info["host"]["security"]["rootless"] or not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Rootless runtime and already-local immutable image required")
    item = json.loads(control(["image", "inspect", image]))[0]
    if item["Id"].removeprefix("sha256:") != image.removeprefix("sha256:"):
        raise ValueError("Local PostgreSQL image identity mismatch")
    user = selected_user(item, image)
    root = Path(tempfile.mkdtemp(prefix="civictrace-pitr-", dir=parent))
    root.chmod(0o700)
    (root / ".owned").write_text(SCHEMA)
    source = root / "source"
    source.mkdir(mode=0o700)
    for folder in (source / "data", root / "archive", root / "backup"):
        folder.mkdir(mode=0o700)
    pg: dict[str, Any] = {
        "schema": MARKER,
        "root": str(source),
        "bin": "",
        "host": "127.0.0.1",
        "port": available_port(),
        "admin_user": "ct_test_admin",
        "admin_password": secrets.token_urlsafe(32),
        "database": "ct_test_" + secrets.token_hex(8),
        "passwords": {role: secrets.token_urlsafe(32) for role in ROLES},
        "backup_password": secrets.token_urlsafe(32),
    }
    for name, contents in [
        ("admin-password", pg["admin_password"] + "\n"),
        ("backup.pgpass", "127.0.0.1:5432:*:ct_fixture_backup:" + pg["backup_password"] + "\n"),
    ]:
        file = source / name
        file.write_text(contents)
        file.chmod(0o400)
    # Only five newly created validated fixture paths receive subordinate ownership.
    control(
        [
            "unshare",
            "chown",
            user,
            *map(
                str,
                [
                    source / "data",
                    root / "archive",
                    root / "backup",
                    source / "admin-password",
                    source / "backup.pgpass",
                ],
            ),
        ]
    )
    state: dict[str, Any] = {
        "schema": SCHEMA,
        "root": str(root),
        "image": image,
        "postgres_user": user,
        "targets": [],
    }
    path = root / "state.json"
    try:
        _new_container(state, pg, target=False)
        wait_database(pg)
        with guarded_admin(pg) as admin:
            admin.execute("CREATE ROLE ct_owner NOLOGIN NOSUPERUSER NOBYPASSRLS")
            for role in ROLES:
                # psycopg composable SQL: Identifier/Literal quotes every substituted value.
                # nosemgrep: sqlalchemy-execute-raw-query
                admin.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER "
                        "NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                    ).format(sql.Identifier(role), sql.Literal(pg["passwords"][role]))
                )
            admin.execute("GRANT ct_owner TO ct_migrator")
            # psycopg composable SQL: Identifier/Literal quotes every substituted value.
            # nosemgrep: sqlalchemy-execute-raw-query
            admin.execute(
                sql.SQL(
                    "CREATE ROLE ct_fixture_backup LOGIN REPLICATION NOINHERIT NOSUPERUSER "
                    "NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                ).format(sql.Literal(pg["backup_password"]))
            )
            # psycopg composable SQL: Identifier/Literal quotes every substituted value.
            # nosemgrep: sqlalchemy-execute-raw-query
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(sql.Identifier(pg["database"]))
            )
            version = admin.execute("SELECT version()").fetchone()
            checksums = admin.execute("SHOW data_checksums").fetchone()
            assert version is not None and checksums is not None
            pg["server_version"] = version[0]
            assert checksums[0] == "on"
        private_json(Path(state["source"]["state"]), pg)
    except BaseException:
        if "source" in state:
            lifecycle(path, "all", "stop")
        raise
    return path


def namespace_copy(root: Path, source: Path, target: Path, user: str = "999:999") -> None:
    root = native_root(root)
    expected = json.loads((root / "state.json").read_text()).get("postgres_user", "999:999")
    if user not in {"999:999", "70:70"} or user != expected:
        raise ValueError("Subordinate copy identity mismatch")
    uid, gid = map(int, user.split(":"))
    source = source.resolve(strict=True)
    target = target.resolve()
    if not source.is_relative_to(root / "backup") or target.exists() or target.is_symlink():
        raise ValueError("Fresh owned backup copy required")
    allowed = (
        target.parent.parent == root
        and target.parent.name.startswith("target-")
        and target.name == "data"
    ) or (target.parent == root / "backup" and target.name.startswith("negative-"))
    if not allowed or any(
        p.is_symlink() or (p.is_file() and p.stat().st_nlink != 1)
        for p in [source, *source.rglob("*")]
    ):
        raise ValueError("Only regular owned backup trees supported")
    shutil.copytree(source, target)
    for path in [target, *target.rglob("*")]:
        os.chown(path, uid, gid)


def privileged_copy(state: dict[str, Any], source: Path, target: Path) -> None:
    user = state_user(state)
    control(
        [
            "unshare",
            sys.executable,
            "-B",
            str(Path(__file__).resolve()),
            "_copy",
            state["root"],
            str(source),
            str(target),
            user,
        ],
        timeout=120,
    )


def namespace_digest(state: dict[str, Any], directory: Path) -> dict[str, Any]:
    return dict(
        json.loads(
            control(
                [
                    "unshare",
                    sys.executable,
                    "-B",
                    str(Path(__file__).resolve()),
                    "_digest",
                    state["root"],
                    str(directory),
                ],
                timeout=120,
            )
        )
    )


def verify_backup(state: dict[str, Any], directory: Path) -> dict[str, Any]:
    user = state_user(state)
    root = native_root(Path(state["root"]))
    if directory.parent != root / "backup" or not re.fullmatch(
        r"(?:base|negative)-[a-f0-9]+", directory.name
    ):
        raise ValueError("Recognized owned physical backup required")
    digest = namespace_digest(state, directory)
    try:
        control(
            [
                "run",
                "--rm",
                "--pull=never",
                "--network=none",
                "--user=" + user,
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--read-only",
                "--pids-limit=64",
                "--memory=536870912",
                "--memory-swap=536870912",
                "--cpus=1",
                "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16777216,mode=1777",
                f"--volume={directory}:/checked-backup:ro",
                "--entrypoint=pg_verifybackup",
                state["image"],
                "--exit-on-error",
                "/checked-backup",
            ],
            timeout=120,
        )
    except RuntimeError:
        raise ValueError("physical_backup_verification_failed") from None
    return digest


def backup(path: Path) -> dict[str, Any]:
    state = load(path)
    root = Path(state["root"])
    pg = load_state(Path(state["source"]["state"]))
    with guarded_admin(pg) as admin:
        for setting in (
            "fsync",
            "full_page_writes",
            "synchronous_commit",
            "archive_mode",
            "data_checksums",
        ):
            # psycopg composable SQL: Identifier/Literal quotes every substituted value.
            # nosemgrep: sqlalchemy-execute-raw-query
            result = admin.execute(sql.SQL("SHOW {}").format(sql.Identifier(setting))).fetchone()
            if result is None or result[0] != "on":
                raise ValueError("Durable checksummed archived fixture required")
    name = "base-" + secrets.token_hex(12)
    control(
        [
            "exec",
            "--env=PGPASSFILE=/run/backup.pgpass",
            state["source"]["id"],
            "pg_basebackup",
            "--host=127.0.0.1",
            "--port=5432",
            "--username=ct_fixture_backup",
            "--no-password",
            "--pgdata=/recovery-backup/" + name,
            "--format=plain",
            "--wal-method=stream",
            "--checkpoint=fast",
            "--manifest-checksums=SHA256",
        ],
        timeout=120,
    )
    state["backup_dir"] = str(root / "backup" / name)
    state["backup_digest"] = verify_backup(state, Path(state["backup_dir"]))
    private_json(root / "state.json", state)
    return state


def recover(
    path: Path,
    source_state: Path,
    point: str,
    *,
    empty_archive: bool = False,
    backup_override: Path | None = None,
) -> Path:
    state = load(path)
    root = Path(state["root"])
    source = load_state(source_state)
    if (
        Path(source["root"]).resolve() != root / "source"
        or source["container_id"] != state["source"]["id"]
    ):
        raise ValueError("Owned source PostgreSQL required")
    if not re.fullmatch(r"ct_pitr_[a-f0-9]{24}", point):
        raise ValueError("Fixed fixture recovery point required")
    backup = backup_override if backup_override is not None else Path(state["backup_dir"])
    if backup.parent != root / "backup" or not backup.name.startswith(("base-", "negative-")):
        raise ValueError("Recognized immutable physical backup required")
    observed = verify_backup(state, backup)
    if observed != state["backup_digest"]:
        raise ValueError("physical_backup_changed")
    target_root = Path(tempfile.mkdtemp(prefix="target-", dir=root))
    privileged_copy(state, backup, target_root / "data")
    # recovery.signal is a fresh file in the copied, never overwritten data directory.
    control(["unshare", "touch", str(target_root / "data/recovery.signal")])
    control(["unshare", "chown", state_user(state), str(target_root / "data/recovery.signal")])
    target = copy.deepcopy(source)
    target.update(root=str(target_root), port=available_port())
    archive = root / "archive"
    if empty_archive:
        archive = Path(tempfile.mkdtemp(prefix="archive-missing-", dir=root))
        control(["unshare", "chown", state_user(state), str(archive)])
    _new_container(state, target, target=True, archive=archive, point=point)
    return target_root / "state.json"


def tree_digest(root: Path, folder: Path) -> dict[str, Any]:
    root = native_root(root)
    folder = folder.resolve(strict=True)
    if not folder.is_relative_to(root / "backup"):
        raise ValueError("Owned backup required")
    digest = hashlib.sha256()
    count = 0
    size = 0
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            raise ValueError("Backup link refused")
        if path.is_file():
            data = path.read_bytes()
            digest.update(str(path.relative_to(folder)).encode())
            digest.update(hashlib.sha256(data).digest())
            count += 1
            size += len(data)
    return {"sha256": digest.hexdigest(), "files": count, "bytes": size}


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] in {"_copy", "_digest", "_corrupt"}:
        mapping = Path("/proc/self/uid_map").read_text().splitlines()[0].split()
        if os.getuid() != 0 or int(mapping[1]) == 0:
            raise ValueError("Rootless subordinate namespace required")
        root = native_root(Path(sys.argv[2]))
        if sys.argv[1] == "_copy":
            namespace_copy(
                root,
                Path(sys.argv[3]),
                Path(sys.argv[4]),
                sys.argv[5] if len(sys.argv) > 5 else "999:999",
            )
        elif sys.argv[1] == "_digest":
            print(json.dumps(tree_digest(root, Path(sys.argv[3]))))
        else:
            directory = Path(sys.argv[3]).resolve(strict=True)
            if directory.parent != root / "backup" or not directory.name.startswith("negative-"):
                raise ValueError("Negative copy required")
            file = directory / "PG_VERSION"
            if file.is_symlink() or file.stat().st_nlink != 1:
                raise ValueError("Backup link refused")
            data = file.read_bytes()
            file.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--parent", type=Path, required=True)
    start.add_argument("--image", required=True)
    for command in ("status", "stop"):
        commands.add_parser(command).add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "start":
        path = create(args.parent, args.image)
    else:
        path = args.state
    if args.command == "stop":
        lifecycle(path, "all", "stop")
    state = load(path)
    print(
        json.dumps(
            {
                "state_path": str(path),
                "image": state["image"],
                "source_running": inspected(state, state["source"])["State"]["Running"],
                "targets": len(state["targets"]),
                "production_acceptance": False,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
