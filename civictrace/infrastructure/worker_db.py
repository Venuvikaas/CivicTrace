"""Worker connection policy: explicit existing database; never initialize a schema."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from civictrace.domain.identity import DomainError
from civictrace.infrastructure.db import session_factory


def worker_sessions() -> sessionmaker[Session]:
    try:
        raw = os.environ.get("DATABASE_URL", "")
        if not raw:
            raise ValueError
        url = make_url(raw)
        if url.get_backend_name() == "sqlite":
            if url.query or not url.database or url.database == ":memory:":
                raise ValueError
            path = Path(url.database).resolve(strict=True)
            if not path.is_file():
                raise ValueError
            url = url.set(database=path.as_uri(), query={"mode": "rw", "uri": "true"})
        elif url.get_backend_name() != "postgresql":
            raise ValueError
        return session_factory(url.render_as_string(hide_password=False))
    except (ValueError, OSError):
        raise DomainError("Worker requires an explicit existing supported database") from None
