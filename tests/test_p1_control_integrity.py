"""Adversarial control proofs on disposable SQLite, with real grants and lineage."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext
from civictrace.application.control import (
    ControlError,
    clear_decision,
    control_problems,
    review_relationship,
    set_controlling_decision,
)
from civictrace.application.evidence_verification import verify_value
from civictrace.application.integrity import bind, binding
from civictrace.domain import new_id
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_claims import Claim, ClaimTemplate, ClaimVersion, PolicyPack
from civictrace.infrastructure.models_control import (
    ControllingSourceDecision,
    DependencyRecord,
    SupersessionRelationship,
)
from civictrace.infrastructure.models_corpus import (
    OriginalArtifact,
    ProcessingJob,
    ProcessingStage,
    Source,
    SourceVersion,
)
from civictrace.infrastructure.models_identity import (
    AuditEvent,
    Base,
    Case,
    CaseMembership,
    User,
    Workspace,
)
from civictrace.infrastructure.models_integrity import IntegrityBinding
from civictrace.infrastructure.models_processing import (
    ExtractedTable,
    Page,
    ProcessingProfile,
    ProcessingRun,
    Region,
    TableCell,
)
from civictrace.infrastructure.models_reconcile import Computation, Recipe
from civictrace.infrastructure.models_review import ChallengeSnapshot

DIMENSIONS = {"line_item": "LI-042", "milestone": "M-04"}


def _add(session: Session, row: Any) -> Any:
    session.add(row)
    session.flush()
    return row


def _scope(session: Session) -> ActorContext:
    user = _add(session, User(id=new_id(), issuer="fixture", subject=new_id()))
    workspace = _add(session, Workspace(id=new_id(), name="Disposable control test"))
    case = _add(session, Case(id=new_id(), workspace_id=workspace.id, title="Control scope"))
    _add(
        session,
        CaseMembership(
            id=new_id(),
            workspace_id=workspace.id,
            case_id=case.id,
            user_id=user.id,
            role="case_lead",
            status="active",
        ),
    )
    return ActorContext(user.id, workspace.id, case.id)


def _claim(session: Session, ctx: ActorContext) -> ClaimVersion:
    pack = _add(
        session,
        PolicyPack(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            pack_id="control-fixture",
            version="1",
        ),
    )
    template = _add(
        session,
        ClaimTemplate(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            pack_id=pack.id,
            template_key="quantity-variance-v1",
            version="1",
            claim_type="quantity_variance",
        ),
    )
    claim = _add(
        session,
        Claim(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            template_id=template.id,
            created_by=ctx.user_id,
        ),
    )
    return _add(
        session,
        ClaimVersion(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_id=claim.id,
            version_no=1,
            structured_assertion={"line_item_ref": "LI-042", "milestone_ref": "M-04"},
            scope="Untrusted free-text LI-999",
            created_by=ctx.user_id,
        ),
    )


def _evidence(session: Session, ctx: ActorContext, *, confidence: float = 0.95) -> dict[str, str]:
    scope = {"workspace_id": ctx.workspace_id, "case_id": ctx.case_id}
    artifact = _add(
        session,
        OriginalArtifact(
            id=new_id(),
            sha256=new_id().replace("-", "").ljust(64, "0"),
            size_bytes=100,
            detected_mime="application/pdf",
            object_key="disposable-fixture",
            scan_status="clean",
        ),
    )
    source = _add(session, Source(id=new_id(), **scope, access_basis="synthetic fixture"))
    version = _add(
        session,
        SourceVersion(
            id=new_id(),
            **scope,
            source_id=source.id,
            artifact_id=artifact.id,
            processing_status="succeeded",
        ),
    )
    job = _add(
        session,
        ProcessingJob(
            id=new_id(),
            **scope,
            source_version_id=version.id,
            state="succeeded",
        ),
    )
    for name in ("inspect", "render", "extract", "normalize"):
        _add(session, ProcessingStage(id=new_id(), job_id=job.id, name=name, state="succeeded"))
    profile = _add(session, ProcessingProfile(id=new_id(), profile_version=new_id()))
    run = _add(
        session,
        ProcessingRun(
            id=new_id(),
            **scope,
            job_id=job.id,
            source_version_id=version.id,
            profile_id=profile.id,
            run_key=new_id(),
            state="succeeded",
        ),
    )
    lineage = {**scope, "source_version_id": version.id, "run_id": run.id}
    page = _add(
        session,
        Page(
            id=new_id(),
            **lineage,
            page_index=0,
            width_pt=612,
            height_pt=792,
        ),
    )
    table = _add(
        session,
        ExtractedTable(
            id=new_id(),
            **lineage,
            page_id=page.id,
            n_rows=1,
            n_cols=2,
            confidence=confidence,
        ),
    )
    cell = _add(
        session,
        TableCell(
            id=new_id(),
            **lineage,
            page_id=page.id,
            table_id=table.id,
            row=0,
            col=1,
            raw_value="1200 m",
            normalized_value="1200 m",
            confidence=confidence,
        ),
    )
    return {
        "source_version_id": version.id,
        "target_type": "table_cell",
        "target_id": cell.id,
        "raw": "1200 m",
    }


@dataclass
class Harness:
    session: Session
    ctx: ActorContext
    version: ClaimVersion
    x: dict[str, str]
    y: dict[str, str]

    def decide(
        self, citation: dict[str, str] | None = None, **changes: Any
    ) -> ControllingSourceDecision:
        cited = self.x if citation is None else citation
        values = {
            "claim_id": self.version.claim_id,
            "input_role": "permitted",
            "dimensions": DIMENSIONS,
            "scope_label": "Declared scope",
            "candidate_version_ids": [cited["source_version_id"]],
            "selected_version_id": cited["source_version_id"],
            "selected_target": cited,
            "reason": "Inspected exact schedule target",
        }
        return set_controlling_decision(self.session, self.ctx, **{**values, **changes})

    def problems(self, citation: dict[str, str] | None = None, **params: Any) -> list[str]:
        return control_problems(
            self.session,
            self.ctx,
            self.version.id,
            {"permitted": self.x if citation is None else citation},
            ["permitted"],
            params,
        )

    def relationship(self, **changes: Any) -> SupersessionRelationship:
        values = {
            "id": new_id(),
            "workspace_id": self.ctx.workspace_id,
            "case_id": self.ctx.case_id,
            "earlier_version_id": self.x["source_version_id"],
            "later_version_id": self.y["source_version_id"],
            "applicability": dict(DIMENSIONS),
            "basis_earlier": dict(self.x),
            "basis_later": dict(self.y),
            "status": "proposed",
            "confidence": "exact",
            "created_by": self.ctx.user_id,
        }
        row = _add(self.session, SupersessionRelationship(**{**values, **changes}))
        self.session.commit()
        return row


@pytest.fixture
def h() -> Iterator[Harness]:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def foreign_keys(connection: Any, _: Any) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as session:
        ctx = _scope(session)
        version = _claim(session, ctx)
        x, y = _evidence(session, ctx), _evidence(session, ctx)
        session.commit()
        yield Harness(session, ctx, version, x, y)
    engine.dispose()


def test_exact_binding_and_server_identity(h: Harness) -> None:
    row = h.decide(selected_target={**h.x, "reviewer": "forged", "target_digest": "forged"})
    proof = binding(h.session, h.ctx, "control", row.id)
    assert row.status == "confirmed" and row.reviewer == h.ctx.user_id
    assert proof is not None and proof.claim_version_id == h.version.id
    assert proof.payload["dimensions"] == DIMENSIONS
    assert row.selected_target["target_digest"] != "forged"
    assert "reviewer" not in row.selected_target
    assert h.problems() == []
    assert h.problems(scope_dimensions=DIMENSIONS) == []
    assert h.problems(scope_dimensions={"line_item": "LI-999"})
    assert h.problems(h.y)  # X cannot authorize Y, even if values are identical.


def test_same_source_different_target_cannot_borrow_control(h: Harness) -> None:
    h.decide()
    cell = h.session.get(TableCell, h.x["target_id"])
    other = _add(
        h.session,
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
            confidence=0.95,
            normalized_value="1200 m",
        ),
    )
    h.session.commit()
    assert h.problems({**h.x, "target_id": other.id})


@pytest.mark.parametrize(
    "citation",
    [
        {},
        {"target_type": "table_cell", "note": "looks exact"},
        {"target_type": "metadata_field", "target_id": "asserted_effective_date"},
        {"target_type": "table_cell", "target_id": "arbitrary"},
        {"target_type": "table_cell", "target_id": {"forged": "identity"}},
    ],
)
def test_empty_or_arbitrary_targets_never_confirm(h: Harness, citation: dict) -> None:
    with pytest.raises(IntegrityError):
        h.decide(selected_target=citation)
    assert h.session.query(ControllingSourceDecision).count() == 0
    assert h.session.query(IntegrityBinding).count() == 0
    assert h.session.query(AuditEvent).count() == 0


def test_target_version_and_candidate_membership_are_exact(h: Harness) -> None:
    with pytest.raises(IntegrityError):
        h.decide(selected_target=h.y)
    with pytest.raises(ControlError, match="candidate"):
        h.decide(selected_version_id=h.y["source_version_id"])
    with pytest.raises(ControlError, match="unique"):
        h.decide(candidate_version_ids=[h.x["source_version_id"]] * 2)


@pytest.mark.parametrize(
    "dimensions",
    [
        {"unknown": "value"},
        {"line_item": ""},
        {"line_item": 42},
        {"period_start": "2024-02-30"},
        {"period_start": "20240101"},
        {"period_start": "2024-06-01", "period_end": "2024-01-01"},
    ],
)
def test_malformed_dimensions_roll_back(h: Harness, dimensions: dict) -> None:
    with pytest.raises(ControlError):
        h.decide(dimensions=dimensions)
    assert h.session.query(ControllingSourceDecision).count() == 0


@pytest.mark.parametrize(
    "dimensions", [{}, {"line_item": "LI-042"}, {**DIMENSIONS, "project": "unproven"}]
)
def test_unknown_or_missing_scope_is_ambiguous(h: Harness, dimensions: dict) -> None:
    assert h.decide(dimensions=dimensions).status == "ambiguous"
    assert h.problems()


def test_assertion_identity_wins_over_free_text_and_caller_scope(h: Harness) -> None:
    for dimensions in ({**DIMENSIONS, "line_item": "LI-999"}, {**DIMENSIONS, "milestone": "M-99"}):
        with pytest.raises(ControlError, match="current assertion"):
            h.decide(dimensions=dimensions)
    h.version.structured_assertion = {}
    h.session.commit()
    assert h.decide().status == "ambiguous"  # No identity can be inferred from wording/scope.


def test_omitted_version_derives_current_but_explicit_old_foreign_rejected(h: Harness) -> None:
    old = h.version
    h.decide(claim_version_id=old.id)
    claim = h.session.get(Claim, old.claim_id)
    claim.version_no = 2
    h.version = _add(
        h.session,
        ClaimVersion(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            case_id=h.ctx.case_id,
            claim_id=claim.id,
            version_no=2,
            structured_assertion=dict(old.structured_assertion),
        ),
    )
    foreign_ctx = _scope(h.session)
    foreign = _claim(h.session, foreign_ctx)
    h.session.commit()
    assert h.problems()  # Historical decision did not migrate to version 2.
    assert control_problems(h.session, h.ctx, old.id, {"permitted": h.x}, ["permitted"], {})
    for identity in (old.id, foreign.id, "missing"):
        with pytest.raises(IntegrityError):
            h.decide(claim_version_id=identity)
    row = h.decide()
    assert binding(h.session, h.ctx, "control", row.id).claim_version_id == h.version.id
    assert h.problems() == []


def test_cross_workspace_and_case_ids_fail_before_mutation(h: Harness) -> None:
    foreign_ctx = _scope(h.session)
    foreign_version = _claim(h.session, foreign_ctx)
    foreign_target = _evidence(h.session, foreign_ctx)
    same_workspace_case = _add(
        h.session,
        Case(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            title="Unrelated case",
        ),
    )
    other_ctx = ActorContext(h.ctx.user_id, h.ctx.workspace_id, same_workspace_case.id)
    other_target = _evidence(h.session, other_ctx)
    h.session.commit()
    for changes in (
        {"claim_id": foreign_version.claim_id},
        {"candidate_version_ids": [foreign_target["source_version_id"]]},
        {"selected_target": {**h.x, "target_id": foreign_target["target_id"]}},
        {"candidate_version_ids": [other_target["source_version_id"]]},
    ):
        with pytest.raises(IntegrityError):
            h.decide(**changes)
    with pytest.raises(IntegrityError):
        control_problems(h.session, h.ctx, foreign_version.id, {}, [], {})
    for cited in (foreign_target, {**h.x, "target_id": foreign_target["target_id"]}):
        with pytest.raises(IntegrityError):
            h.problems(cited)
    forged = ActorContext(h.ctx.user_id, foreign_ctx.workspace_id, h.ctx.case_id)
    with pytest.raises(IntegrityError):
        set_controlling_decision(h.session, forged, claim_id=h.version.claim_id)
    assert h.session.query(ControllingSourceDecision).count() == 0


@pytest.mark.parametrize("role,status", [("investigator", "active"), ("case_lead", "revoked")])
def test_actual_grants_required_for_all_mutating_commands(
    h: Harness, role: str, status: str
) -> None:
    row = h.decide()
    relationship = h.relationship()
    grant = h.session.query(CaseMembership).filter_by(user_id=h.ctx.user_id).one()
    grant.role, grant.status = role, status
    h.session.commit()
    for command in (
        lambda: h.decide(),
        lambda: clear_decision(h.session, h.ctx, row.id),
        lambda: review_relationship(
            h.session, h.ctx, relationship.id, action="confirm", reason="x"
        ),
    ):
        with pytest.raises(IntegrityError) as exc:
            command()
        assert exc.value.status == 403
    assert h.session.get(ControllingSourceDecision, row.id).status == "confirmed"


def test_low_confidence_needs_durable_verification_not_flags(h: Harness) -> None:
    low = _evidence(h.session, h.ctx, confidence=0.3)
    h.session.commit()
    row = h.decide(
        low, selected_target={**low, "visually_verified": True, "reviewer": h.ctx.user_id}
    )
    assert row.status == "ambiguous" and h.problems(low)
    verification = verify_value(
        h.session,
        h.ctx,
        source_version_id=low["source_version_id"],
        target_type=low["target_type"],
        target_id=low["target_id"],
        confirmed_value="1200 m",
        reason="Read exact cell on rendered page",
        visually_verified=True,
    )
    row = h.decide(low, selected_target={**low, "verification_id": verification.id})
    assert row.status == "confirmed" and h.problems(low) == []
    with pytest.raises(IntegrityError):
        h.decide(selected_target={**h.x, "verification_id": verification.id})


@pytest.mark.parametrize("stage", ["inspect", "render", "extract", "normalize"])
def test_required_processing_failures_block_control(h: Harness, stage: str) -> None:
    cell = h.session.get(TableCell, h.x["target_id"])
    run = h.session.get(ProcessingRun, cell.run_id)
    row = h.session.query(ProcessingStage).filter_by(job_id=run.job_id, name=stage).one()
    row.state = "failed"
    h.session.commit()
    with pytest.raises(IntegrityError, match="incomplete"):
        h.decide()


def test_region_targets_have_the_same_provenance_gate(h: Harness) -> None:
    cell = h.session.get(TableCell, h.x["target_id"])
    region = _add(
        h.session,
        Region(
            id=new_id(),
            workspace_id=cell.workspace_id,
            case_id=cell.case_id,
            page_id=cell.page_id,
            source_version_id=cell.source_version_id,
            run_id=cell.run_id,
            x0=1,
            y0=1,
            x1=10,
            y1=10,
            raw_text="1200 m",
            normalized_text="1200 m",
            confidence=0.99,
        ),
    )
    h.session.commit()
    citation = {**h.x, "target_type": "region", "target_id": region.id}
    assert h.decide(citation).status == "confirmed"
    assert h.problems(citation) == []


def test_partial_row_amendment_does_not_supersede_a_disjoint_row(h: Harness) -> None:
    relationship = h.relationship(applicability={"line_item": "LI-099", "milestone": "M-04"})
    review_relationship(
        h.session, h.ctx, relationship.id, action="confirm", reason="Other row only"
    )
    assert h.decide().status == "confirmed"
    assert h.problems() == []


def test_nonparty_invoice_is_not_blocked_by_schedule_conflicts(h: Harness) -> None:
    h.relationship(status="conflicted")
    invoice = _evidence(h.session, h.ctx)
    h.session.commit()
    assert h.decide(invoice).status == "confirmed"
    assert h.problems(invoice) == []


@pytest.mark.parametrize("status", ["proposed", "ambiguous", "conflicted"])
def test_relevant_unresolved_relationships_cannot_confirm(h: Harness, status: str) -> None:
    h.relationship(status=status)
    with pytest.raises(ControlError, match="conflicted"):
        h.decide(h.y)


@pytest.mark.parametrize("applicability", [{}, {"line_item": "LI-042"}])
def test_missing_relationship_scope_is_ambiguous(h: Harness, applicability: dict) -> None:
    h.relationship(applicability=applicability)
    assert h.decide(h.y).status == "ambiguous"
    assert h.problems(h.y)


def test_confirmed_earlier_is_superseded_only_in_matching_scope(h: Harness) -> None:
    rel = h.relationship()
    review_relationship(h.session, h.ctx, rel.id, action="confirm", reason="Exact replacement")
    with pytest.raises(ControlError, match="superseded"):
        h.decide()
    assert h.decide(h.y).status == "confirmed" and h.problems(h.y) == []


def test_competing_confirmed_successors_remain_conflicted(h: Harness) -> None:
    first = h.relationship()
    review_relationship(h.session, h.ctx, first.id, action="confirm", reason="A2 row")
    z = _evidence(h.session, h.ctx)
    second = h.relationship(later_version_id=z["source_version_id"], basis_later=z)
    review_relationship(h.session, h.ctx, second.id, action="confirm", reason="Competing A3 row")
    for citation in (h.y, z):
        with pytest.raises(ControlError, match="conflicted"):
            h.decide(citation)


@pytest.mark.parametrize(
    "basis", [{"note": "exact row"}, {"target_type": "table_cell", "target_id": "fake"}]
)
def test_relationship_note_only_or_fake_basis_cannot_confirm(h: Harness, basis: dict) -> None:
    rel = h.relationship(basis_earlier=basis)
    with pytest.raises(IntegrityError):
        review_relationship(
            h.session, h.ctx, rel.id, action="confirm", reason="Cannot substitute notes"
        )
    assert h.session.get(SupersessionRelationship, rel.id).status == "proposed"


def test_relationship_basis_must_belong_to_each_exact_version(h: Harness) -> None:
    rel = h.relationship(basis_earlier=h.y)
    with pytest.raises(IntegrityError):
        review_relationship(h.session, h.ctx, rel.id, action="confirm", reason="Wrong version")


def test_relationship_conflict_cannot_be_silently_resolved(h: Harness) -> None:
    rel = h.relationship(status="conflicted")
    with pytest.raises(ControlError, match="conflicted"):
        review_relationship(h.session, h.ctx, rel.id, action="confirm", reason="Just choose it")


@pytest.mark.parametrize("action", ["confirm", "reject", "mark_ambiguous", "mark_conflicted"])
def test_relationship_review_requires_reason(h: Harness, action: str) -> None:
    rel = h.relationship()
    with pytest.raises(ControlError, match="reason"):
        review_relationship(h.session, h.ctx, rel.id, action=action, reason=" ")


@pytest.mark.parametrize("action", ["confirm", "reject", "mark_ambiguous", "mark_conflicted"])
def test_relationship_changes_revoke_dependent_control_only(h: Harness, action: str) -> None:
    dependent = h.decide()
    invoice = _evidence(h.session, h.ctx)
    unrelated = h.decide(invoice, input_role="invoiced")
    rel = h.relationship()
    review_relationship(
        h.session, h.ctx, rel.id, action=action, reason="Reassessed exact relationship"
    )
    assert h.session.get(ControllingSourceDecision, dependent.id).status == "stale"
    assert h.session.get(ControllingSourceDecision, unrelated.id).status == "confirmed"
    assert h.problems()


def test_disjoint_relationship_review_preserves_control(h: Harness) -> None:
    row = h.decide()
    rel = h.relationship(applicability={"line_item": "LI-099"})
    review_relationship(h.session, h.ctx, rel.id, action="confirm", reason="Other row")
    assert row.status == "confirmed" and h.problems() == []


def test_legacy_decision_is_readable_but_never_authority(h: Harness) -> None:
    legacy = _add(
        h.session,
        ControllingSourceDecision(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            case_id=h.ctx.case_id,
            claim_id=h.version.claim_id,
            input_role="permitted",
            status="confirmed",
            selected_version_id=h.x["source_version_id"],
            selected_target=dict(h.x),
        ),
    )
    h.session.commit()
    assert h.problems()
    h.decide()
    assert h.problems() == []
    assert h.session.get(ControllingSourceDecision, legacy.id).status == "confirmed"
    assert binding(h.session, h.ctx, "control", legacy.id) is None


def test_exactly_one_current_control_is_required(h: Harness) -> None:
    first = h.decide()
    second = h.decide(h.y)
    assert first.status == "stale" and second.status == "confirmed"
    assert h.problems() and h.problems(h.y) == []
    # Simulate preexisting inconsistent dual-current rows; no latest-label winner.
    duplicate = _add(
        h.session,
        ControllingSourceDecision(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            case_id=h.ctx.case_id,
            claim_id=h.version.claim_id,
            input_role="permitted",
            status="confirmed",
            selected_version_id=h.y["source_version_id"],
            selected_target=dict(second.selected_target),
            scope_label=second.scope_label,
            reviewer=h.ctx.user_id,
            candidate_version_ids=[h.y["source_version_id"]],
        ),
    )
    payload = dict(binding(h.session, h.ctx, "control", second.id).payload)
    bind(h.session, h.ctx, "control", duplicate.id, h.version, payload)
    h.session.commit()
    assert h.problems(h.y)


@pytest.mark.parametrize("change", ["digest", "run", "dependency", "cleared", "stale", "label"])
def test_lazy_proof_rejects_changed_or_invalidated_control(h: Harness, change: str) -> None:
    row = h.decide()
    if change == "digest":
        h.session.get(TableCell, h.x["target_id"]).normalized_value = "1300 m"
    elif change == "run":
        cell = h.session.get(TableCell, h.x["target_id"])
        run = h.session.get(ProcessingRun, cell.run_id)
        _add(
            h.session,
            ProcessingRun(
                id=new_id(),
                workspace_id=h.ctx.workspace_id,
                case_id=h.ctx.case_id,
                source_version_id=run.source_version_id,
                job_id=run.job_id,
                profile_id=run.profile_id,
                run_key=new_id(),
                state="succeeded",
            ),
        )
    elif change == "dependency":
        _add(
            h.session,
            DependencyRecord(
                id=new_id(),
                workspace_id=h.ctx.workspace_id,
                case_id=h.ctx.case_id,
                source_version_id=h.y["source_version_id"],
                dependent_type="controlling_decision",
                dependent_id=row.id,
                status="invalidated",
                reason="Changed control dependency",
            ),
        )
    elif change == "label":
        row.selected_version_id = h.y["source_version_id"]
    else:
        row.status = change
    h.session.commit()
    assert h.problems()


@pytest.mark.parametrize("operation", ["replace", "clear"])
def test_control_changes_invalidate_readiness_and_computations(h: Harness, operation: str) -> None:
    row = h.decide()
    claim = h.session.get(Claim, h.version.claim_id)
    claim.state = "approved_for_export"
    snapshot = _add(
        h.session,
        ChallengeSnapshot(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            case_id=h.ctx.case_id,
            claim_id=claim.id,
            claim_version_id=h.version.id,
            status="active",
        ),
    )
    recipe = _add(
        h.session,
        Recipe(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            recipe_key="fixture",
            version="1",
        ),
    )
    computation = _add(
        h.session,
        Computation(
            id=new_id(),
            workspace_id=h.ctx.workspace_id,
            case_id=h.ctx.case_id,
            claim_id=claim.id,
            claim_version_id=h.version.id,
            recipe_id=recipe.id,
            state="complete",
            result_digest="fixture",
            code_version="fixture",
        ),
    )
    h.session.commit()
    if operation == "clear":
        clear_decision(h.session, h.ctx, row.id)
    else:
        h.decide(h.y)
    assert snapshot.status == "superseded"
    assert claim.state == "evidence_gathering"
    assert computation.state == "invalidated"
    assert h.problems()
    assert binding(h.session, h.ctx, "control", row.id) is not None
    assert all(event.actor == h.ctx.user_id for event in h.session.query(AuditEvent))


def test_missing_schema_blocks_new_authority_without_changing_legacy_rows(h: Harness) -> None:
    row = h.decide()
    IntegrityBinding.__table__.drop(h.session.get_bind())
    with pytest.raises(IntegrityError) as exc:
        h.decide(h.y)
    assert exc.value.code == "integrity_schema_required"
    assert h.session.get(ControllingSourceDecision, row.id).status == "confirmed"
    assert h.problems()


@pytest.mark.parametrize(
    "start,end,expected",
    [
        ("2023-01-01", "2023-12-31", "confirmed"),
        ("2024-03-01", "2024-06-30", "ambiguous"),
        ("2024-01-01", "2024-12-31", "confirmed"),
    ],
)
def test_period_scope_requires_full_explicit_coverage(
    h: Harness,
    start: str,
    end: str,
    expected: str,
) -> None:
    dimensions = {**DIMENSIONS, "period_start": "2024-01-01", "period_end": "2024-12-31"}
    h.version.structured_assertion = {
        **h.version.structured_assertion,
        "period_start": "2024-01-01",
        "period_end": "2024-12-31",
    }
    rel = h.relationship(applicability={**DIMENSIONS, "period_start": start, "period_end": end})
    review_relationship(h.session, h.ctx, rel.id, action="confirm", reason="Bound interval only")
    row = h.decide(h.y, dimensions=dimensions)
    assert row.status == expected
    assert bool(h.problems(h.y)) == (expected == "ambiguous")


def test_connected_competing_relationship_review_invalidates_a_later_selection(h: Harness) -> None:
    first = h.relationship()
    review_relationship(h.session, h.ctx, first.id, action="confirm", reason="A2 replaces original")
    row = h.decide(h.y)
    z = _evidence(h.session, h.ctx)
    second = h.relationship(later_version_id=z["source_version_id"], basis_later=z)
    review_relationship(h.session, h.ctx, second.id, action="confirm", reason="Competing A3")
    assert row.status == "stale" and h.problems(h.y)


def test_rejected_relationship_does_not_establish_supersession(h: Harness) -> None:
    rel = h.relationship()
    review_relationship(h.session, h.ctx, rel.id, action="reject", reason="Replacement unsupported")
    assert h.decide().status == "confirmed"
    assert h.problems() == []


def test_empty_selection_is_explicit_ambiguity_and_revokes_old_control(h: Harness) -> None:
    old = h.decide()
    empty = h.decide(selected_version_id="", selected_target={})
    assert old.status == "stale" and empty.status == "ambiguous" and h.problems()
    assert binding(h.session, h.ctx, "control", empty.id).payload["target_id"] == ""


def test_different_role_and_foreign_decision_ids_cannot_supply_authority(h: Harness) -> None:
    row = h.decide(input_role="invoiced")
    assert h.problems()
    foreign = _scope(h.session)
    foreign_version = _claim(h.session, foreign)
    foreign_target = _evidence(h.session, foreign)
    h.session.commit()
    other = set_controlling_decision(
        h.session,
        foreign,
        claim_id=foreign_version.claim_id,
        input_role="permitted",
        dimensions=DIMENSIONS,
        candidate_version_ids=[foreign_target["source_version_id"]],
        selected_version_id=foreign_target["source_version_id"],
        selected_target=foreign_target,
        reason="Other case only",
    )
    with pytest.raises(IntegrityError):
        clear_decision(h.session, h.ctx, other.id)
    assert h.session.get(ControllingSourceDecision, row.id).status == "confirmed"
    assert control_problems(h.session, h.ctx, h.version.id, {}, ["permitted"], {})


def test_forged_input_processing_fingerprint_is_provisional(h: Harness) -> None:
    h.decide()
    assert h.problems({**h.x, "processing_run_id": "some-other-run"})
    assert h.problems({**h.x, "target_digest": "some-other-fingerprint"})


def test_invalid_verification_and_missing_reason_cannot_create_authority(h: Harness) -> None:
    with pytest.raises(IntegrityError):
        h.decide(selected_target={**h.x, "verification_id": {"forged": "identity"}})
    with pytest.raises(ControlError, match="reason"):
        h.decide(reason="  ")
    assert h.session.query(ControllingSourceDecision).count() == 0


def test_error_after_binding_rolls_back_decision_binding_and_invalidation(
    h: Harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = h.decide()
    count = h.session.query(AuditEvent).count()

    def fail_audit(*_: Any, **__: Any) -> None:
        raise RuntimeError("forced transactional failure")

    monkeypatch.setattr("civictrace.application.control._audit", fail_audit)
    with pytest.raises(RuntimeError, match="transactional failure"):
        h.decide(h.y)
    assert h.session.query(ControllingSourceDecision).count() == 1
    assert h.session.query(IntegrityBinding).count() == 1
    assert h.session.query(AuditEvent).count() == count
    assert h.session.get(ControllingSourceDecision, original.id).status == "confirmed"
    assert h.problems() == []
