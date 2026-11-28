"""Actual logical dump/restore of synthetic evidence, RLS, audit and signed export."""

from __future__ import annotations

import copy
import json
import os
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from apps.api.deps import get_session
from apps.api.main import app
from civictrace.application import cases
from civictrace.application.authz import ActorContext
from civictrace.infrastructure.db import session_factory
from civictrace.infrastructure.models_identity import Case, User
from civictrace.infrastructure.postgres_context import set_scope
from civictrace.infrastructure.recovery_files import RecoveryFileError
from scripts.disposable_postgres import guarded_admin, load_state, role_url
from scripts.migrate_postgres import migrate
from scripts.postgres_restore_drill import (
    RestoreError,
    _checked_store,
    _fingerprint,
    _object,
    _owner,
    create_source_store,
    restore_disposable,
    snapshot,
    verify_audits,
)
from tests import test_phase11_export as flow


@pytest.fixture(scope="module")
def recovery_source():
    supplied = os.environ.get("CIVICTRACE_POSTGRES_TEST_STATE")
    if not supplied:
        pytest.skip("Explicit guarded PostgreSQL required; not executed restore acceptance")
    state = copy.deepcopy(load_state(Path(supplied)))
    state["database"] = "ct_test_" + secrets.token_hex(8)
    with guarded_admin(state) as admin:
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(sql.Identifier(state["database"]))
        )
    state_path = Path(state["root"]) / (state["database"] + "-recovery-source.json")
    state_path.write_text(json.dumps(state), encoding="utf8")
    state_path.chmod(0o600)
    migrate(state_path, True)
    store = create_source_store(state_path)
    patch = pytest.MonkeyPatch()
    patch.setenv("CIVICTRACE_ENV", "test")
    patch.setenv("AUTH_MODE", "fake")
    patch.setenv(
        "CIVICTRACE_AUTH_DATABASE_URL",
        role_url(state, "ct_identity").render_as_string(hide_password=False),
    )
    patch.setenv("CIVICTRACE_STORE", "filesystem")
    patch.setenv("CIVICTRACE_STORE_PATH", str(store))
    patch.setenv("CIVICTRACE_OCR", "heuristic")
    runtime = session_factory(role_url(state, "ct_runtime").render_as_string(hide_password=False))
    identity = create_engine(role_url(state, "ct_identity"))
    patch.setattr(flow, "TestingSession", sessionmaker(bind=identity, expire_on_commit=False))
    private = flow._configure_signing_key(patch)
    original = app.dependency_overrides[get_session]

    def override():
        with runtime() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, raise_server_exceptions=True) as client:
            ws_response = client.post(
                "/api/v1/workspaces", headers=flow.A, json={"name": "Recovery fixture"}
            )
            assert ws_response.status_code == 201, ws_response.text
            workspace = ws_response.json()["id"]
            response = client.post(
                f"/api/v1/workspaces/{workspace}/cases",
                headers=flow.A,
                json={"title": "Restorable exact evidence"},
            )
            assert response.status_code == 201, response.text
            case = response.json()["id"]
            flow._users(client, workspace, case)
            evidence = flow._approved(client, workspace, case)
            package = flow._request_approve(
                client, workspace, case, flow.A, flow.C, evidence["claim_id"]
            )
            flow._build(client, workspace, case, flow.A, package)
            assert flow._download(client, workspace, case, flow.A, package)
            foreign_ws = client.post(
                "/api/v1/workspaces", headers=flow.B, json={"name": "Foreign recovery"}
            ).json()["id"]
            response = client.post(
                f"/api/v1/workspaces/{foreign_ws}/cases",
                headers=flow.B,
                json={"title": "Other tenant"},
            )
            assert response.status_code == 201, response.text
            foreign_case = response.json()["id"]
        with sessionmaker(bind=identity)() as session:
            actor = (
                session.query(User.id)
                .filter_by(issuer=flow.A["x-test-issuer"], subject=flow.A["x-test-subject"])
                .scalar()
            )
        policy = flow._trust_policy(private, workspace)
        patch.delenv("CIVICTRACE_EXPORT_PRIVATE_KEY")
        # Only the public trust policy survives in the yielded fixture; private
        # signing material is neither backed up nor needed to verify old exports.
        private = None
        yield {
            "state": state_path,
            "store": store,
            "policy": policy,
            "actor": actor,
            "workspace": workspace,
            "case": case,
            "foreign": foreign_case,
        }
    finally:
        app.dependency_overrides[get_session] = original
        runtime.kw["bind"].dispose()
        identity.dispose()
        patch.undo()


