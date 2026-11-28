"""Minimal observability tests (Phase-12 task T8): request metrics endpoint."""

from __future__ import annotations

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from apps.api.errors import install_problem_handlers
from apps.api.metrics import reset, snapshot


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


def test_metrics_preserves_nested_route_templates() -> None:
    reset()
    app = FastAPI()
    install_problem_handlers(app)
    api_router = APIRouter()
    widgets_router = APIRouter(prefix="/widgets")

    @widgets_router.get("/{widget_id}")
    async def read_widget(widget_id: str) -> dict[str, str]:
        return {"id": widget_id}

    api_router.include_router(widgets_router)
    app.include_router(api_router, prefix="/api/v1")
    with TestClient(app) as client:
        for widget_id in ("first", "second"):
            response = client.get(f"/api/v1/widgets/{widget_id}")
            assert response.status_code == 200
            assert response.json() == {"id": widget_id}

    metrics = snapshot()
    template = "/api/v1/widgets/{widget_id}"
    assert metrics["requests"] == [{"method": "GET", "route": template, "status": 200, "count": 2}]
    assert set(metrics["latency_ms"]) == {f"GET {template}"}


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
