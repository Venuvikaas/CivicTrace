"""Owned local TLS Redis/certificate fixture. No provider or production provisioning."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import ipaddress
import json
import os
import re
import secrets
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from redis import Redis
from redis.exceptions import RedisError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.disposable_services import (  # noqa:E402
    _start_owned,
    _stop_unit,
    available_port,
    control,
    private_json,
)

SCHEMA = "civictrace-browser-fixture-v1"
LABEL = "io.civictrace.browser-fixture-root"


def certificates(root: Path) -> None:
    """Generate a short-lived private CA and an IP/DNS-bound fixture leaf."""
    now = dt.datetime.now(dt.UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CivicTrace local fixture CA")])
    ca = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
        .issuer_name(name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                ]
            ),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    for filename, data in {
        "ca.pem": ca.public_bytes(serialization.Encoding.PEM),
        "server.pem": leaf.public_bytes(serialization.Encoding.PEM),
        "server-key.pem": leaf_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    }.items():
        path = root / filename
        path.write_bytes(data)
        path.chmod(0o600)
    # The CA signing key is deliberately not retained. Expired fixtures need a fresh root.


def load(path: Path) -> dict[str, Any]:
    path = path.resolve(strict=True)
    state = json.loads(path.read_text(encoding="utf-8"))
    root = Path(state.get("root", "")).resolve(strict=True)
    if (
        state.get("schema") != SCHEMA
        or root != path.parent
        or not root.name.startswith("civictrace-browser-")
        or str(root).startswith("/mnt/")
        or not (root / ".owned").is_file()
        or root.stat().st_uid != os.getuid()
        or root.stat().st_mode & 0o077
    ):
        raise ValueError("Unrecognized owned native browser fixture")
    for name in ("ca.pem", "server.pem", "server-key.pem", "redis.conf", "users.acl"):
        if (root / name).resolve(strict=True).parent != root:
            raise ValueError("Foreign fixture path")
    redis = state["redis"]
    for key, user in (("redis_url", "ct_session"), ("admin_url", "ct_fixture_admin")):
        url = urlsplit(state[key])
        if (
            url.scheme != "rediss"
            or url.hostname != "127.0.0.1"
            or url.port != redis["port"]
            or url.username != user
            or not url.password
            or url.path != "/0"
            or url.query
            or url.fragment
        ):
            raise ValueError("Foreign fixture endpoint")
    inspected = json.loads(control(["inspect", redis["id"]]))[0]
    host = inspected["HostConfig"]
    if (
        inspected["Id"] != redis["id"]
        or inspected["Image"].removeprefix("sha256:") != redis["image"].removeprefix("sha256:")
        or inspected["Config"]["Labels"].get(LABEL) != str(root)
        or host["Privileged"]
        or not host["ReadonlyRootfs"]
        or host["PortBindings"]
        != {"6379/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(redis["port"])}]}
    ):
        raise ValueError("Fixture ownership, image or loopback binding mismatch")
    return dict(state)


def admin(state: dict[str, Any]) -> Redis[bytes]:
    return Redis.from_url(
        state["admin_url"],
        ssl_ca_certs=str(Path(state["root"]) / "ca.pem"),
        ssl_check_hostname=True,
        socket_timeout=3,
        socket_connect_timeout=3,
    )


def action(path: Path, operation: str) -> dict[str, Any]:
    state = load(path)
    identity = state["redis"]["id"]
    if operation == "stop":
        control(["stop", "--time=5", identity])
        _stop_unit(identity)
    elif operation == "resume":
        _start_owned(identity)
        deadline = time.monotonic() + 20
        while True:
            try:
                with admin(state) as client:
                    client.ping()
                break
            except (RedisError, OSError):
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned TLS Redis did not become ready") from None
                time.sleep(0.1)
    elif operation != "status":
        raise ValueError("Unsupported fixture action")
    inspected = json.loads(control(["inspect", identity]))[0]
    return {
        "state_path": str(path),
        "running": inspected["State"]["Running"],
        "image": state["redis"]["image"],
        "tls": True,
        "production_acceptance": False,
    }


def create(parent: Path, image: str) -> Path:
    info = json.loads(control(["info", "--format=json"]))
    if not info["host"]["security"]["rootless"]:
        raise ValueError("Rootless runtime required")
    parent = parent.resolve(strict=True)
    if not parent.is_dir() or str(parent).startswith("/mnt/"):
        raise ValueError("Existing native Linux parent required")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Already-local immutable image ID required")
    inspected = json.loads(control(["image", "inspect", image]))[0]
    if inspected["Id"].removeprefix("sha256:") != image.removeprefix("sha256:"):
        raise ValueError("Local image identity mismatch")
    root = Path(tempfile.mkdtemp(prefix="civictrace-browser-", dir=parent))
    root.chmod(0o700)
    (root / ".owned").touch(mode=0o600)
    certificates(root)
    (root / "data").mkdir(mode=0o700)
    password, admin_password = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    acl = (
        "user default off\n"
        f"user ct_fixture_admin on >{admin_password} ~* +@all\n"
        f"user ct_session on >{password} ~ct:bff:* -@all +get +getdel +set +del +ping +hello "
        "+client|setinfo +client|setname\n"
    )
    (root / "users.acl").write_text(acl, encoding="utf-8")
    (root / "redis.conf").write_text(
        "bind 0.0.0.0\nprotected-mode yes\nport 0\ntls-port 6379\ntls-auth-clients no\n"
        "tls-cert-file /fixture/server.pem\ntls-key-file /fixture/server-key.pem\n"
        "tls-ca-cert-file /fixture/ca.pem\naclfile /fixture/users.acl\n"
        'dir /data\nappendonly yes\nappendfsync always\nsave ""\n'
        "maxmemory 128mb\nmaxmemory-policy noeviction\n",
        encoding="utf-8",
    )
    for name in ("users.acl", "redis.conf"):
        (root / name).chmod(0o600)
    port = available_port()
    identity = control(
        [
            "create",
            "--name=ct-browser-redis-" + secrets.token_hex(6),
            "--pull=never",
            "--network=slirp4netns:port_handler=slirp4netns",
            "--label=" + LABEL + "=" + str(root),
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=128",
            "--cpus=1",
            "--memory=268435456",
            "--memory-swap=268435456",
            "--read-only",
            "--user=0:0",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=16777216,mode=1777",
            f"--publish=127.0.0.1:{port}:6379",
            *[
                f"--volume={root / name}:/fixture/{name}:ro"
                for name in ("server.pem", "server-key.pem", "ca.pem", "users.acl", "redis.conf")
            ],
            f"--volume={root / 'data'}:/data:rw",
            "--entrypoint=/usr/local/bin/redis-server",
            image,
            "/fixture/redis.conf",
        ]
    ).strip()
    state = {
        "schema": SCHEMA,
        "root": str(root),
        "redis": {"id": identity, "image": image, "port": port},
        "redis_url": f"rediss://ct_session:{password}@127.0.0.1:{port}/0",
        "admin_url": f"rediss://ct_fixture_admin:{admin_password}@127.0.0.1:{port}/0",
        "encryption_key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("="),
        "client_secret": secrets.token_urlsafe(32),
    }
    path = root / "state.json"
    private_json(path, state)
    try:
        action(path, "resume")
    except Exception:
        action(path, "stop")
        raise
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--parent", type=Path, required=True)
    start.add_argument("--redis-image", required=True)
    for command in ("resume", "stop", "status"):
        commands.add_parser(command).add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "start":
        path = create(args.parent, args.redis_image)
        result = action(path, "status")
    else:
        result = action(args.state, args.command)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
