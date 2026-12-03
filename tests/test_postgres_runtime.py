"""Real PostgreSQL migration, restricted SQL, non-spoofable context and API gates.

Run through scripts/run_postgres_tests.py. No URL fallback, SQLite substitute or
owner connection is used as evidence of runtime isolation.
"""

from __future__ import annotations

import copy
import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from psycopg import sql
from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, create_engine, inspect, text
from sqlalchemy.exc import DBAPIError

from scripts.disposable_postgres import guarded_admin, load_state, role_url
from scripts.local_dev import register_models
from scripts.migrate_postgres import migrate

pytestmark = pytest.mark.integration
CONTRACT = json.loads(
    (Path(__file__).parents[1] / "migrations/contracts/0015-ownership.json").read_text()
)["tables"]
DEFER = {
    "source_version_links",
    "supersession_relationships",
    "computations",
    "audit_events",
    "outbox_events",
    "assignments",
    "embeddings",
    "evidence_links",
    "retrieval_candidates",
    "redaction_proposals",
    "integrity_bindings",
    "disclosure_bindings",
    "evidence_value_verifications",
}


def identifier() -> str:
    from uuid import uuid4

    return str(uuid4())


@pytest.fixture(scope="module")
def pg() -> dict[str, Any]:
    supplied = os.environ.get("CIVICTRACE_POSTGRES_TEST_STATE")
    if not supplied:
        pytest.skip("Real guarded PostgreSQL state required; this is not a passed runtime gate")
    state = load_state(Path(supplied))
    with guarded_admin(state) as admin:
        state = copy.deepcopy(state)
        state["database"] = "ct_test_" + secrets.token_hex(8)
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(sql.Identifier(state["database"]))
        )
    path = Path(state["root"]) / ("state-" + state["database"] + ".json")
    path.write_text(json.dumps(state), encoding="utf8")
    state["state_file"] = path
    assert migrate(path)["before"]["applied"] == []
    applied = migrate(path, True)
    assert applied["after"]["pending"] == [] and len(applied["executed"]) == 17
    owner = create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )
    runtime = create_engine(role_url(state, "ct_runtime"), pool_size=1, max_overflow=0)
    control = create_engine(role_url(state, "ct_identity"))
    state.update(owner=owner, runtime=runtime, control=control)
    state["rows"] = seed(owner)
    return state


