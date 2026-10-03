"""Dramatiq actors for processing pipeline stages.

Each actor wraps a processing stage in the sandboxed execution environment.
Actors are registered with the Dramatiq broker and consume jobs from the
Redis-backed queue.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any, cast

import dramatiq

from civictrace.infrastructure.sandbox import execute_stage


def _stage(name: str) -> Callable[..., Any]:
    """Resolve a processing stage entry point by name.

    Stage functions live outside this module's static surface, so resolve
    them here to keep the dynamic boundary explicit for the type checker.
    Resolution still happens at call time, exactly like attribute access.
    """
    from civictrace.application import processing as proc_mod

    return cast("Callable[..., Any]", getattr(proc_mod, name))


@dramatiq.actor(max_retries=3, time_limit=300_000)
def process_ingest(job_id: str, content_b64: str, filename: str, mime: str) -> dict[str, Any]:
    """Ingest actor: store bytes and create source version."""
    import base64

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from civictrace.application.authz import ActorContext
    from civictrace.infrastructure.models_identity import Base

    db_url = os.environ.get("DATABASE_URL", "sqlite:///./civictrace.db")
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    content = base64.b64decode(content_b64)
    with factory() as session:
        from civictrace.infrastructure.models_identity import User

        user = session.query(User).first()
        if user is None:
            user = User(id="worker", subject="worker", display_name="Worker")
            session.add(user)
            session.commit()

        ctx = ActorContext(user_id=user.id, workspace_id="default", case_id="default")
        result, facts = execute_stage(
            "ingest",
            lambda: _stage("register_source")(
                session,
                ctx,
                filename=filename,
                declared_mime=mime,
                declared_size=len(content),
                source_type="uploaded",
                access_basis="public records",
                content=content,
            ),
        )
        session.commit()
        return {"source_id": result.id, "facts": facts.__dict__}


@dramatiq.actor(max_retries=2, time_limit=600_000)
def process_extract(source_id: str) -> dict[str, Any]:
    """Extract actor: run text/layout/table extraction on a source version."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from civictrace.application.authz import ActorContext
    from civictrace.infrastructure.models_identity import Base

    db_url = os.environ.get("DATABASE_URL", "sqlite:///./civictrace.db")
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    with factory() as session:
        from civictrace.infrastructure.models_identity import User

        user = session.query(User).first()
        if user is None:
            user = User(id="worker", subject="worker", display_name="Worker")
            session.add(user)
            session.commit()

        ctx = ActorContext(user_id=user.id, workspace_id="default", case_id="default")
        result, facts = execute_stage(
            "extract",
            lambda: _stage("run_extraction")(session, ctx, source_id),
        )
        session.commit()
        return {"source_id": source_id, "facts": facts.__dict__}


@dramatiq.actor(max_retries=2, time_limit=300_000)
def process_ocr(source_id: str) -> dict[str, Any]:
    """OCR actor: run OCR on scanned pages."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from civictrace.application.authz import ActorContext
    from civictrace.infrastructure.models_identity import Base

    db_url = os.environ.get("DATABASE_URL", "sqlite:///./civictrace.db")
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    with factory() as session:
        from civictrace.infrastructure.models_identity import User

        user = session.query(User).first()
        if user is None:
            user = User(id="worker", subject="worker", display_name="Worker")
            session.add(user)
            session.commit()

        ctx = ActorContext(user_id=user.id, workspace_id="default", case_id="default")
        result, facts = execute_stage(
            "ocr",
            lambda: _stage("run_ocr")(session, ctx, source_id),
        )
        session.commit()
        return {"source_id": source_id, "facts": facts.__dict__}


def register_actors(broker: Any) -> None:
    """Register all actors with the Dramatiq broker."""
    process_ingest.broker = broker
    process_extract.broker = broker
    process_ocr.broker = broker
