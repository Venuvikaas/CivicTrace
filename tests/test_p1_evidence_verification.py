"""Adversarial P1 value-verification proofs on fresh, disposable SQLite only.

Exercise the real HTTP/application commands, case grants, extraction lineage and
create_all immutability triggers. No object store, migrations or services run.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, event, update
from sqlalchemy.exc import IntegrityError as DatabaseIntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from apps.api.deps import get_session
from apps.api.errors import install_problem_handlers
from apps.api.routers_reconcile import router as reconcile_router
from apps.api.routers_verification import router as verification_router
from civictrace.application.authz import ActorContext
from civictrace.application.control import set_controlling_decision
from civictrace.application.evidence_verification import (
    verification_dto,
    verification_for_citation,
    verify_value,
)
from civictrace.application.integrity import binding, computation_problems, facts
from civictrace.application.reconcile import (
    RECIPE_SCHEMAS,
    ComputationError,
    replay_computation,
    run_computation,
    verify_computation_input,
)
from civictrace.domain import new_id
from civictrace.domain.integrity import IntegrityError
from civictrace.domain.reconcile import CODE_VERSION, RECIPE_VERSIONS, ReconcileError
from civictrace.infrastructure.models_claims import Claim, ClaimVersion
from civictrace.infrastructure.models_control import ControllingSourceDecision
from civictrace.infrastructure.models_corpus import OriginalArtifact, ProcessingStage, SourceVersion
from civictrace.infrastructure.models_identity import (
    AuditEvent,
    Base,
    Case,
    CaseMembership,
    OutboxEvent,
    User,
    WorkspaceMembership,
)
from civictrace.infrastructure.models_integrity import EvidenceValueVerification, IntegrityBinding
from civictrace.infrastructure.models_processing import (
    CorrectionAnnotation,
    ExtractedTable,
    Page,
    ProcessingRun,
    Region,
    TableCell,
)
from civictrace.infrastructure.models_reconcile import Computation, Recipe
from civictrace.infrastructure.models_review import ChallengeSnapshot
from tests.test_p1_control_integrity import DIMENSIONS, _add, _claim, _evidence, _scope

RECIPE = "quantity_permitted_vs_invoiced"
REASON = "Read this exact quantity on the rendered synthetic page"


def _principal(session: Session, ctx: ActorContext, role: str) -> ActorContext:
    user = _add(session, User(id=new_id(), issuer="fixture", subject=new_id()))
    _add(
        session,
        WorkspaceMembership(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            user_id=user.id,
            role=role,
        ),
    )
    _add(
        session,
        CaseMembership(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            user_id=user.id,
            role=role,
            status="active",
        ),
    )
    return ActorContext(user.id, ctx.workspace_id, ctx.case_id)


def _region(
    session: Session,
    citation: dict[str, Any],
    *,
    confidence: float = 0.95,
    needs_visual_verification: bool = False,
) -> dict[str, Any]:
    cell = session.get(TableCell, citation["target_id"])
    row = _add(
        session,
        Region(
            id=new_id(),
            workspace_id=cell.workspace_id,
            case_id=cell.case_id,
            source_version_id=cell.source_version_id,
            run_id=cell.run_id,
            page_id=cell.page_id,
            x0=1,
            y0=1,
            x1=100,
            y1=20,
            raw_text=citation["raw"],
            normalized_text=citation["raw"],
            confidence=confidence,
            needs_visual_verification=needs_visual_verification,
        ),
    )
    return {**citation, "target_type": "region", "target_id": row.id}


def _sibling_cell(session: Session, citation: dict[str, Any]) -> dict[str, Any]:
    cell = session.get(TableCell, citation["target_id"])
    other = _add(
        session,
        TableCell(
            id=new_id(),
            workspace_id=cell.workspace_id,
            case_id=cell.case_id,
            source_version_id=cell.source_version_id,
            run_id=cell.run_id,
            page_id=cell.page_id,
            table_id=cell.table_id,
            row=1,
            col=1,
            raw_value=citation["raw"],
            normalized_value=citation["raw"],
            confidence=0.95,
        ),
    )
    return {**citation, "target_id": other.id}


def _replacement_run(session: Session, citation: dict[str, Any]) -> dict[str, Any]:
    cell = session.get(TableCell, citation["target_id"])
    old = session.get(ProcessingRun, cell.run_id)
    run = _add(
        session,
        ProcessingRun(
            id=new_id(),
            workspace_id=old.workspace_id,
            case_id=old.case_id,
            source_version_id=old.source_version_id,
            job_id=old.job_id,
            profile_id=old.profile_id,
            run_key=new_id(),
            state="succeeded",
            created_at=datetime.now(UTC) + timedelta(seconds=1),
        ),
    )
    lineage = {
        "workspace_id": cell.workspace_id,
        "case_id": cell.case_id,
        "source_version_id": cell.source_version_id,
        "run_id": run.id,
    }
    page = _add(session, Page(id=new_id(), **lineage, page_index=0, width_pt=612, height_pt=792))
    table = _add(
        session,
        ExtractedTable(
            id=new_id(), **lineage, page_id=page.id, n_rows=1, n_cols=2, confidence=0.95
        ),
    )
    current = _add(
        session,
        TableCell(
            id=new_id(),
            **lineage,
            page_id=page.id,
            table_id=table.id,
            row=0,
            col=1,
            raw_value=citation["raw"],
            normalized_value=citation["raw"],
            confidence=0.95,
        ),
    )
    return {**citation, "target_id": current.id}


@dataclass
class VerificationHarness:
    session: Session
    client: TestClient
    lead: ActorContext
    reviewer: ActorContext
    investigator: ActorContext
    version: ClaimVersion
    permitted: dict[str, Any]
    invoiced: dict[str, Any]

    def headers(self, ctx: ActorContext) -> dict[str, str]:
        user = self.session.get(User, ctx.user_id)
        return {"x-test-issuer": user.issuer, "x-test-subject": user.subject}

    def body(self, citation: dict[str, Any], **changes: Any) -> dict[str, Any]:
        return {
            **{key: citation[key] for key in ("source_version_id", "target_type", "target_id")},
            "confirmed_value": citation["raw"],
            "reason": REASON,
            "visually_verified": False,
            **changes,
        }

    def post(
        self,
        citation: dict[str, Any],
        *,
        ctx: ActorContext | None = None,
        **changes: Any,
    ) -> Any:
        actor = ctx or self.reviewer
        return self.client.post(
            f"/api/v1/cases/{actor.case_id}/evidence-verifications",
            params={"workspace_id": actor.workspace_id},
            headers=self.headers(actor),
            json=self.body(citation, **changes),
        )

    def verify(self, citation: dict[str, Any], **changes: Any) -> dict[str, Any]:
        record = verify_value(self.session, self.reviewer, **self.body(citation, **changes))
        return {**citation, "verification": "extracted_verified", "verification_id": record.id}

    def inputs(self, **changes: Any) -> dict[str, Any]:
        return {
            "permitted": {**self.permitted, "verification": "extracted_unverified"},
            "invoiced": {**self.invoiced, "verification": "extracted_unverified"},
            **changes,
        }

    def control(self, inputs: dict[str, Any] | None = None) -> None:
        for role, citation in (inputs or self.inputs()).items():
            set_controlling_decision(
                self.session,
                self.lead,
                claim_id=self.version.claim_id,
                claim_version_id=self.version.id,
                input_role=role,
                dimensions=dict(DIMENSIONS),
                candidate_version_ids=[citation["source_version_id"]],
                selected_version_id=citation["source_version_id"],
                selected_target=citation,
                reason="Exact LI-042 / M-04 input inspected",
            )

    def run(self, inputs: dict[str, Any] | None = None) -> Computation:
        return run_computation(
            self.session,
            self.investigator,
            recipe_key=RECIPE,
            claim_id=self.version.claim_id,
            claim_version_id=self.version.id,
            inputs=inputs or self.inputs(),
            tolerance={"absolute": "10"},
            params={"scope_dimensions": dict(DIMENSIONS)},
            assumptions=["Synthetic fixture tolerance only"],
        )

    def state(self) -> dict[str, Any]:
        return {
            model.__tablename__: [
                facts(row) for row in self.session.query(model).order_by(model.id)
            ]
            for model in (
                EvidenceValueVerification,
                IntegrityBinding,
                Computation,
                ControllingSourceDecision,
                AuditEvent,
                OutboxEvent,
                Claim,
                ChallengeSnapshot,
            )
        }


@pytest.fixture
def h() -> Iterator[VerificationHarness]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def foreign_keys(connection: Any, _: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    app = FastAPI()
    install_problem_handlers(app)
    app.include_router(verification_router, prefix="/api/v1")
    app.include_router(reconcile_router, prefix="/api/v1")

    def session_override() -> Iterator[Session]:
        with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    try:
        with sessions() as session, TestClient(app, raise_server_exceptions=False) as client:
            lead = _scope(session)
            _add(
                session,
                WorkspaceMembership(
                    id=new_id(),
                    workspace_id=lead.workspace_id,
                    user_id=lead.user_id,
                    role="case_lead",
                ),
            )
            reviewer = _principal(session, lead, "reviewer")
            investigator = _principal(session, lead, "investigator")
            assert len({lead.user_id, reviewer.user_id, investigator.user_id}) == 3
            version = _claim(session, lead)
            permitted, invoiced = _evidence(session, lead), _evidence(session, lead)
            # Set synthetic invoice extraction before any verification or binding.
            cell = session.get(TableCell, invoiced["target_id"])
            cell.raw_value = cell.normalized_value = invoiced["raw"] = "1260 m"
            _add(
                session,
                Recipe(
                    id=new_id(),
                    workspace_id=lead.workspace_id,
                    recipe_key=RECIPE,
                    version=RECIPE_VERSIONS[RECIPE],
                    schema=dict(RECIPE_SCHEMAS[RECIPE]),
                    code_version=CODE_VERSION,
                ),
            )
            session.commit()
            yield VerificationHarness(
                session,
                client,
                lead,
                reviewer,
                investigator,
                version,
                permitted,
                invoiced,
            )
    finally:
        engine.dispose()


@pytest.mark.parametrize("asserted_state", ["extracted_verified", "manual"])
def test_caller_flags_without_record_stay_provisional(
    h: VerificationHarness,
    asserted_state: str,
) -> None:
    h.control()
    inputs = {
        role: {
            **citation,
            "verification": asserted_state,
            "reviewer": h.reviewer.user_id,
            "visually_verified": True,
            "verified": True,
        }
        for role, citation in h.inputs().items()
    }
    result = h.run(inputs)
    assert result.state == "provisional"
    assert result.outputs["delta"] == "60"
    for role in inputs:
        assert (
            f"{role}: input has no durable target-bound reviewer verification"
            in result.provisional_reasons
        )
        assert result.inputs[role]["verification"] == "extracted_unverified"
        assert result.inputs[role]["verification_id"] == result.inputs[role]["reviewer"] == ""
    assert h.session.query(EvidenceValueVerification).count() == 0


@pytest.mark.parametrize("field", ["reviewer", "reviewer_id", "created_at"])
def test_api_forbids_submitted_server_owned_fields(h: VerificationHarness, field: str) -> None:
    before = h.state()
    response = h.post(h.permitted, **{field: h.lead.user_id})
    assert response.status_code == 422, response.text
    assert any(
        error["type"] == "extra_forbidden" and error["loc"] == ["body", field]
        for error in response.json()["errors"]
    )
    assert h.state() == before


@pytest.mark.parametrize("kind", ["region", "table_cell"])
def test_api_derives_reviewer_utc_time_and_idempotent_record(
    h: VerificationHarness,
    kind: str,
) -> None:
    cited = _region(h.session, h.permitted) if kind == "region" else h.permitted
    h.session.commit()
    start = datetime.now(UTC)
    first = h.post(cited)
    end = datetime.now(UTC)
    assert first.status_code == 201, first.text
    dto = first.json()
    assert dto["reviewer_id"] == h.reviewer.user_id != h.lead.user_id
    timestamp = datetime.fromisoformat(dto["created_at"])
    assert timestamp.utcoffset() == timedelta(0) and start <= timestamp <= end
    assert dto["current"] is True and dto["id"]
    row = h.session.get(EvidenceValueVerification, dto["id"])
    target_row = h.session.get(Region if kind == "region" else TableCell, cited["target_id"])
    version = h.session.get(SourceVersion, cited["source_version_id"])
    artifact = h.session.get(OriginalArtifact, version.artifact_id)
    assert row.processing_run_id == target_row.run_id
    assert row.source_sha256 == artifact.sha256
    assert row.original_value == row.raw_extracted_value == row.confirmed_value == cited["raw"]
    replay = h.post(cited)
    assert replay.status_code == 201 and replay.json() == dto
    assert h.session.query(EvidenceValueVerification).count() == 1
    audits = h.session.query(AuditEvent).filter_by(action="evidence.value_verify").all()
    assert len(audits) == 1 and audits[0].actor == h.reviewer.user_id
    assert audits[0].object_id == row.id
    assert audits[0].reason == row.reason == REASON
    assert audits[0].after["reason"] == REASON
    assert h.session.query(OutboxEvent).count() == 1
    listed = h.client.get(
        f"/api/v1/cases/{h.lead.case_id}/evidence-verifications",
        params={"workspace_id": h.lead.workspace_id, "target_id": cited["target_id"]},
        headers=h.headers(h.investigator),
    )
    assert listed.status_code == 200 and listed.json()["items"] == [dto]


@pytest.mark.parametrize("kind", ["region", "table_cell"])
def test_verified_value_must_equal_this_extraction(h: VerificationHarness, kind: str) -> None:
    cited = _region(h.session, h.permitted) if kind == "region" else h.permitted
    h.session.commit()
    before = h.state()
    response = h.post(cited, confirmed_value="1260 m", visually_verified=True)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "verification_value_mismatch"
    assert h.state() == before


@pytest.mark.parametrize("other", ["sibling_cell", "region", "source_version"])
def test_verification_cannot_be_borrowed_by_another_real_target(
    h: VerificationHarness,
    other: str,
) -> None:
    if other == "sibling_cell":
        cited = _sibling_cell(h.session, h.permitted)
    elif other == "region":
        cited = _region(h.session, h.permitted)
    else:
        cited = _evidence(h.session, h.lead)  # Same value, distinct source/version/run.
    h.session.commit()
    verified = h.verify(h.permitted)
    h.control(h.inputs(permitted=cited))
    before = h.state()
    with pytest.raises(IntegrityError) as error:
        h.run(
            h.inputs(
                permitted={
                    **cited,
                    "verification": "extracted_verified",
                    "verification_id": verified["verification_id"],
                }
            )
        )
    assert error.value.code == "verification_target_mismatch"
    assert h.state() == before


def test_api_rejects_real_target_under_wrong_source_version(h: VerificationHarness) -> None:
    before = h.state()
    response = h.post({**h.permitted, "source_version_id": h.invoiced["source_version_id"]})
    assert response.status_code == 422 and response.json()["code"] == "invalid_target"
    assert h.state() == before


def _accepted_correction(h: VerificationHarness, citation: dict[str, Any]) -> CorrectionAnnotation:
    return _add(
        h.session,
        CorrectionAnnotation(
            id=new_id(),
            workspace_id=h.lead.workspace_id,
            case_id=h.lead.case_id,
            region_id=citation["target_id"],
            proposed_text="1210 m",
            status="accepted",
            proposed_by=h.investigator.user_id,
            reviewed_by=h.reviewer.user_id,
            reason=REASON,
        ),
    )


def test_accepted_correction_at_a_cannot_verify_existing_region_b(h: VerificationHarness) -> None:
    a, b = _region(h.session, h.permitted), _region(h.session, h.permitted)
    correction = _accepted_correction(h, a)
    h.session.commit()
    verified_a = h.verify(a, confirmed_value="1210 m", correction_annotation_id=correction.id)
    before = h.state()
    response = h.post(b, confirmed_value="1210 m", correction_annotation_id=correction.id)
    assert response.status_code == 422 and response.json()["code"] == "correction_target_mismatch"
    assert h.state() == before
    with pytest.raises(ComputationError, match="accepted correction"):
        h.run(
            h.inputs(
                permitted={
                    **b,
                    "raw": "1210 m",
                    "verification": "corrected",
                    "correction_annotation_id": correction.id,
                }
            )
        )
    assert h.state() == before
    row = h.session.get(EvidenceValueVerification, verified_a["verification_id"])
    assert row.target_id == a["target_id"] and row.correction_annotation_id == correction.id
    assert row.original_value == row.raw_extracted_value == "1200 m"
    assert h.session.get(Region, a["target_id"]).normalized_text == "1200 m"


@pytest.mark.parametrize("failure", ["omitted_reference", "different_value"])
def test_current_accepted_correction_requires_exact_reference_and_value(
    h: VerificationHarness,
    failure: str,
) -> None:
    cited = _region(h.session, h.permitted)
    correction = _accepted_correction(h, cited)
    h.session.commit()
    changes = (
        {"confirmed_value": "1210 m"}
        if failure == "omitted_reference"
        else {"confirmed_value": "1200 m", "correction_annotation_id": correction.id}
    )
    response = h.post(cited, **changes)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == (
        "correction_reference_required"
        if failure == "omitted_reference"
        else "correction_value_mismatch"
    )
    assert h.session.query(EvidenceValueVerification).count() == 0


@pytest.mark.parametrize("kind", ["region", "table_cell", "flagged_region"])
def test_low_quality_needs_durable_visual_confirmation_to_complete(
    h: VerificationHarness,
    kind: str,
) -> None:
    if kind == "table_cell":
        cited = _evidence(h.session, h.lead, confidence=0.3)
    else:
        cited = _region(
            h.session,
            h.permitted,
            confidence=0.95 if kind == "flagged_region" else 0.3,
            needs_visual_verification=kind == "flagged_region",
        )
    h.session.commit()
    response = h.post(cited)
    assert response.status_code == 422 and response.json()["code"] == "visual_verification_required"
    assert h.session.query(EvidenceValueVerification).count() == 0
    forged = h.inputs(
        permitted={
            **cited,
            "verification": "extracted_verified",
            "visually_verified": True,
            "reviewer": h.reviewer.user_id,
        }
    )
    h.control(forged)
    assert h.run(forged).state == "provisional"
    verified = h.verify(cited, visually_verified=True)
    invoice = h.verify(h.invoiced)
    inputs = h.inputs(permitted=verified, invoiced=invoice)
    h.control(inputs)
    result = h.run(inputs)
    assert result.state == "complete" and computation_problems(h.session, h.lead, result) == []
    assert h.session.get(EvidenceValueVerification, verified["verification_id"]).visually_verified


def test_input_raw_cannot_differ_from_its_durable_record(h: VerificationHarness) -> None:
    inputs = h.inputs(permitted=h.verify(h.permitted), invoiced=h.verify(h.invoiced))
    h.control(inputs)
    before = h.state()
    inputs["permitted"] = {**inputs["permitted"], "raw": "1000 m"}
    with pytest.raises(IntegrityError) as error:
        h.run(inputs)
    assert error.value.code == "verification_value_mismatch"
    assert h.state() == before


@pytest.mark.parametrize("stage", ["inspect", "render", "extract", "normalize"])
def test_failed_required_stage_rejects_new_and_stales_existing_verification(
    h: VerificationHarness,
    stage: str,
) -> None:
    verified = h.verify(h.permitted)
    cell = h.session.get(TableCell, h.permitted["target_id"])
    run = h.session.get(ProcessingRun, cell.run_id)
    h.session.query(ProcessingStage).filter_by(job_id=run.job_id, name=stage).one().state = "failed"
    h.session.commit()
    before = h.state()
    response = h.post(h.permitted, visually_verified=True)
    assert response.status_code == 422 and response.json()["code"] == "unavailable_extraction"
    with pytest.raises(IntegrityError) as error:
        h.run(h.inputs(permitted=verified))
    assert error.value.code == "stale_verification" and error.value.status == 409
    assert h.state() == before
    record = h.session.get(EvidenceValueVerification, verified["verification_id"])
    assert verification_dto(h.session, h.lead, record)["current"] is False


def test_new_processing_run_rejects_old_target_and_old_verification(h: VerificationHarness) -> None:
    old = h.verify(h.permitted)
    current = _replacement_run(h.session, h.permitted)
    h.session.commit()
    response = h.post(h.permitted)
    assert response.status_code == 422 and response.json()["code"] == "unavailable_extraction"
    with pytest.raises(IntegrityError) as error:
        h.run(h.inputs(permitted=old))
    assert error.value.code == "stale_verification"
    with pytest.raises(IntegrityError) as error:
        verification_for_citation(
            h.session, h.lead, {**current, "verification_id": old["verification_id"]}
        )
    assert error.value.code == "verification_target_mismatch"
    fresh = h.verify(current)
    assert fresh["verification_id"] != old["verification_id"]
    first, second = [
        h.session.get(EvidenceValueVerification, item["verification_id"]) for item in (old, fresh)
    ]
    assert first.processing_run_id != second.processing_run_id
    assert verification_dto(h.session, h.lead, second)["current"] is True


@pytest.mark.parametrize("change", ["extraction", "accepted_correction"])
def test_changed_extraction_or_correction_stales_proof(h: VerificationHarness, change: str) -> None:
    cited = _region(h.session, h.permitted)
    h.session.commit()
    verified = h.verify(cited)
    if change == "extraction":
        h.session.get(Region, cited["target_id"]).normalized_text = "1210 m"
    else:
        _accepted_correction(h, cited)
    h.session.commit()
    with pytest.raises(IntegrityError) as error:
        h.run(h.inputs(permitted=verified))
    assert error.value.code == "stale_verification"
    assert h.session.query(Computation).count() == 0


@pytest.mark.parametrize(
    "denial",
    [
        "workspace",
        "case",
        "workspace_case_mismatch",
        "investigator",
        "viewer",
        "revoked",
        "disabled",
    ],
)
def test_scope_and_review_denied_before_any_sql_mutation(
    h: VerificationHarness, denial: str
) -> None:
    actor = h.reviewer
    cited = h.permitted
    # Missing/revoked scope is concealed uniformly; existing lower-capability
    # members and disabled authenticated users retain explicit forbidden errors.
    expected = 404 if denial in {"workspace", "case", "revoked"} else 403
    if denial == "workspace":
        foreign = _scope(h.session)
        cited = _evidence(h.session, foreign)
        actor = ActorContext(h.reviewer.user_id, foreign.workspace_id, foreign.case_id)
    elif denial == "case":
        other = _add(
            h.session,
            Case(id=new_id(), workspace_id=h.lead.workspace_id, title="Other synthetic case"),
        )
        owner = _principal(
            h.session, ActorContext(h.lead.user_id, h.lead.workspace_id, other.id), "case_lead"
        )
        cited = _evidence(h.session, owner)
        actor = ActorContext(h.reviewer.user_id, owner.workspace_id, owner.case_id)
    elif denial == "workspace_case_mismatch":
        foreign = _scope(h.session)
        actor = ActorContext(h.reviewer.user_id, foreign.workspace_id, h.lead.case_id)
        expected = 404
    elif denial == "investigator":
        actor = h.investigator
    elif denial == "viewer":
        actor = _principal(h.session, h.lead, "viewer")
    elif denial == "revoked":
        h.session.query(CaseMembership).filter_by(user_id=actor.user_id).one().status = "revoked"
    else:
        h.session.get(User, actor.user_id).status = "disabled"
    h.session.commit()
    before = h.state()
    writes: list[str] = []

    def observe(_: Any, __: Any, statement: str, *args: Any) -> None:
        if statement.lstrip().split()[0].upper() in {"UPDATE", "INSERT", "DELETE"}:
            writes.append(statement)

    engine = h.session.get_bind()
    event.listen(engine, "before_cursor_execute", observe)
    try:
        response = h.post(cited, ctx=actor, visually_verified=True)
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert response.status_code == expected, response.text
    assert writes == []
    assert h.state() == before


@pytest.mark.parametrize("foreign_workspace", [True, False])
def test_real_foreign_verification_id_never_supplies_authority(
    h: VerificationHarness,
    foreign_workspace: bool,
) -> None:
    if foreign_workspace:
        owner = _scope(h.session)
    else:
        case = _add(
            h.session, Case(id=new_id(), workspace_id=h.lead.workspace_id, title="Other case")
        )
        owner = _principal(
            h.session, ActorContext(h.lead.user_id, h.lead.workspace_id, case.id), "case_lead"
        )
    cited = _evidence(h.session, owner)
    h.session.commit()
    foreign = verify_value(h.session, owner, **h.body(cited))
    before = h.state()
    with pytest.raises(IntegrityError) as error:
        h.run(
            h.inputs(
                permitted={
                    **h.permitted,
                    "verification": "extracted_verified",
                    "verification_id": foreign.id,
                }
            )
        )
    assert error.value.code == "invalid_verification"
    assert h.state() == before


def test_revoked_record_reviewer_cannot_keep_input_verified(h: VerificationHarness) -> None:
    verified = h.verify(h.permitted)
    h.session.query(CaseMembership).filter_by(user_id=h.reviewer.user_id).one().status = "revoked"
    h.session.commit()
    with pytest.raises(IntegrityError) as error:
        h.run(h.inputs(permitted=verified))
    assert error.value.code == "ineligible_verification"
    assert h.session.query(Computation).count() == 0


def test_source_write_investigator_cannot_verify_computation_input(h: VerificationHarness) -> None:
    old = h.run()  # The same real investigator can create a provisional computation.
    before = h.state()
    response = h.client.post(
        f"/api/v1/computations/{old.id}/inputs/verify",
        params={"workspace_id": h.lead.workspace_id, "case_id": h.lead.case_id},
        headers=h.headers(h.investigator),
        json={
            "role": "permitted",
            "verification": "extracted_verified",
            "reason": REASON,
            "reviewer": h.reviewer.user_id,
            "visually_verified": True,
        },
    )
    assert response.status_code == 403 and response.json()["code"] == "forbidden"
    assert h.state() == before


def test_input_verification_appends_run_and_preserves_old_computation(
    h: VerificationHarness,
) -> None:
    invoice = h.verify(h.invoiced)
    h.control()
    old = h.run(h.inputs(invoiced=invoice))
    frozen, proof = facts(old), facts(binding(h.session, h.lead, "computation", old.id))
    response = h.client.post(
        f"/api/v1/computations/{old.id}/inputs/verify",
        params={"workspace_id": h.lead.workspace_id, "case_id": h.lead.case_id},
        headers=h.headers(h.reviewer),
        json={"role": "permitted", "verification": "manual", "reason": REASON},
    )
    assert response.status_code == 200, response.text
    dto = response.json()
    assert dto["id"] != old.id and dto["supersedes_id"] == old.id
    assert dto["state"] == "complete" and dto["integrity_problems"] == []
    assert dto["inputs"]["permitted"]["reviewer"] == h.reviewer.user_id
    assert dto["inputs"]["permitted"]["verification"] == "extracted_verified"
    h.session.expire_all()
    assert facts(h.session.get(Computation, old.id)) == frozen
    assert facts(binding(h.session, h.lead, "computation", old.id)) == proof
    assert h.session.query(Computation).count() == 2
    assert h.session.query(EvidenceValueVerification).count() == 2
    with pytest.raises(IntegrityError) as error:
        verify_computation_input(
            h.session,
            h.reviewer,
            old.id,
            role="permitted",
            verification="extracted_verified",
            reason=REASON,
        )
    assert error.value.code == "state_conflict"
    assert h.session.query(Computation).count() == 2


def test_later_calculation_failure_rolls_back_verification_audit_and_run(
    h: VerificationHarness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    h.control()
    old = h.run()
    claim = h.session.get(Claim, h.version.claim_id)
    claim.state = "reviewed"
    _add(
        h.session,
        ChallengeSnapshot(
            id=new_id(),
            workspace_id=h.lead.workspace_id,
            case_id=h.lead.case_id,
            claim_id=claim.id,
            claim_version_id=h.version.id,
            status="active",
        ),
    )
    h.session.commit()
    before = h.state()
    observed: list[str] = []

    def fail_calculation(*args: Any, **kwargs: Any) -> Any:
        # Prove this fails after verification and its transactional audit/outbox insert.
        record = h.session.query(EvidenceValueVerification).one()
        observed.append(record.id)
        assert h.session.query(AuditEvent).filter_by(object_id=record.id).count() == 1
        raise ReconcileError("invalid_unit", "Injected later deterministic calculation failure")

    monkeypatch.setattr(
        "civictrace.application.reconcile.compute_quantity_variance", fail_calculation
    )
    with pytest.raises(ComputationError, match="later deterministic calculation") as error:
        verify_computation_input(
            h.session,
            h.reviewer,
            old.id,
            role="permitted",
            verification="extracted_verified",
            reason=REASON,
        )
    assert error.value.code == "invalid_unit" and len(observed) == 1
    assert h.state() == before
    assert h.session.get(EvidenceValueVerification, observed[0]) is None


@pytest.mark.parametrize("kind", ["region", "table_cell"])
def test_legitimate_scoped_verified_and_controlled_inputs_complete(
    h: VerificationHarness,
    kind: str,
) -> None:
    permitted = _region(h.session, h.permitted) if kind == "region" else h.permitted
    h.session.commit()
    inputs = h.inputs(permitted=h.verify(permitted), invoiced=h.verify(h.invoiced))
    h.control(inputs)
    result = h.run(inputs)
    assert result.state == "complete" and result.provisional_reasons == []
    assert result.outputs["permitted"] == "1200 m" and result.outputs["invoiced"] == "1260 m"
    assert result.outputs["delta"] == "60" and result.outputs["relative"] == "0.0500"
    assert result.outputs["exceeds_tolerance"] is True
    assert computation_problems(h.session, h.investigator, result) == []
    assert replay_computation(h.session, h.investigator, result.id)["match"] is True
    for role, citation in result.inputs.items():
        assert citation["verification_id"] == inputs[role]["verification_id"]
        assert citation["reviewer"] == h.reviewer.user_id
        assert citation["processing_run_id"] and citation["target_digest"]
        decision = h.session.get(ControllingSourceDecision, citation["control_decision_id"])
        assert decision.status == "confirmed" and decision.reviewer == h.lead.user_id


@pytest.mark.parametrize("operation", ["update", "delete"])
def test_database_triggers_preserve_verification_records(
    h: VerificationHarness,
    operation: str,
) -> None:
    verified = h.verify(h.permitted)
    record = h.session.get(EvidenceValueVerification, verified["verification_id"])
    before = facts(record)
    statement = (
        update(EvidenceValueVerification).values(confirmed_value="9999 m")
        if operation == "update"
        else delete(EvidenceValueVerification)
    )
    with pytest.raises(DatabaseIntegrityError, match="append-only"):
        h.session.execute(statement.where(EvidenceValueVerification.id == record.id))
    h.session.rollback()
    assert facts(h.session.get(EvidenceValueVerification, record.id)) == before


def _span_digest(h: VerificationHarness, citation: dict[str, Any]) -> str:
    response = h.client.get(
        f"/api/v1/cases/{h.reviewer.case_id}/evidence-verifications",
        params={
            "workspace_id": h.reviewer.workspace_id,
            **{key: citation[key] for key in ("source_version_id", "target_type", "target_id")},
        },
        headers=h.headers(h.reviewer),
    )
    assert response.status_code == 200, response.text
    return str(response.json()["span_source"]["target_digest"])


def test_repeated_quantity_span_verification_and_replay(h: VerificationHarness) -> None:
    line = "🚧 Permitted: 1200 m; prior: 1200 m; reference: 1200 mm"
    citation = _region(h.session, {**h.permitted, "raw": line})
    h.session.commit()
    first = line.index("1200 m")
    second = line.index("1200 m", first + 1)
    payload = {
        "start": second,
        "end": second + len("1200 m"),
        "expected_target_digest": _span_digest(h, citation),
    }
    selected = {**citation, "raw": "1200 m", "verification": "extracted_verified"}
    response = h.post(selected, text_span=payload)
    assert response.status_code == 201, response.text
    proof = response.json()
    assert proof["current"] and proof["original_value"] == line
    assert proof["text_span"]["start"] == second
    assert proof["text_span"]["end"] == payload["end"]
    assert proof["text_span"]["bbox"] == [1, 1, 100, 20]
    assert proof["correction_annotation_id"] == ""
    assert h.post(selected, text_span=payload).json()["id"] == proof["id"]

    other = h.post(
        selected,
        text_span={**payload, "start": first, "end": first + len("1200 m")},
    )
    assert other.status_code == 201, other.text
    assert other.json()["id"] != proof["id"]
    assert other.json()["target_digest"] != proof["target_digest"]

    h.session.expire_all()
    inputs = h.inputs(
        permitted={**selected, "verification_id": proof["id"]},
        invoiced=h.verify(h.invoiced),
    )
    h.control(inputs)
    run = h.run(inputs)
    assert run.state == "complete"
    assert run.inputs["permitted"]["verification_id"] == proof["id"]
    assert run.outputs["delta"] == "60"
    replay = h.client.post(
        f"/api/v1/computations/{run.id}/replay",
        params={"workspace_id": h.lead.workspace_id, "case_id": h.lead.case_id},
        headers=h.headers(h.investigator),
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["match"] is True

    switched = h.run(
        {
            **inputs,
            "permitted": {**inputs["permitted"], "verification_id": other.json()["id"]},
        }
    )
    assert switched.state == "provisional"
    assert any("quantity span differs" in reason for reason in switched.provisional_reasons)

    region = h.session.get(Region, citation["target_id"])
    # Re-review is required even when the selected bytes did not change.
    region.x0 = 2
    h.session.commit()
    with pytest.raises(IntegrityError, match="Extraction/correction/processing changed"):
        h.run(inputs)
    stale = h.post(selected, text_span=payload)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_verification"


@pytest.mark.parametrize(
    ("line", "value", "accepted"),
    [
        ("Permitted: 500 m", "00 m", False),
        ("Permitted: .5 m", "5 m", False),
        ("Permitted: − 500 m", "500 m", False),
        ("Permitted: −500 m", "500 m", False),
        ("Permitted: −500 m", "−500 m", True),
        ("Permitted: 1,250.5 m", "250.5 m", False),
        ("Permitted: 1,250.5 m", "1,250.5 m", True),
        ("Permitted: 12,5 m", "12,5 m", False),
        ("Permitted: 500 mm", "500 m", False),
        ("Permitted: 500 m/s", "500 m", False),
    ],
)
def test_table_cell_quantity_span_boundaries(
    h: VerificationHarness, line: str, value: str, accepted: bool
) -> None:
    cell = h.session.get(TableCell, h.permitted["target_id"])
    cell.normalized_value = line
    h.session.commit()
    start = line.index(value)
    response = h.post(
        {**h.permitted, "raw": value},
        text_span={
            "start": start,
            "end": start + len(value),
            "expected_target_digest": _span_digest(h, h.permitted),
        },
    )
    assert response.status_code == (201 if accepted else 422), response.text