def seed(engine: Any) -> dict[str, dict[str, Any]]:
    base = register_models()
    ids = {
        label: {table.name: identifier() for table in base.metadata.sorted_tables}
        for label in ("a", "b")
    }
    for label in ids:
        ids[label]["processing_profiles"] = "00000000-0000-4000-8000-000000000015"
    records: dict[str, dict[str, Any]] = {"a": {}, "b": {}}
    order = [t for t in base.metadata.sorted_tables if t.name not in DEFER] + [
        base.metadata.tables[n]
        for n in (
            "source_version_links",
            "supersession_relationships",
            "computations",
            "audit_events",
            "outbox_events",
            "assignments",
            "embeddings",
            "evidence_links",
            "retrieval_candidates",
            "redaction_proposals",
            "integrity_bindings",
            "disclosure_bindings",
            "evidence_value_verifications",
        )
    ]
    with engine.begin() as connection:
        for label in ("a", "b"):
            current = ids[label]
            for table in order:
                name = table.name
                if name == "processing_profiles":
                    continue
                values: dict[str, Any] = {"id": current[name]}
                parents = CONTRACT[name]["parents"]
                for column in table.c:
                    key = column.name
                    if key == "id":
                        continue
                    if key == "workspace_id":
                        values[key] = current["workspaces"]
                    elif key == "case_id":
                        values[key] = current["cases"]
                    elif key in parents and parents[key] in current:
                        # Optional circular/history pointers are intentionally unbound.
                        if column.default is not None and key in (
                            "snapshot_id",
                            "target_version_id",
                            "prior_version_id",
                            "new_version_id",
                            "supersedes_id",
                            "supersedes_package_id",
                            "request_id",
                            "earlier_version_id",
                            "later_version_id",
                            "selected_version_id",
                        ):
                            continue
                        values[key] = current[parents[key]]
                    elif key in (
                        "created_by",
                        "actor",
                        "reviewer",
                        "reviewer_id",
                        "approved_by",
                        "requested_by",
                    ):
                        values[key] = current["users"]
                    elif key in (
                        "sha256",
                        "source_sha256",
                        "target_digest",
                        "material_digest",
                        "content_digest",
                        "result_digest",
                        "object_hash",
                        "source_hash",
                        "prev_hash",
                        "hash",
                    ):
                        values[key] = ("a" if label == "a" else "b") * 64
                    elif (
                        column.default is None
                        and column.server_default is None
                        and not column.nullable
                    ):
                        if isinstance(column.type, JSON):
                            values[key] = {}
                        elif isinstance(column.type, Boolean):
                            values[key] = False
                        elif isinstance(column.type, (Integer, Float)):
                            values[key] = 1
                        elif isinstance(column.type, DateTime):
                            values[key] = datetime.now(UTC)
                        else:
                            values[key] = "synthetic"
                if name == "users":
                    values.update(issuer="pg-test", subject=label, status="active")
                if name == "workspaces":
                    values.update(
                        name="Protected " + label, status="active", created_by=current["users"]
                    )
                if name in ("workspace_memberships", "case_memberships"):
                    values.update(role="case_lead", status="active")
                if name in ("assignments",):
                    values.update(target_type="claim", target_id=current["claims"])
                if name in (
                    "embeddings",
                    "evidence_links",
                    "retrieval_candidates",
                    "redaction_proposals",
                    "evidence_value_verifications",
                ):
                    values.update(target_type="region", target_id=current["regions"])
                if name == "integrity_bindings":
                    values.update(kind="snapshot", target_id=current["challenge_snapshots"])
                if name == "disclosure_bindings":
                    values.update(kind="package", target_id=current["export_packages"])
                if name == "original_artifacts":
                    values["object_key"] = "synthetic/" + label
                if name == "outbox_events":
                    values.update(
                        aggregate="fixture",
                        payload={
                            "workspace_id": current["workspaces"],
                            "case_id": current["cases"],
                            "audit_event_id": current["audit_events"],
                        },
                    )
                connection.execute(table.insert().values(**values))
                records[label][name] = values
            connection.execute(
                text(
                    "INSERT INTO artifact_scopes(workspace_id,case_id,artifact_id,created_by) "
                    "VALUES(:w,:c,:a,:u)"
                ),
                {
                    "w": current["workspaces"],
                    "c": current["cases"],
                    "a": current["original_artifacts"],
                    "u": current["users"],
                },
            )
    return {"ids": ids, "values": records}


def scope(pg: dict[str, Any], connection: Any, label: str = "a") -> str:
    ids = pg["rows"]["ids"][label]
    pid, xid = connection.execute(text("SELECT pg_backend_pid(),txid_current()")).one()
    with pg["control"].begin() as control:
        token = control.execute(
            text("SELECT ct_security.issue_scope(:w,:c,:u,:p,:x,false)"),
            {"w": ids["workspaces"], "c": ids["cases"], "u": ids["users"], "p": pid, "x": xid},
        ).scalar_one()
    connection.execute(text("SELECT set_config('civictrace.scope_token',:t,true)"), {"t": token})
    return str(token)


def test_real_migrations_and_repeat_check(pg: dict[str, Any]) -> None:
    one = migrate(pg["state_file"])
    two = migrate(pg["state_file"])
    assert one == two and one["before"]["pending"] == [] and one["schema_contract_version"] == 16
    assert len(one["before"]["applied"]) == 17
    with pg["owner"].connect() as owner:
        assert (
            owner.execute(
                text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
            ).scalar_one()
            == 80
        )
        for name, spec in CONTRACT.items():
            columns = set(spec["columns"])
            if name == "evidence_value_verifications":
                columns.add("text_span")
            assert {c["name"] for c in inspect(owner).get_columns(name)} == columns


def test_actual_restricted_role_and_ownership(pg: dict[str, Any]) -> None:
    with pg["runtime"].connect() as runtime:
        row = runtime.execute(
            text(
                "SELECT current_user,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,"
                "pg_has_role(current_user,'ct_owner','MEMBER') "
                "FROM pg_roles WHERE rolname=current_user"
            )
        ).one()
        assert row == ("ct_runtime", False, False, False, False, False)
        rows = runtime.execute(
            text(
                "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,r.rolname "
                "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
                "JOIN pg_roles r ON r.oid=c.relowner WHERE n.nspname='public' "
                "AND c.relkind='r' AND c.relname<>'schema_migrations'"
            )
        ).all()
        assert len(rows) == 79 and all(
            enabled and forced and role == "ct_owner" for _, enabled, forced, role in rows
        )


