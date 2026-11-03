"""Versioned deterministic integrity primitives; no persistence or model authority."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

MATERIAL_SCHEMA = "review-material-v1"


class IntegrityError(ValueError):
    def __init__(self, code: str, detail: str, status: int = 422) -> None:
        super().__init__(detail)
        self.code = code
        self.status = status


def canonical_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or UTC).astimezone(UTC).isoformat()
    if isinstance(value, dict):
        return {str(key): canonical_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [canonical_value(item) for item in value]
    return value


def digest(value: Any) -> str:
    encoded = json.dumps(
        canonical_value(value), sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(encoded.encode()).hexdigest()
