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


CONTEXT_KEY = "__audit_context_v2"
CONTEXT_SCHEMA = "audit-context-v2"
CONTEXT_FIELDS = ("id", "case_id", "reason", "request_id", "trace_id")


def context(
    identity: str, case_id: str | None, reason: str, request_id: str, trace_id: str
) -> dict[str, object]:
    return {
        "schema": CONTEXT_SCHEMA,
        "id": identity,
        "case_id": case_id,
        "reason": reason,
        "request_id": request_id,
        "trace_id": trace_id,
    }


def verify_chain(
    events: list[dict[str, object]], workspace_id: str, *, require_context: bool = False
) -> tuple[bool, str]:
    """Verify complete ordered history; report legacy context coverage explicitly."""
    expected_prev = genesis_hash(workspace_id)
    prior_time = None
    legacy = 0
    for i, event in enumerate(events):
        try:
            if event["workspace_id"] != workspace_id:
                return False, f"event {i}: workspace mismatch"
            if event["prev_hash"] != expected_prev:
                return False, f"event {i}: prev_hash link broken"
            after = event.get("after", {})
            before = event.get("before", {})
            if not isinstance(after, dict) or not isinstance(before, dict):
                return False, f"event {i}: malformed audit payload"
            instant = datetime.fromisoformat(canonical_ts(str(event["timestamp"])))
            if CONTEXT_KEY in after:
                if any(key not in event for key in CONTEXT_FIELDS):
                    return False, f"event {i}: protected context fields absent"
                expected = {"schema": CONTEXT_SCHEMA, **{key: event[key] for key in CONTEXT_FIELDS}}
                if after[CONTEXT_KEY] != expected:
                    return False, f"event {i}: protected context mismatch (tamper)"
                if prior_time is not None and instant <= prior_time:
                    return False, f"event {i}: nonmonotonic audit timestamp"
            else:
                legacy += 1
                if require_context:
                    return False, f"event {i}: legacy audit context is unbound"
            recomputed = event_hash(
                str(event["prev_hash"]),
                workspace_id,
                str(event["actor"]),
                str(event["action"]),
                str(event["object_type"]),
                str(event["object_id"]),
                str(event["timestamp"]),
                cast(dict[str, object], before),
                cast(dict[str, object], after),
            )
            if recomputed != event["hash"]:
                return False, f"event {i}: hash mismatch (tamper)"
            expected_prev = str(event["hash"])
            prior_time = instant
        except (KeyError, TypeError, ValueError, OverflowError):
            return False, f"event {i}: malformed audit event"
    return True, f"chain ok: {len(events)} events; {legacy} legacy events without context binding"