@pytest.mark.parametrize("table", sorted(CONTRACT))
def test_every_table_populated_and_tenant_select(pg: dict[str, Any], table: str) -> None:
    if table == "processing_profiles":
        with pg["runtime"].connect() as runtime:
            assert (
                runtime.execute(text("SELECT count(*) FROM processing_profiles")).scalar_one() == 1
            )
        return
    for label, foreign in (("a", "b"), ("b", "a")):
        with pg["runtime"].begin() as runtime:
            scope(pg, runtime, label)
            actual = set(runtime.execute(text(f'SELECT id FROM "{table}"')).scalars())  # noqa:S608 -- frozen table allowlist
            assert pg["rows"]["ids"][label][table] in actual
            assert pg["rows"]["ids"][foreign][table] not in actual
            assert (
                runtime.execute(
                    text(f'SELECT count(*) FROM "{table}" WHERE id=:id'),  # noqa:S608 -- frozen table allowlist
                    {"id": pg["rows"]["ids"][foreign][table]},
                ).scalar_one()
                == 0
            )


@pytest.mark.parametrize("table", sorted(set(CONTRACT) - {"processing_profiles"}))
def test_missing_context_returns_no_protected_rows(pg: dict[str, Any], table: str) -> None:
    with pg["runtime"].connect() as runtime:
        assert runtime.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one() == 0  # noqa:S608 -- frozen table allowlist


@pytest.mark.parametrize(
    "table",
    sorted(set(CONTRACT) - {"processing_profiles", "users", "original_artifacts", "outbox_events"}),
)
@pytest.mark.parametrize("operation", ["update", "delete", "insert"])
def test_every_protected_table_foreign_dml(pg: dict[str, Any], table: str, operation: str) -> None:
    with pg["runtime"].connect() as runtime:
        transaction = runtime.begin()
        scope(pg, runtime)
        try:
            if operation == "insert":
                row = copy.deepcopy(pg["rows"]["values"]["b"][table])
                row["id"] = identifier()
                target = register_models().metadata.tables[table]
                try:
                    runtime.execute(target.insert().values(**row))
                    runtime.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
                    pytest.fail("Foreign insert unexpectedly allowed: " + table)
                except DBAPIError:
                    pass
            else:
                query = (
                    f'UPDATE "{table}" SET id=id WHERE id=:id'  # noqa:S608 -- frozen table allowlist
                    if operation == "update"
                    else f'DELETE FROM "{table}" WHERE id=:id'  # noqa:S608 -- frozen table allowlist
                )
                try:
                    result = runtime.execute(text(query), {"id": pg["rows"]["ids"]["b"][table]})
                    assert result.rowcount == 0
                except DBAPIError as error:
                    assert getattr(error.orig, "sqlstate", None) in ("42501", "23514")
        finally:
            transaction.rollback()


def test_nonspoofable_context_and_pool_reuse(pg: dict[str, Any]) -> None:
    a = pg["rows"]["ids"]["a"]
    b = pg["rows"]["ids"]["b"]
    with pg["runtime"].begin() as runtime:
        backend = runtime.execute(text("SELECT pg_backend_pid()")).scalar_one()
        token = scope(pg, runtime)
        runtime.execute(
            text("SELECT set_config('app.workspace_id',:w,true),set_config('app.user_id',:u,true)"),
            {"w": b["workspaces"], "u": b["users"]},
        )
        assert set(runtime.execute(text("SELECT id FROM cases")).scalars()) == {a["cases"]}
    with pg["runtime"].begin() as runtime:
        assert runtime.execute(text("SELECT pg_backend_pid()")).scalar_one() == backend
        runtime.execute(text("SELECT set_config('civictrace.scope_token',:t,true)"), {"t": token})
        assert runtime.execute(text("SELECT count(*) FROM cases")).scalar_one() == 0
        scope(pg, runtime, "b")
        assert set(runtime.execute(text("SELECT id FROM cases")).scalars()) == {b["cases"]}
    with pg["runtime"].connect() as runtime:
        transaction = runtime.begin()
        scope(pg, runtime)
        try:
            runtime.execute(text("SELECT 1/0"))
        except DBAPIError:
            transaction.rollback()
        assert runtime.execute(text("SELECT count(*) FROM cases")).scalar_one() == 0


