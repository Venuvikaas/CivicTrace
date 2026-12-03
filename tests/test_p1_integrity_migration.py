"""P1 revision/ORM safeguards; every database here is disposable tmp_path SQLite.

PostgreSQL coverage is DDL compilation/source parity ONLY, not runtime proof.
The shared conftest registers the baseline models through the API composition.
"""

from __future__ import annotations

import io
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from importlib import import_module
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import MetaData, Table, create_engine, delete, event, inspect, select, text, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import URL, Engine
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from civictrace.infrastructure.models_identity import Base
from civictrace.infrastructure.models_integrity import (
    INTEGRITY_TABLES,
    EvidenceValueVerification,
    IntegrityBinding,
    integrity_trigger_sql,
)
from scripts import migrate_p1_integrity as runner

REVISION = runner.load_revision()
MODELS = (EvidenceValueVerification, IntegrityBinding)


def sqlite_url(path: Path) -> str:
    return URL.create("sqlite+pysqlite", database=str(path)).render_as_string()


def seed_legacy(engine: Engine) -> None:
    scope = {"workspace_id": "workspace", "case_id": "case"}
    evidence = {**scope, "source_version_id": "source-version", "run_id": "run", "page_id": "page"}
    rows = {
        "workspaces": {"id": "workspace", "name": "sentinel workspace"},
        "users": {"id": "reviewer", "issuer": "fixture", "subject": "human"},
        "cases": {"id": "case", "workspace_id": "workspace", "title": "sentinel case"},
        "original_artifacts": {
            "id": "original",
            "sha256": "a" * 64,
            "size_bytes": 123,
            "detected_mime": "application/pdf",
            "object_key": "sentinel/original.pdf",
        },
        "sources": {"id": "source", **scope, "original_filename": "original.pdf"},
        "source_versions": {
            "id": "source-version",
            **scope,
            "source_id": "source",
            "artifact_id": "original",
        },
        "processing_jobs": {"id": "job", **scope, "source_version_id": "source-version"},
        "processing_profiles": {"id": "profile", "profile_version": "fixture-v1"},
        "processing_runs": {
            "id": "run",
            **scope,
            "source_version_id": "source-version",
            "job_id": "job",
            "profile_id": "profile",
            "run_key": "fixture-run",
        },
        "pages": {
            "id": "page",
            **scope,
            "source_version_id": "source-version",
            "run_id": "run",
            "page_index": 0,
            "width_pt": 100,
            "height_pt": 100,
        },
        "regions": {
            "id": "region",
            **evidence,
            "x0": 0,
            "x1": 20,
            "y0": 0,
            "y1": 20,
            "raw_text": "123",
            "normalized_text": "123",
        },
        "extracted_tables": {"id": "table", **evidence},
        "table_cells": {
            "id": "cell",
            **evidence,
            "table_id": "table",
            "row": 0,
            "col": 0,
            "raw_value": "123",
            "normalized_value": "123",
        },
        "correction_annotations": {
            "id": "correction",
            **scope,
            "region_id": "region",
            "proposed_text": "124",
            "status": "accepted",
        },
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
        "claim_versions": {"id": "claim-version", **scope, "claim_id": "claim", "version_no": 1},
        "evidence_links": {
            "id": "legacy-link",
            **scope,
            "claim_id": "claim",
            "claim_version_id": "claim-version",
            "source_version_id": "source-version",
            "target_type": "region",
            "target_id": "region",
            "role": "supports",
            "status": "confirmed",
            "visual_verified": True,
            "reviewer": "historical untrusted flag",
        },
        "recipes": {
            "id": "recipe",
            "workspace_id": "workspace",
            "recipe_key": "quantity",
            "version": "1",
        },
        "computations": {
            "id": "legacy-computation",
            **scope,
            "claim_id": "claim",
            "claim_version_id": "claim-version",
            "recipe_id": "recipe",
            "state": "complete",
            "inputs": {"quantity": {"verified": True}},
        },
        "review_decisions": {
            "id": "legacy-decision",
            **scope,
            "claim_id": "claim",
            "review_type": "challenge",
            "decision": "approve",
            "reviewer": "historical assertion",
        },
    }
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            if table.name in rows:
                connection.execute(table.insert().values(**rows[table.name]))
        connection.execute(
            Base.metadata.tables["workspaces"].insert().values(id="other", name="other")
        )
        connection.execute(
            Base.metadata.tables["cases"]
            .insert()
            .values(id="other-case", workspace_id="workspace", title="other case")
        )
        connection.execute(
            Base.metadata.tables["claims"]
            .insert()
            .values(
                id="other-claim", workspace_id="workspace", case_id="case", template_id="template"
            )
        )
        connection.execute(
            Base.metadata.tables["source_versions"]
            .insert()
            .values(id="other-version", **scope, source_id="source", artifact_id="original")
        )
        connection.execute(
            Base.metadata.tables["processing_runs"]
            .insert()
            .values(
                id="other-run",
                **scope,
                source_version_id="other-version",
                job_id="job",
                profile_id="profile",
                run_key="other-run",
            )
        )


