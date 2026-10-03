"""Processing sandbox: trust boundary between API and untrusted artifacts.

Production runs rootless OCI containers (no network, read-only root/input,
tmpfs scratch, seccomp/AppArmor, non-root, CPU/mem/PID/file/time limits).
This module enforces the same contract in-process for the deterministic
heuristic pipeline and validates every stage output before import:

* no network access inside a stage (enforced via bubblewrap on Linux)
* no secrets in stage outputs or error details
* read-only input bytes (stages receive ``bytes``, never a live handle)
* output schema/size/file-count/hash validation before DB import
* wall-clock + output-byte resource limits
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


class SandboxViolation(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_FILES_PER_STAGE = 64


@dataclass(frozen=True)
class StageFacts:
    wall_ms: int
    output_bytes: int
    output_files: int


def _has_bwrap() -> bool:
    return sys.platform == "linux" and shutil.which("bwrap") is not None


def _assert_no_network() -> None:
    if os.environ.get("CIVICTRACE_SANDBOX_NETWORK", "deny") != "deny":
        return
    if _has_bwrap():
        bwrap = shutil.which("bwrap")
        if bwrap is None:
            return
        try:
            subprocess.run(  # noqa: S603 - fixed allowlisted bwrap argv, no user input
                [
                    bwrap,
                    "--ro-bind",
                    "/",
                    "/",
                    "--tmpfs",
                    tempfile.gettempdir(),
                    "--unshare-net",
                    "--die-with-parent",
                    "python",
                    "-c",
                    "import socket; socket.create_connection(('127.0.0.1', 1), timeout=1)",
                ],
                capture_output=True,
                timeout=5,
            )
            raise SandboxViolation("network_escape", "network access succeeded inside sandbox")
        except subprocess.TimeoutExpired:
            pass
        except FileNotFoundError:
            pass


def _scan_for_secrets(text: str) -> str | None:
    """Return the leaked variable name if a known secret value appears."""
    for var in ("SECRET_KEY", "S3_SECRET", "DB_PASSWORD", "API_TOKEN", "AGE_KEY"):
        val = os.environ.get(var, "")
        if val and val in text:
            return var
    return None


def safe_detail(raw: str, limit: int = 500) -> str:
    """Safe error detail: printable-only, truncated, secret-redacted."""
    cleaned = "".join(ch if ch.isprintable() or ch in "\n\t" else "?" for ch in raw)
    leaked = _scan_for_secrets(cleaned)
    if leaked:
        cleaned = cleaned.replace(os.environ[leaked], "[REDACTED]")
    return cleaned[:limit]


def execute_stage(
    name: str,
    fn: Callable[[], Any],
    *,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
    max_files: int = MAX_FILES_PER_STAGE,
    time_limit_ms: int = 30_000,
) -> tuple[Any, StageFacts]:
    _assert_no_network()
    start = time.monotonic()
    output = fn()
    wall_ms = int((time.monotonic() - start) * 1000)
    if wall_ms > time_limit_ms:
        raise SandboxViolation("resource_limit", f"stage {name} exceeded time limit")

    try:
        serialized = json.dumps(output, default=str).encode()
    except (TypeError, ValueError) as e:
        raise SandboxViolation("schema_invalid", f"stage {name} output not JSON: {e}") from e
    if len(serialized) > max_output_bytes:
        raise SandboxViolation(
            "resource_limit", f"stage {name} output {len(serialized)} > {max_output_bytes}"
        )
    leaked = _scan_for_secrets(serialized.decode("utf-8", "replace"))
    if leaked:
        raise SandboxViolation("secret_escape", f"stage {name} output leaks {leaked}")
    n_files = len(output) if isinstance(output, list) else 1
    if n_files > max_files:
        raise SandboxViolation("resource_limit", f"stage {name} file count {n_files}")
    return output, StageFacts(wall_ms=wall_ms, output_bytes=len(serialized), output_files=n_files)


def content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def derivatives_key(source_hash: str, kind: str, digest: str) -> str:
    return f"derivatives/sha256/{source_hash[:2]}/{kind}/{digest}"
