"""ADR 024 persistence: every real database is disposable tmp_path SQLite.

PostgreSQL coverage is compilation/parity and mocked runner control flow only;
it is explicitly not PostgreSQL runtime, RLS or restore verification.
"""

from __future__ import annotations

import io
import json
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, call

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import String, create_engine, delete, event, inspect, select, text, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import URL, Engine, Row
from sqlalchemy.exc import IntegrityError, OperationalError, StatementError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlalchemy.sql import Executable

from civictrace.infrastructure.models_disclosure import (
    DISCLOSURE_TABLES,
    DisclosureBinding,
    disclosure_trigger_sql,
    export_key_guard_drop_sql,
    export_key_trigger_sql,
)
from civictrace.infrastructure.models_export import ExportKey
from civictrace.infrastructure.models_identity import Base
from civictrace.infrastructure.models_integrity import UTCDateTime
from scripts import migrate_secure_disclosure as runner

REVISION = runner.load_revision()
TABLE = Base.metadata.tables["disclosure_bindings"]
KEY_TABLE = Base.metadata.tables["export_keys"]
KEY_GUARD_NAMES = {"p1_export_keys_insert", "p1_export_keys_update", "p1_export_keys_delete"}
BINDING_KINDS = ("redaction", "package", "retraction", "supersession")


def sqlite_url(path: Path) -> str:
    return URL.create("sqlite+pysqlite", database=str(path)).render_as_string()