@pytest.fixture
def legacy(tmp_path):
    path = tmp_path / "legacy.sqlite"
    engine = create_engine(sqlite_url(path))

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(
        engine, tables=[t for t in Base.metadata.sorted_tables if t.name not in INTEGRITY_TABLES]
    )
    seed_legacy(engine)
    yield engine, path
    engine.dispose()


def legacy_snapshot(engine: Engine):
    with engine.connect() as connection:
        schema = connection.exec_driver_sql(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE tbl_name NOT IN ('evidence_value_verifications', 'integrity_bindings') "
            "ORDER BY type, name"
        ).fetchall()
        columns = {}
        contents = {}
        for table in Base.metadata.sorted_tables:
            if table.name not in INTEGRITY_TABLES:
                columns[table.name] = connection.exec_driver_sql(
                    f'PRAGMA table_info("{table.name}")'
                ).fetchall()
                contents[table.name] = connection.exec_driver_sql(
                    f'SELECT * FROM "{table.name}" ORDER BY id'  # noqa: S608 - ORM metadata names
                ).fetchall()
        return schema, columns, contents


def migrate(engine: Engine, direction: str = "upgrade") -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        with Operations.context(MigrationContext.configure(connection)):
            getattr(REVISION, direction)()


def verification(**overrides):
    return {
        "id": "verification",
        "workspace_id": "workspace",
        "case_id": "case",
        "source_version_id": "source-version",
        "target_type": "region",
        "target_id": "region",
        "processing_run_id": "run",
        "source_sha256": "a" * 64,
        "target_digest": "b" * 64,
        "raw_extracted_value": "123",
        "original_value": "123",
        "confirmed_value": "123",
        "reviewer_id": "reviewer",
        "reason": "Inspected the exact source region",
        **overrides,
    }


def binding(**overrides):
    return {
        "id": "binding",
        "workspace_id": "workspace",
        "case_id": "case",
        "claim_id": "claim",
        "claim_version_id": "claim-version",
        "kind": "link",
        "target_id": "legacy-link",
        "material_digest": "c" * 64,
        "created_by": "reviewer",
        **overrides,
    }


def install(engine: Engine, method: str) -> None:
    if method == "revision":
        migrate(engine)
        # These cases exercise the current ORM and the guards from revision
        # 0013. Apply the additive span migration before loading current rows.
        spans = import_module("migrations.versions.0017_evidence_text_spans")
        with (
            engine.begin() as connection,
            Operations.context(MigrationContext.configure(connection)),
        ):
            spans.upgrade()
    else:
        Base.metadata.create_all(engine)
        Base.metadata.create_all(engine)  # existing tables do not reinstall/duplicate triggers


def insert_sidecars(engine: Engine) -> None:
    with engine.begin() as connection:
        table = Table(EvidenceValueVerification.__tablename__, MetaData(), autoload_with=connection)
        connection.execute(table.insert().values(**verification()))
        connection.execute(IntegrityBinding.__table__.insert().values(**binding()))


def sidecar_rows(engine: Engine):
    with engine.connect() as connection:
        return [
            connection.execute(
                select(Table(model.__tablename__, MetaData(), autoload_with=connection))
            ).fetchall()
            for model in MODELS
        ]


def test_revision_adds_only_two_empty_tables_and_disposable_downgrade_reupgrade(legacy):
    engine, _ = legacy
    before = legacy_snapshot(engine)
    old_tables = set(inspect(engine).get_table_names())
    assert REVISION.down_revision == "0012_phase11_export"
    migrate(engine)
    assert set(inspect(engine).get_table_names()) - old_tables == INTEGRITY_TABLES
    assert sidecar_rows(engine) == [[], []]  # no grandfathering of legacy confirmations
    assert legacy_snapshot(engine) == before
    insert_sidecars(engine)
    migrate(engine, "downgrade")  # populated sidecars and enabled FKs/guards
    assert set(inspect(engine).get_table_names()) == old_tables
    assert legacy_snapshot(engine) == before
    migrate(engine)
    insert_sidecars(engine)
    assert legacy_snapshot(engine) == before


