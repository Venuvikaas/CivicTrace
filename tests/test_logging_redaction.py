"""No-secret-logs test: logging redacts bearer tokens/passwords/subjects."""

from __future__ import annotations

from apps.api.logging import redact


def test_redaction():
    msg = "Authorization: Bearer abc123 password: hunter2 subject: alice@example.com"
    out = redact(msg)
    assert "abc123" not in out and "hunter2" not in out
    assert "[REDACTED]" in out