def test_actual_restore_preserves_rows_objects_audits_and_runtime_rls(recovery_source, monkeypatch):
    fixture = recovery_source
    result = restore_disposable(fixture["state"], fixture["store"], trust_policy=fixture["policy"])
    assert result["pass"] and result["source_unchanged"]
    assert result["row_objects"] >= 3 and result["objects"] > 0
    assert result["exports_consistent"] == result["trusted_exports"] == 1
    assert result["audit_workspaces"] >= 2
    state = load_state(Path(result["restored_state"]))
    monkeypatch.setenv(
        "CIVICTRACE_AUTH_DATABASE_URL",
        role_url(state, "ct_identity").render_as_string(hide_password=False),
    )
    runtime = session_factory(role_url(state, "ct_runtime").render_as_string(hide_password=False))
    try:
        with runtime() as session:
            assert session.execute(text("SELECT current_user")).scalar_one() == "ct_runtime"
            assert session.query(Case).count() == 0  # Actual restored FORCE RLS, no scope.
            session.rollback()
            set_scope(session, fixture["actor"], fixture["workspace"], fixture["case"])
            session.info["ct_request_actor"] = fixture["actor"]
            assert [row.id for row in session.query(Case).all()] == [fixture["case"]]
            assert session.query(Case).filter_by(id=fixture["foreign"]).first() is None
            current = session.get(Case, fixture["case"])
            cases.update_case(
                session,
                ActorContext(fixture["actor"], fixture["workspace"], fixture["case"]),
                fixture["case"],
                {"title": "Resumed through restored grant issuer"},
                current.version_no,
            )
        owner = _owner(state)
        try:
            assert (
                verify_audits(snapshot(owner)) == result["audit_workspaces"]
            )  # New append works after restore.
        finally:
            owner.dispose()
        source_owner = _owner(load_state(fixture["state"]))
        try:
            assert _fingerprint(snapshot(source_owner)) == result["rows_sha256"]
        finally:
            source_owner.dispose()
    finally:
        runtime.kw["bind"].dispose()


def test_corrupt_restored_bytes_are_rejected(recovery_source, monkeypatch):
    import scripts.postgres_restore_drill as drill

    original = drill._copy_objects

    def corrupt(source, target, expected):
        original(source, target, expected)
        if target.name == "restored-store":
            # Deterministic corruption after a completed copy, before acceptance.
            first = sorted(expected)[0]
            target.joinpath(*first.split("/")).write_bytes(b"synthetic restore corruption")

    monkeypatch.setattr(drill, "_copy_objects", corrupt)
    with pytest.raises(RestoreError, match="restored_inventory_mismatch"):
        restore_disposable(
            recovery_source["state"],
            recovery_source["store"],
            trust_policy=recovery_source["policy"],
        )


@pytest.mark.parametrize("key", ["../outside", "/absolute", "C:/secret", "a\\\\b", ""])
def test_restore_refuses_unsafe_object_paths(tmp_path, key):
    with pytest.raises(RecoveryFileError, match="unsafe_object_key"):
        _object(tmp_path, key)


def test_restore_refuses_unmarked_or_unrelated_stores(tmp_path):
    unrelated = tmp_path / "existing-store"
    unrelated.mkdir()
    sentinel = unrelated / "sentinel"
    sentinel.write_bytes(b"unchanged")
    with pytest.raises(RestoreError, match="synthetic_store_required"):
        _checked_store({"root": str(tmp_path), "database": "ct_test_fixture"}, unrelated)
    assert sentinel.read_bytes() == b"unchanged"