def test_fresh_orm_create_all_and_sidecar_only_drop_all(tmp_path):
    engine = create_engine(sqlite_url(tmp_path / "fresh.sqlite"))
    try:
        Base.metadata.create_all(engine)
        seed_legacy(engine)
        before = legacy_snapshot(engine)
        insert_sidecars(engine)
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(delete(EvidenceValueVerification))
        Base.metadata.drop_all(engine, tables=[model.__table__ for model in MODELS])
        assert legacy_snapshot(engine) == before
        Base.metadata.create_all(engine)
        insert_sidecars(engine)
    finally:
        engine.dispose()


def test_revision_refuses_missing_baseline_before_ddl(tmp_path):
    engine = create_engine(sqlite_url(tmp_path / "empty.sqlite"))
    try:
        with pytest.raises(RuntimeError, match="existing legacy baseline"):
            migrate(engine)
        assert inspect(engine).get_table_names() == []
    finally:
        engine.dispose()


@pytest.mark.parametrize("partial", [False, True])
def test_rerun_and_partial_installation_are_conflicts_before_writes(legacy, partial):
    engine, _ = legacy
    migrate(engine)
    if partial:
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE integrity_bindings")
    else:
        insert_sidecars(engine)
    before = legacy_snapshot(engine), sidecar_rows(engine) if not partial else None
    tables = inspect(engine).get_table_names()
    with pytest.raises(RuntimeError, match="sidecar conflict"):
        migrate(engine)
    assert inspect(engine).get_table_names() == tables
    assert (legacy_snapshot(engine), sidecar_rows(engine) if not partial else None) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
@pytest.mark.parametrize(
    "model,values", [(EvidenceValueVerification, verification), (IntegrityBinding, binding)]
)
def test_core_raw_sql_and_orm_update_delete_and_replace_are_blocked(legacy, method, model, values):
    engine, _ = legacy
    before = legacy_snapshot(engine)
    install(engine, method)
    insert_sidecars(engine)
    rows = sidecar_rows(engine)
    column = "reason" if model is EvidenceValueVerification else "material_digest"
    replacement = "tampered" if column == "reason" else "d" * 64
    for statement in (
        update(model).values({column: replacement}),
        delete(model),
        text(f"UPDATE {model.__tablename__} SET {column} = :value"),  # noqa: S608 - fixed model/column
        text(f"DELETE FROM {model.__tablename__}"),  # noqa: S608 - fixed model
        model.__table__.insert()
        .prefix_with("OR REPLACE")
        .values(**values(**{column: replacement})),
    ):
        with pytest.raises(IntegrityError, match="append-only"), engine.begin() as connection:
            connection.execute(statement, {"value": replacement})
        assert sidecar_rows(engine) == rows
    for action in ("update", "delete"):
        with Session(engine) as session:
            row = session.get(model, values()["id"])
            if action == "delete":
                session.delete(row)
            else:
                setattr(row, column, replacement)
            with pytest.raises(ValueError, match="append-only"):
                session.flush()
            session.rollback()
        assert sidecar_rows(engine) == rows
    # Bulk ORM statements bypass mapper guards but must still hit DB triggers.
    with Session(engine) as session:
        with pytest.raises(IntegrityError, match="append-only"):
            session.execute(update(model).values({column: replacement}))
        session.rollback()
    assert sidecar_rows(engine) == rows
    assert legacy_snapshot(engine) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
