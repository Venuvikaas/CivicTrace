"""Independent-session command races on file SQLite and real restricted PostgreSQL."""

from __future__ import annotations

import copy
import json
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from civictrace.application import cases, claims
from civictrace.application.authz import ActorContext
from civictrace.domain.identity import CaseScope, DomainError
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_claims import Claim
from civictrace.infrastructure.models_identity import (
    AuditEvent,
    Case,
    CaseMembership,
    OutboxEvent,
    User,
)
from civictrace.infrastructure.postgres_context import set_scope
from scripts.disposable_postgres import guarded_admin, load_state, role_url
from scripts.local_dev import register_models
from scripts.migrate_postgres import migrate


@pytest.fixture(scope="module", params=["sqlite", "postgres"])
def database(request, tmp_path_factory):
    patch = pytest.MonkeyPatch()
    if request.param == "sqlite":
        path = tmp_path_factory.mktemp("command-db") / "commands.sqlite3"
        owner = create_engine(
            f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False, "timeout": 15}
        )
        register_models().metadata.create_all(owner)
        factory = sessionmaker(bind=owner, expire_on_commit=False)
    else:
        supplied = os.environ.get("CIVICTRACE_POSTGRES_TEST_STATE")
        if not supplied:
            pytest.skip("Explicit guarded PostgreSQL state required; not an executed PG gate")
        state = copy.deepcopy(load_state(Path(supplied)))
        with guarded_admin(state) as admin:
            state["database"] = "ct_test_" + secrets.token_hex(8)
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER ct_owner").format(
                    sql.Identifier(state["database"])
                )
            )
        path = Path(state["root"]) / (state["database"] + "-commands.json")
        path.write_text(json.dumps(state), encoding="utf8")
        migrate(path, True)
        owner = create_engine(
            role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
        )
        patch.setenv(
            "CIVICTRACE_AUTH_DATABASE_URL",
            role_url(state, "ct_identity").render_as_string(hide_password=False),
        )
        from civictrace.infrastructure.db import session_factory

        factory = session_factory(
            role_url(state, "ct_runtime").render_as_string(hide_password=False)
        )
    try:
        yield {"owner": owner, "factory": factory, "backend": request.param}
    finally:
        factory.kw["bind"].dispose()
        owner.dispose()
        patch.undo()


@pytest.fixture
def world(database):
    actor, target = str(uuid4()), str(uuid4())
    with Session(database["owner"]) as session:
        session.add_all(
            [
                User(id=actor, issuer="transaction-test", subject=actor),
                User(id=target, issuer="transaction-test", subject=target),
            ]
        )
        session.commit()
    with database["factory"]() as session:
        session.info["ct_request_actor"] = actor
        set_scope(session, actor)
        workspace = cases.create_workspace(session, actor, "Disposable transaction test")
        wid = workspace.id
        case = cases.create_case(session, ActorContext(actor, wid), CaseScope(title="Initial case"))
        cid = case.id
        cases.set_membership(
            session, ActorContext(actor, wid, cid), cid, target, "investigator", "active"
        )

    @contextmanager
    def connect(user=actor):
        with database["factory"]() as session:
            session.info["ct_request_actor"] = user
            set_scope(session, user, wid, cid)
            yield session

    return {
        **database,
        "actor": actor,
        "target": target,
        "workspace": wid,
        "case": cid,
        "ctx": ActorContext(actor, wid, cid),
        "connect": connect,
    }


def counts(session, world):
    return (
        session.query(Case).filter_by(workspace_id=world["workspace"]).count(),
        session.query(AuditEvent).filter_by(workspace_id=world["workspace"]).count(),
        session.query(OutboxEvent).count(),
    )


def test_cached_case_cannot_overwrite_newer_committed_version(world):
    with world["connect"]() as stale:
        cached = stale.get(Case, world["case"])
        assert cached.version_no == 1
        stale.commit()
        with world["connect"]() as winner:
            cases.update_case(winner, world["ctx"], world["case"], {"title": "Winner"}, 1)
        with pytest.raises(cases._Conflict):
            cases.update_case(stale, world["ctx"], world["case"], {"title": "Stale overwrite"}, 1)
        stale.commit()  # Catching a failed command must not make partial state committable.
    with world["connect"]() as check:
        row = check.get(Case, world["case"])
        assert (row.title, row.version_no) == ("Winner", 2)


