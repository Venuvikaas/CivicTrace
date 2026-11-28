"""Exact-material review and export gates, using disposable databases only."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from apps.api.deps import get_session
from apps.api.main import app
from civictrace.application import export as export_app
from civictrace.application import review as review_app
from civictrace.application.authz import ActorContext
from civictrace.application.integrity import binding, facts, material_hash
from civictrace.application.review import (
    ReviewError,
    approve_export,
    challenge_decide,
    full_gates,
    get_policy,
    review_eligibility,
    snapshot_freshness,
)
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_claims import Claim, ClaimVersion, EvidenceLink
from civictrace.infrastructure.models_control import ControllingSourceDecision
from civictrace.infrastructure.models_disclosure import DisclosureBinding
from civictrace.infrastructure.models_export import ExportPackage
from civictrace.infrastructure.models_identity import AuditEvent, Base, Case, CaseMembership, User
from civictrace.infrastructure.models_integrity import IntegrityBinding
from civictrace.infrastructure.models_processing import Region
from civictrace.infrastructure.models_reconcile import Computation
from civictrace.infrastructure.models_review import (
    ApprovalPolicy,
    ChallengeSnapshot,
    ReviewDecision,
)
from tests import test_phase10_review as p10
from tests.conftest import headers_for

D = headers_for("dave-p1")
E = headers_for("editor-p1")


@pytest.fixture()
def world(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'review.sqlite').as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def session_override():  # type: ignore[no-untyped-def]
        with sessions() as session:
            yield session

    previous = app.dependency_overrides[get_session]
    app.dependency_overrides[get_session] = session_override
    monkeypatch.setattr(p10, "TestingSession", sessions)
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path / "objects"))
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            ws, case = p10._bootstrap(client, p10.A, "P1 disposable review")
            p10._users(client, ws, case)
            for headers, subject, role in (
                (D, "dave-p1", "reviewer"),
                (E, "editor-p1", "workspace_admin"),
            ):
                client.post("/api/v1/workspaces", json={"name": subject}, headers=headers)
                with sessions() as session:
                    user_id = session.query(User).filter_by(subject=subject).one().id
                added = client.post(
                    f"/api/v1/cases/{case}/members?workspace_id={ws}",
                    json={"user_id": user_id, "role": role, "status": "active"},
                    headers=p10.A,
                )
                assert added.status_code == 201, added.text
            with sessions() as session:
                users = {user.subject: user.id for user in session.query(User)}
            yield SimpleNamespace(
                client=client,
                ws=ws,
                case=case,
                sessions=sessions,
                engine=engine,
                users=users,
            )
    finally:
        app.dependency_overrides[get_session] = previous
        engine.dispose()


def _url(world, path):  # type: ignore[no-untyped-def]
    return f"/api/v1/{path}?workspace_id={world.ws}&case_id={world.case}"


def _ctx(world, subject="bob-p10"):  # type: ignore[no-untyped-def]
    return ActorContext(world.users[subject], world.ws, world.case)


def _ready(world):  # type: ignore[no-untyped-def]
    return p10._ready(world.client, world.ws, world.case)


def _prepare(world, ids):  # type: ignore[no-untyped-def]
    response = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/challenge/prepare"),
        headers=p10.B,
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _wording(world, ids):  # type: ignore[no-untyped-def]
    response = world.client.post(
        _url(world, f"claim-versions/{ids['version_id']}/wording-approval"),
        json={"reason": "neutral and limited to this exact material"},
        headers=p10.B,
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _decide(world, snapshot_id, headers=p10.B):  # type: ignore[no-untyped-def]
    return world.client.post(
        _url(world, f"challenge/{snapshot_id}/decide"),
        json={"decision": "challenge_approved", "reason": "independent exact-material check"},
        headers=headers,
    )


def _reviewed(world, ids):  # type: ignore[no-untyped-def]
    snapshot = _prepare(world, ids)
    _wording(world, ids)
    response = _decide(world, snapshot)
    assert response.status_code == 200, response.text
    return snapshot


def _approved(world, ids):  # type: ignore[no-untyped-def]
    snapshot = _reviewed(world, ids)
    response = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/approve-export"),
        json={"reason": "independent disclosure decision"},
        headers=p10.C,
    )
    assert response.status_code == 200, response.text
    return snapshot


def test_policy_read_is_pure_and_scoped(world):  # type: ignore[no-untyped-def]
    with world.sessions() as session:
        before = session.query(AuditEvent).count()
        commits = []
        event.listen(session, "after_commit", lambda _: commits.append(True))
        assert get_policy(session, _ctx(world))["min_reviewers"] == 1
        assert session.query(ApprovalPolicy).count() == 0
        assert session.query(AuditEvent).count() == before
        assert commits == []
        with pytest.raises(IntegrityError) as error:
            get_policy(session, ActorContext(world.users["bob-p10"], "wrong-ws", world.case))
        assert error.value.status == 404


@pytest.mark.parametrize("value", [True, False, 0, 33, 1.0, "2", None])
def test_policy_minimum_strict_and_atomic(world, value):  # type: ignore[no-untyped-def]
    response = world.client.put(
        _url(world, f"cases/{world.case}/approval-policy"),
        json={"policy": {"min_reviewers": value}},
        headers=p10.A,
    )
    assert response.status_code == 422, response.text
    with world.sessions() as session:
        assert session.query(ApprovalPolicy).count() == 0


@pytest.mark.parametrize("field", ["independent_challenge", "require_wording_approval"])
def test_policy_booleans_are_strict(world, field):  # type: ignore[no-untyped-def]
    response = world.client.put(
        _url(world, f"cases/{world.case}/approval-policy"),
        json={"policy": {field: "false"}},
        headers=p10.A,
    )
    assert response.status_code == 422, response.text


def test_distinct_quorum_duplicate_conflict_and_immutable_binding(world):  # type: ignore[no-untyped-def]
    response = world.client.put(
        _url(world, f"cases/{world.case}/approval-policy"),
        json={"policy": {"min_reviewers": 2}},
        headers=p10.A,
    )
    assert response.status_code == 200, response.text
    ids = _ready(world)
    snapshot = _prepare(world, ids)
    assert _prepare(world, ids) == snapshot
    _wording(world, ids)
    with world.sessions() as session:
        frozen = deepcopy(binding(session, _ctx(world), "snapshot", snapshot).payload)
    assert _decide(world, snapshot).status_code == 200
    duplicate = _decide(world, snapshot)
    assert duplicate.status_code == 409, duplicate.text
    with world.sessions() as session:
        assert session.get(Claim, ids["claim_id"]).state == "ready_for_challenge"
        assert session.get(ChallengeSnapshot, snapshot).status == "active"
        assert binding(session, _ctx(world), "snapshot", snapshot).payload == frozen
        assert snapshot_freshness(session, _ctx(world), session.get(ChallengeSnapshot, snapshot))[0]
        assert review_eligibility(session, _ctx(world), ids["claim_id"])
    assert _decide(world, snapshot, D).status_code == 200
    with world.sessions() as session:
        assert session.get(Claim, ids["claim_id"]).state == "reviewed"
        assert session.get(ChallengeSnapshot, snapshot).status == "decided"
        assert review_eligibility(session, _ctx(world), ids["claim_id"]) == []
        assert binding(session, _ctx(world), "snapshot", snapshot).payload == frozen


def test_current_version_editor_cannot_self_challenge_or_export_approve(world):  # type: ignore[no-untyped-def]
    ids = p10._ready(world.client, world.ws, world.case, editor_headers=E)
    snapshot = _prepare(world, ids)
    _wording(world, ids)
    self_review = _decide(world, snapshot, E)
    assert self_review.status_code == 403, self_review.text
    assert self_review.json()["code"] == "self_review"
    assert _decide(world, snapshot).status_code == 200
    self_export = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/approve-export"),
        json={"reason": "editor tries export approval"},
        headers=E,
    )
    assert self_export.status_code == 403, self_export.text
    assert self_export.json()["code"] == "self_approval"
    with world.sessions() as session:
        assert session.get(ClaimVersion, ids["version_id"]).created_by == world.users["editor-p1"]
        assert session.get(Claim, ids["claim_id"]).state == "reviewed"


@pytest.mark.parametrize("route", ["alternatives", "disputes", "decisions"])
def test_list_routes_reject_cross_case_and_workspace(world, route):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    other = world.client.post(
        f"/api/v1/workspaces/{world.ws}/cases",
        json={"title": "other", "access_basis": "public"},
        headers=p10.A,
    ).json()["id"]
    response = world.client.get(
        f"/api/v1/claims/{ids['claim_id']}/{route}?workspace_id={world.ws}&case_id={other}",
        headers=p10.A,
    )
    assert response.status_code == 404, response.text
    response = world.client.get(
        f"/api/v1/claims/{ids['claim_id']}/{route}?workspace_id=wrong&case_id={world.case}",
        headers=p10.A,
    )
    assert response.status_code == 404, response.text


def test_no_active_grant_and_revoked_reviewer_cannot_supply_quorum(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    snapshot = _reviewed(world, ids)
    with world.sessions() as session:
        session.query(CaseMembership).filter_by(
            user_id=world.users["bob-p10"],
            case_id=world.case,
        ).one().status = "revoked"
        session.commit()
    response = _decide(world, snapshot)
    assert response.status_code in (403, 404), response.text
    with world.sessions() as session:
        reasons = review_eligibility(session, _ctx(world, "dave-p1"), ids["claim_id"])
        assert any("quorum" in reason for reason in reasons)


@pytest.mark.parametrize(
    "change",
    ["policy", "link", "control", "requirement", "disclosure", "corpus", "wording"],
)
def test_material_change_revokes_approved_authority_preserving_history(world, change):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    snapshot = _approved(world, ids)
    with world.sessions() as session:
        decisions = [
            facts(row)
            for row in session.query(ReviewDecision)
            .filter_by(
                claim_id=ids["claim_id"],
            )
            .order_by(ReviewDecision.id)
        ]
        proofs = [
            facts(row)
            for row in session.query(IntegrityBinding)
            .filter_by(
                claim_id=ids["claim_id"],
                kind="decision",
            )
            .order_by(IntegrityBinding.id)
        ]
        if change == "link":
            session.get(EvidenceLink, ids["links"][0]).status = "rejected"
        elif change == "control":
            session.query(ControllingSourceDecision).filter_by(
                claim_id=ids["claim_id"],
                input_role="permitted",
            ).one().status = "cleared"
        elif change == "requirement":
            from civictrace.infrastructure.models_claims import EvidenceRequirement

            requirement = (
                session.query(EvidenceRequirement).filter_by(claim_id=ids["claim_id"]).first()
            )
            requirement.required = False
        elif change == "disclosure":
            session.get(Case, world.case).disclosure_status = "restricted"
        elif change == "corpus":
            from civictrace.infrastructure.models_corpus import Source

            source = session.query(Source).filter_by(case_id=world.case).first()
            source.access_basis = "updated basis"
        session.commit()
    if change == "policy":
        changed = world.client.put(
            _url(world, f"cases/{world.case}/approval-policy"),
            json={"policy": {"min_reviewers": 2}},
            headers=p10.A,
        )
        assert changed.status_code == 200, changed.text
    elif change == "wording":
        changed = world.client.post(
            _url(world, f"claims/{ids['claim_id']}/versions"),
            json={
                "expected_version_no": 1,
                "wording": "Revised quantity remains under review.",
                "reason": "new precise wording",
            },
            headers=E,
        )
        assert changed.status_code == 201, changed.text
    with world.sessions() as session:
        frozen = session.get(ChallengeSnapshot, snapshot)
        assert not snapshot_freshness(session, _ctx(world), frozen)[0]
        assert review_eligibility(
            session,
            _ctx(world),
            ids["claim_id"],
            require_export_approval=True,
        )
        assert decisions == [
            facts(row)
            for row in session.query(ReviewDecision)
            .filter_by(
                claim_id=ids["claim_id"],
            )
            .order_by(ReviewDecision.id)
        ]
        assert proofs == [
            facts(row)
            for row in session.query(IntegrityBinding)
            .filter_by(
                claim_id=ids["claim_id"],
                kind="decision",
            )
            .order_by(IntegrityBinding.id)
        ]
    requested = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/exports/request"),
        json={},
        headers=p10.A,
    )
    assert requested.status_code == 422, requested.text


@pytest.mark.parametrize("withdraw", [False, True])
def test_dispute_closure_without_new_challenge_never_restores_reviewed(world, withdraw):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    snapshot = _reviewed(world, ids)
    opened = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/disputes"),
        json={"statement": "Further measurement needs review"},
        headers=p10.B,
    )
    assert opened.status_code == 201, opened.text
    closed = world.client.post(
        _url(world, f"disputes/{opened.json()['id']}/resolve"),
        json={"resolution": "Rechecking with new evidence", "withdraw": withdraw},
        headers=p10.B,
    )
    assert closed.status_code == 200, closed.text
    with world.sessions() as session:
        assert session.get(Claim, ids["claim_id"]).state == "evidence_gathering"
        assert session.get(ChallengeSnapshot, snapshot).status == "superseded"
        assert review_eligibility(session, _ctx(world), ids["claim_id"])


def test_wording_old_material_and_stale_failure_roll_back(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    snapshot = _prepare(world, ids)
    _wording(world, ids)
    with world.sessions() as session:
        session.get(Case, world.case).disclosure_status = "changed"
        session.commit()
    with world.sessions() as session:
        before = session.query(ReviewDecision).count(), session.query(AuditEvent).count()
        with pytest.raises(ReviewError, match="material change"):
            challenge_decide(
                session,
                _ctx(world),
                snapshot,
                decision="challenge_approved",
                reason="check",
            )
        assert before == (session.query(ReviewDecision).count(), session.query(AuditEvent).count())
        assert session.get(ChallengeSnapshot, snapshot).status == "active"
        assert session.get(Claim, ids["claim_id"]).state == "ready_for_challenge"
    replacement = _prepare(world, ids)
    assert replacement != snapshot
    denied = _decide(world, replacement)
    assert denied.status_code == 422
    assert "wording" in denied.json()["detail"]


@pytest.mark.parametrize("duplicate", [False, True])
def test_parallel_reviewers_use_independent_sessions(world, duplicate):  # type: ignore[no-untyped-def]
    changed = world.client.put(
        _url(world, f"cases/{world.case}/approval-policy"),
        json={"policy": {"min_reviewers": 2}},
        headers=p10.A,
    )
    assert changed.status_code == 200
    ids = _ready(world)
    snapshot = _prepare(world, ids)
    _wording(world, ids)
    barrier = Barrier(2)

    def decide(subject):  # type: ignore[no-untyped-def]
        with world.sessions() as session:
            barrier.wait(timeout=10)
            try:
                record = challenge_decide(
                    session,
                    _ctx(world, subject),
                    snapshot,
                    decision="challenge_approved",
                    reason="concurrent independent decision",
                )
                return record.id
            except IntegrityError as error:
                return error.status

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(decide, ["bob-p10", "bob-p10" if duplicate else "dave-p1"]))
    assert sum(isinstance(result, str) for result in results) == (1 if duplicate else 2), results
    if duplicate:
        assert 409 in results
    with world.sessions() as session:
        assert session.get(Claim, ids["claim_id"]).state == (
            "ready_for_challenge" if duplicate else "reviewed"
        )
        assert bool(review_eligibility(session, _ctx(world), ids["claim_id"])) == duplicate
        assert session.query(ReviewDecision).filter_by(snapshot_id=snapshot).count() == (
            1 if duplicate else 2
        )


@pytest.mark.parametrize("value", [[], "bad", False, None])
def test_nonobject_policy_is_rejected_without_writes(world, value):  # type: ignore[no-untyped-def]
    response = world.client.put(
        _url(world, f"cases/{world.case}/approval-policy"),
        json={"policy": value},
        headers=p10.A,
    )
    assert response.status_code == 422, response.text
    with world.sessions() as session:
        assert session.query(ApprovalPolicy).count() == 0


def _package(world, ids):  # type: ignore[no-untyped-def]
    requested = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/exports/request"),
        json={},
        headers=p10.A,
    )
    assert requested.status_code == 201, requested.text
    package_id = requested.json()["id"]
    approved = world.client.post(
        _url(world, f"exports/{package_id}/approve"),
        json={"reason": "disclosure of exact reviewed material"},
        headers=p10.C,
    )
    assert approved.status_code == 200, approved.text
    return package_id


@pytest.mark.parametrize("freeze", [{}, {"snapshot_id": "historical"}, "legacy"])
def test_empty_or_label_only_package_freeze_cannot_authorize_build(world, freeze):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    _approved(world, ids)
    package_id = _package(world, ids)
    with world.sessions() as session:
        package = session.get(ExportPackage, package_id)
        proof = (
            session.query(DisclosureBinding).filter_by(kind="package", target_id=package.id).one()
        )
        assert package.approval_freeze["record_id"] == proof.id
        review_freeze = proof.payload["review_freeze"]
        assert isinstance(review_freeze, dict) and review_freeze["approval_binding_ids"]
        package.approval_freeze = freeze
        session.commit()
    built = world.client.post(_url(world, f"exports/{package_id}/build"), headers=p10.A)
    assert built.status_code == 200, built.text
    assert built.json()["status"] == "failed"
    assert built.json()["error_code"] == "readiness_blocked"


def test_export_build_requires_still_eligible_bound_approver(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    _approved(world, ids)
    package_id = _package(world, ids)
    with world.sessions() as session:
        session.query(CaseMembership).filter_by(
            case_id=world.case,
            user_id=world.users["carol-p10"],
        ).one().status = "revoked"
        session.commit()
    built = world.client.post(_url(world, f"exports/{package_id}/build"), headers=p10.A)
    assert built.status_code == 200, built.text
    assert built.json()["status"] == "failed"
    assert built.json()["error_code"] == "readiness_blocked"


@pytest.mark.parametrize("operation", ["challenge", "export_approval", "package_approval"])
def test_injected_audit_failure_rolls_back_decision_binding_and_state(
    world, monkeypatch, operation
):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    snapshot = _prepare(world, ids)
    _wording(world, ids)
    if operation != "challenge":
        assert _decide(world, snapshot).status_code == 200
    if operation == "package_approval":
        approved = world.client.post(
            _url(world, f"claims/{ids['claim_id']}/approve-export"),
            json={"reason": "independent review"},
            headers=p10.C,
        )
        assert approved.status_code == 200, approved.text
        requested = world.client.post(
            _url(world, f"claims/{ids['claim_id']}/exports/request"),
            json={},
            headers=p10.A,
        )
        assert requested.status_code == 201, requested.text
        package_id = requested.json()["id"]
    with world.sessions() as session:
        before = (
            session.query(ReviewDecision).count(),
            session.query(IntegrityBinding).count(),
            session.query(AuditEvent).count(),
            session.get(Claim, ids["claim_id"]).state,
            session.get(ChallengeSnapshot, snapshot).status,
        )

    def fail(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("injected audit failure after mutation")

    monkeypatch.setattr(
        export_app if operation == "package_approval" else review_app, "_audit", fail
    )
    if operation == "challenge":
        failed = _decide(world, snapshot)
    else:
        path = (
            f"exports/{package_id}/approve"
            if operation == "package_approval"
            else f"claims/{ids['claim_id']}/approve-export"
        )
        failed = world.client.post(_url(world, path), json={"reason": "check"}, headers=p10.C)
    assert failed.status_code == 500
    with world.sessions() as session:
        assert before == (
            session.query(ReviewDecision).count(),
            session.query(IntegrityBinding).count(),
            session.query(AuditEvent).count(),
            session.get(Claim, ids["claim_id"]).state,
            session.get(ChallengeSnapshot, snapshot).status,
        )
        if operation == "package_approval":
            package = session.get(ExportPackage, package_id)
            assert not package.approved_by
            assert not package.approval_freeze


def test_parallel_export_approval_creates_one_decision(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    _reviewed(world, ids)
    barrier = Barrier(2)

    def approve():  # type: ignore[no-untyped-def]
        with world.sessions() as session:
            barrier.wait(timeout=10)
            try:
                return approve_export(
                    session,
                    _ctx(world, "carol-p10"),
                    ids["claim_id"],
                    reason="independent review",
                ).id
            except (IntegrityError, ReviewError) as error:
                return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = [
            future.result() for future in (executor.submit(approve), executor.submit(approve))
        ]
    assert results.count("transition_blocked") == 1, results
    with world.sessions() as session:
        assert (
            session.query(ReviewDecision)
            .filter_by(
                claim_id=ids["claim_id"],
                review_type="export_approval",
            )
            .count()
            == 1
        )
        assert (
            review_eligibility(
                session,
                _ctx(world),
                ids["claim_id"],
                require_export_approval=True,
            )
            == []
        )


@pytest.mark.parametrize("second_subject", ["carol-p10", "editor-p1"])
def test_parallel_package_approvals_cannot_overwrite_the_first(world, second_subject):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    _approved(world, ids)
    requested = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/exports/request"), json={}, headers=p10.A
    )
    assert requested.status_code == 201, requested.text
    package_id = requested.json()["id"]
    barrier = Barrier(2)

    def approve(subject):  # type: ignore[no-untyped-def]
        with world.sessions() as session:
            barrier.wait(timeout=10)
            try:
                package = export_app.approve_export_package(
                    session, _ctx(world, subject), package_id, reason="independent disclosure check"
                )
                return package.approved_by
            except IntegrityError as error:
                return error.status

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(approve, ["carol-p10", second_subject]))
    assert results.count(409) == 1, results
    winner = next(result for result in results if isinstance(result, str))
    with world.sessions() as session:
        package = session.get(ExportPackage, package_id)
        assert package.approved_by == winner
        proof = (
            session.query(DisclosureBinding).filter_by(kind="package", target_id=package.id).one()
        )
        assert package.approval_freeze["record_id"] == proof.id
        review_freeze = proof.payload["review_freeze"]
        assert isinstance(review_freeze, dict) and review_freeze["approval_binding_ids"]
        assert (
            session.query(AuditEvent)
            .filter_by(
                object_id=package_id,
                action="export.approve",
            )
            .count()
            == 1
        )


def test_scalar_legacy_computation_inputs_fail_export_gates_without_crashing(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    _approved(world, ids)
    package_id = _package(world, ids)
    with world.sessions() as session:
        computation = session.query(Computation).filter_by(claim_id=ids["claim_id"]).one()
        computation.inputs = {"permitted": "1200 m", "invoiced": 1260, "optional": None}
        session.commit()
    with world.sessions() as session:
        assert {
            link.source_version_id
            for link in session.query(EvidenceLink).filter_by(claim_id=ids["claim_id"])
        } == {ids["amend"]["version_id"], ids["invoice"]["version_id"]}
        gates = full_gates(session, _ctx(world), ids["claim_id"])
        assert any("computation" in gate for gate in gates)
        problems = export_app._readiness(
            session, _ctx(world), session.get(ExportPackage, package_id)
        )
        assert problems
        assert "current_review_stale" in problems
    denied = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/exports/request"),
        json={},
        headers=p10.A,
    )
    assert denied.status_code == 422, denied.text


def test_legacy_database_full_gates_remain_read_only_and_commands_require_migration(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    _approved(world, ids)
    from civictrace.infrastructure.models_integrity import EvidenceValueVerification

    IntegrityBinding.__table__.drop(world.engine)
    EvidenceValueVerification.__table__.drop(world.engine)
    with world.sessions() as session:
        before = session.query(AuditEvent).count()
        commits = []
        event.listen(session, "after_commit", lambda _: commits.append(True))
        assert full_gates(session, _ctx(world), ids["claim_id"]) == [
            "P1 integrity schema required: evidence/review proof is unavailable",
        ]
        assert get_policy(session, _ctx(world))["min_reviewers"] == 1
        assert session.query(AuditEvent).count() == before
        assert commits == []
    response = world.client.get(
        _url(world, f"claims/{ids['claim_id']}/readiness/full"), headers=p10.B
    )
    assert response.status_code == 200, response.text
    assert response.json()["ready"] is False
    denied = world.client.post(
        _url(world, f"claims/{ids['claim_id']}/exports/request"),
        json={},
        headers=p10.A,
    )
    assert denied.status_code == 503, denied.text
    assert denied.json()["code"] == "integrity_schema_required"
    with world.sessions() as session:
        assert session.query(AuditEvent).count() == before
        assert session.query(ExportPackage).count() == 0


@pytest.mark.parametrize("cited", [False, True])
def test_target_correction_invalidates_only_dependent_review_material(world, cited):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    with world.sessions() as session:
        region_id = (
            session.query(Region)
            .filter_by(
                source_version_id=ids["amend"]["version_id"],
            )
            .first()
            .id
        )
    if cited:
        linked = world.client.post(
            _url(world, f"claim-versions/{ids['version_id']}/links"),
            json={
                "source_version_id": ids["amend"]["version_id"],
                "target_type": "region",
                "target_id": region_id,
                "role": "contextualizes",
            },
            headers=p10.A,
        )
        assert linked.status_code == 201, linked.text
        moved = world.client.post(
            _url(world, f"claims/{ids['claim_id']}/transition"),
            json={"to_state": "ready_for_challenge"},
            headers=p10.A,
        )
        assert moved.status_code == 200, moved.text
    snapshot = _approved(world, ids)
    with world.sessions() as session:
        before = material_hash(session, _ctx(world), ids["claim_id"])
        decisions = [
            facts(row) for row in session.query(ReviewDecision).order_by(ReviewDecision.id)
        ]
    proposed = world.client.post(
        _url(world, f"regions/{region_id}/corrections"),
        json={"proposed_text": "Corrected scope annotation", "reason": "checked the page"},
        headers=E,
    )
    assert proposed.status_code == 200, proposed.text
    accepted = world.client.post(
        _url(world, f"corrections/{proposed.json()['id']}/accept"),
        json={"reason": "independently checked the rendered annotation"},
        headers=p10.B,
    )
    assert accepted.status_code == 200, accepted.text
    with world.sessions() as session:
        assert (material_hash(session, _ctx(world), ids["claim_id"]) != before) == cited
        assert (
            snapshot_freshness(session, _ctx(world), session.get(ChallengeSnapshot, snapshot))[0]
            != cited
        )
        assert (
            bool(
                review_eligibility(
                    session,
                    _ctx(world),
                    ids["claim_id"],
                    require_export_approval=True,
                )
            )
            == cited
        )
        assert decisions == [
            facts(row) for row in session.query(ReviewDecision).order_by(ReviewDecision.id)
        ]
        assert session.get(Claim, ids["claim_id"]).state == (
            "evidence_gathering" if cited else "approved_for_export"
        )


def test_unrelated_claim_edit_preserves_current_approval(world):  # type: ignore[no-untyped-def]
    ids = _ready(world)
    snapshot = _approved(world, ids)
    with world.sessions() as session:
        before = material_hash(session, _ctx(world), ids["claim_id"])
        assertion = session.get(ClaimVersion, ids["version_id"]).structured_assertion
    unrelated = world.client.post(
        _url(world, f"cases/{world.case}/claims"),
        json={
            "template_key": "quantity-variance-v1",
            "title": "separate claim",
            "wording": "Another quantity remains under review.",
            "assertion": assertion,
        },
        headers=E,
    )
    assert unrelated.status_code == 201, unrelated.text
    edited = world.client.post(
        _url(world, f"claims/{unrelated.json()['id']}/versions"),
        json={
            "expected_version_no": 1,
            "wording": "Another separate quantity is under review.",
            "reason": "unrelated wording change",
        },
        headers=E,
    )
    assert edited.status_code == 201, edited.text
    with world.sessions() as session:
        assert material_hash(session, _ctx(world), ids["claim_id"]) == before
        assert snapshot_freshness(session, _ctx(world), session.get(ChallengeSnapshot, snapshot))[0]
        assert (
            review_eligibility(
                session,
                _ctx(world),
                ids["claim_id"],
                require_export_approval=True,
            )
            == []
        )
