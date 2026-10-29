"""Health (liveness vs readiness) + version endpoints. Phase 0 only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from apps.api.config import settings
from apps.api.deps import get_session
from apps.api.metrics import snapshot as metrics_snapshot
from apps.api.readiness import core_readiness

router = APIRouter(tags=["system"])

STARTED = True


@router.get("/health/live")
def live() -> dict[str, str]:
    """Liveness: process is running. No dependency checks."""
    return {"status": "alive"}


@router.get(
    "/health/ready", responses={503: {"description": "Manual-workbench prerequisite unavailable"}}
)
def ready(
    response: Response, session: Annotated[Session, Depends(get_session)]
) -> dict[str, object]:
    """Manual-workbench prerequisites; never initializes schema or storage."""
    ok, checks, detail = core_readiness(session)
    response.status_code = 200 if ok else 503
    return {
        "status": "ready" if ok else "not_ready",
        "checks": checks,
        "detail": detail,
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
