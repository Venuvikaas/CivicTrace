"""Persisted two-workspace/four-case IDOR matrix, real API commands and scope checks."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from civictrace.application import ai, review
from civictrace.application.authz import ActorContext, case_role, require_case_capability
from civictrace.application.operations import MaintenanceService, OperationsContext
from civictrace.domain import new_id
from civictrace.domain.identity import DomainError
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_ai import AIProposal
from civictrace.infrastructure.models_export import ExportPackage
from civictrace.infrastructure.models_identity import (
    Base,
    CaseMembership,
    User,
    Workspace,
    WorkspaceMembership,
)
from civictrace.infrastructure.models_review import ChallengeSnapshot, Dispute
from tests.conftest import TestingSession, headers_for
from tests.test_phase9_ai import CONTRACT_PDF, _ids, _png, _upload


def request(
    client: TestClient,
    method: str,
    path: str,
    headers: dict[str, str],
    body: Any = None,
    expected: int = 200,
) -> Any:
    response = client.request(
        method, "/api/v1" + path, headers=headers, **({"json": body} if body is not None else {})
    )
    assert response.status_code == expected, response.text
    return response.json()


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv("CIVICTRACE_ENV", "test")
        environment.setenv("AUTH_MODE", "fake")
        environment.setenv("CIVICTRACE_STORE", "filesystem")
        environment.setenv("CIVICTRACE_STORE_PATH", str(tmp_path_factory.mktemp("authz-store")))
        environment.setenv("CIVICTRACE_OCR", "heuristic")
        environment.delenv("CIVICTRACE_OPERATIONS_USERS", raising=False)
        with TestClient(app, raise_server_exceptions=False) as client:
            roles = ("owner-a", "owner-b", "investigator", "reviewer", "administrator", "outsider")
            headers = {role: headers_for("authz-" + role) for role in roles}
            workspaces = {
                role: request(
                    client, "POST", "/workspaces", headers[role], {"name": "authz " + role}, 201
                )["id"]
                for role in roles
            }
            with TestingSession() as session:
                users = {
                    role: session.query(User).filter_by(subject="authz-" + role).one().id
                    for role in roles
                }
            cases = []
            for owner in ("owner-a", "owner-b"):
                ws = workspaces[owner]
                request(client, "POST", f"/packs/seed?workspace_id={ws}", headers[owner])
                for number in range(2):
                    case = request(
                        client,
                        "POST",
                        f"/workspaces/{ws}/cases",
                        headers[owner],
                        {"title": f"PROTECTED-{owner}-{number}"},
                        201,
                    )["id"]
                    scope = f"workspace_id={ws}&case_id={case}"
                    claim = request(
                        client,
                        "POST",
                        f"/cases/{case}/claims?workspace_id={ws}",
                        headers[owner],
                        {
                            "template_key": "quantity-variance-v1",
                            "title": f"PROTECTED-{case}",
                            "wording": "Quantities under review.",
                            "assertion": {
                                "line_item_ref": "LI-042",
                                "permitted_quantity": "1200 m",
                                "invoiced_quantity": "1260 m",
                                "unit": "m",
                            },
                        },
                        201,
                    )
                    historical = claim["versions"][0]["id"]
                    version = request(
                        client,
                        "POST",
                        f"/claims/{claim['id']}/versions?{scope}",
                        headers[owner],
                        {
                            "wording": "Current qualified wording.",
                            "reason": "history",
                            "expected_version_no": 1,
                        },
                        201,
                    )
                    document = _upload(
                        client,
                        ws,
                        case,
                        headers[owner],
                        CONTRACT_PDF,
                        "application/pdf",
                        "synthetic.pdf",
                        new_id(),
                    )
                    regions, _, _ = _ids(client, ws, document["version_id"], headers[owner])
                    assert regions, "Matrix must have real protected extraction records"
                    link = request(
                        client,
                        "POST",
                        f"/claim-versions/{version['id']}/links?{scope}",
                        headers[owner],
                        {
                            "source_version_id": document["version_id"],
                            "target_type": "region",
                            "target_id": regions[0]["id"],
                            "role": "supports",
                        },
                        201,
                    )
                    alternative = request(
                        client,
                        "POST",
                        f"/claims/{claim['id']}/alternatives?{scope}",
                        headers[owner],
                        {"text": "PROTECTED alternative", "category": "timing"},
                        201,
                    )
                    dispute = {"id": new_id()}
                    request(
                        client,
                        "PUT",
                        f"/cases/{case}/approval-policy?workspace_id={ws}",
                        headers[owner],
                        {"policy": {"min_reviewers": 2}},
                    )
                    proposal = request(
                        client,
                        "POST",
                        f"/cases/{case}/ai/propose?workspace_id={ws}",
                        headers[owner],
                        {
                            "operation": "missing_evidence_suggestion",
                            "payload": {"claim_id": claim["id"]},
                        },
                    )
                    assert proposal["status"] == "proposed" and proposal["output"]["missing"]
                    with TestingSession() as session:
                        snapshot, package = new_id(), new_id()
                        session.add(
                            Dispute(
                                id=dispute["id"],
                                workspace_id=ws,
                                case_id=case,
                                claim_id=claim["id"],
                                statement="PROTECTED legacy dispute",
                                raised_by=users[owner],
                            )
                        )
                        # Persisted unapproved legacy records; no review authority is fabricated.
                        session.add(
                            ChallengeSnapshot(
                                id=snapshot,
                                workspace_id=ws,
                                case_id=case,
                                claim_id=claim["id"],
                                claim_version_id=version["id"],
                                created_by=users[owner],
                            )
                        )
                        session.add(
                            ExportPackage(
                                id=package,
                                workspace_id=ws,
                                case_id=case,
                                claim_id=claim["id"],
                                requested_by=users[owner],
                            )
                        )
                        session.commit()
                    cases.append(
                        dict(
                            ws=ws,
                            case=case,
                            claim=claim["id"],
                            version=version["id"],
                            historical=historical,
                            document=document,
                            region=regions[0]["id"],
                            link=link["id"],
                            alternative=alternative["id"],
                            dispute=dispute["id"],
                            proposal=proposal["id"],
                            snapshot=snapshot,
                            package=package,
                            owner=owner,
                        )
                    )
            own = cases[0]
            for actor, role in (
                ("investigator", "investigator"),
                ("reviewer", "reviewer"),
                ("administrator", "workspace_admin"),
            ):
                request(
                    client,
                    "POST",
                    f"/cases/{own['case']}/members?workspace_id={own['ws']}",
                    headers["owner-a"],
                    {"user_id": users[actor], "role": role, "status": "active"},
                    201,
                )
            yield {"client": client, "cases": cases, "headers": headers, "users": users}


def database_state() -> str:
    with TestingSession() as session:
        return json.dumps(
            {
                table.name: [list(row) for row in session.execute(table.select()).all()]
                for table in Base.metadata.sorted_tables
            },
            default=str,
            sort_keys=True,
        )


READS = ("alternatives", "disputes", "decisions", "readiness/full", "disclosure-inventory")


@pytest.mark.parametrize(
    "foreign_index", [1, 2, 3], ids=["same-workspace", "foreign-workspace", "foreign-second-case"]
)
@pytest.mark.parametrize("resource", READS)
def test_claim_child_reads_require_exact_parent(
    world: dict[str, Any], foreign_index: int, resource: str
) -> None:
    client, own, foreign = world["client"], world["cases"][0], world["cases"][foreign_index]
    before = database_state()
    for _ in range(2):
        response = client.get(
            f"/api/v1/claims/{foreign['claim']}/{resource}?workspace_id={own['ws']}&case_id={own['case']}",
            headers=world["headers"]["investigator"],
        )
        assert response.status_code == 404, response.text
        assert "PROTECTED" not in response.text and foreign["claim"] not in response.text
    assert database_state() == before
    # Real foreign record is accessible to its actual owner, not an empty fixture.
    request(
        client,
        "GET",
        f"/claims/{foreign['claim']}/{resource}?workspace_id={foreign['ws']}&case_id={foreign['case']}",
        world["headers"][foreign["owner"]],
    )


@pytest.mark.parametrize(
    "operation",
    [
        "alternative",
        "dispute",
        "resolve",
        "decide",
        "challenge",
        "policy",
        "proposal",
        "correction",
        "link",
        "export",
    ],
)
@pytest.mark.parametrize("foreign_index", [1, 2])
def test_mutations_cannot_substitute_foreign_resources(
    world: dict[str, Any], operation: str, foreign_index: int
) -> None:
    own, foreign = world["cases"][0], world["cases"][foreign_index]
    scope = f"workspace_id={own['ws']}&case_id={own['case']}"
    paths = {
        "alternative": ("POST", f"/claims/{foreign['claim']}/alternatives", {"text": "injected"}),
        "dispute": ("POST", f"/claims/{foreign['claim']}/disputes", {"statement": "injected"}),
        "resolve": ("POST", f"/disputes/{foreign['dispute']}/resolve", {"resolution": "injected"}),
        "decide": (
            "POST",
            f"/alternatives/{foreign['alternative']}/decide",
            {"status": "plausible", "reason": "injected"},
        ),
        "challenge": (
            "POST",
            f"/challenge/{foreign['snapshot']}/decide",
            {"decision": "challenge_approved", "reason": "injected"},
        ),
        "policy": (
            "PUT",
            f"/cases/{foreign['case']}/approval-policy",
            {"policy": {"min_reviewers": 1}},
        ),
        "proposal": (
            "POST",
            f"/ai/proposals/{foreign['proposal']}/accept",
            {"reason": "injected", "extra": {"claim_id": own["claim"]}},
        ),
        "correction": (
            "POST",
            f"/regions/{foreign['region']}/corrections",
            {"proposed_text": "injected"},
        ),
        "link": (
            "POST",
            f"/claim-versions/{foreign['version']}/links",
            {
                "source_version_id": own["document"]["version_id"],
                "target_type": "region",
                "target_id": own["region"],
                "role": "supports",
            },
        ),
        "export": ("POST", f"/exports/{foreign['package']}/build", {}),
    }
    method, path, body = paths[operation]
    before = database_state()
    response = world["client"].request(
        method,
        f"/api/v1{path}?{scope}",
        json=body,
        headers=world["headers"]["administrator" if operation == "policy" else "owner-a"],
    )
    assert response.status_code == 404, response.text
    assert database_state() == before


@pytest.mark.parametrize("actor", ["investigator", "reviewer", "administrator", "outsider"])
def test_actual_scope_enumeration_and_historical_sources(world: dict[str, Any], actor: str) -> None:
    own, foreign = world["cases"][0], world["cases"][2]
    headers, client = world["headers"][actor], world["client"]
    for path in (
        f"/cases/{foreign['case']}/claims",
        f"/cases/{foreign['case']}/sources",
        f"/cases/{foreign['case']}/ai/proposals",
        f"/claims/{foreign['claim']}",
        f"/sources/{foreign['document']['source_id']}",
        f"/sources/versions/{foreign['document']['version_id']}/original",
        f"/claim-versions/{foreign['historical']}/links",
        "/visual-gate",
        "/recipes",
    ):
        denied = client.get(
            f"/api/v1{path}?workspace_id={foreign['ws']}&case_id={foreign['case']}", headers=headers
        )
        assert denied.status_code == 404, (path, denied.text)
        assert "PROTECTED" not in denied.text
    if actor != "outsider":
        response = request(
            client, "GET", f"/claims/{own['claim']}?workspace_id={own['ws']}", headers
        )
        assert len(response["versions"]) == 2
        request(
            client,
            "GET",
            f"/sources/{own['document']['source_id']}?workspace_id={own['ws']}",
            headers,
        )


@pytest.mark.parametrize("target", ["same-case-other-claim", "same-workspace", "foreign-workspace"])
def test_proposal_acceptance_cannot_redirect_even_an_owner(
    world: dict[str, Any], target: str
) -> None:
    own = world["cases"][0]
    wrong = world["cases"][1 if target == "same-workspace" else 2]["claim"]
    if target == "same-case-other-claim":
        with TestingSession() as session:
            from civictrace.application.claims import create_claim

            ctx = ActorContext(world["users"]["owner-a"], own["ws"], own["case"])
            wrong = create_claim(
                session,
                ctx,
                template_key="quantity-variance-v1",
                title="Other target",
                wording="Under review.",
                assertion={
                    "line_item_ref": "other",
                    "permitted_quantity": "1 m",
                    "invoiced_quantity": "2 m",
                    "unit": "m",
                },
            ).id
    before = database_state()
    response = world["client"].post(
        f"/api/v1/ai/proposals/{own['proposal']}/accept?workspace_id={own['ws']}&case_id={own['case']}",
        headers=world["headers"]["owner-a"],
        json={"reason": "redirect", "extra": {"claim_id": wrong}},
    )
    assert response.status_code == 422 and response.json()["code"] == "invalid_accept"
    assert database_state() == before


def test_legitimate_proposal_acceptance_uses_authenticated_actor(world: dict[str, Any]) -> None:
    own = world["cases"][0]
    result = request(
        world["client"],
        "POST",
        f"/ai/proposals/{own['proposal']}/accept?workspace_id={own['ws']}&case_id={own['case']}",
        world["headers"]["owner-a"],
        {
            "reason": "Authorized exact original target",
            "reviewer": "spoofed",
            "extra": {"claim_id": own["claim"], "index": 0},
        },
    )
    assert result["created"]["records_request_id"]
    with TestingSession() as session:
        assert session.get(AIProposal, own["proposal"]).reviewer == world["users"]["owner-a"]


@pytest.mark.parametrize("state", ["invited", "active", "revoked"])
def test_nonactive_and_malformed_grants_do_not_authorize(world: dict[str, Any], state: str) -> None:
    own, foreign = world["cases"][0], world["cases"][2]
    with TestingSession() as session:
        grant = CaseMembership(
            id=new_id(),
            workspace_id=own["ws"],
            case_id=foreign["case"],
            user_id=world["users"]["investigator"],
            role="workspace_admin",
            status=state,
        )
        session.add(grant)
        session.commit()
        try:
            assert case_role(session, grant.user_id, foreign["case"], own["ws"]) is None
            with pytest.raises(DomainError):
                require_case_capability(
                    session, ActorContext(grant.user_id, own["ws"], foreign["case"]), "source_write"
                )
        finally:
            session.delete(grant)
            session.commit()


@pytest.mark.parametrize("boundary", ["workspace", "user", "case-grant", "workspace-grant"])
def test_current_active_state_rechecked(world: dict[str, Any], boundary: str) -> None:
    own = world["cases"][0]
    with TestingSession() as session:
        if boundary == "workspace":
            row = session.get(Workspace, own["ws"])
            row.status = "inactive"
        elif boundary == "user":
            row = session.get(User, world["users"]["investigator"])
            row.status = "inactive"
        elif boundary == "case-grant":
            row = (
                session.query(CaseMembership)
                .filter_by(case_id=own["case"], user_id=world["users"]["investigator"])
                .one()
            )
            row.status = "revoked"
        else:
            row = WorkspaceMembership(
                id=new_id(),
                workspace_id=own["ws"],
                user_id=world["users"]["investigator"],
                role="workspace_admin",
                status="revoked",
            )
            session.add(row)
        session.commit()
        try:
            response = world["client"].get(
                f"/api/v1/claims/{own['claim']}?workspace_id={own['ws']}",
                headers=world["headers"]["investigator"],
            )
            assert response.status_code in (403, 404)
        finally:
            if boundary == "workspace-grant":
                session.delete(row)
            else:
                row.status = "active"
            session.commit()


def test_service_entry_points_reject_scope_substitution(world: dict[str, Any]) -> None:
    own, foreign = world["cases"][0], world["cases"][2]
    ctx = ActorContext(world["users"]["owner-a"], own["ws"], own["case"])
    before = database_state()
    with TestingSession() as session:
        with pytest.raises((DomainError, IntegrityError)):
            review.propose_alternative(session, ctx, foreign["claim"], text="injected")
        with pytest.raises((DomainError, IntegrityError)):
            review.set_policy(
                session, ActorContext(ctx.user_id, own["ws"], foreign["case"]), {"min_reviewers": 1}
            )
        with pytest.raises(DomainError):
            ai.accept(
                session,
                ctx,
                foreign["proposal"],
                reason="injected",
                extra={"claim_id": own["claim"]},
            )
    assert database_state() == before


@pytest.mark.parametrize("operation", ["outbox/dispatch", "jobs/sweep"])
def test_global_operations_require_separate_server_authority(
    world: dict[str, Any], monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    own = world["cases"][0]
    url = f"/api/v1/ops/{operation}?workspace_id={own['ws']}"
    before = database_state()
    for actor in ("owner-a", "investigator", "reviewer", "administrator", "outsider"):
        response = world["client"].post(
            url, headers={**world["headers"][actor], "x-operations": "true"}
        )
        assert response.status_code in (403, 404), response.text
    assert database_state() == before
    monkeypatch.setenv("CIVICTRACE_OPERATIONS_USERS", json.dumps([world["users"]["owner-a"]]))
    if operation == "outbox/dispatch":
        # Operations authority does not make an unconfigured broker available.
        monkeypatch.delenv("REDIS_URL", raising=False)
        response = world["client"].post(url, headers=world["headers"]["owner-a"])
        assert response.status_code == 503 and response.json()["code"] == "broker_unavailable"
        from civictrace.application.delivery import DeliveryReceipt

        def controlled_receipt(event_id, aggregate, payload):
            return DeliveryReceipt(event_id, "explicit-controlled-transport")

        monkeypatch.setattr("apps.api.routers_corpus.queue_publisher", lambda: controlled_receipt)
    assert world["client"].post(url, headers=world["headers"]["owner-a"]).status_code == 200
    from civictrace.application.ingest import dispatch_pending_outbox, recover_stale_leases

    with TestingSession() as session:
        with pytest.raises(DomainError):
            recover_stale_leases(
                session, operator=OperationsContext(world["users"]["investigator"])
            )
        with pytest.raises(DomainError):
            dispatch_pending_outbox(
                session, lambda *args: None, operator=MaintenanceService("leases")
            )


@pytest.mark.parametrize("operation", ["candidate_evidence_link", "selected_evidence_summary"])
def test_bound_claim_version_acceptance_and_positive_flow(
    world: dict[str, Any], operation: str
) -> None:
    own, foreign = world["cases"][0], world["cases"][2]
    payload = {
        "claim_version_id": own["version"],
        "query_text": "LI-042",
        "link_ids": [own["link"]],
    }
    proposal = request(
        world["client"],
        "POST",
        f"/cases/{own['case']}/ai/propose?workspace_id={own['ws']}",
        world["headers"]["owner-a"],
        {"operation": operation, "payload": payload},
    )
    assert proposal["status"] == "proposed", proposal
    path = f"/ai/proposals/{proposal['id']}/accept?workspace_id={own['ws']}&case_id={own['case']}"
    before = database_state()
    denied = world["client"].post(
        "/api/v1" + path,
        headers=world["headers"]["owner-a"],
        json={"reason": "wrong target", "extra": {"claim_version_id": foreign["version"]}},
    )
    assert denied.status_code == 422 and denied.json()["code"] == "invalid_accept"
    assert database_state() == before
    accepted = request(
        world["client"],
        "POST",
        path,
        world["headers"]["owner-a"],
        {
            "reason": "Exact original authorized version",
            "extra": {"claim_version_id": own["version"]},
        },
    )
    assert accepted["created"]


def test_visual_acceptance_cannot_retarget_foreign_image(world: dict[str, Any]) -> None:
    images = []
    for item in (world["cases"][0], world["cases"][2]):
        image = _upload(
            world["client"],
            item["ws"],
            item["case"],
            world["headers"][item["owner"]],
            _png(),
            "image/png",
            "synthetic.png",
            new_id(),
        )
        _, _, rows = _ids(
            world["client"], item["ws"], image["version_id"], world["headers"][item["owner"]]
        )
        assert rows
        images.append(rows[0]["id"])
    own = world["cases"][0]
    proposal = request(
        world["client"],
        "POST",
        f"/cases/{own['case']}/ai/propose?workspace_id={own['ws']}",
        world["headers"]["owner-a"],
        {"operation": "observable_attribute_proposal", "payload": {"image_region_id": images[0]}},
    )
    assert proposal["status"] == "proposed"
    path = f"/ai/proposals/{proposal['id']}/accept?workspace_id={own['ws']}&case_id={own['case']}"
    before = database_state()
    request(
        world["client"],
        "POST",
        path,
        world["headers"]["owner-a"],
        {"reason": "wrong image", "extra": {"image_region_id": images[1]}},
        422,
    )
    assert database_state() == before
    result = request(
        world["client"],
        "POST",
        path,
        world["headers"]["owner-a"],
        {"reason": "Observable content only", "extra": {"image_region_id": images[0]}},
    )
    assert result["created"]["visual_annotation_id"]


def test_signing_key_administration_cannot_cross_workspace(world: dict[str, Any]) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    own, foreign = world["cases"][0], world["cases"][2]
    public = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    key = request(
        world["client"],
        "POST",
        f"/export/keys?workspace_id={foreign['ws']}",
        world["headers"]["owner-b"],
        {"public_key_hex": public},
        201,
    )
    before = database_state()
    request(
        world["client"],
        "POST",
        f"/export/keys/{key['key_id']}/revoke?workspace_id={own['ws']}",
        world["headers"]["owner-a"],
        {"reason": "unauthorized cross-workspace"},
        404,
    )
    assert database_state() == before
    request(
        world["client"],
        "POST",
        f"/export/keys/{key['key_id']}/revoke?workspace_id={foreign['ws']}",
        world["headers"]["owner-b"],
        {"reason": "Authorized exact workspace revocation"},
    )


@pytest.mark.parametrize("operation", ["membership", "upload", "claim"])
def test_case_owner_cannot_forge_parent_workspace(world: dict[str, Any], operation: str) -> None:
    own, foreign = world["cases"][0], world["cases"][2]
    suffix, body = {
        "membership": (
            "members",
            {"user_id": world["users"]["outsider"], "role": "workspace_admin", "status": "active"},
        ),
        "upload": (
            "upload-sessions",
            {"filename": "forged.pdf", "declared_mime": "application/pdf", "declared_size": 10},
        ),
        "claim": (
            "claims",
            {
                "template_key": "quantity-variance-v1",
                "title": "forged",
                "wording": "under review",
                "assertion": {},
            },
        ),
    }[operation]
    before = database_state()
    request(
        world["client"],
        "POST",
        f"/cases/{foreign['case']}/{suffix}?workspace_id={own['ws']}",
        world["headers"]["owner-b"],
        body,
        404,
    )
    assert database_state() == before


@pytest.mark.parametrize(
    "operation", ["regions", "table", "semantic", "embeddings", "rerank", "visual"]
)
def test_direct_searches_authorize_before_candidate_or_provider_access(
    world: dict[str, Any], operation: str
) -> None:
    from civictrace.application import retrieval, semantic

    foreign = world["cases"][2]
    ctx = ActorContext(world["users"]["investigator"], foreign["ws"], foreign["case"])
    with TestingSession() as session, pytest.raises(DomainError):
        if operation == "regions":
            retrieval.authorized_regions_query(session, ctx)
        elif operation == "table":
            retrieval.search_table(session, ctx, "1200 m")
        elif operation == "semantic":
            semantic.search_semantic(session, ctx, "LI-042")
        elif operation == "embeddings":
            semantic.authorized_embedding_rows(session, ctx, "unneeded-model")
        elif operation == "rerank":
            semantic.rerank_candidates(
                session, ctx, "unneeded-run", query_text="LI-042", candidate_ids=[]
            )
        else:
            ai.visual_search(session, ctx, query_text="photo")


def test_worker_uses_actual_persisted_submitter_and_rechecks_revocation(
    world: dict[str, Any],
) -> None:
    from civictrace.application.job_execution import ProcessingService, execute_persisted_job
    from civictrace.infrastructure.storage import default_store

    own = world["cases"][0]
    upload = request(
        world["client"],
        "POST",
        f"/cases/{own['case']}/upload-sessions?workspace_id={own['ws']}",
        world["headers"]["owner-a"],
        {
            "filename": "worker-synthetic.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(CONTRACT_PDF),
            "idempotency_key": new_id(),
            "source_type": "uploaded",
            "access_basis": "synthetic fixture",
        },
        201,
    )
    scope = f"workspace_id={own['ws']}&case_id={own['case']}"
    put = world["client"].put(
        f"/api/v1/upload-sessions/{upload['session_id']}/bytes?{scope}",
        headers=world["headers"]["owner-a"],
        content=CONTRACT_PDF,
    )
    assert put.status_code == 200, put.text
    queued = request(
        world["client"],
        "POST",
        f"/upload-sessions/{upload['session_id']}/finalize?{scope}",
        world["headers"]["owner-a"],
        {},
    )
    with TestingSession() as session:
        from civictrace.infrastructure.models_corpus import ProcessingJob

        authority = session.get(ProcessingJob, queued["job_id"]).progress["authorization"]
        assert authority["actor_id"] == world["users"]["owner-a"]
        run = execute_persisted_job(session, ProcessingService(), queued["job_id"], default_store())
        assert run.source_version_id == queued["version_id"] and run.state == "succeeded"
        grant = (
            session.query(CaseMembership)
            .filter_by(case_id=own["case"], user_id=world["users"]["owner-a"])
            .one()
        )
        grant.status = "revoked"
        session.commit()
        before = database_state()
        try:
            with pytest.raises(DomainError):
                execute_persisted_job(
                    session, ProcessingService(), queued["job_id"], default_store()
                )
            assert database_state() == before
        finally:
            grant.status = "active"
            session.commit()


@pytest.mark.parametrize("attack", ["missing", "actor", "scope", "profile"])
def test_worker_execution_binding_cannot_be_borrowed_or_promoted(
    world: dict[str, Any], attack: str
) -> None:
    import copy

    from civictrace.application.job_execution import ProcessingService, execute_persisted_job
    from civictrace.infrastructure.models_corpus import ProcessingJob
    from civictrace.infrastructure.storage import default_store

    own = world["cases"][0]
    with TestingSession() as session:
        job = session.get(ProcessingJob, own["document"]["job_id"])
        original = copy.deepcopy(job.progress)
        changed = copy.deepcopy(original)
        if attack == "missing":
            changed.pop("authorization")
        elif attack == "actor":
            changed["authorization"]["actor_id"] = world["users"]["outsider"]
        elif attack == "scope":
            changed["authorization"]["case_id"] = world["cases"][2]["case"]
        else:
            changed["authorization"]["profile"] = "production"
        job.progress = changed
        session.commit()
        before = database_state()
        try:
            with pytest.raises(DomainError):
                execute_persisted_job(session, ProcessingService(), job.id, default_store())
            assert database_state() == before
        finally:
            job.progress = original
            session.commit()
