"""Check (default), or explicitly apply ONLY additive P1 revision 0013.

Usage: python scripts/migrate_p1_integrity.py --database-url <existing-db-url>
Apply additionally requires --apply --backup <existing-backup-file>.
DATABASE_URL is an optional process-environment fallback; no env files are read.
This runner deliberately bypasses the unwired legacy Alembic environment/chain,
does not stamp migration history, and never offers automatic downgrade.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import sqlite3
from pathlib import Path
from types import ModuleType

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL, Engine, make_url


class SafetyError(ValueError):
    """An operator-safe message, never a raw driver/URL exception."""


def load_revision() -> ModuleType:
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/0013_evidence_review_integrity.py"
    )
    spec = importlib.util.spec_from_file_location("p1_integrity_revision", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("P1 revision could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_url(raw: str) -> tuple[URL, Path | None]:
    try:
        url = make_url(raw)
    except Exception:
        raise SafetyError("A valid explicit database URL is required") from None
    if url.get_backend_name() not in {"sqlite", "postgresql"}:
        raise SafetyError("Only SQLite/PostgreSQL database URLs are supported")
    if url.get_backend_name() != "sqlite":
        return url, None
    # Reject memory DBs and URI/query overrides that could select another file.
    if url.drivername not in {"sqlite", "sqlite+pysqlite"} or url.query:
        raise SafetyError("SQLite requires a plain existing file URL without query parameters")
    if not url.database or url.database == ":memory:":
        raise SafetyError("SQLite requires an existing database file")
    try:
        path = Path(url.database).resolve(strict=True)
        if not path.is_file():
            raise OSError
    except OSError:
        raise SafetyError("SQLite database file must already exist; no file was created") from None
    return url, path


def existing_sqlite_engine(path: Path, *, apply: bool) -> Engine:
    # mode=rw also closes the check/connect race: SQLite cannot create the file.
    uri = f"{path.as_uri()}?mode={'rw' if apply else 'ro'}"

    def connect() -> sqlite3.Connection:
        connection = sqlite3.connect(uri, uri=True)
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    return create_engine("sqlite+pysqlite://", creator=connect)


def verify_backup(argument: str, database: Path | None, required: frozenset[str]) -> str:
    try:
        backup = Path(argument).resolve(strict=True)
        if not backup.is_file() or backup.stat().st_size == 0:
            raise OSError
        if database is not None and backup.samefile(database):
            raise SafetyError("Backup must be a separate existing file, not the target database")
        with backup.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if database is not None:
            connection = sqlite3.connect(f"{backup.as_uri()}?mode=ro", uri=True)
            try:
                if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise SafetyError("SQLite backup integrity check failed")
                tables = {
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                if not required.issubset(tables):
                    raise SafetyError("SQLite backup lacks the required legacy baseline")
            finally:
                connection.close()
        return digest
    except (OSError, sqlite3.Error):
        raise SafetyError(
            "Backup must be an existing readable, nonempty valid backup file"
        ) from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", help="Existing database URL (or process DATABASE_URL)")
    parser.add_argument("--apply", action="store_true", help="Explicit consent to additive DDL")
    parser.add_argument(
        "--backup", help="Existing independently created backup file; never created here"
    )
    args = parser.parse_args(argv)
    engine = None
    try:
        if args.apply and not args.backup:
            raise SafetyError("--apply requires --backup with a verified existing backup file")
        if args.backup and not args.apply:
            raise SafetyError("--backup requires explicit --apply consent; no writes performed")
        raw = args.database_url or os.environ.get("DATABASE_URL")
        if not raw:
            raise SafetyError(
                "Supply --database-url or process DATABASE_URL; there is no default DB"
            )
        url, sqlite_path = validate_url(raw)
        revision = load_revision()
        backup_digest = None
        if args.apply:
            backup_digest = verify_backup(args.backup, sqlite_path, revision.REQUIRED_TABLES)
        engine = (
            existing_sqlite_engine(sqlite_path, apply=args.apply)
            if sqlite_path is not None
            else create_engine(url)
        )
        with engine.connect() as connection:
            if url.get_backend_name() == "postgresql":
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            existing = set(inspect(connection).get_table_names())
            present = sorted(existing.intersection(revision.TABLES))
            pending = sorted(set(revision.TABLES) - existing)
            print(
                f"Mode: {'APPLY' if args.apply else 'CHECK-ONLY'}; "
                f"dialect: {connection.dialect.name}"
            )
            print(
                f"Present sidecars (presence only, not certified): {', '.join(present) or 'none'}"
            )
            print(f"Pending tables: {', '.join(pending) or 'none'}")
            print(
                "Action: add only two sidecars, constraints, indexes "
                "and append-only/scope triggers."
            )
            print(
                "Legacy tables/data are not altered or backfilled; "
                "no verification records are invented."
            )
            if present:
                raise SafetyError(
                    "Existing/partial P1 sidecars conflict; inspect manually before any apply"
                )
            revision.preflight(connection)
            connection.rollback()
            if not args.apply:
                print("Check complete. No writes. Apply requires explicit --apply and --backup.")
                return 0
            print("WARNING: authorized apply creates ONLY the two new tables and their safeguards.")
            print(f"Backup file checked; SHA-256: {backup_digest}")
            if sqlite_path is None:
                print(
                    "PostgreSQL backup presence/readability/hash checked; "
                    "restore is not verified here."
                )
            with connection.begin():
                # SQLite's legacy DBAPI transaction mode does not BEGIN for DDL.
                if sqlite_path is not None:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                with Operations.context(MigrationContext.configure(connection)):
                    revision.upgrade()
            print(
                "Applied revision 0013 only; "
                "no legacy migration chain/history changes or downgrade."
            )
            return 0
    except SafetyError as error:
        print(f"Refused: {error}")
        return 2
    except Exception:
        # DBAPI/SQLAlchemy exceptions may contain passwords, URLs or SQL values.
        print("P1 check/apply failed; connection/schema error. No automatic downgrade attempted.")
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