def disposable_engine(path: Path) -> Engine:
    engine = create_engine(sqlite_url(path))

    @event.listens_for(engine, "connect")
    def foreign_keys(connection: sqlite3.Connection, record: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def seed_baseline(engine: Engine) -> None:
    scope = {"workspace_id": "workspace", "case_id": "case"}
    rows: dict[str, dict[str, Any]] = {
        "workspaces": {"id": "workspace", "name": "unchanged sentinel workspace"},
        "users": {"id": "reviewer", "issuer": "fixture", "subject": "human"},
        "cases": {"id": "case", "workspace_id": "workspace", "title": "sentinel case"},
        "policy_packs": {
            "id": "pack",
            "workspace_id": "workspace",
            "pack_id": "fixture",
            "version": "1",
        },
        "claim_templates": {
            "id": "template",
            "workspace_id": "workspace",
            "pack_id": "pack",
            "template_key": "quantity",
            "version": "1",
            "claim_type": "quantity_variance",
        },
        "claims": {"id": "claim", **scope, "template_id": "template", "title": "sentinel claim"},
        "claim_versions": {"id": "version", **scope, "claim_id": "claim", "version_no": 1},
        "integrity_bindings": {
            "id": "p1-sentinel",
            **scope,
            "claim_id": "claim",
            "claim_version_id": "version",
            "kind": "snapshot",
            "target_id": "historical-snapshot",
            "material_digest": "a" * 64,
            "payload": {"historical": "do not backfill"},
            "created_by": "reviewer",
        },
    }
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            if table.name in rows:
                connection.execute(table.insert().values(**rows[table.name]))
        connection.execute(
            Base.metadata.tables["workspaces"].insert().values(id="foreign", name="foreign")
        )
        for case_id, workspace in (("other-case", "workspace"), ("foreign-case", "foreign")):
            connection.execute(
                Base.metadata.tables["cases"]
                .insert()
                .values(id=case_id, workspace_id=workspace, title=case_id)
            )
        for prefix, case_id, workspace in (
            ("", "case", "workspace"),
            ("second-", "case", "workspace"),
            ("other-", "other-case", "workspace"),
            ("foreign-", "foreign-case", "foreign"),
        ):
            connection.execute(
                Base.metadata.tables["redaction_proposals"]
                .insert()
                .values(
                    id=f"{prefix}redaction",
                    workspace_id=workspace,
                    case_id=case_id,
                    target_type="field",
                    target_id="case.purpose",
                    pattern="literal",
                    literal="internal protected sentinel",
                    status="approved",
                )
            )
            if not prefix or prefix == "second-":
                connection.execute(
                    Base.metadata.tables["export_packages"]
                    .insert()
                    .values(
                        id=f"{prefix}package",
                        workspace_id=workspace,
                        case_id=case_id,
                        claim_id="claim",
                        approval_freeze={"legacy": "unchanged"},
                    )
                )


@pytest.fixture
def baseline(tmp_path: Path) -> Iterator[tuple[Engine, Path]]:
    path = tmp_path / "baseline.sqlite"
    engine = disposable_engine(path)
    try:
        Base.metadata.create_all(
            engine,
            tables=[
                t
                for t in Base.metadata.sorted_tables
                if t.name not in DISCLOSURE_TABLES | {"export_keys"}
            ],
        )
        # A real pre-0014 baseline has no key guards. Direct frozen-shape DDL
        # deliberately bypasses the new ORM after_create hook in this fixture.
        with engine.begin() as connection:
            connection.execute(CreateTable(KEY_TABLE))
        seed_baseline(engine)
        yield engine, path
    finally:
        engine.dispose()


def baseline_snapshot(engine: Engine) -> tuple[object, object]:
    with engine.connect() as connection:
        schema = connection.exec_driver_sql(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE tbl_name != 'disclosure_bindings' AND name NOT IN "
            "('p1_export_keys_insert', 'p1_export_keys_update', 'p1_export_keys_delete') "
            "ORDER BY type, name"
        ).fetchall()
        contents = {
            table.name: connection.exec_driver_sql(
                f'SELECT * FROM "{table.name}" ORDER BY id'  # noqa: S608 - ORM metadata
            ).fetchall()
            for table in Base.metadata.sorted_tables
            if table.name not in DISCLOSURE_TABLES
        }
        return schema, contents


def migrate(engine: Engine, direction: str = "upgrade") -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        with Operations.context(MigrationContext.configure(connection)):
            getattr(REVISION, direction)()


def install(engine: Engine, method: str) -> None:
    if method == "revision":
        migrate(engine)
    else:
        # Disposable empty fixture only: fresh create_all hooks do not retrofit
        # guards onto existing tables. Recreate the empty key table for this path.
        assert key_rows(engine) == []
        KEY_TABLE.drop(engine)
        Base.metadata.create_all(engine)
        Base.metadata.create_all(engine)  # no duplicate guards on repeat create_all


def binding(kind: str = "redaction", **overrides: Any) -> dict[str, Any]:
    payload: dict[str, object]
    if kind == "redaction":
        payload = {
            "target": {"workspace_id": "workspace", "case_id": "case", "field": "case.purpose"},
            "provenance": {"fingerprint": "b" * 64},
            "protected_values": ["internal protected sentinel"],
            "reviewer_reason": "Internal reviewer reason",
        }
    elif kind == "package":
        payload = {
            "raw_snapshot": {"purpose": "internal protected sentinel"},
            "disclosed_snapshot": {"purpose": "[REDACTED]"},
            "redaction_ids": ["redaction"],
            "review_freeze": {"snapshot_id": "approved-review"},
        }
    else:
        payload = {"package_id": "package", "reason": "Authenticated terminal disposition"}
        if kind == "supersession":
            payload["replacement_package_id"] = "second-package"
    return {
        "id": f"{kind}-binding",
        "workspace_id": "workspace",
        "case_id": "case",
        "kind": kind,
        "target_id": "redaction" if kind == "redaction" else "package",
        "content_digest": "c" * 64,
        "payload": payload,
        "created_by": "reviewer",
        **overrides,
    }


def sidecar_rows(engine: Engine) -> list[Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(select(TABLE).order_by(TABLE.c.id)))


def key_values(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "key",
        "workspace_id": "workspace",
        "key_id": "key-identifier",
        "public_key_hex": "a" * 64,
        "algorithm": "Ed25519",
        "active": True,
        "created_by": "reviewer",
        "created_at": datetime(2026, 1, 2, tzinfo=UTC),
        **overrides,
    }


def key_rows(engine: Engine) -> list[Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(select(KEY_TABLE).order_by(KEY_TABLE.c.id)))


def key_guard_names(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        names = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'export_keys'"
        ).scalars()
        return set(names).intersection(KEY_GUARD_NAMES)


def complete_schema(engine: Engine) -> list[Row[Any]]:
    with engine.connect() as connection:
        return list(
            connection.exec_driver_sql(
                "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
            )
        )


def update_key(engine: Engine, access: str, changes: dict[str, Any]) -> None:
    if access == "orm":
        with Session(engine) as session:
            row = session.get(ExportKey, "key")
            assert row is not None
            for column, value in changes.items():
                setattr(row, column, value)
            session.commit()
    else:
        with engine.begin() as connection:
            if access == "core":
                connection.execute(
                    update(KEY_TABLE).where(KEY_TABLE.c.id == "key").values(**changes)
                )
            else:
                assert set(changes).issubset(KEY_TABLE.columns.keys())
                assignments = ", ".join(f"{column} = :{column}" for column in changes)
                connection.execute(
                    text(f"UPDATE export_keys SET {assignments} WHERE id = :lookup"),  # noqa: S608 - fixed metadata columns
                    {
                        **{
                            column: value.isoformat() if isinstance(value, datetime) else value
                            for column, value in changes.items()
                        },
                        "lookup": "key",
                    },
                )


def backup_database(path: Path, backup: Path) -> None:
    source = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    target = sqlite3.connect(backup)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()


def test_revision_adds_only_one_empty_table_and_no_backfill(
    baseline: tuple[Engine, Path],
) -> None:
    engine, _ = baseline
    before = baseline_snapshot(engine)
    tables = set(inspect(engine).get_table_names())
    assert REVISION.down_revision == "0013_evidence_review_integrity"
    assert frozenset(REVISION.TABLES) == DISCLOSURE_TABLES == {"disclosure_bindings"}
    migrate(engine)
    assert set(inspect(engine).get_table_names()) - tables == DISCLOSURE_TABLES
    assert sidecar_rows(engine) == []
    assert key_guard_names(engine) == KEY_GUARD_NAMES
    assert key_rows(engine) == []
    assert baseline_snapshot(engine) == before
    with engine.begin() as connection:
        connection.execute(TABLE.insert().values(**binding()))
    migrate(engine, "downgrade")  # explicit disposable-only exercise, never runner behavior
    assert set(inspect(engine).get_table_names()) == tables
    assert key_guard_names(engine) == set()
    assert baseline_snapshot(engine) == before
    migrate(engine)
    assert sidecar_rows(engine) == []


@pytest.mark.parametrize("kind", BINDING_KINDS)
def test_fresh_create_all_installs_guards_and_recreates_sidecar(tmp_path: Path, kind: str) -> None:
    engine = disposable_engine(tmp_path / "fresh.sqlite")
    try:
        Base.metadata.create_all(engine)
        seed_baseline(engine)
        before = baseline_snapshot(engine)
        with engine.begin() as connection:
            connection.execute(TABLE.insert().values(**binding(kind)))
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(delete(TABLE))
        Base.metadata.drop_all(engine, tables=[TABLE])
        assert baseline_snapshot(engine) == before
        Base.metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(TABLE.insert().values(**binding(kind)))
    finally:
        engine.dispose()


@pytest.mark.parametrize("missing", [None, *sorted(REVISION.REQUIRED_TABLES)])
def test_preflight_requires_every_legacy_and_p1_baseline_table(
    tmp_path: Path,
    missing: str | None,
) -> None:
    engine = disposable_engine(tmp_path / "incomplete.sqlite")
    try:
        if missing is not None:
            Base.metadata.create_all(
                engine,
                tables=[Base.metadata.tables[t] for t in REVISION.REQUIRED_TABLES if t != missing],
            )
        tables = inspect(engine).get_table_names()
        with pytest.raises(RuntimeError, match="legacy and P1 baseline"):
            migrate(engine)
        assert inspect(engine).get_table_names() == tables
    finally:
        engine.dispose()


@pytest.mark.parametrize("partial", ["complete", "table", "view"])
def test_existing_or_partial_sidecar_is_never_adopted(
    baseline: tuple[Engine, Path],
    partial: str,
) -> None:
    engine, path = baseline
    if partial == "complete":
        migrate(engine)
        with engine.begin() as connection:
            connection.execute(TABLE.insert().values(**binding()))
    else:
        with engine.begin() as connection:
            if partial == "table":
                connection.exec_driver_sql("CREATE TABLE disclosure_bindings (id TEXT)")
            else:
                connection.exec_driver_sql("CREATE VIEW disclosure_bindings AS SELECT 'partial' id")
    before = baseline_snapshot(engine), path.read_bytes()
    with pytest.raises(RuntimeError, match="sidecar conflict"):
        migrate(engine)
    assert (baseline_snapshot(engine), path.read_bytes()) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
@pytest.mark.parametrize("kind", BINDING_KINDS)
def test_orm_core_raw_sql_and_replace_cannot_mutate_bindings(
    baseline: tuple[Engine, Path],
    method: str,
    kind: str,
) -> None:
    engine, _ = baseline
    before = baseline_snapshot(engine)
    install(engine, method)
    values = binding(kind)
    with engine.begin() as connection:
        connection.execute(TABLE.insert().values(**values))
    rows = sidecar_rows(engine)
    statements: list[Executable] = [
        update(TABLE).values(content_digest="d" * 64),
        delete(TABLE),
        text("UPDATE disclosure_bindings SET content_digest = :digest"),
        text("DELETE FROM disclosure_bindings"),
        # Collide on both constraints, PK only, or unique target only. Even with
        # SQLite recursive_triggers OFF none may implicitly delete the old row.
        TABLE.insert().prefix_with("OR REPLACE").values(**binding(kind)),
        TABLE.insert()
        .prefix_with("OR REPLACE")
        .values(**binding(kind, target_id=f"second-{values['target_id']}")),
        TABLE.insert().prefix_with("OR REPLACE").values(**binding(kind, id="different-id")),
        sqlite_insert(TABLE)
        .values(**binding(kind))
        .on_conflict_do_update(
            index_elements=["kind", "target_id"], set_={"content_digest": "d" * 64}
        ),
    ]
    for statement in statements:
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA recursive_triggers=OFF")
            connection.execute(statement, {"digest": "d" * 64})
        assert sidecar_rows(engine) == rows
    raw_values = {**values, "id": "raw-replacement", "payload": json.dumps(values["payload"])}
    for verb in ("REPLACE", "INSERT OR REPLACE"):
        statement = text(
            f"{verb} INTO disclosure_bindings "  # noqa: S608 - two fixed SQL verbs
            "(id, workspace_id, case_id, kind, target_id, content_digest, payload, created_by) "
            "VALUES (:id, :workspace_id, :case_id, :kind, :target_id, :content_digest, "
            ":payload, :created_by)"
        )
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(statement, raw_values)
        assert sidecar_rows(engine) == rows
    for action in ("update", "delete"):
        with Session(engine) as session:
            row = session.get(DisclosureBinding, values["id"])
            assert row is not None
            if action == "update":
                row.payload = {"tampered": True}
            else:
                session.delete(row)
            with pytest.raises(ValueError, match="append-only"):
                session.flush()
            session.rollback()
        with Session(engine) as session:
            statement = (
                update(DisclosureBinding).values(content_digest="d" * 64)
                if action == "update"
                else delete(DisclosureBinding)
            )
            with pytest.raises(IntegrityError, match="append-only"):
                session.execute(statement)
            session.rollback()
        assert sidecar_rows(engine) == rows
    assert baseline_snapshot(engine) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
@pytest.mark.parametrize("access", ["orm", "core", "raw"])
def test_key_identity_is_immutable_and_revocation_is_one_way(
    baseline: tuple[Engine, Path], method: str, access: str
) -> None:
    engine, _ = baseline
    install(engine, method)
    assert key_guard_names(engine) == KEY_GUARD_NAMES
    with Session(engine) as session:
        session.add(ExportKey(**key_values()))
        session.commit()
    original = key_rows(engine)
    for changes in ({"active": True}, {"public_key_hex": "a" * 64}, {"created_by": "reviewer"}):
        update_key(engine, access, changes)
        assert key_rows(engine) == original
    for column, value in {
        "id": "replacement-id",
        "workspace_id": "foreign",
        "key_id": "replacement-identifier",
        "public_key_hex": "b" * 64,
        "algorithm": "different",
        "created_by": "different-reviewer",
        "created_at": datetime(2026, 1, 3, tzinfo=UTC),
    }.items():
        with pytest.raises(IntegrityError, match="identity is immutable"):
            update_key(engine, access, {column: value})
        assert key_rows(engine) == original
    update_key(engine, access, {"active": False})
    revoked = key_rows(engine)
    assert revoked[0]._mapping["active"] is False
    update_key(engine, access, {"active": False})
    for value in (True, None):
        with pytest.raises(IntegrityError, match="revocation is permanent"):
            update_key(engine, access, {"active": value})
        assert key_rows(engine) == revoked
    if access == "orm":
        with Session(engine) as session:
            row = session.get(ExportKey, "key")
            assert row is not None
            session.delete(row)
            with pytest.raises(IntegrityError, match="history cannot be deleted"):
                session.flush()
            session.rollback()
    else:
        with (
            pytest.raises(IntegrityError, match="history cannot be deleted"),
            engine.begin() as conn,
        ):
            conn.execute(delete(KEY_TABLE) if access == "core" else text("DELETE FROM export_keys"))
    assert key_rows(engine) == revoked


@pytest.mark.parametrize("method", ["revision", "orm"])
@pytest.mark.parametrize("active", [False, True])
def test_key_duplicate_insert_and_sqlite_replace_cannot_erase_history(
    baseline: tuple[Engine, Path], method: str, active: bool
) -> None:
    engine, _ = baseline
    install(engine, method)
    with engine.begin() as connection:
        connection.execute(KEY_TABLE.insert().values(**key_values(active=active)))
    original = key_rows(engine)
    replacements = (
        key_values(public_key_hex="b" * 64),  # PK only
        key_values(id="new-id", key_id="new-identifier"),  # workspace/public material only
        key_values(id="case-variant", public_key_hex="A" * 64),
    )
    for values in replacements:
        for prefix in (None, "OR REPLACE", "OR IGNORE"):
            statement = KEY_TABLE.insert()
            if prefix is not None:
                statement = statement.prefix_with(prefix)
            with pytest.raises(IntegrityError, match="immutable history"), engine.begin() as conn:
                conn.exec_driver_sql("PRAGMA recursive_triggers=OFF")
                conn.execute(statement.values(**values))
            assert key_rows(engine) == original
        for verb in ("REPLACE", "INSERT OR REPLACE"):
            with pytest.raises(IntegrityError, match="immutable history"), engine.begin() as conn:
                conn.execute(
                    text(
                        f"{verb} INTO export_keys "  # noqa: S608 - two fixed SQL verbs
                        "(id, workspace_id, key_id, public_key_hex, algorithm, active, created_by, "
                        "created_at) VALUES (:id, :workspace_id, :key_id, :public_key_hex, "
                        ":algorithm, :active, :created_by, :created_at)"
                    ),
                    {**values, "created_at": values["created_at"].isoformat()},
                )
            assert key_rows(engine) == original
    with pytest.raises(IntegrityError, match="immutable history"), engine.begin() as connection:
        connection.execute(
            sqlite_insert(KEY_TABLE)
            .values(**key_values())
            .on_conflict_do_update(index_elements=["id"], set_={"active": True})
        )
    assert key_rows(engine) == original
    with engine.begin() as connection:
        connection.execute(
            KEY_TABLE.insert().values(**key_values(id="other-workspace", workspace_id="foreign"))
        )
        connection.execute(
            KEY_TABLE.insert().values(**key_values(id="fresh-material", public_key_hex="b" * 64))
        )
    assert len(key_rows(engine)) == 3


def test_migration_preserves_empty_and_duplicate_legacy_keys_and_downgrade_preserves_history(
    baseline: tuple[Engine, Path],
) -> None:
    engine, _ = baseline
    with engine.begin() as connection:
        for values in (
            key_values(id="empty-one", public_key_hex="", active=False, created_by=""),
            key_values(id="empty-two", public_key_hex="", created_by=""),
            key_values(id="legacy-revoked", active=False),
            key_values(id="legacy-active"),
            key_values(id="legacy-uppercase", public_key_hex="A" * 64),
        ):
            connection.execute(KEY_TABLE.insert().values(**values))
        connection.exec_driver_sql(
            "CREATE TRIGGER legacy_key_observer AFTER UPDATE ON export_keys BEGIN SELECT 1; END"
        )
    original = key_rows(engine)
    schema_before = complete_schema(engine)
    baseline_before = baseline_snapshot(engine)
    migrate(engine)
    assert key_rows(engine) == original
    assert baseline_snapshot(engine) == baseline_before
    assert key_guard_names(engine) == KEY_GUARD_NAMES
    assert sidecar_rows(engine) == []
    with engine.begin() as connection:
        connection.execute(
            update(KEY_TABLE).where(KEY_TABLE.c.id == "legacy-active").values(active=False)
        )
        connection.execute(TABLE.insert().values(**binding()))
    revoked = key_rows(engine)
    migrate(engine, "downgrade")
    assert "export_keys" in inspect(engine).get_table_names()
    assert key_rows(engine) == revoked
    assert complete_schema(engine) == schema_before
    assert key_guard_names(engine) == set()
    migrate(engine)
    assert key_rows(engine) == revoked
    assert key_guard_names(engine) == KEY_GUARD_NAMES


def test_fresh_key_table_disposable_drop_cleans_and_reinstalls_own_guards(tmp_path: Path) -> None:
    engine = disposable_engine(tmp_path / "fresh-keys.sqlite")
    try:
        Base.metadata.create_all(engine)
        seed_baseline(engine)
        with engine.begin() as connection:
            connection.execute(KEY_TABLE.insert().values(**key_values(active=False)))
        Base.metadata.drop_all(engine, tables=[KEY_TABLE])
        assert "export_keys" not in inspect(engine).get_table_names()
        Base.metadata.create_all(engine)
        Base.metadata.create_all(engine)
        assert key_guard_names(engine) == KEY_GUARD_NAMES
        with engine.begin() as connection:
            connection.execute(KEY_TABLE.insert().values(**key_values(active=False)))
        with pytest.raises(IntegrityError, match="permanent"), engine.begin() as connection:
            connection.execute(update(KEY_TABLE).values(active=True))
    finally:
        engine.dispose()


def test_partial_key_guard_installation_is_refused_before_ddl(
    baseline: tuple[Engine, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    engine, path = baseline
    with engine.begin() as connection:
        connection.exec_driver_sql(export_key_trigger_sql("sqlite")[0])
    before = complete_schema(engine), path.read_bytes()
    with pytest.raises(RuntimeError, match="key guard conflict"):
        migrate(engine)
    assert runner.main(["--database-url", sqlite_url(path)]) == 2
    assert "key guard conflict" in capsys.readouterr().out
    assert (complete_schema(engine), path.read_bytes()) == before
    assert "disclosure_bindings" not in inspect(engine).get_table_names()


@pytest.mark.parametrize("method", ["revision", "orm"])
@pytest.mark.parametrize("foreign_keys", [False, True])
@pytest.mark.parametrize("kind", BINDING_KINDS)
def test_constraints_exact_scope_actor_and_target_existence(
    baseline: tuple[Engine, Path],
    method: str,
    foreign_keys: bool,
    kind: str,
) -> None:
    engine, _ = baseline
    install(engine, method)
    before = baseline_snapshot(engine)
    invalid: list[dict[str, Any]] = [
        {"kind": "unsupported"},
        {"target_id": " "},
        {"target_id": "absent"},
        {"target_id": "package" if kind == "redaction" else "redaction"},
        {"target_id": "other-redaction"},
        {"target_id": "foreign-redaction"},
        {"workspace_id": "foreign"},
        {"workspace_id": "foreign", "case_id": "foreign-case"},
        {"workspace_id": "absent"},
        {"case_id": "other-case"},
        {"case_id": "foreign-case"},
        {"case_id": "absent"},
        {"created_by": "absent"},
        {"created_by": " "},
        {"content_digest": "short"},
        {"content_digest": "d" * 65},
        {"payload": None},
        *[{column.name: None} for column in TABLE.columns],
    ]
    for override in invalid:
        with engine.connect() as connection:
            connection.exec_driver_sql(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
            connection.commit()
            with pytest.raises(IntegrityError):
                connection.execute(TABLE.insert().values(**{**binding(kind), **override}))
            connection.rollback()
        assert sidecar_rows(engine) == []
    with engine.begin() as connection:
        connection.execute(TABLE.insert().values(**binding(kind)))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(TABLE.insert().values(**binding(kind, id=f"duplicate-{kind}")))
    with Session(engine) as session:
        record = session.get(DisclosureBinding, f"{kind}-binding")
        assert record is not None and record.payload == binding(kind)["payload"]
        assert record.created_at.tzinfo is UTC
    inspector = inspect(engine)
    assert len(inspector.get_check_constraints(TABLE.name)) == 4
    assert {tuple(fk["constrained_columns"]) for fk in inspector.get_foreign_keys(TABLE.name)} == {
        ("workspace_id",),
        ("case_id",),
        ("created_by",),
    }
    columns = inspector.get_columns(TABLE.name)
    assert all(not column["nullable"] for column in columns)
    target_type = next(column["type"] for column in columns if column["name"] == "target_id")
    assert isinstance(target_type, String) and target_type.length == 36
    assert "claim_id" not in {column["name"] for column in columns}
    assert inspector.get_unique_constraints(TABLE.name)[0]["column_names"] == ["kind", "target_id"]
    assert inspector.get_indexes(TABLE.name)[0]["column_names"] == [
        "workspace_id",
        "case_id",
        "kind",
        "target_id",
    ]
    assert baseline_snapshot(engine) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
def test_case_level_redaction_and_unique_kind_target_contract(
    baseline: tuple[Engine, Path], method: str
) -> None:
    engine, _ = baseline
    install(engine, method)
    with engine.begin() as connection:
        # IDs are unique per legacy table, not across the two target kinds.
        connection.execute(
            Base.metadata.tables["redaction_proposals"]
            .insert()
            .values(
                id="package",
                workspace_id="workspace",
                case_id="case",
                target_type="field",
                target_id="case.purpose",
                pattern="literal",
            )
        )
        claims = Base.metadata.tables["claims"]
        assert (
            connection.execute(select(claims).where(claims.c.case_id == "other-case")).first()
            is None
        )
    before = baseline_snapshot(engine)
    values = binding(id="case-level", case_id="other-case", target_id="other-redaction")
    values["payload"]["target"]["case_id"] = "other-case"
    with engine.begin() as connection:
        connection.execute(TABLE.insert().values(**values))
        connection.execute(TABLE.insert().values(**binding(target_id="package")))
        for kind in ("package", "retraction", "supersession"):
            connection.execute(TABLE.insert().values(**binding(kind)))
    assert len(sidecar_rows(engine)) == 5
    assert baseline_snapshot(engine) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
@pytest.mark.parametrize("kind", ["retraction", "supersession"])
def test_terminal_disposition_survives_mutable_legacy_status_resets(
    baseline: tuple[Engine, Path], method: str, kind: str
) -> None:
    engine, _ = baseline
    install(engine, method)
    with engine.begin() as connection:
        connection.execute(TABLE.insert().values(**binding("package")))
        connection.execute(TABLE.insert().values(**binding(kind)))
    rows = sidecar_rows(engine)
    packages = Base.metadata.tables["export_packages"]
    for status in ("requested", "approved", "ready"):
        # Disposable legacy data only: simulate the status-resurrection defect.
        with engine.begin() as connection:
            connection.execute(
                update(packages).where(packages.c.id == "package").values(status=status)
            )
        with Session(engine) as session:
            dispositions = session.scalars(
                select(DisclosureBinding).where(
                    DisclosureBinding.workspace_id == "workspace",
                    DisclosureBinding.case_id == "case",
                    DisclosureBinding.target_id == "package",
                    DisclosureBinding.kind.in_(("retraction", "supersession")),
                )
            ).all()
            assert len(dispositions) == 1 and dispositions[0].kind == kind
            assert dispositions[0].payload == binding(kind)["payload"]
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(TABLE.insert().values(**binding(kind, id="repeated-disposition")))
        assert sidecar_rows(engine) == rows


@pytest.mark.parametrize("method", ["revision", "orm"])
def test_utc_defaults_offset_roundtrip_and_reject_naive_timestamps(
    baseline: tuple[Engine, Path],
    method: str,
) -> None:
    engine, _ = baseline
    install(engine, method)
    assert isinstance(TABLE.c.created_at.type, UTCDateTime)
    local = datetime(2026, 1, 2, 12, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    with Session(engine) as session:
        session.add(DisclosureBinding(**binding(created_at=local)))
        session.commit()
    # Omit both timestamp and payload to exercise DB server defaults, not Python.
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO disclosure_bindings "
                "(id, workspace_id, case_id, kind, target_id, content_digest, created_by) "
                "VALUES ('raw-binding', 'workspace', 'case', 'package', 'package', "
                ":digest, 'reviewer')"
            ),
            {"digest": "c" * 64},
        )
    with Session(engine) as session:
        offset = session.get(DisclosureBinding, "redaction-binding")
        raw = session.get(DisclosureBinding, "raw-binding")
        assert offset is not None and offset.created_at == local.astimezone(UTC)
        assert raw is not None and raw.payload == {} and raw.created_at.tzinfo is UTC
        assert abs((datetime.now(UTC) - raw.created_at).total_seconds()) < 60
    with pytest.raises(StatementError, match="timezone-aware"), engine.begin() as connection:
        connection.execute(
            TABLE.insert().values(
                **binding(
                    id="naive", target_id="second-redaction", created_at=local.replace(tzinfo=None)
                )
            )
        )


def test_runner_default_check_only_and_explicit_apply(
    baseline: tuple[Engine, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    engine, path = baseline
    before = baseline_snapshot(engine)
    file_before = path.read_bytes()
    args = ["--database-url", sqlite_url(path)]
    assert runner.main(args) == 0
    output = capsys.readouterr().out
    assert "CHECK-ONLY" in output and "disclosure_bindings" in output
    assert "Binding kinds: redaction, package, retraction, supersession." in output
    assert "install lifecycle guards on existing export_keys" in output
    assert path.read_bytes() == file_before
    backup = tmp_path / "backup.sqlite"
    backup_database(path, backup)
    backup_before = backup.read_bytes()
    assert runner.main([*args, "--apply", "--backup", str(backup)]) == 0
    output = capsys.readouterr().out
    assert "SHA-256" in output and "Applied revision 0014 only" in output
    assert backup.read_bytes() == backup_before
    assert sidecar_rows(engine) == [] and baseline_snapshot(engine) == before
    assert runner.main(args) == 2
    assert "conflict" in capsys.readouterr().out
    assert runner.main([*args, "--apply", "--backup", str(backup)]) == 2
    assert "conflict" in capsys.readouterr().out


def test_sqlite_connection_modes_prevent_writes_or_new_files(
    baseline: tuple[Engine, Path],
    tmp_path: Path,
) -> None:
    _, path = baseline
    engine = runner.existing_sqlite_engine(path, apply=False)
    try:
        with pytest.raises(OperationalError, match="readonly"), engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE forbidden_write (id TEXT)")
    finally:
        engine.dispose()
    missing = tmp_path / "missing.sqlite"
    for apply in (False, True):
        engine = runner.existing_sqlite_engine(missing, apply=apply)
        try:
            with pytest.raises(OperationalError), engine.connect():
                pytest.fail("Neither connection mode may create a missing file")
        finally:
            engine.dispose()
        assert not missing.exists()


@pytest.mark.parametrize("failure", ["index", "trigger", "key-guard", "after-upgrade"])
def test_runner_rolls_back_all_new_ddl_on_failure(
    baseline: tuple[Engine, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    engine, path = baseline
    with engine.begin() as connection:
        connection.execute(KEY_TABLE.insert().values(**key_values(active=False)))
    before = baseline_snapshot(engine)
    schema_before = complete_schema(engine)
    tables = inspect(engine).get_table_names()
    backup = tmp_path / "backup.sqlite"
    backup_database(path, backup)
    revision = runner.load_revision()
    if failure == "after-upgrade":
        upgrade = revision.upgrade

        def fail_after_ddl() -> None:
            upgrade()
            raise RuntimeError("simulated failure before commit")

        monkeypatch.setattr(revision, "upgrade", fail_after_ddl)
    elif failure == "key-guard":
        statements = revision.export_key_trigger_sql("sqlite")
        monkeypatch.setattr(
            revision,
            "export_key_trigger_sql",
            lambda dialect: (
                statements[0],
                "CREATE TRIGGER deliberately invalid DDL",
            ),
        )
    else:

        def fail_during_ddl(*args: Any, **kwargs: Any) -> None:
            raise RuntimeError("simulated DDL failure")

        monkeypatch.setattr(
            revision.op, "create_index" if failure == "index" else "execute", fail_during_ddl
        )
    monkeypatch.setattr(runner, "load_revision", lambda: revision)
    assert (
        runner.main(
            [
                "--database-url",
                sqlite_url(path),
                "--apply",
                "--backup",
                str(backup),
            ]
        )
        == 2
    )
    assert inspect(engine).get_table_names() == tables
    assert baseline_snapshot(engine) == before
    assert complete_schema(engine) == schema_before


@pytest.mark.parametrize(
    "mode",
    [
        "no-backup",
        "no-consent",
        "missing",
        "empty",
        "same",
        "hardlink",
        "invalid",
        "baseline-missing",
    ],
)
def test_apply_and_backup_guards_refuse_before_target_connection(
    baseline: tuple[Engine, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
) -> None:
    _, path = baseline
    backup = tmp_path / "backup.sqlite"
    if mode == "same":
        backup = path
    elif mode == "hardlink":
        backup.hardlink_to(path)
    elif mode in {"empty", "no-consent"}:
        backup.touch()
    elif mode == "invalid":
        backup.write_bytes(b"not a SQLite backup")
    elif mode == "baseline-missing":
        connection = sqlite3.connect(backup)
        connection.execute("CREATE TABLE unrelated (id TEXT)")
        connection.close()
    args = ["--database-url", sqlite_url(path)]
    if mode != "no-consent":
        args += ["--apply"]
    if mode != "no-backup":
        args += ["--backup", str(backup)]

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Backup and intent checks must precede target connection")

    monkeypatch.setattr(runner, "existing_sqlite_engine", forbidden)
    before = path.read_bytes()
    assert runner.main(args) == 2
    assert path.read_bytes() == before


@pytest.mark.parametrize("suffix", ["", "?mode=rwc&uri=true"])
def test_runner_cannot_create_a_missing_sqlite_file(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / "must-not-exist.sqlite"
    assert runner.main(["--database-url", sqlite_url(path) + suffix]) == 2
    assert not path.exists()


@pytest.mark.parametrize(
    "url",
    [
        "not-a-url",
        "sqlite://",
        "sqlite:///:memory:",
        "sqlite+aiosqlite:///absent.sqlite",
        "sqlite://host/existing.sqlite",
        "sqlite://user:secret@/existing.sqlite",
        "mysql://localhost/database",
    ],
)
def test_invalid_or_nonfile_urls_are_refused(url: str) -> None:
    with pytest.raises(runner.SafetyError):
        runner.validate_url(url)


def test_runner_ignores_environment_and_does_not_leak_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    secret = "must-not-appear"  # noqa: S105 - deliberate sanitization fixture
    url = f"postgresql+psycopg://operator:{secret}@invalid.example/database"
    monkeypatch.setenv("DATABASE_URL", url)
    (tmp_path / ".env").write_text(f"DATABASE_URL={url}\n", encoding="utf-8")
    connect = MagicMock(side_effect=ValueError(url))
    monkeypatch.setattr(runner, "create_engine", connect)
    assert runner.main([]) == 2
    connect.assert_not_called()
    assert runner.main(["--database-url", url]) == 2
    connect.assert_called_once()
    output = capsys.readouterr().out
    assert secret not in output and "invalid.example" not in output


def test_postgresql_check_requests_readonly_transaction_mocked_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.dialect.name = "postgresql"
    inspector = MagicMock()
    inspector.get_table_names.return_value = sorted(REVISION.REQUIRED_TABLES)
    revision = runner.load_revision()
    preflight = MagicMock()
    monkeypatch.setattr(revision, "preflight", preflight)
    monkeypatch.setattr(runner, "load_revision", lambda: revision)
    monkeypatch.setattr(runner, "create_engine", lambda *args, **kwargs: engine)
    monkeypatch.setattr(runner, "inspect", lambda c: inspector)
    assert runner.main(["--database-url", "postgresql://unused.example/fixture"]) == 0
    assert connection.exec_driver_sql.call_args_list == [call("SET TRANSACTION READ ONLY")]
    preflight.assert_called_once_with(connection)
    connection.rollback.assert_called_once()
    connection.begin.assert_not_called()
    engine.dispose.assert_called_once()


def test_postgresql_frozen_ddl_compile_and_trigger_parity_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": output},
    )
    # Offline SQL cannot inspect a live baseline. No PostgreSQL execution occurs.
    monkeypatch.setattr(REVISION, "preflight", lambda connection: None)
    with Operations.context(context):
        REVISION.upgrade()
        REVISION.downgrade()
    ddl = output.getvalue()
    assert ddl.count("CREATE TABLE ") == 1
    assert "TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL" in ddl
    assert "BEFORE UPDATE OR DELETE" in ddl and "BEFORE TRUNCATE" in ddl
    assert "ALTER TABLE" not in ddl and "INSERT INTO" not in ddl
    assert "uq_disclosure_binding_target UNIQUE (kind, target_id)" in ddl
    assert "FOREIGN KEY(created_by) REFERENCES users (id)" in ddl
    assert "DROP FUNCTION p1_disclosure_bindings_scope()" in ddl
    assert "CREATE TRIGGER p1_export_keys_update BEFORE UPDATE ON export_keys" in ddl
    assert "CREATE TRIGGER p1_export_keys_delete BEFORE DELETE ON export_keys" in ddl
    assert "CREATE TRIGGER p1_export_keys_insert BEFORE INSERT ON export_keys" in ddl
    assert "CREATE TRIGGER p1_export_keys_truncate BEFORE TRUNCATE ON export_keys" in ddl
    assert "DROP TRIGGER IF EXISTS p1_export_keys_update ON export_keys" in ddl
    assert "DROP FUNCTION IF EXISTS p1_export_keys_insert_guard()" in ddl
    assert "DROP TABLE export_keys" not in ddl
    assert "pg_advisory_xact_lock(hashtextextended(NEW.workspace_id, 14))" in ddl
    assert "read-committed isolation" in ddl
    assert "NEW.active IS NOT DISTINCT FROM OLD.active" in ddl
    model_ddl = str(CreateTable(TABLE).compile(dialect=context.dialect))
    for fragment in (
        "target_id VARCHAR(36) NOT NULL",
        "content_digest VARCHAR(64) NOT NULL",
        "TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL",
        "payload JSON DEFAULT '{}' NOT NULL",
        "length(content_digest) = 64",
        "uq_disclosure_binding_target UNIQUE (kind, target_id)",
        "kind IN ('redaction', 'package', 'retraction', 'supersession')",
    ):
        assert fragment in ddl and fragment in model_ddl
    for index in TABLE.indexes:
        assert str(CreateIndex(index).compile(dialect=context.dialect)) in ddl
    for dialect in ("sqlite", "postgresql"):
        assert export_key_trigger_sql(dialect) == REVISION.export_key_trigger_sql(dialect)
        assert export_key_guard_drop_sql(dialect) == REVISION.export_key_guard_drop_sql(dialect)
        assert "NEW.kind IN ('package', 'retraction', 'supersession')" in " ".join(
            disclosure_trigger_sql(TABLE.name, dialect)
        )
        assert disclosure_trigger_sql(TABLE.name, dialect) == REVISION.disclosure_trigger_sql(
            TABLE.name,
            dialect,
        )


@pytest.mark.parametrize(
    "table,dialect",
    [
        ("cases", "sqlite"),
        ("disclosure_bindings", "mysql"),
        ("untrusted; SQL", "postgresql"),
    ],
)
def test_trigger_identifiers_and_dialects_are_allowlisted(table: str, dialect: str) -> None:
    for generate in (disclosure_trigger_sql, REVISION.disclosure_trigger_sql):
        with pytest.raises(ValueError):
            generate(table, dialect)


@pytest.mark.parametrize("dialect", ["mysql", "postgres", "sqlite; SQL"])
def test_key_guard_dialects_are_allowlisted(dialect: str) -> None:
    for generate in (
        export_key_trigger_sql,
        export_key_guard_drop_sql,
        REVISION.export_key_trigger_sql,
        REVISION.export_key_guard_drop_sql,
    ):
        with pytest.raises(ValueError):
            generate(dialect)
