"""Restore a recognized synthetic PostgreSQL/object fixture into fresh owned targets.

No production URL, default store, overwrite, DROP DATABASE or recursive delete.
This is a logical restore drill, not PITR/object-versioning/KMS acceptance.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from civictrace.domain.audit import genesis_hash, verify_chain  # noqa: E402
from civictrace.domain.package_integrity import verify_package_bytes  # noqa: E402
from civictrace.infrastructure.db import session_factory  # noqa: E402
from civictrace.infrastructure.recovery_files import (  # noqa: E402
    RecoveryFileError,
    inventory,
)
from civictrace.infrastructure.recovery_files import (  # noqa: E402
    copy_objects as _copy_objects,
)
from civictrace.infrastructure.recovery_files import (  # noqa: E402
    file_hash as _hash,
)
from civictrace.infrastructure.recovery_files import (  # noqa: E402
    object_path as _object,
)
from scripts.disposable_postgres import guarded_admin, load_state, role_url  # noqa: E402
from scripts.migrate_postgres import migrate  # noqa: E402

SOURCE_MARKER = "civictrace-synthetic-recovery-store-v1"


class RestoreError(ValueError):
    """Static diagnostic codes; never embed connection strings or row contents."""


def create_source_store(state_path: Path) -> Path:
    state = load_state(state_path)
    with guarded_admin(state):
        pass
    parent = Path(tempfile.mkdtemp(prefix="recovery-source-", dir=state["root"]))
    (parent / "source.json").write_text(
        json.dumps({"schema": SOURCE_MARKER, "database": state["database"]}), encoding="utf8"
    )
    store = parent / "store"
    store.mkdir()
    return store


def _checked_store(state: dict[str, Any], store: Path) -> Path:
    resolved = store.resolve(strict=True)
    parent = resolved.parent
    cluster = Path(state["root"]).resolve(strict=True)
    if (
        store.is_symlink()
        or resolved.name != "store"
        or not parent.name.startswith("recovery-source-")
        or parent.parent != cluster
        or not resolved.is_dir()
    ):
        raise RestoreError("synthetic_store_required")
    marker = json.loads((parent / "source.json").read_text(encoding="utf8"))
    if marker != {"schema": SOURCE_MARKER, "database": state["database"]}:
        raise RestoreError("synthetic_store_required")
    return resolved


def _owner(state: dict[str, Any]) -> Engine:
    return create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )


def _rows(connection: Connection, table: str) -> list[dict[str, Any]]:
    # Identifiers are composed through psycopg, never interpolated as SQL values.
    statement = sql.SQL("SELECT to_jsonb(t) FROM public.{} t").format(sql.Identifier(table))
    return list(connection.exec_driver_sql(statement.as_string()).scalars())


def snapshot(engine: Engine) -> dict[str, Any]:
    with engine.connect() as connection, connection.begin():
        connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        names = (
            connection.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
            )
            .scalars()
            .all()
        )
        if "schema_migrations" not in names or "audit_events" not in names:
            raise RestoreError("migrated_fixture_required")
        rows = {name: _rows(connection, name) for name in names}
    return rows


def _fingerprint(rows: dict[str, Any]) -> str:
    canonical = {
        name: sorted(json.dumps(row, sort_keys=True) for row in value)
        for name, value in rows.items()
    }
    return hashlib.sha256(json.dumps(canonical, sort_keys=True).encode()).hexdigest()


def verify_objects(
    rows: dict[str, Any], store: Path, trust_policy: dict[str, Any] | None = None
) -> dict[str, int]:
    count, exports, trusted = 0, 0, 0
    specifications = (
        ("original_artifacts", "sha256", "size_bytes"),
        ("derived_representations", "object_hash", None),
        ("export_packages", "package_hash", None),
    )
    for table, field, size_field in specifications:
        for row in rows[table]:
            if table == "export_packages" and row["status"] != "ready":
                continue
            path = _object(store, row["object_key"])
            if _hash(path) != row[field] or (size_field and path.stat().st_size != row[size_field]):
                raise RestoreError("row_object_mismatch")
            count += 1
            if table == "export_packages":
                result = verify_package_bytes(path.read_bytes(), trust_policy=trust_policy)
                if not result["ok"]:
                    raise RestoreError("export_verification_failed")
                exports += 1
                trusted += int(bool(result["trusted"]))
    if count == 0 or exports == 0:
        raise RestoreError("nonempty_evidence_and_export_required")
    return {"row_objects": count, "exports_consistent": exports, "trusted_exports": trusted}


def verify_audits(rows: dict[str, Any]) -> int:
    by_workspace: dict[str, list[dict[str, Any]]] = {}
    for event in rows["audit_events"]:
        by_workspace.setdefault(event["workspace_id"], []).append(event)
    if not by_workspace:
        raise RestoreError("nonempty_audit_required")
    for workspace, events in by_workspace.items():
        # Follow the chain rather than assuming timestamp/UUID ordering for v1.
        by_previous = {event["prev_hash"]: event for event in events}
        ordered: list[dict[str, Any]] = []
        tip = genesis_hash(workspace)
        while tip in by_previous and len(ordered) <= len(events):
            event = by_previous.pop(tip)
            ordered.append(event)
            tip = event["hash"]
        if len(ordered) != len(events) or not verify_chain(ordered, workspace)[0]:
            raise RestoreError("audit_verification_failed")
    return len(by_workspace)


def _tool(state: dict[str, Any], name: str, database: str, extra: list[str]) -> None:
    executable = Path(state["bin"]) / (name + (".exe" if os.name == "nt" else ""))
    if not executable.is_file():
        raise RestoreError("restore_binaries_required")
    environment = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
    environment.update(
        PGHOST=state["host"],
        PGPORT=str(state["port"]),
        PGUSER="ct_migrator",
        PGPASSWORD=state["passwords"]["ct_migrator"],
        PGDATABASE=database,
        PGCONNECT_TIMEOUT="5",
        PGSSLMODE="disable",
    )
    result = subprocess.run(  # noqa: S603 -- recognized owned binaries, fixed argv, no shell/URI
        [str(executable), "--no-password", "--role=ct_owner", *extra],
        env=environment,
        capture_output=True,
        timeout=120,
        check=False,
    )
    if result.returncode:
        raise RestoreError(
            "database_backup_failed" if name == "pg_dump" else "database_restore_failed"
        )


def restore_disposable(
    state_path: Path, store: Path, *, trust_policy: dict[str, Any] | None = None
) -> dict[str, Any]:
    state = load_state(state_path)
    with guarded_admin(state):
        pass
    store = _checked_store(state, store)
    # Check migration history/ownership fingerprint without applying any migration.
    migration = migrate(state_path)
    if migration["before"]["pending"]:
        raise RestoreError("current_migrations_required")
    owner = _owner(state)
    evidence: Path | None = None
    try:
        before = snapshot(owner)
        source_hash = _fingerprint(before)
        objects = inventory(store)
        source_checks = verify_objects(before, store, trust_policy)
        audit_count = verify_audits(before)
        evidence = Path(tempfile.mkdtemp(prefix="recovery-restore-", dir=state["root"]))
        archive = evidence / "database.dump"
        _tool(
            state,
            "pg_dump",
            state["database"],
            ["--format=custom", "--enable-row-security", "--file", str(archive)],
        )
        archive_hash = _hash(archive)
        _copy_objects(store, evidence / "backup-store", objects)
        target = copy.deepcopy(state)
        target["database"] = "ct_test_" + secrets.token_hex(8)
        with guarded_admin(state) as admin:
            # psycopg composable SQL: Identifier/Literal quotes every substituted value.
            # nosemgrep: sqlalchemy-execute-raw-query
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(
                    sql.Identifier(target["database"])
                )
            )
        target_state = Path(state["root"]) / (target["database"] + "-restored.json")
        target_state.write_text(json.dumps(target), encoding="utf8")
        target_state.chmod(0o600)
        if _hash(archive) != archive_hash:
            raise RestoreError("backup_archive_changed")
        _tool(
            state,
            "pg_restore",
            target["database"],
            [
                "--dbname",
                target["database"],
                "--single-transaction",
                "--exit-on-error",
                str(archive),
            ],
        )
        restored_store = evidence / "restored-store"
        _copy_objects(evidence / "backup-store", restored_store, objects)
        restored_owner = _owner(target)
        try:
            restored = snapshot(restored_owner)
        finally:
            restored_owner.dispose()
        if _fingerprint(restored) != source_hash:
            raise RestoreError("restored_rows_differ")
        if verify_audits(restored) != audit_count:
            raise RestoreError("restored_audits_differ")
        if inventory(restored_store) != objects:
            raise RestoreError("restored_inventory_mismatch")
        if verify_objects(restored, restored_store, trust_policy) != source_checks:
            raise RestoreError("restored_objects_differ")
        if _fingerprint(snapshot(owner)) != source_hash or inventory(store) != objects:
            raise RestoreError("source_changed_during_drill")
        restored_migration = migrate(target_state)
        if restored_migration["before"]["pending"]:
            raise RestoreError("restored_migrations_differ")
        runtime = session_factory(
            role_url(target, "ct_runtime").render_as_string(hide_password=False)
        )
        try:
            with runtime() as session:
                # Connection policy actually validates owner/FORCE RLS/contract.
                if session.execute(text("SELECT count(*) FROM cases")).scalar_one() != 0:
                    raise RestoreError("restored_unscoped_rls_failed")
        finally:
            runtime.kw["bind"].dispose()
        result = {
            "schema": "civictrace-logical-restore-drill-v1",
            "pass": True,
            "public_tables": len(before),
            "rows": sum(len(value) for value in before.values()),
            "objects": len(objects),
            "audit_workspaces": audit_count,
            **source_checks,
            "database_sha256": archive_hash,
            "rows_sha256": source_hash,
            "source_unchanged": True,
            "restored_state": str(target_state),
            "runtime_unscoped_denied": True,
            "restored_store": str(restored_store),
            "evidence": str(evidence),
            "limitations": [
                "logical dump only; not PITR",
                "same cluster roles; not cluster-loss recovery",
                "filesystem fixture; not S3 versioning",
                "no signing private-key/KMS recovery",
                "positive and cross-tenant RLS probes require the restored-scope acceptance test",
            ],
        }
        (evidence / "report.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        return result
    except Exception as error:
        if evidence is not None:
            code = (
                str(error)
                if isinstance(error, (RestoreError, RecoveryFileError))
                else type(error).__name__
            )
            (evidence / "failure.json").write_text(
                json.dumps({"pass": False, "code": code}), encoding="utf8"
            )
        raise
    finally:
        owner.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--store", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(restore_disposable(args.state, args.store), indent=2))
        return 0
    except Exception:
        print(
            json.dumps({"pass": False, "detail": "Restore drill refused; inspect owned evidence."})
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
