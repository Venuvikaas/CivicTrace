"""Read-only prerequisites for the manual workbench, not full-system readiness."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from civictrace.infrastructure.models_disclosure import DISCLOSURE_TABLES
from civictrace.infrastructure.models_identity import Base
from civictrace.infrastructure.models_integrity import INTEGRITY_TABLES


def core_readiness(session: Session) -> tuple[bool, dict[str, str], str]:
    checks = {
        "database": "not_checked",
        "redis": "not_required_for_manual_workflow",
        "object_storage": "not_checked",
    }
    problems: list[str] = []
    try:
        bind = session.get_bind()
        database = bind.url.database if hasattr(bind, "url") else None
        if (
            bind.dialect.name == "sqlite"
            and database not in (None, "", ":memory:")
            and not Path(database).is_file()
        ):
            # Connecting to an absent SQLite file would silently create it.
            checks["database"] = "database_missing"
            problems.append(
                "Database is absent. Run scripts/local_dev.py init-db for a NEW local database."
            )
        else:
            session.execute(text("SELECT 1"))
            existing = set(inspect(session.connection()).get_table_names())
            if (set(Base.metadata.tables) - INTEGRITY_TABLES - DISCLOSURE_TABLES) - existing:
                checks["database"] = "schema_missing"
                problems.append(
                    "Database schema is incomplete. Use init-db only for a NEW local SQLite file; "
                    "existing databases require an explicitly authorized schema upgrade."
                )
            else:
                checks["database"] = "ok"
    except (SQLAlchemyError, OSError):
        checks["database"] = "database_unavailable"
        problems.append(
            "Database is unreachable. Check DATABASE_URL and start its service; "
            "run scripts/local_dev.py doctor."
        )
    if os.environ.get("CIVICTRACE_STORE", "filesystem") == "s3":
        checks["object_storage"] = "s3_not_checked"
    else:
        root = Path(os.environ.get("CIVICTRACE_STORE_PATH", "./var/store"))
        if not root.is_dir() or not os.access(root, os.W_OK | os.X_OK):
            checks["object_storage"] = "store_unavailable"
            problems.append(
                "Artifact directory is missing or not writable. Check CIVICTRACE_STORE_PATH; "
                "no directory was created by this probe."
            )
        else:
            checks["object_storage"] = "ok"
    detail = (
        " ".join(problems)
        if problems
        else (
            "Database/schema checked; artifact status is reported above. This does not verify "
            "workers, Redis, S3, OCR, AI, or end-to-end workflows."
        )
    )
    return not problems, checks, detail