def test_parallel_case_edits_have_one_winner_and_one_conflict(world):
    barrier = Barrier(2)

    def edit(title):
        with world["connect"]() as session:
            cached = session.get(Case, world["case"])
            assert cached.version_no == 1
            session.commit()
            barrier.wait(timeout=10)
            try:
                cases.update_case(session, world["ctx"], world["case"], {"title": title}, 1)
                return "ok"
            except cases._Conflict:
                session.commit()
                return "conflict"
            except IntegrityError as error:
                assert error.code == "state_conflict" and error.status == 409
                session.commit()
                return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(edit, name) for name in ("First", "Second")]
        assert sorted(future.result(timeout=30) for future in futures) == ["conflict", "ok"]
    with world["connect"]() as check:
        assert check.get(Case, world["case"]).version_no == 2
        assert (
            check.query(AuditEvent)
            .filter_by(workspace_id=world["workspace"], action="case.update")
            .count()
            == 1
        )


@pytest.mark.parametrize("operation", ["create_case", "update_case", "membership"])
def test_audit_failure_rolls_back_entire_case_command(world, monkeypatch, operation):
    with world["connect"]() as check:
        before = counts(check, world)

    def fail(*args, **kwargs):
        raise RuntimeError("injected command audit failure")

    with world["connect"]() as session:
        with monkeypatch.context() as patch:
            patch.setattr(cases, "_audit", fail)
            with pytest.raises(RuntimeError, match="injected command audit failure"):
                if operation == "create_case":
                    cases.create_case(
                        session,
                        ActorContext(world["actor"], world["workspace"]),
                        CaseScope(title="Must roll back"),
                    )
                elif operation == "update_case":
                    cases.update_case(
                        session, world["ctx"], world["case"], {"title": "Must roll back"}, 1
                    )
                else:
                    cases.set_membership(
                        session,
                        world["ctx"],
                        world["case"],
                        world["target"],
                        "investigator",
                        "revoked",
                    )
        session.commit()
    with world["connect"]() as check:
        assert counts(check, world) == before
        assert check.get(Case, world["case"]).title == "Initial case"
        assert (
            check.query(CaseMembership)
            .filter_by(case_id=world["case"], user_id=world["target"])
            .one()
            .status
            == "active"
        )


def test_cached_claim_edit_rejects_obsolete_version(world):
    with world["connect"]() as setup:
        claims.seed_pack(setup, world["ctx"])
        claim = claims.create_claim(
            setup,
            world["ctx"],
            template_key="quantity-variance-v1",
            title="Quantity review",
            wording="Potential quantity variance.",
            assertion={
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200",
                "invoiced_quantity": "1260",
                "unit": "m",
            },
        )
        claim_id = claim.id
    with world["connect"]() as stale:
        cached = stale.get(Claim, claim_id)
        assert cached.version_no == 1
        stale.commit()
        with world["connect"]() as winner:
            claims.edit_claim(
                winner,
                world["ctx"],
                claim_id,
                expected_version_no=1,
                wording="Updated quantity review.",
                reason="New material",
            )
        with pytest.raises(cases._Conflict):
            claims.edit_claim(
                stale,
                world["ctx"],
                claim_id,
                expected_version_no=1,
                wording="Stale wording.",
                reason="Must conflict",
            )
        stale.commit()


def test_revoked_grant_is_rechecked_with_a_reused_session(world):
    ctx = ActorContext(world["target"], world["workspace"], world["case"])
    with world["connect"](world["target"]) as stale:
        cached = stale.get(Case, world["case"])
        stale.commit()
        with world["connect"]() as revoker:
            cases.set_membership(
                revoker, world["ctx"], world["case"], world["target"], "investigator", "revoked"
            )
        with pytest.raises((DomainError, IntegrityError)):
            cases.update_case(
                stale, ctx, world["case"], {"title": "Revoked edit"}, cached.version_no
            )
        stale.commit()
    with world["connect"]() as check:
        assert check.get(Case, world["case"]).title == "Initial case"


