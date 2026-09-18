"""Health (liveness vs readiness) + version endpoints. Phase 0 only."""

from __future__ import annotations

from fastapi import APIRouter

from apps.api.config import settings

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
