"""Health (liveness vs readiness) + version endpoints. Phase 0 only."""

from __future__ import annotations

from fastapi import APIRouter

from apps.api.config import settings
from apps.api.metrics import snapshot as metrics_snapshot

router = APIRouter(tags=["system"])

STARTED = True


@router.get("/health/live")
def live() -> dict[str, str]:
    """Liveness: process is running. No dependency checks."""
    return {"status": "alive"}


@router.get("/health/ready")
def ready() -> dict[str, object]:
    """Readiness: dependencies reachable. Phase 0 reports static skeleton status."""
    return {
        "status": "ready",
        "checks": {
            "database": "not_checked_phase0",
            "redis": "not_checked_phase0",
            "object_storage": "not_checked_phase0",
        },
    }


@router.get("/version")
def version() -> dict[str, str]:
    return {"version": settings.app_version, "api": "v1"}


@router.get("/metrics")
def metrics() -> dict[str, object]:
    """Minimal in-process request counters (Phase-12 task T8).

    No authentication: same posture as the liveness probe. Counters reset
    on restart and carry no payload data — method, route template, status.
    """
    return metrics_snapshot()