def test_constraints_foreign_keys_scope_and_permitted_defaults(legacy, method):
    engine, _ = legacy
    install(engine, method)
    before = legacy_snapshot(engine)
    invalid_verifications = [
        {"target_type": "image_region"},
        {"target_id": " "},
        {"confirmed_value": " "},
        {"reviewer_id": " "},
        {"reason": " "},
        {"source_sha256": "short"},
        {"target_digest": "b" * 65},
        {"reviewer_id": "absent"},
        {"processing_run_id": "absent"},
        {"workspace_id": "other"},
        {"case_id": "other-case"},
        {"source_version_id": "absent"},
        {"source_version_id": "other-version"},
        {"processing_run_id": "other-run"},
        {"target_type": "table_cell", "target_id": "region"},
        {"correction_annotation_id": "absent"},
        {
            "target_type": "table_cell",
            "target_id": "cell",
            "correction_annotation_id": "correction",
        },
    ]
    invalid_bindings = [
        {"kind": "unsupported"},
        {"target_id": " "},
        {"material_digest": "short"},
        {"created_by": " "},
        {"created_by": "absent"},
        {"workspace_id": "other"},
        {"case_id": "other-case"},
        {"claim_id": "other-claim"},
        {"claim_version_id": "absent"},
    ]
    for model, factory, invalid in (
        (EvidenceValueVerification, verification, invalid_verifications),
        (IntegrityBinding, binding, invalid_bindings),
    ):
        for override in invalid:
            with pytest.raises(IntegrityError), engine.begin() as connection:
                connection.execute(model.__table__.insert().values(**factory(**override)))
        assert sidecar_rows(engine) == [[], []]
    with engine.begin() as connection:
        connection.execute(EvidenceValueVerification.__table__.insert().values(**verification()))
        connection.execute(
            EvidenceValueVerification.__table__.insert().values(
                **verification(id="cell-verification", target_type="table_cell", target_id="cell")
            )
        )
        connection.execute(
            EvidenceValueVerification.__table__.insert().values(
                **verification(
                    id="corrected-verification",
                    confirmed_value="124",
                    correction_annotation_id="correction",
                )
            )
        )
        for kind in ("link", "control", "computation", "snapshot", "decision"):
            connection.execute(
                IntegrityBinding.__table__.insert().values(**binding(id=kind, kind=kind))
            )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(IntegrityBinding.__table__.insert().values(**binding(id="duplicate")))
    with Session(engine) as session:
        record = session.get(EvidenceValueVerification, "verification")
        assert record.correction_annotation_id == ""
        assert record.visually_verified is False
        assert record.created_at.utcoffset() == timedelta(0)
        assert session.get(IntegrityBinding, "link").payload == {}
    assert len(inspect(engine).get_check_constraints("evidence_value_verifications")) == 7
    assert len(inspect(engine).get_check_constraints("integrity_bindings")) == 4
    assert legacy_snapshot(engine) == before