@pytest.mark.parametrize(
    "attack",
    [
        "SET ROLE ct_owner",
        "SET ROLE ct_identity",
        "SET ROLE ct_maintenance",
        "SET SESSION AUTHORIZATION ct_migrator",
        "ALTER TABLE cases DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE cases OWNER TO ct_runtime",
        "SELECT * FROM ct_security.context_grants",
        "CREATE FUNCTION public.bad() RETURNS int LANGUAGE sql AS 'SELECT 1'",
        "SELECT ct_security.issue_scope('','','',1,1,false)",
        "TRUNCATE audit_events",
    ],
)
def test_runtime_cannot_obtain_privileged_paths(pg: dict[str, Any], attack: str) -> None:
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        with pytest.raises(DBAPIError):
            runtime.execute(text(attack))


def test_cross_tenant_join_and_parent_substitution(pg: dict[str, Any]) -> None:
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        assert (
            runtime.execute(
                text("SELECT count(*) FROM claims a JOIN cases b ON a.workspace_id<>b.workspace_id")
            ).scalar_one()
            == 0
        )
        a = pg["rows"]["ids"]["a"]
        b = pg["rows"]["ids"]["b"]
        with pytest.raises(DBAPIError):
            runtime.execute(
                text(
                    "INSERT INTO claim_comments(id,workspace_id,case_id,claim_id,author,body,"
                    "created_at) "
                    "VALUES(:i,:w,:c,:claim,:u,'attack',now())"
                ),
                {
                    "i": identifier(),
                    "w": a["workspaces"],
                    "c": a["cases"],
                    "claim": b["claims"],
                    "u": a["users"],
                },
            )


def test_direct_write_requires_atomic_audit(pg: dict[str, Any]) -> None:
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        runtime.execute(text("UPDATE claims SET title='unaudited'"))
        with pytest.raises(DBAPIError):
            runtime.commit()
    with pg["runtime"].begin() as runtime:
        scope(pg, runtime)
        assert (
            runtime.execute(
                text("SELECT count(*) FROM claims WHERE title='unaudited'")
            ).scalar_one()
            == 0
        )


def test_sqlalchemy_transaction_context(
    pg: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from civictrace.infrastructure.db import session_factory
    from civictrace.infrastructure.postgres_context import set_scope

    monkeypatch.setenv(
        "CIVICTRACE_AUTH_DATABASE_URL",
        role_url(pg, "ct_identity").render_as_string(hide_password=False),
    )
    factory = session_factory(role_url(pg, "ct_runtime").render_as_string(hide_password=False))
    a = pg["rows"]["ids"]["a"]
    b = pg["rows"]["ids"]["b"]
    with factory() as session:
        set_scope(session, a["users"], a["workspaces"], a["cases"])
        assert session.execute(text("SELECT id FROM claims")).scalars().all() == [a["claims"]]
        session.commit()
        assert session.execute(text("SELECT count(*) FROM claims")).scalar_one() == 0
        session.rollback()
        set_scope(session, b["users"], b["workspaces"], b["cases"])
        assert session.execute(text("SELECT id FROM claims")).scalars().all() == [b["claims"]]
        session.rollback()
        assert session.execute(text("SELECT count(*) FROM claims")).scalar_one() == 0


def test_postgres_api_p1_workflow(
    pg: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from apps.api.deps import get_session
    from apps.api.main import app
    from civictrace.infrastructure.db import session_factory
    from tests import test_phase11_export as flow

    monkeypatch.setenv(
        "CIVICTRACE_AUTH_DATABASE_URL",
        role_url(pg, "ct_identity").render_as_string(hide_password=False),
    )
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path / "objects"))
    monkeypatch.setenv("CIVICTRACE_OCR", "heuristic")
    runtime = session_factory(role_url(pg, "ct_runtime").render_as_string(hide_password=False))
    # The old helper only uses this factory for identity-directory bootstrap,
    # exactly the separate production control-role purpose, never protected evidence.
    monkeypatch.setattr(
        flow, "TestingSession", sessionmaker(bind=pg["control"], expire_on_commit=False)
    )
    private = flow._configure_signing_key(monkeypatch)
    original = app.dependency_overrides[get_session]

    def override():
        with runtime() as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, raise_server_exceptions=True) as client:
            created = client.post(
                "/api/v1/workspaces", headers=flow.A, json={"name": "Real PG workflow"}
            )
            assert created.status_code == 201, created.text
            ws = created.json()["id"]
            case = client.post(
                f"/api/v1/workspaces/{ws}/cases",
                headers=flow.A,
                json={"title": "PG exact evidence"},
            )
            assert case.status_code == 201, case.text
            cid = case.json()["id"]
            flow._users(client, ws, cid)
            evidence = flow._approved(client, ws, cid)
            package = flow._request_approve(client, ws, cid, flow.A, flow.C, evidence["claim_id"])
            flow._build(client, ws, cid, flow.A, package)
            content = flow._download(client, ws, cid, flow.A, package)
            from civictrace.domain.package_integrity import verify_package_bytes

            assert verify_package_bytes(content, trust_policy=flow._trust_policy(private, ws))[
                "trusted"
            ]
            foreign = client.get(
                f"/api/v1/claims/{pg['rows']['ids']['b']['claims']}?workspace_id={pg['rows']['ids']['b']['workspaces']}",
                headers=flow.A,
            )
            assert foreign.status_code in (403, 404)
    finally:
        app.dependency_overrides[get_session] = original


