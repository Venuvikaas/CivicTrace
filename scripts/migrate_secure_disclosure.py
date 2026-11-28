"""Check (default), or explicitly apply ONLY additive disclosure revision 0014.

Usage: python scripts/migrate_secure_disclosure.py --database-url <existing-db-url>
Apply additionally requires --apply --backup <independently-created-backup-file>.
The one sidecar stores redaction proofs, package freezes and immutable retraction/
supersession dispositions; existing package statuses are not altered or backfilled.
Additive lifecycle triggers on existing export_keys freeze identity/material,
permit only no-op/true-to-false active updates and reject deletes/duplicate inserts
(plus PostgreSQL truncate). Legacy key columns/rows are not altered or backfilled.
No default database, process-environment fallback or environment files are used.
This frozen runner does not import application configuration/models, stamp/repair
migration history, follow the legacy migration chain or automatically downgrade.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import sqlite3
from pathlib import Path
from types import ModuleType

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL, Engine, make_url


class SafetyError(ValueError):
    """Operator-safe message without driver details, credentials or payloads."""


def load_revision() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "migrations/versions/0014_secure_disclosure.py"
    spec = importlib.util.spec_from_file_location("secure_disclosure_revision", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Disclosure revision could not be loaded")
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
    if (
        url.drivername not in {"sqlite", "sqlite+pysqlite"}
        or url.query
        or any(value is not None for value in (url.host, url.port, url.username, url.password))
    ):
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
    # mode=rw closes the validation/connect race without permitting file creation.
    uri = f"{path.as_uri()}?mode={'rw' if apply else 'ro'}"

    def connect() -> sqlite3.Connection:
        connection = sqlite3.connect(uri, uri=True)
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    return create_engine("sqlite+pysqlite://", creator=connect)


def verify_backup(argument: str, database: Path | None, required: frozenset[str]) -> str:
    """Read/hash a separate backup; additionally quick-check SQLite and its baseline.

    PostgreSQL dump restore/target identity must be verified independently by the
    operator. File readability and a hash are not a verified PostgreSQL restore.
    """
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
                    raise SafetyError("SQLite backup lacks the required legacy and P1 baseline")
            finally:
                connection.close()
        return digest
    except (OSError, sqlite3.Error):
        raise SafetyError(
            "Backup must be an existing readable, nonempty valid backup file"
        ) from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", help="Explicit existing SQLite/PostgreSQL database URL")
    parser.add_argument("--apply", action="store_true", help="Explicit consent to additive DDL")
    parser.add_argument(
        "--backup", help="Existing independently verified backup file; never created here"
    )
    args = parser.parse_args(argv)
    engine = None
    try:
        if args.apply and not args.backup:
            raise SafetyError("--apply requires --backup with a verified existing backup file")
        if args.backup and not args.apply:
            raise SafetyError("--backup requires explicit --apply consent; no writes performed")
        if not args.database_url:
            raise SafetyError("Supply --database-url; there is no default database")
        url, sqlite_path = validate_url(args.database_url)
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
            print(f"Present sidecars (presence only): {', '.join(present) or 'none'}")
            print(f"Pending tables: {', '.join(pending) or 'none'}")
            print(
                "Action: create only disclosure_bindings with its constraints/index/guards; "
                "install lifecycle guards on existing export_keys."
            )
            print("Binding kinds: redaction, package, retraction, supersession.")
            print(
                "Key lifecycle: immutable identity/material, permanent revocation, "
                "no delete/duplicate insert; PostgreSQL also blocks truncate."
            )
            if present:
                raise SafetyError("Existing/partial disclosure sidecar conflict; inspect manually")
            try:
                revision.preflight(connection)
            except revision.PreflightError as error:
                raise SafetyError(str(error)) from None
            connection.rollback()
            if not args.apply:
                print("Check complete. No writes. Apply requires explicit --apply and --backup.")
                return 0
            print(f"Backup file checked; SHA-256: {backup_digest}")
            if sqlite_path is None:
                print("PostgreSQL backup readability/hash checked; restore is not verified here.")
            with connection.begin():
                # SQLite's legacy DBAPI transaction mode does not BEGIN for DDL.
                if sqlite_path is not None:
                    connection.exec_driver_sql("BEGIN IMMEDIATE")
                with Operations.context(MigrationContext.configure(connection)):
                    revision.upgrade()
            print(
                "Applied revision 0014 only: disclosure_bindings and export_keys lifecycle guards; "
                "no legacy column/data backfill or migration history changes."
            )
            return 0
    except SafetyError as error:
        print(f"Refused: {error}")
        return 2
    except Exception:
        # Driver exceptions may contain URLs, credentials, SQL or sensitive values.
        print("Disclosure check/apply failed; connection/schema error. No automatic downgrade.")
        return 2
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
