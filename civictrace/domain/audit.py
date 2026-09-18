"""Append-only audit hash chain (per workspace partition) + consistency checker."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import cast

GENESIS_PREFIX = "GENESIS"


def genesis_hash(workspace_id: str) -> str:
    return hashlib.sha256(f"{GENESIS_PREFIX}:{workspace_id}".encode()).hexdigest()


def canonical_ts(value: str) -> str:
    """Canonical UTC instant: survives SQLite tz-naive round-trips identically."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


def event_hash(
    prev_hash: str,
    workspace_id: str,
    actor: str,
    action: str,
    object_type: str,
    object_id: str,
    timestamp_iso: str,
    before: dict[str, object],
    after: dict[str, object],
) -> str:
    canonical = json.dumps(
        {
            "prev": prev_hash,
            "workspace_id": workspace_id,
            "actor": actor,
            "action": action,
            "object_type": object_type,
            "object_id": object_id,
            "timestamp": canonical_ts(timestamp_iso),
            "before": before,
            "after": after,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def verify_chain(events: list[dict[str, object]], workspace_id: str) -> tuple[bool, str]:
    """Verify ordered events (each with prev_hash/hash). Returns (ok, detail)."""
    expected_prev = genesis_hash(workspace_id)
    for i, e in enumerate(events):
        if e["prev_hash"] != expected_prev:
            return False, f"event {i}: prev_hash link broken"
        recomputed = event_hash(
            str(e["prev_hash"]),
            str(e["workspace_id"]),
            str(e["actor"]),
            str(e["action"]),
            str(e["object_type"]),
            str(e["object_id"]),
            str(e["timestamp"]),
            cast(dict[str, object], e.get("before") or {}),
            cast(dict[str, object], e.get("after") or {}),
        )
        if recomputed != e["hash"]:
            return False, f"event {i}: hash mismatch (tamper)"
        expected_prev = str(e["hash"])
    return True, f"chain ok: {len(events)} events"