def fresh_state(pg: dict[str, Any]) -> Path:
    state = copy.deepcopy(
        {
            k: v
            for k, v in pg.items()
            if k not in ("owner", "runtime", "control", "rows", "state_file")
        }
    )
    state["database"] = "ct_test_" + secrets.token_hex(8)
    with guarded_admin(state) as admin:
        admin.execute(
            sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(sql.Identifier(state["database"]))
        )
    path = Path(state["root"]) / ("state-" + state["database"] + ".json")
    path.write_text(json.dumps(state), encoding="utf8")
    return path


def test_sequenced_upgrade_and_rollback_recovery(
    pg: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import migrate_postgres as runner

    path = fresh_state(pg)
    before = migrate(path, True, stop_after="0012_phase11_export")
    assert len(before["after"]["applied"]) == 12 and len(before["after"]["pending"]) == 5
    assert len(migrate(path, True)["executed"]) == 5
    failed = fresh_state(pg)
    chain = runner.revisions()
    upgrade = chain[-1].upgrade

    def interrupted():
        upgrade()
        raise RuntimeError("simulated after transactional DDL")

    chain[-1].upgrade = interrupted
    with monkeypatch.context() as patch:
        patch.setattr(runner, "revisions", lambda: chain)
        with pytest.raises(RuntimeError):
            migrate(failed, True)
    check = migrate(failed)
    assert check["before"]["applied"] == [] and check["before"]["tables"] == 0
    assert len(migrate(failed, True)["executed"]) == 17


def test_partial_or_incompatible_schema_refused(pg: dict[str, Any]) -> None:
    path = fresh_state(pg)
    migrate(path, True, stop_after="0012_phase11_export")
    state = load_state(path)
    engine = create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE disclosure_bindings(partial text)"))
    for apply in (False, True):
        with pytest.raises(ValueError, match="Incompatible/partial"):
            migrate(path, apply)
    with engine.connect() as connection:
        assert len(connection.execute(text("SELECT revision FROM schema_migrations")).all()) == 12
    engine.dispose()


@pytest.mark.parametrize(
    "table", ["original_artifacts", "users", "outbox_events", "artifact_scopes"]
)
def test_special_resource_write_boundaries(pg: dict[str, Any], table: str) -> None:
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        if table == "artifact_scopes":
            with pytest.raises(DBAPIError):
                runtime.execute(
                    text(
                        "INSERT INTO artifact_scopes(workspace_id,case_id,artifact_id,created_by) "
                        "VALUES(:w,:c,:a,:u)"
                    ),
                    {
                        "w": pg["rows"]["ids"]["a"]["workspaces"],
                        "c": pg["rows"]["ids"]["a"]["cases"],
                        "a": pg["rows"]["ids"]["b"]["original_artifacts"],
                        "u": pg["rows"]["ids"]["a"]["users"],
                    },
                )
        else:
            foreign = pg["rows"]["ids"]["b"][table]
            try:
                changed = runtime.execute(
                    text(f'UPDATE "{table}" SET id=id WHERE id=:id'),  # noqa:S608 -- fixed allowlist
                    {"id": foreign},
                )
                assert changed.rowcount == 0
            except DBAPIError as error:
                assert getattr(error.orig, "sqlstate", None) == "42501"


@pytest.mark.parametrize(
    "table,column",
    [
        ("evidence_links", "source_version_id"),
        ("review_decisions", "claim_id"),
        ("evidence_value_verifications", "target_id"),
        ("disclosure_bindings", "target_id"),
        ("processing_jobs", "source_version_id"),
    ],
)
def test_forged_owned_row_foreign_parent(pg: dict[str, Any], table: str, column: str) -> None:
    values = copy.deepcopy(pg["rows"]["values"]["a"][table])
    values["id"] = identifier()
    target = {
        "target_id": "regions" if table == "evidence_value_verifications" else "export_packages"
    }.get(column, CONTRACT[table]["parents"].get(column))
    values[column] = pg["rows"]["ids"]["b"][target]
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        with pytest.raises(DBAPIError) as error:
            runtime.execute(register_models().metadata.tables[table].insert().values(**values))
        assert getattr(error.value.orig, "sqlstate", None) in ("23514", "42501")


def test_token_from_other_backend_is_not_authority(pg: dict[str, Any]) -> None:
    second = create_engine(role_url(pg, "ct_runtime"))
    try:
        with pg["runtime"].connect() as first, second.connect() as other:
            scope(pg, first, "a")
            borrowed = scope(pg, other, "b")
            first.execute(
                text("SELECT set_config('civictrace.scope_token',:t,true)"), {"t": borrowed}
            )
            assert first.execute(text("SELECT count(*) FROM cases")).scalar_one() == 0
    finally:
        second.dispose()


def test_savepoint_and_rollback_do_not_promote_scope(
    pg: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from civictrace.infrastructure.db import session_factory
    from civictrace.infrastructure.postgres_context import set_scope

    monkeypatch.setenv(
        "CIVICTRACE_AUTH_DATABASE_URL",
        role_url(pg, "ct_identity").render_as_string(hide_password=False),
    )
    with session_factory(
        role_url(pg, "ct_runtime").render_as_string(hide_password=False)
    )() as session:
        a = pg["rows"]["ids"]["a"]
        set_scope(session, a["users"], a["workspaces"], a["cases"])
        nested = session.begin_nested()
        session.execute(text("SELECT 1"))
        nested.rollback()
        assert session.execute(text("SELECT id FROM cases")).scalars().all() == [a["cases"]]
        session.commit()
        assert session.execute(text("SELECT count(*) FROM cases")).scalar_one() == 0


@pytest.mark.parametrize("wid", ["garbage", "-" * 36])
def test_malformed_or_unauthorized_context_refused_by_issuer(pg: dict[str, Any], wid: str) -> None:
    a = pg["rows"]["ids"]["a"]
    with pg["control"].begin() as control:
        with pytest.raises(DBAPIError):
            control.execute(
                text("SELECT ct_security.issue_scope(:w,'',:u,1,1,true)"),
                {"w": wid, "u": a["users"]},
            )


@pytest.mark.parametrize(
    "table",
    [
        "audit_events",
        "claim_versions",
        "computations",
        "review_decisions",
        "corrections",
        "retractions",
        "coverage_history",
        "evidence_value_verifications",
        "integrity_bindings",
        "disclosure_bindings",
    ],
)
def test_own_history_cannot_be_rewritten(pg: dict[str, Any], table: str) -> None:
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        with pytest.raises(DBAPIError) as error:
            runtime.execute(
                text(f'UPDATE "{table}" SET id=id WHERE id=:i'),  # noqa:S608 -- fixed history allowlist
                {"i": pg["rows"]["ids"]["a"][table]},
            )
        assert getattr(error.value.orig, "sqlstate", None) == "23514"


def test_control_role_is_not_a_content_reader(pg: dict[str, Any]) -> None:
    with pg["control"].connect() as control:
        with pytest.raises(DBAPIError):
            control.execute(text("SELECT title FROM cases"))
    with pg["runtime"].connect() as runtime:
        with pytest.raises(DBAPIError):
            runtime.execute(
                text("SELECT ct_security.job_binding(:j)"),
                {"j": pg["rows"]["ids"]["b"]["processing_jobs"]},
            )


def test_elevated_credentials_masked_with_set_role_are_refused(pg: dict[str, Any]) -> None:
    from civictrace.domain.integrity import IntegrityError
    from civictrace.infrastructure.db import session_factory

    url = (
        role_url(pg, "ct_runtime")
        .set(
            username=pg["admin_user"],
            password=pg["admin_password"],
            query={"options": "-c role=ct_runtime"},
        )
        .render_as_string(hide_password=False)
    )
    with (
        session_factory(url)() as session,
        pytest.raises(IntegrityError, match="restricted runtime"),
    ):
        session.execute(text("SELECT 1"))


def test_unbound_outbox_is_not_accepted(pg: dict[str, Any]) -> None:
    with pg["runtime"].connect() as runtime:
        scope(pg, runtime)
        with pytest.raises(DBAPIError):
            runtime.execute(
                text(
                    "INSERT INTO outbox_events(id,aggregate,payload,created_at) "
                    "VALUES(:i,'bad',CAST(:p AS jsonb),now())"
                ),
                {
                    "i": identifier(),
                    "p": json.dumps(
                        {
                            "workspace_id": pg["rows"]["ids"]["a"]["workspaces"],
                            "case_id": pg["rows"]["ids"]["a"]["cases"],
                            "audit_event_id": pg["rows"]["ids"]["b"]["audit_events"],
                        }
                    ),
                },
            )


def test_populated_baseline_history_survives_upgrade(pg: dict[str, Any]) -> None:
    from civictrace.domain.audit import event_hash, genesis_hash

    path = fresh_state(pg)
    migrate(path, True, stop_after="0014_secure_disclosure")
    state = load_state(path)
    owner = create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )
    user, workspace, audit, outbox = identifier(), identifier(), identifier(), identifier()
    instant = datetime.now(UTC)
    digest = event_hash(
        genesis_hash(workspace),
        workspace,
        user,
        "historical.fixture",
        "workspace",
        workspace,
        instant.isoformat(),
        {},
        {},
    )
    with owner.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users(id,issuer,subject,display_name,status,created_at) "
                "VALUES(:u,'historical','same','same','active',:ts)"
            ),
            {"u": user, "ts": instant},
        )
        connection.execute(
            text(
                "INSERT INTO workspaces(id,name,created_at,created_by) "
                "VALUES(:w,'Historical unchanged',:ts,:u)"
            ),
            {"w": workspace, "ts": instant, "u": user},
        )
        connection.execute(
            text(
                "INSERT INTO audit_events(id,workspace_id,actor,action,object_type,"
                "object_id,timestamp,prev_hash,hash) "
                "VALUES(:i,:w,:u,'historical.fixture','workspace',:w,:ts,:p,:h)"
            ),
            {
                "i": audit,
                "w": workspace,
                "u": user,
                "ts": instant,
                "p": genesis_hash(workspace),
                "h": digest,
            },
        )
        connection.execute(
            text(
                "INSERT INTO outbox_events(id,aggregate,payload,created_at) "
                "VALUES(CAST(:i AS uuid),'workspace',CAST(:p AS jsonb),:ts)"
            ),
            {
                "i": outbox,
                "p": json.dumps({"action": "historical.fixture", "object_id": workspace}),
                "ts": instant,
            },
        )
        before = (
            connection.execute(text("SELECT * FROM audit_events WHERE id=:i"), {"i": audit})
            .mappings()
            .one()
        )
    assert migrate(path, True)["executed"] == [
        "0015_postgres_tenant_security",
        "0016_audit_context_integrity",
        "0017_evidence_text_spans",
    ]
    with owner.connect() as connection:
        assert dict(
            connection.execute(text("SELECT * FROM audit_events WHERE id=:i"), {"i": audit})
            .mappings()
            .one()
        ) == dict(before)
        assert connection.execute(text("SELECT id FROM outbox_events")).scalar_one() == outbox
        assert (
            connection.execute(text("SELECT payload->>'object_id' FROM outbox_events")).scalar_one()
            == workspace
        )
    owner.dispose()


