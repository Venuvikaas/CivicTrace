"""Actual pg_basebackup/WAL named-point recovery into a separate owned cluster.

All application evidence, approvals and keys are newly generated synthetic fixtures.
Source storage is retained; no live deployment or independent failure domain is claimed.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import text

from civictrace.application import cases
from civictrace.application.authz import ActorContext
from civictrace.domain.audit import CONTEXT_KEY
from civictrace.infrastructure.db import session_factory
from civictrace.infrastructure.models_identity import Case
from civictrace.infrastructure.postgres_context import set_scope
from civictrace.infrastructure.recovery_files import copy_objects, inventory
from scripts.disposable_physical_postgres import (
    backup,
    container_logs,
    inspected,
    lifecycle,
    load,
    namespace_digest,
    privileged_copy,
    recover,
    wait_database,
)
from scripts.disposable_postgres import guarded_admin, load_state, role_url
from scripts.disposable_services import control
from scripts.migrate_postgres import migrate
from scripts.postgres_restore_drill import (
    RestoreError,
    _fingerprint,
    _owner,
    snapshot,
    verify_audits,
    verify_objects,
)
from tests import test_phase11_export as export_flow
from tests.native_pdf_fixtures import table_pdf
from tests.test_linux_processing_isolation import actual_linux_runtime  # noqa:F401
from tests.test_postgres_restore import recovery_source  # noqa:F401

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("CIVICTRACE_PHYSICAL_TEST_STATE"),
        reason="Use verify_physical_recovery.py with an explicit owned cluster",
    ),
]


@pytest.fixture(scope="module", autouse=True)
def native_export_documents():
    # Only this recovery session replaces legacy malformed PDF byte fixtures.
    # All upload, extraction, verification, approval and signature commands stay real.
    patch = pytest.MonkeyPatch()
    patch.setattr(
        export_flow,
        "AMEND_PDF",
        table_pdf("1200 m", "INR 2500", title="Amendment A2 to CT-DEMO-001 effective 2024-06-01"),
    )
    patch.setattr(
        export_flow,
        "INVOICE_PDF",
        table_pdf("1260 m", "INR 3150000", title="Invoice INV-007 milestone M-04 line LI-042"),
    )
    try:
        yield
    finally:
        patch.undo()


def rows(state):
    owner = _owner(state)
    try:
        return snapshot(owner)
    finally:
        owner.dispose()


def strict_audits(data):
    assert data["audit_events"] and all(
        CONTEXT_KEY in event["after"] for event in data["audit_events"]
    )
    return verify_audits(data)


def command(state, fixture, title):
    runtime = session_factory(role_url(state, "ct_runtime").render_as_string(hide_password=False))
    try:
        with runtime() as session:
            set_scope(session, fixture["actor"], fixture["workspace"], fixture["case"])
            session.info["ct_request_actor"] = fixture["actor"]
            current = session.get(Case, fixture["case"])
            assert current is not None
            cases.update_case(
                session,
                ActorContext(fixture["actor"], fixture["workspace"], fixture["case"]),
                fixture["case"],
                {"title": title},
                current.version_no,
            )
    finally:
        runtime.kw["bind"].dispose()


@pytest.fixture(scope="module")
def checkpoint(recovery_source):  # noqa:F811
    path = Path(os.environ["CIVICTRACE_PHYSICAL_TEST_STATE"])
    state = load(path)
    root = Path(state["root"])
    fixture = recovery_source
    source = load_state(fixture["state"])
    objects = inventory(fixture["store"])
    backed_store = root / ("objects-backup-" + secrets.token_hex(6))
    copy_objects(fixture["store"], backed_store, objects)
    before = rows(source)
    checks = verify_objects(before, fixture["store"], fixture["policy"])
    assert checks["trusted_exports"] >= 1
    assert strict_audits(before) >= 2
    backup(path)
    state = load(path)
    # Ensure the wanted transaction/restore point use WAL not contained in the base copy.
    with guarded_admin(source) as admin:
        admin.execute("SELECT pg_switch_wal()")
        identity = str(
            admin.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0]
        )
        timeline = admin.execute("SELECT timeline_id FROM pg_control_checkpoint()").fetchone()[0]
    command(source, fixture, "Keep this committed post-backup title")
    wanted = rows(source)
    point = "ct_pitr_" + secrets.token_hex(12)
    with guarded_admin(source) as admin:
        lsn = str(admin.execute("SELECT pg_create_restore_point(%s)", (point,)).fetchone()[0])
        wal = admin.execute("SELECT pg_walfile_name(%s::pg_lsn)", (lsn,)).fetchone()[0]
    command(source, fixture, "Exclude this later committed title")
    after = rows(source)
    assert _fingerprint(after) != _fingerprint(wanted)
    with guarded_admin(source) as admin:
        admin.execute("SELECT pg_switch_wal()")
        deadline = time.monotonic() + 30
        while True:
            archived = admin.execute("SELECT last_archived_wal FROM pg_stat_archiver").fetchone()[0]
            if archived and archived >= wal:
                break
            assert time.monotonic() < deadline, "Fixture restore-point WAL was not archived"
            time.sleep(0.1)
    assert inventory(fixture["store"]) == objects
    lifecycle(path, "source", "stop")
    result = {
        "path": path,
        "state": state,
        "fixture": fixture,
        "source": source,
        "root": root,
        "objects": objects,
        "backed_store": backed_store,
        "wanted": wanted,
        "after": after,
        "point": point,
        "lsn": lsn,
        "wal": wal,
        "system_identifier": identity,
        "source_timeline": timeline,
    }
    try:
        yield result
    finally:
        lifecycle(path, "all", "stop")


def test_actual_named_wal_recovery_roles_rls_audit_and_signed_objects(checkpoint, monkeypatch):
    cp = checkpoint
    state = load(cp["path"])
    assert not inspected(state, state["source"])["State"]["Running"]
    target_path = recover(cp["path"], cp["fixture"]["state"], cp["point"])
    target = load_state(target_path)
    try:
        wait_database(target)
        with guarded_admin(target) as admin:
            assert admin.execute("SELECT pg_is_in_recovery()").fetchone()[0] is False
            system = str(
                admin.execute("SELECT system_identifier FROM pg_control_system()").fetchone()[0]
            )
            admin.execute("CHECKPOINT")
            timeline = admin.execute("SELECT timeline_id FROM pg_control_checkpoint()").fetchone()[
                0
            ]
            assert system == cp["system_identifier"] and timeline > cp["source_timeline"]
            roles = admin.execute(
                "SELECT rolname,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolcanlogin "
                "FROM pg_roles WHERE rolname LIKE 'ct_%' ORDER BY rolname"
            ).fetchall()
            canonical = [
                r
                for r in roles
                if r[0]
                in {"ct_runtime", "ct_identity", "ct_maintenance", "ct_migrator", "ct_owner"}
            ]
            assert len(canonical) == 5
            assert all(not any(r[1:5]) for r in canonical)
            assert next(r for r in canonical if r[0] == "ct_owner")[5] is False
        assert not migrate(target_path)["before"]["pending"]
        recovered = rows(target)
        assert _fingerprint(recovered) == _fingerprint(cp["wanted"])
        assert _fingerprint(recovered) != _fingerprint(cp["after"])
        audits = strict_audits(recovered)
        store = target_path.parent / "restored-store"
        copy_objects(cp["backed_store"], store, cp["objects"])
        assert inventory(store) == cp["objects"]
        checks = verify_objects(recovered, store, cp["fixture"]["policy"])
        assert checks["trusted_exports"] >= 1
        monkeypatch.setenv(
            "CIVICTRACE_AUTH_DATABASE_URL",
            role_url(target, "ct_identity").render_as_string(hide_password=False),
        )
        runtime = session_factory(
            role_url(target, "ct_runtime").render_as_string(hide_password=False)
        )
        try:
            with runtime() as session:
                assert session.execute(text("SELECT current_user")).scalar_one() == "ct_runtime"
                assert session.query(Case).count() == 0
                session.rollback()
                f = cp["fixture"]
                set_scope(session, f["actor"], f["workspace"], f["case"])
                session.info["ct_request_actor"] = f["actor"]
                assert [row.id for row in session.query(Case).all()] == [f["case"]]
                assert session.query(Case).filter_by(id=f["foreign"]).first() is None
        finally:
            runtime.kw["bind"].dispose()
        command(target, cp["fixture"], "New audited command after physical recovery")
        appended = rows(target)
        assert strict_audits(appended) == audits
        assert len(appended["audit_events"]) == len(recovered["audit_events"]) + 1
        # The source remains stopped until all target checks pass. Then prove preservation.
        assert not inspected(load(cp["path"]), load(cp["path"])["source"])["State"]["Running"]
        lifecycle(cp["path"], "source", "start")
        wait_database(cp["source"])
        assert _fingerprint(rows(cp["source"])) == _fingerprint(cp["after"])
        assert inventory(cp["fixture"]["store"]) == cp["objects"]
        report = {
            "physical_basebackup": True,
            "named_wal_target": cp["point"],
            "restore_lsn": cp["lsn"],
            "required_archive_segment": cp["wal"],
            "source_offline_during_restore": True,
            "source_preserved": True,
            "tables": len(recovered),
            "rows": sum(len(v) for v in recovered.values()),
            "stored_files": len(cp["objects"]),
            "audit_workspaces": audits,
            **checks,
            "same_physical_system_identifier": True,
            "source_timeline": cp["source_timeline"],
            "target_timeline": timeline,
            "roles_restored": len(canonical),
            "unscoped_rls_denied": True,
            "scoped_read_and_cross_tenant_denial": True,
            "new_audited_append": True,
            "different_target_storage": target["root"] != cp["source"]["root"],
            "production_acceptance": False,
            "independent_failure_domain": False,
        }
        (cp["root"] / "physical-recovery-report.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )
    finally:
        lifecycle(cp["path"], "all", "stop")


def test_corrupt_physical_copy_is_refused_before_target_creation(checkpoint):
    cp = checkpoint
    state = load(cp["path"])
    original = Path(state["backup_dir"])
    before = namespace_digest(state, original)
    negative = cp["root"] / "backup" / ("negative-" + secrets.token_hex(6))
    privileged_copy(state, original, negative)
    control(
        [
            "unshare",
            sys.executable,
            "-B",
            str(Path(__file__).resolve().parents[1] / "scripts/disposable_physical_postgres.py"),
            "_corrupt",
            state["root"],
            str(negative),
        ]
    )
    count = len(state["targets"])
    with pytest.raises(ValueError, match="physical_backup_verification_failed"):
        recover(cp["path"], cp["fixture"]["state"], cp["point"], backup_override=negative)
    assert len(load(cp["path"])["targets"]) == count
    assert namespace_digest(load(cp["path"]), original) == before


@pytest.mark.parametrize("failure", ["missing-wal", "missing-target"])
def test_incomplete_recovery_cannot_be_promoted_or_reported_ready(checkpoint, failure):
    cp = checkpoint
    point = cp["point"] if failure == "missing-wal" else "ct_pitr_" + secrets.token_hex(12)
    target_path = recover(
        cp["path"], cp["fixture"]["state"], point, empty_archive=failure == "missing-wal"
    )
    try:
        state = load(cp["path"])
        node = next(n for n in state["targets"] if n["state"] == str(target_path))
        deadline = time.monotonic() + 25
        while inspected(state, node)["State"]["Running"]:
            assert time.monotonic() < deadline, "Incomplete WAL target remained running"
            time.sleep(0.1)
        logs = container_logs(state, node)
        assert "recovery ended before configured recovery target was reached" in logs
        assert not inspected(state, node)["State"]["Running"]
    finally:
        lifecycle(cp["path"], "all", "stop")


def test_corrupt_restored_object_is_refused_without_touching_sources(checkpoint):
    cp = checkpoint
    target = cp["root"] / ("objects-negative-" + secrets.token_hex(6))
    copy_objects(cp["backed_store"], target, cp["objects"])
    key = next(row["object_key"] for row in cp["wanted"]["original_artifacts"])
    target.joinpath(*key.split("/")).write_bytes(b"physical recovery negative fixture")
    with pytest.raises(RestoreError, match="row_object_mismatch"):
        verify_objects(cp["wanted"], target, cp["fixture"]["policy"])
    assert inventory(cp["fixture"]["store"]) == cp["objects"]


def test_forged_owned_state_cannot_stop_a_different_image(checkpoint):
    cp = checkpoint
    lifecycle(cp["path"], "source", "start")
    wait_database(cp["source"])
    original = cp["path"].read_bytes()
    try:
        for overrides in (
            {"image": "sha256:" + "0" * 64},
            {"postgres_user": None},
            {"postgres_user": "0:0"},
        ):
            state = json.loads(original) | overrides
            cp["path"].write_text(json.dumps(state))
            cp["path"].chmod(0o600)
            with pytest.raises(ValueError):
                lifecycle(cp["path"], "all", "stop")
    finally:
        cp["path"].write_bytes(original)
    with guarded_admin(cp["source"]) as admin:
        assert admin.execute("SELECT 1").fetchone()[0] == 1
    lifecycle(cp["path"], "all", "stop")
