"""Harmless attack probes. Invokable only inside the strict appliance, never unsafe mode.

No HTTP endpoint accepts these operations. Heavy probes rely on the real container
limits and are never dispatched by application extraction or on Windows fixtures.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def probe(request: dict[str, Any]) -> dict[str, Any]:
    linux_socket: Any = socket
    linux_os: Any = os
    action = request.get("action")
    path = str(request.get("path", "/not-a-mounted-host-path"))
    if action in {"read", "write", "symlink", "hardlink"}:
        try:
            if action == "read":
                with open(path, "rb") as handle:
                    handle.read(1)
            elif action == "write":
                with open(path, "wb") as handle:
                    handle.write(b"HARMLESS-ISOLATION-PROBE")
            elif action == "symlink":
                with tempfile.TemporaryDirectory() as directory:
                    link = Path(directory) / "probe-link"
                    os.symlink(path, link)
                    link.read_bytes()
            else:
                with tempfile.TemporaryDirectory() as directory:
                    os.link(path, Path(directory) / "probe-hardlink")
            return {"allowed": True}
        except OSError:
            return {"allowed": False}
    if action in {"network", "dns", "socket"}:
        try:
            if action == "dns":
                socket.getaddrinfo("example.com", 443)
            elif action == "socket":
                with socket.socket(linux_socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                    connection.settimeout(0.5)
                    connection.connect(path)
            else:
                with socket.create_connection(
                    (request.get("host", "1.1.1.1"), int(request.get("port", 443))), timeout=0.5
                ):
                    pass
            return {"allowed": True}
        except OSError:
            return {"allowed": False}
    if action == "environment":
        return {
            "keys": sorted(os.environ),
            "fds": sorted(os.listdir("/proc/self/fd")),
            "uid": linux_os.getuid(),
            "status": Path("/proc/self/status").read_text()[:4096],
            "memory": Path("/sys/fs/cgroup/memory.max").read_text().strip(),
            "pids": Path("/sys/fs/cgroup/pids.max").read_text().strip(),
            "cpu": Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
        }
    if action == "descendants":
        children = []
        try:
            for _ in range(100):
                children.append(
                    subprocess.Popen(  # noqa:S603 -- fixed harmless probe argv
                        [sys.executable, "-I", "-c", "import time; time.sleep(5)"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        close_fds=True,
                    )
                )
        except OSError:
            return {"spawned": len(children), "limited": True}
        finally:
            for child in children:
                child.kill()
                child.wait()
        return {"spawned": len(children), "limited": False}
    if action == "memory":
        retained = [bytearray(64 * 1024 * 1024) for _ in range(20)]
        return {"allocated": len(retained)}
    if action == "disk":
        written = 0
        try:
            with tempfile.TemporaryDirectory() as directory:
                for index in range(10):
                    with (Path(directory) / str(index)).open("wb") as file_output:
                        file_output.write(b"x" * (8 * 1024 * 1024))
                    written += 8 * 1024 * 1024
        except OSError:
            return {"limited": True, "written": written}
        return {"limited": False, "written": written}
    if action in {"cpu", "timeout"}:
        while True:
            if action == "timeout":
                time.sleep(0.1)
    if action in {"stdout", "stderr"}:
        stream = sys.stdout.buffer if action == "stdout" else sys.stderr.buffer
        while True:
            stream.write(b"x" * 65536)
            stream.flush()
    return {"unsupported": True}
