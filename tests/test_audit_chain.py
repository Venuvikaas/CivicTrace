"""Audit hash-chain unit tests: genesis, linkage, tamper detection."""

from __future__ import annotations

from civictrace.domain.audit import event_hash, genesis_hash, verify_chain


def _make_chain(n: int = 3) -> list[dict[str, object]]:
    ws = "ws-1"
    prev = genesis_hash(ws)
    events: list[dict[str, object]] = []
    for i in range(n):
        h = event_hash(
            prev,
            ws,
            "alice",
            f"action.{i}",
            "case",
            f"obj-{i}",
            f"2026-01-0{i + 1}T00:00:00Z",
            {},
            {"i": i},
        )
        events.append(
            {
                "workspace_id": ws,
                "actor": "alice",
                "action": f"action.{i}",
                "object_type": "case",
                "object_id": f"obj-{i}",
                "timestamp": f"2026-01-0{i + 1}T00:00:00Z",
                "before": {},
                "after": {"i": i},
                "prev_hash": prev,
                "hash": h,
            }
        )
        prev = h
    return events


def test_valid_chain_verifies():
    ok, detail = verify_chain(_make_chain(), "ws-1")
    assert ok, detail


def test_tampered_payload_detected():
    events = _make_chain()
    events[1]["after"] = {"i": 999}
    ok, detail = verify_chain(events, "ws-1")
    assert not ok and "tamper" in detail


def test_broken_link_detected():
    events = _make_chain()
    events[2]["prev_hash"] = "0" * 64
    ok, _ = verify_chain(events, "ws-1")
    assert not ok


def test_genesis_is_workspace_scoped():
    assert genesis_hash("ws-1") != genesis_hash("ws-2")