def test_legacy_null_diagnostic_never_repairs_history(pg: dict[str, Any]) -> None:
    path = fresh_state(pg)
    migrate(path, True, stop_after="0014_secure_disclosure")
    state = load_state(path)
    owner = create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )
    with owner.begin() as connection:
        connection.execute(
            text("INSERT INTO workspaces(id,name,created_at) VALUES(:i,'Preserve NULL',NULL)"),
            {"i": identifier()},
        )
    with pytest.raises(ValueError, match="remediation"):
        migrate(path)
    with pytest.raises(ValueError, match="NULL"):
        migrate(path, True)
    with owner.connect() as connection:
        assert connection.execute(text("SELECT created_at IS NULL FROM workspaces")).scalar_one()
        assert len(connection.execute(text("SELECT revision FROM schema_migrations")).all()) == 14
    owner.dispose()


def test_real_postgres_worker_bound_job(
    pg: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from fastapi.testclient import TestClient

    from apps.api.deps import get_session
    from apps.api.main import app
    from civictrace.application.job_execution import ProcessingService, execute_persisted_job
    from civictrace.infrastructure.db import session_factory
    from civictrace.infrastructure.storage import default_store
    from tests.test_phase11_export import AMEND_PDF, A

    monkeypatch.setenv(
        "CIVICTRACE_AUTH_DATABASE_URL",
        role_url(pg, "ct_identity").render_as_string(hide_password=False),
    )
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path / "worker-store"))
    monkeypatch.setenv("CIVICTRACE_OCR", "heuristic")
    factory = session_factory(role_url(pg, "ct_runtime").render_as_string(hide_password=False))

    def override():
        with factory() as session:
            yield session

    original = app.dependency_overrides[get_session]
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, raise_server_exceptions=True) as client:
            ws = client.post(
                "/api/v1/workspaces", headers=A, json={"name": "Bound worker PG"}
            ).json()["id"]
            case = client.post(
                f"/api/v1/workspaces/{ws}/cases", headers=A, json={"title": "Worker PG"}
            ).json()["id"]
            scope_query = f"workspace_id={ws}&case_id={case}"
            created = client.post(
                f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
                headers=A,
                json={
                    "filename": "worker.pdf",
                    "declared_mime": "application/pdf",
                    "declared_size": len(AMEND_PDF),
                    "idempotency_key": identifier(),
                    "source_type": "uploaded",
                    "access_basis": "synthetic test",
                },
            )
            assert created.status_code == 201, created.text
            upload = created.json()["session_id"]
            assert (
                client.put(
                    f"/api/v1/upload-sessions/{upload}/bytes?{scope_query}",
                    headers=A,
                    content=AMEND_PDF,
                ).status_code
                == 200
            )
            final = client.post(
                f"/api/v1/upload-sessions/{upload}/finalize?{scope_query}", headers=A, json={}
            )
            assert final.status_code == 200, final.text
        with factory() as session:
            run = execute_persisted_job(
                session, ProcessingService(), final.json()["job_id"], default_store()
            )
            assert run.state == "succeeded"
            assert session.execute(text("SELECT count(*) FROM processing_jobs")).scalar_one() == 0
    finally:
        app.dependency_overrides[get_session] = original


