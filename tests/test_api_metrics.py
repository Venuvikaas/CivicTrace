"""Minimal observability tests (Phase-12 task T8): request metrics endpoint."""

from __future__ import annotations

from apps.api.metrics import reset


def test_metrics_endpoint_counts_requests(client):  # type: ignore[no-untyped-def]
    reset()
    r = client.get("/api/v1/version")
    assert r.status_code == 200
    body = client.get("/api/v1/metrics").json()
    assert isinstance(body["uptime_seconds"], (int, float))
    rows = [row for row in body["requests"] if row["route"] == "/api/v1/version"]
    assert rows and rows[0]["method"] == "GET"
    assert rows[0]["count"] >= 1
    assert "GET /api/v1/version" in body["latency_ms"]


def test_metrics_normalizes_unmatched_paths(client):  # type: ignore[no-untyped-def]
    reset()
    for i in range(5):
        r = client.get(f"/api/v1/no-such-route-{i}")
        assert r.status_code == 404
    body = client.get("/api/v1/metrics").json()
    unmatched = [row for row in body["requests"] if row["route"] == "unmatched"]
    assert unmatched
    assert sum(row["count"] for row in unmatched) >= 5
    # No attacker-controlled path fragment becomes a metric key.
    assert not any("no-such-route" in row["route"] for row in body["requests"])
    assert not any("no-such-route" in key for key in body["latency_ms"])


def test_metrics_endpoint_is_unauthenticated_and_payload_free(client):  # type: ignore[no-untyped-def]
    reset()
    client.get("/api/v1/version")
    r = client.get("/api/v1/metrics")
    assert r.status_code == 200
    body = r.json()
    # Rows carry only routing metadata — no bodies, ids, or claim data.
    assert body["requests"]
    for row in body["requests"]:
        assert set(row) == {"method", "route", "status", "count"}