def test_revocation_wins_before_a_waiting_writer_acquires_guard(world):
    from threading import Event, current_thread

    from sqlalchemy import event

    from civictrace.application.transactions import lock_workspace

    waiting = Event()
    engine = world["factory"].kw["bind"]

    def observe(connection, cursor, statement, parameters, context, many):
        if current_thread().name.startswith(
            "revoked-writer"
        ) and statement.lstrip().upper().startswith("UPDATE WORKSPACES"):
            waiting.set()

    def write():
        with world["connect"](world["target"]) as session:
            cached = session.get(Case, world["case"])
            assert cached.title == "Initial case"
            ctx = ActorContext(world["target"], world["workspace"], world["case"])
            try:
                cases.update_case(session, ctx, world["case"], {"title": "Revoked waiting edit"}, 1)
            except (DomainError, IntegrityError):
                session.commit()
                return "denied"
            return "unexpected success"

    event.listen(engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="revoked-writer") as pool:
            with world["connect"]() as revoker:
                lock_workspace(revoker, world["workspace"])
                future = pool.submit(write)
                assert waiting.wait(timeout=10), "Writer never reached the actual database guard"
                cases.set_membership(
                    revoker, world["ctx"], world["case"], world["target"], "investigator", "revoked"
                )
            assert future.result(timeout=15) == "denied"
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    with world["connect"]() as check:
        row = check.get(Case, world["case"])
        assert (row.title, row.version_no) == ("Initial case", 1)
        assert (
            check.query(AuditEvent)
            .filter_by(workspace_id=world["workspace"], actor=world["target"], action="case.update")
            .count()
            == 0
        )


def test_workspace_bootstrap_audit_failure_leaves_no_workspace_or_grant(world, monkeypatch):
    from civictrace.infrastructure.models_identity import Workspace, WorkspaceMembership

    name = "Failed workspace " + str(uuid4())

    def fail(*args, **kwargs):
        raise RuntimeError("injected bootstrap audit failure")

    with world["factory"]() as session:
        session.info["ct_request_actor"] = world["actor"]
        set_scope(session, world["actor"])
        with monkeypatch.context() as patch:
            patch.setattr(cases, "_audit", fail)
            with pytest.raises(RuntimeError, match="injected bootstrap audit failure"):
                cases.create_workspace(session, world["actor"], name)
        session.commit()
    with Session(world["owner"]) as check:
        assert check.query(Workspace).filter_by(name=name).count() == 0
        assert (
            check.query(WorkspaceMembership)
            .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
            .filter(Workspace.name == name)
            .count()
            == 0
        )


def test_writer_holding_guard_finishes_before_revocation(world):
    from threading import Event, current_thread

    from sqlalchemy import event

    from civictrace.application.transactions import lock_workspace

    waiting = Event()
    engine = world["factory"].kw["bind"]

    def observe(connection, cursor, statement, parameters, context, many):
        if current_thread().name.startswith(
            "waiting-revoker"
        ) and statement.lstrip().upper().startswith("UPDATE WORKSPACES"):
            waiting.set()

    def revoke():
        with world["connect"]() as session:
            cases.set_membership(
                session, world["ctx"], world["case"], world["target"], "investigator", "revoked"
            )

    ctx = ActorContext(world["target"], world["workspace"], world["case"])
    event.listen(engine, "before_cursor_execute", observe)
    try:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="waiting-revoker") as pool:
            with world["connect"](world["target"]) as writer:
                lock_workspace(writer, world["workspace"])
                future = pool.submit(revoke)
                assert waiting.wait(timeout=10), "Revoker never reached the actual database guard"
                cases.update_case(writer, ctx, world["case"], {"title": "Authorized first"}, 1)
            future.result(timeout=15)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    with world["connect"]() as check:
        row = check.get(Case, world["case"])
        assert (row.title, row.version_no) == ("Authorized first", 2)
        assert (
            check.query(CaseMembership)
            .filter_by(case_id=world["case"], user_id=world["target"])
            .one()
            .status
            == "revoked"
        )
        assert (
            check.query(AuditEvent)
            .filter_by(workspace_id=world["workspace"], actor=world["target"], action="case.update")
            .count()
            == 1
        )
    with world["factory"]() as denied:
        denied.info["ct_request_actor"] = world["target"]
        set_scope(denied, world["target"])
        with pytest.raises((DomainError, IntegrityError)):
            cases.update_case(denied, ctx, world["case"], {"title": "After revocation"}, 2)