def test_applied_security_fingerprint_drift_is_refused(pg: dict[str, Any]) -> None:
    with pg["owner"].begin() as owner:
        original = owner.execute(text("SELECT fingerprint FROM ct_security.contract")).scalar_one()
        owner.execute(text("UPDATE ct_security.contract SET fingerprint='changed'"))
    try:
        with pytest.raises(ValueError, match="frozen source contract"):
            migrate(pg["state_file"])
    finally:
        with pg["owner"].begin() as owner:
            owner.execute(text("UPDATE ct_security.contract SET fingerprint=:h"), {"h": original})


def test_maintenance_role_is_column_limited_and_separate(pg: dict[str, Any]) -> None:
    maintenance = create_engine(role_url(pg, "ct_maintenance"))
    try:
        with maintenance.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM outbox_events")).scalar_one() >= 2
            with pytest.raises(DBAPIError):
                connection.execute(text("SELECT title FROM claims"))
        with maintenance.connect() as connection:
            with pytest.raises(DBAPIError):
                connection.execute(text("UPDATE processing_jobs SET progress='{}'"))
        with pg["runtime"].connect() as runtime:
            assert not runtime.execute(
                text(
                    "SELECT pg_has_role(current_user,'ct_identity','MEMBER') OR "
                    "pg_has_role(current_user,'ct_maintenance','MEMBER')"
                )
            ).scalar_one()
    finally:
        maintenance.dispose()
