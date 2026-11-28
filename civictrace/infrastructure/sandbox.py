"""Legacy helpers. In-process parser callbacks are forbidden (ADR027).

The former network probe did not confine the callable. Actual untrusted parsing
must use processing_runner; output checks are not an operating-system sandbox.
"""

from __future__ import annotations

import hashlib
import os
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
    raise SandboxViolation("in_process_parser_forbidden")


def content_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def derivatives_key(source_hash: str, kind: str, digest: str) -> str:
    return f"derivatives/sha256/{source_hash[:2]}/{kind}/{digest}"