def test_corrupt_backup_archive_is_refused_before_restore(recovery_source, monkeypatch):
    import scripts.postgres_restore_drill as drill

    original = drill._copy_objects

    def corrupt(source, target, expected):
        original(source, target, expected)
        if target.name == "backup-store":
            archive = target.parent / "database.dump"
            data = archive.read_bytes()
            archive.write_bytes(bytes([data[0] ^ 1]) + data[1:])

    monkeypatch.setattr(drill, "_copy_objects", corrupt)
    with pytest.raises(RestoreError, match="backup_archive_changed"):
        restore_disposable(
            recovery_source["state"],
            recovery_source["store"],
            trust_policy=recovery_source["policy"],
        )


def test_source_write_during_backup_cannot_be_reported_as_a_consistent_restore(
    recovery_source, monkeypatch
):
    import scripts.postgres_restore_drill as drill

    fixture = recovery_source
    original = drill._tool

    def concurrent_write(state, name, database, extra):
        original(state, name, database, extra)
        if name == "pg_dump":
            runtime = session_factory(
                role_url(state, "ct_runtime").render_as_string(hide_password=False)
            )
            try:
                with runtime() as session:
                    session.info["ct_request_actor"] = fixture["actor"]
                    set_scope(session, fixture["actor"], fixture["workspace"], fixture["case"])
                    case = session.get(Case, fixture["case"])
                    cases.update_case(
                        session,
                        ActorContext(fixture["actor"], fixture["workspace"], fixture["case"]),
                        fixture["case"],
                        {"title": "Deliberate concurrent fixture write"},
                        case.version_no,
                    )
            finally:
                runtime.kw["bind"].dispose()

    monkeypatch.setattr(drill, "_tool", concurrent_write)
    with pytest.raises(RestoreError, match="source_changed_during_drill"):
        restore_disposable(fixture["state"], fixture["store"], trust_policy=fixture["policy"])


def test_portable_export_and_store_restore_preserves_its_sources(recovery_source):
    from civictrace.infrastructure.recovery_files import file_hash, inventory
    from scripts import backup_restore_drill as portable

    fixture = recovery_source
    owner = _owner(load_state(fixture["state"]))
    try:
        row = next(item for item in snapshot(owner)["export_packages"] if item["status"] == "ready")
    finally:
        owner.dispose()
    package = _object(fixture["store"], row["object_key"])
    before_hash, before_objects = file_hash(package), inventory(fixture["store"])
    result = portable.run(package, store=fixture["store"])
    assert result["pass"] and result["mode"] == "export_and_explicit_filesystem"
    assert file_hash(package) == before_hash and inventory(fixture["store"]) == before_objects
    assert Path(result["restored_package"]).read_bytes() == package.read_bytes()


def test_invalid_portable_package_is_retained_and_never_uses_default_store(tmp_path, monkeypatch):
    from scripts import backup_restore_drill as portable

    package = tmp_path / "invalid.zip"
    package.write_bytes(b"synthetic invalid archive")
    forbidden = tmp_path / "must-not-be-created"
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(forbidden))
    result = portable.run(package)
    assert result["pass"] is False and package.read_bytes() == b"synthetic invalid archive"
    assert not forbidden.exists()


def test_portable_cli_report_cannot_overwrite_a_source(tmp_path):
    import subprocess
    import sys

    package = tmp_path / "source.zip"
    package.write_bytes(b"source bytes retained even on CLI refusal")
    result = subprocess.run(  # noqa: S603 -- fixed local script and synthetic paths, no shell
        [
            sys.executable,
            "-B",
            "scripts/backup_restore_drill.py",
            "--package",
            str(package),
            "--json-out",
            str(package),
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 1
    assert package.read_bytes() == b"source bytes retained even on CLI refusal"


def test_missing_explicit_store_cannot_be_accepted_as_an_empty_restore(tmp_path):
    from civictrace.infrastructure.recovery_files import inventory

    absent = tmp_path / "absent-store"
    with pytest.raises(RecoveryFileError, match="existing_regular_store_required"):
        inventory(absent)
    assert not absent.exists()