@pytest.mark.parametrize("method", ["revision", "orm"])
def test_utc_offset_roundtrip_and_raw_sql_server_defaults(legacy, method):
    engine, _ = legacy
    install(engine, method)
    local = datetime(2026, 1, 2, 12, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    with Session(engine) as session:
        session.add(EvidenceValueVerification(**verification(created_at=local)))
        session.commit()
    with engine.begin() as connection:
        # Text SQL deliberately bypasses SQLAlchemy's Python-side defaults.
        connection.execute(
            text(
                "INSERT INTO integrity_bindings "
                "(id, workspace_id, case_id, claim_id, claim_version_id, kind, target_id, "
                "material_digest, created_by) VALUES "
                "('raw', 'workspace', 'case', 'claim', 'claim-version', 'link', "
                "'raw-target', :digest, 'reviewer')"
            ),
            {"digest": "c" * 64},
        )
    with Session(engine) as session:
        assert session.get(
            EvidenceValueVerification, "verification"
        ).created_at == local.astimezone(UTC)
        row = session.get(IntegrityBinding, "raw")
        assert row.payload == {}
        assert row.created_at.tzinfo is UTC


def backup_database(path: Path, backup: Path) -> None:
    with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as source:
        with sqlite3.connect(backup) as target:
            source.backup(target)


def test_script_default_readonly_check_and_explicit_apply(legacy, tmp_path, capsys):
    engine, path = legacy
    before = legacy_snapshot(engine)
    file_before = path.read_bytes()
    args = ["--database-url", sqlite_url(path)]
    assert runner.main(args) == 0
    output = capsys.readouterr().out
    assert "CHECK-ONLY" in output and "Pending tables:" in output
    assert all(name in output for name in INTEGRITY_TABLES)
    assert path.read_bytes() == file_before
    backup = tmp_path / "backup.sqlite"
    backup_database(path, backup)
    backup_before = backup.read_bytes()
    assert runner.main([*args, "--apply", "--backup", str(backup)]) == 0
    output = capsys.readouterr().out
    assert "WARNING" in output and "SHA-256" in output and "Applied revision 0013 only" in output
    assert backup.read_bytes() == backup_before
    assert sidecar_rows(engine) == [[], []]
    assert legacy_snapshot(engine) == before
    assert runner.main([*args, "--apply", "--backup", str(backup)]) == 2
    assert "conflict" in capsys.readouterr().out


def test_sqlite_connection_modes_enforce_no_writes_and_no_creation(legacy, tmp_path):
    _, path = legacy
    engine = runner.existing_sqlite_engine(path, apply=False)
    try:
        with pytest.raises(OperationalError, match="readonly"), engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE forbidden_write (id TEXT)")
    finally:
        engine.dispose()
    missing = tmp_path / "removed-before-connect.sqlite"
    for apply in (False, True):
        engine = runner.existing_sqlite_engine(missing, apply=apply)
        try:
            with pytest.raises(OperationalError):
                engine.connect()
        finally:
            engine.dispose()
        assert not missing.exists()


def test_script_ddl_failure_rolls_back_only_new_schema(legacy, tmp_path, monkeypatch):
    engine, path = legacy
    before = legacy_snapshot(engine)
    tables = inspect(engine).get_table_names()
    backup = tmp_path / "backup.sqlite"
    backup_database(path, backup)
    revision = runner.load_revision()
    upgrade = revision.upgrade

    def fail_after_ddl():
        upgrade()
        raise RuntimeError("simulated failure before commit")

    monkeypatch.setattr(revision, "upgrade", fail_after_ddl)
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
    assert legacy_snapshot(engine) == before


@pytest.mark.parametrize("mode", ["no-backup", "no-consent", "missing", "empty", "same", "invalid"])
def test_apply_consent_and_backup_fail_before_connect_or_write(legacy, tmp_path, monkeypatch, mode):
    _, path = legacy
    backup = tmp_path / "backup.sqlite"
    if mode == "same":
        backup = path
    elif mode in {"empty", "no-consent"}:
        backup.touch()
    elif mode == "invalid":
        backup.write_bytes(b"not a SQLite backup")
    args = ["--database-url", sqlite_url(path)]
    if mode != "no-consent":
        args += ["--apply"]
    if mode != "no-backup":
        args += ["--backup", str(backup)]

    def forbidden(*args, **kwargs):
        pytest.fail("Consent/backup refusal must precede connecting to the target database")

    monkeypatch.setattr(runner, "existing_sqlite_engine", forbidden)
    before = path.read_bytes()
    assert runner.main(args) == 2
    assert path.read_bytes() == before


@pytest.mark.parametrize("suffix", ["", "?mode=rwc&uri=true"])
def test_check_missing_sqlite_file_cannot_create_it(tmp_path, suffix):
    path = tmp_path / "must-not-exist.sqlite"
    assert runner.main(["--database-url", sqlite_url(path) + suffix]) == 2
    assert not path.exists()


def test_script_has_no_default_database_and_never_prints_credentials(monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert runner.main([]) == 2
    secret = "password-that-must-not-be-printed"  # noqa: S105 - deliberate redaction fixture
    url = f"postgresql+psycopg://operator:{secret}@invalid.example/civictrace"

    def fail_connect(*args, **kwargs):
        raise ValueError(url)

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(runner, "create_engine", fail_connect)
    assert runner.main([]) == 2
    output = capsys.readouterr().out
    assert secret not in output and "invalid.example" not in output


def test_postgresql_ddl_compile_and_frozen_trigger_parity_only(monkeypatch):
    output = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={
            "as_sql": True,
            "output_buffer": output,
        },
    )
    # Offline compilation cannot inspect a live baseline. This is not execution.
    monkeypatch.setattr(REVISION, "preflight", lambda connection: None)
    with Operations.context(context):
        REVISION.upgrade()
        REVISION.downgrade()
    ddl = output.getvalue()
    assert ddl.count("CREATE TABLE ") == 2
    assert "TIMESTAMP WITH TIME ZONE" in ddl
    assert "BEFORE UPDATE OR DELETE" in ddl and "BEFORE TRUNCATE" in ddl
    assert "ALTER TABLE" not in ddl
    for model in MODELS:
        table = model.__tablename__
        assert "TIMESTAMP WITH TIME ZONE" in str(
            CreateTable(model.__table__).compile(dialect=postgresql.dialect())
        )
        for dialect in ("sqlite", "postgresql"):
            assert integrity_trigger_sql(table, dialect) == REVISION.integrity_trigger_sql(
                table, dialect
            )
