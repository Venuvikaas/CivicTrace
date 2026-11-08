"""FastAPI composition root: /api/v1, OpenAPI contract, Problem Details, logging."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from apps.api.config import settings
from apps.api.errors import install_problem_handlers
from apps.api.logging import configure_logging
from apps.api.routers import router
from apps.api.routers_ai import router as ai_router
from apps.api.routers_cases import router as cases_router
from apps.api.routers_claims import router as claims_router
from apps.api.routers_control import router as control_router
from apps.api.routers_corpus import router as corpus_router
from apps.api.routers_export import router as export_router
from apps.api.routers_processing import router as processing_router
from apps.api.routers_reconcile import router as reconcile_router
from apps.api.routers_retrieval import router as retrieval_router
from apps.api.routers_review import router as review_router
from apps.api.routers_semantic import router as semantic_router
from apps.api.routers_verification import router as verification_router
from civictrace.infrastructure.auth_config import auth_settings

configure_logging(settings.log_level)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    identity = auth_settings()  # Fail startup, without opening the database or contacting an IdP.
    application.state.auth_profile = identity.profile
    if identity.mode == "fake":
        logging.getLogger("civictrace.api").warning(
            "NON-PRODUCTION development identity selection enabled"
        )
    yield


app = FastAPI(
    title="CivicTrace Cases API",
    version=settings.app_version,
    docs_url="/api/v1/docs",
    openapi_url="/api/v1/openapi.json",
    lifespan=lifespan,
)
install_problem_handlers(app)
app.include_router(router, prefix="/api/v1")
app.include_router(ai_router, prefix="/api/v1")
app.include_router(cases_router, prefix="/api/v1")
app.include_router(corpus_router, prefix="/api/v1")
app.include_router(export_router, prefix="/api/v1")
app.include_router(control_router, prefix="/api/v1")
app.include_router(reconcile_router, prefix="/api/v1")
app.include_router(review_router, prefix="/api/v1")
app.include_router(claims_router, prefix="/api/v1")
app.include_router(processing_router, prefix="/api/v1")
app.include_router(retrieval_router, prefix="/api/v1")
app.include_router(semantic_router, prefix="/api/v1")
app.include_router(verification_router, prefix="/api/v1")
