"""RFC 9457 Problem Details middleware + handlers (EXECUTION.md §3.3)."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from apps.api.logging import new_correlation_id
from apps.api.metrics import record_request
from civictrace.domain.integrity import IntegrityError

log = logging.getLogger("civictrace.api")


def problem(
    status: int,
    code: str,
    detail: str,
    correlation_id: str,
    errors: Sequence[dict[str, Any]] | Sequence[Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": f"https://civictrace.example/problems/{code}",
        "title": code.replace("_", " ").title(),
        "status": status,
        "code": code,
        "detail": detail,
        "correlationId": correlation_id,
    }
    if errors:
        body["errors"] = errors
    return JSONResponse(status_code=status, content=body)


def install_problem_handlers(app: FastAPI) -> None:
    @app.exception_handler(IntegrityError)
    async def integrity_handler(request: Request, exc: IntegrityError) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", new_correlation_id())
        return problem(exc.status, exc.code, str(exc), cid)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", new_correlation_id())
        return problem(exc.status_code, "http_error", str(exc.detail), cid)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", new_correlation_id())
        return problem(
            422, "validation_error", "Request validation failed.", cid, errors=exc.errors()
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        cid = getattr(request.state, "correlation_id", new_correlation_id())
        log.exception("unhandled error", extra={"correlation_id": cid})
        return problem(500, "internal_error", "Unexpected error.", cid)

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next: Any) -> Any:
        supplied = request.headers.get("x-correlation-id", "")
        cid = supplied if re.fullmatch(r"[A-Za-z0-9._:-]{1,64}", supplied) else new_correlation_id()
        request.state.correlation_id = cid
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["x-correlation-id"] = cid
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        # FastAPI 0.165 keeps include_router prefixes on the effective
        # route context. The scope's route can be the original APIRoute.
        effective_route = request.scope.get("fastapi", {}).get("effective_route_context")
        route = request.scope.get("route")
        # Unmatched (404) paths normalize to a constant label: recording the
        # raw URL path would let arbitrary attacker-controlled URLs create
        # unbounded metric keys. Method/status stay distinct per row.
        route_path = (
            getattr(effective_route, "path", None) or getattr(route, "path", None) or "unmatched"
        )
        record_request(request.method, route_path, response.status_code, elapsed_ms)
        log.info(
            "%s %s -> %s (%sms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            extra={"correlation_id": cid},
        )
        _ = uuid.uuid4  # keep import surface stable for future trace_id wiring
        return response
