"""Structured JSON logging with secret/PII redaction (Phase 0 gate: no-secret logs)."""

from __future__ import annotations

import json
import logging
import re
import sys
import uuid

REDACT_PATTERNS = [
    re.compile(
        r"(?i)(password|secret|token|api[_-]?key|authorization)[\"']?\s*[:=]\s*[\"']?([^\s\"',}]+)"
    ),
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"(?i)(subject|email)[\"']?\s*[:=]\s*[\"']?([^\s\"',}]+)"),
]

REDACTED = "[REDACTED]"


def redact(text: str) -> str:
    out = re.sub(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", "Bearer [REDACTED]", text)
    out = re.sub(
        r"(?i)(password|secret|token|api[_-]?key|authorization|subject|email)([\"']?\s*[:=]\s*[\"']?)([^\s\"',}]+)",
        lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}",
        out,
    )
    return out


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
            "correlation_id": getattr(record, "correlation_id", None),
            "trace_id": getattr(record, "trace_id", None),
        }
        return json.dumps(payload)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


def new_correlation_id() -> str:
    fn = getattr(uuid, "uuid7", None)
    return str(fn()) if fn else str(uuid.uuid4())
