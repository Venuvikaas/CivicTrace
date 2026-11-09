"""Shared P1 scope, target, serialization and material-snapshot contracts.

Helpers never commit. Every consequential command locks before mutation and
owns one commit; the guard rolls the whole transaction back on failure.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar, cast

from sqlalchemy import inspect, update
from sqlalchemy.exc import IntegrityError as DatabaseIntegrityError
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, case_role
from civictrace.domain import new_id
from civictrace.domain.identity import ROLE_CAPABILITIES
from civictrace.domain.integrity import MATERIAL_SCHEMA, IntegrityError, canonical_value, digest
from civictrace.infrastructure.models_claims import (
    Claim,
    ClaimTemplate,
    ClaimVersion,
    CoverageEntry,
    EvidenceLink,
    EvidenceRequirement,
)
from civictrace.infrastructure.models_control import (
    ControllingSourceDecision,
    SupersessionRelationship,
)
from civictrace.infrastructure.models_corpus import (
    OriginalArtifact,
    ProcessingJob,
    ProcessingStage,
    Source,
    SourceVersion,
)
from civictrace.infrastructure.models_identity import Case, Workspace
from civictrace.infrastructure.models_integrity import (
    INTEGRITY_TABLES,
    EvidenceValueVerification,
    IntegrityBinding,
)
from civictrace.infrastructure.models_processing import (
    CorrectionAnnotation,
    DerivedRepresentation,
    ImageRegion,
    Page,
    ProcessingProfile,
    ProcessingRun,
    Region,
    TableCell,
)
from civictrace.infrastructure.models_reconcile import Computation, Recipe
from civictrace.infrastructure.models_review import (
    DEFAULT_POLICY,
    AlternativeExplanation,
    ApprovalPolicy,
    ChallengeSnapshot,
    Correction,
    Dispute,
    Retraction,
)

F = TypeVar("F", bound=Callable[..., Any])


def schema_available(session: Session) -> bool:
    return INTEGRITY_TABLES.issubset(set(inspect(session.connection()).get_table_names()))


def require_schema(session: Session) -> None:
    if not schema_available(session):
        raise IntegrityError(
            "integrity_schema_required",
            "P1 verification/review schema is not installed. Source browsing remains available; "
            "apply the additive migration only after backup, safety checks and authorization.",
            503,
        )


def require_scope(session: Session, ctx: ActorContext, capability: str = "source_read") -> Case:
    case = (
        session.query(Case).filter_by(id=ctx.case_id, workspace_id=ctx.workspace_id).one_or_none()
    )
    if case is None:
        raise IntegrityError("not_found", "Case not found in this workspace.", 404)
    if not eligible_reviewer(session, ctx, ctx.user_id, capability):
        raise IntegrityError(
            "forbidden", "An active case grant with the required capability is needed.", 403
        )
    return case


def lock_scope(session: Session, ctx: ActorContext, capability: str = "source_write") -> Case:
    require_scope(session, ctx, capability)
    # A real no-op UPDATE locks on SQLite and PostgreSQL. All P1 material writers
    # share this workspace guard; PostgreSQL retains it to transaction end.
    session.execute(
        update(Workspace).where(Workspace.id == ctx.workspace_id).values(status=Workspace.status)
    )
    session.execute(
        update(Case)
        .where(
            Case.id == ctx.case_id,
            Case.workspace_id == ctx.workspace_id,
        )
        .values(status=Case.status)
    )
    # Recheck grants after obtaining the serialization guard.
    return require_scope(session, ctx, capability)


def guarded(capability: str = "source_write", *, schema: bool = False) -> Callable[[F], F]:
    def decorate(function: F) -> F:
        @wraps(function)
        def command(session: Session, ctx: ActorContext, *args: Any, **kwargs: Any) -> Any:
            try:
                lock_scope(session, ctx, capability)
                if schema:
                    require_schema(session)
                return function(session, ctx, *args, **kwargs)
            except (OperationalError, DatabaseIntegrityError) as exc:
                session.rollback()
                raise IntegrityError(
                    "state_conflict", "Concurrent or duplicate state change; reload and retry.", 409
                ) from exc
            except Exception:
                session.rollback()
                raise

        return cast(F, command)

    return decorate


def current_version(session: Session, ctx: ActorContext, claim_id: str) -> ClaimVersion:
    require_scope(session, ctx)
    claim = (
        session.query(Claim)
        .filter_by(
            id=claim_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if claim is None:
        raise IntegrityError("not_found", "Claim not found in this case.", 404)
    version = (
        session.query(ClaimVersion)
        .filter_by(
            claim_id=claim.id,
            version_no=claim.version_no,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if version is None:
        raise IntegrityError("invalid_provenance", "Current claim version is absent.")
    return version


def eligible_reviewer(
    session: Session, ctx: ActorContext, user_id: str, capability: str = "review"
) -> bool:
    role = case_role(session, user_id, ctx.case_id or "", ctx.workspace_id)
    return capability in ROLE_CAPABILITIES.get(role or "", frozenset())


def facts(row: Any, *, exclude: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        column.key: canonical_value(getattr(row, column.key))
        for column in row.__table__.columns
        if column.key not in exclude
    }


def target(
    session: Session,
    ctx: ActorContext,
    source_version_id: str,
    target_type: str,
    target_id: str,
) -> dict[str, Any]:
    """Resolve source -> original -> run -> page -> exact target before trusting it."""
    require_scope(session, ctx)
    version = (
        session.query(SourceVersion)
        .filter_by(
            id=source_version_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    models: dict[str, type[Region] | type[TableCell] | type[ImageRegion]] = {
        "region": Region,
        "table_cell": TableCell,
        "image_region": ImageRegion,
    }
    model = models.get(target_type)
    if version is None or model is None:
        raise IntegrityError(
            "invalid_target", "Unsupported target or source version outside this case."
        )
    row = cast(
        Region | TableCell | ImageRegion | None,
        session.query(model)
        .filter_by(
            id=target_id,
            source_version_id=version.id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none(),
    )
    if row is None:
        raise IntegrityError("invalid_target", "Target does not belong to the cited version.")
    run = (
        session.query(ProcessingRun)
        .filter_by(
            id=row.run_id,
            source_version_id=version.id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    artifact = session.query(OriginalArtifact).filter_by(id=version.artifact_id).one_or_none()
    page = (
        session.query(Page)
        .filter_by(
            id=row.page_id,
            source_version_id=version.id,
            run_id=row.run_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if run is None or artifact is None or page is None or not artifact.sha256:
        raise IntegrityError(
            "invalid_provenance", "Target lacks an exact run/page/original lineage."
        )
    stages = {s.name: s.state for s in session.query(ProcessingStage).filter_by(job_id=run.job_id)}
    job = (
        session.query(ProcessingJob)
        .filter_by(
            id=run.job_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            source_version_id=version.id,
        )
        .one_or_none()
    )
    latest = (
        session.query(ProcessingRun)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            source_version_id=version.id,
        )
        .order_by(ProcessingRun.created_at.desc(), ProcessingRun.id.desc())
        .first()
    )
    required_ok = all(
        stages.get(name) == "succeeded" for name in ("inspect", "render", "extract", "normalize")
    )
    profile = session.query(ProcessingProfile).filter_by(id=run.profile_id).one_or_none()
    annotations = (
        session.query(CorrectionAnnotation)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            region_id=row.id,
            status="accepted",
        )
        .order_by(CorrectionAnnotation.created_at, CorrectionAnnotation.id)
        .all()
        if target_type == "region"
        else []
    )
    value = getattr(row, "normalized_text", getattr(row, "normalized_value", "")) or ""
    raw = getattr(row, "raw_text", getattr(row, "raw_value", "")) or ""
    confidence = getattr(row, "confidence", 0.0)
    processing_origin = (
        session.query(DerivedRepresentation)
        .filter_by(
            run_id=run.id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            kind="normalized_json",
        )
        .first()
    )
    low = (
        not math.isfinite(confidence)
        or confidence < 0.8
        or bool(getattr(row, "needs_visual_verification", False))
        or bool(
            processing_origin and processing_origin.processor_versions.get("isolation_protocol")
        )
    )
    identity = {
        "source_version": facts(version, exclude=("processing_status",)),
        "source_sha256": artifact.sha256,
        "scan_status": artifact.scan_status,
        "run": facts(run, exclude=("updated_at",)),
        "profile": facts(profile) if profile else None,
        "page": facts(page),
        "target_type": target_type,
        "target": facts(row),
        "accepted_corrections": [facts(annotation) for annotation in annotations],
    }
    return {
        "source_version_id": version.id,
        "target_type": target_type,
        "target_id": row.id,
        "processing_run_id": run.id,
        "source_sha256": artifact.sha256,
        "original_value": value,
        "raw_extracted_value": raw,
        "low_confidence": low,
        "digest": digest(identity),
        "identity": identity,
        "processable": required_ok
        and job is not None
        and latest is not None
        and latest.id == run.id
        and run.state in ("succeeded", "partial")
        and version.status == "accepted"
        and artifact.scan_status == "clean",
    }


def binding(
    session: Session, ctx: ActorContext, kind: str, target_id: str
) -> IntegrityBinding | None:
    if not schema_available(session):
        return None
    return (
        session.query(IntegrityBinding)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            kind=kind,
            target_id=target_id,
        )
        .one_or_none()
    )


def bind(
    session: Session,
    ctx: ActorContext,
    kind: str,
    target_id: str,
    version: ClaimVersion,
    payload: dict[str, Any],
    *,
    material_digest: str | None = None,
) -> IntegrityBinding:
    require_schema(session)
    if version.workspace_id != ctx.workspace_id or version.case_id != ctx.case_id:
        raise IntegrityError("invalid_target", "Binding version is outside this scope.")
    if binding(session, ctx, kind, target_id) is not None:
        raise IntegrityError("state_conflict", "This record already has an immutable binding.", 409)
    row = IntegrityBinding(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=version.claim_id,
        claim_version_id=version.id,
        kind=kind,
        target_id=target_id,
        material_digest=material_digest or digest(payload),
        payload=canonical_value(payload),
        created_by=ctx.user_id,
    )
    session.add(row)
    session.flush()
    return row


def computation_parameters(
    session: Session, ctx: ActorContext, computation_id: str
) -> dict[str, Any]:
    proof = binding(session, ctx, "computation", computation_id)
    if proof is None:
        return {}
    parameters = proof.payload.get("params", {})
    if not isinstance(parameters, dict) or any(not isinstance(key, str) for key in parameters):
        raise IntegrityError("invalid_provenance", "Stored computation parameters are invalid.")
    return dict(parameters)


def material(session: Session, ctx: ActorContext, claim_id: str) -> dict[str, Any]:
    """Canonical current material; approvals/audit/workflow labels are not inputs."""
    require_schema(session)
    version = current_version(session, ctx, claim_id)
    claim = session.query(Claim).filter_by(id=claim_id).one()
    case = require_scope(session, ctx)

    def rows(model: Any, **filters: Any) -> list[Any]:
        return list(
            session.query(model)
            .filter_by(
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                **filters,
            )
            .order_by(model.id)
            .all()
        )

    links = rows(EvidenceLink, claim_version_id=version.id)
    decisions = rows(ControllingSourceDecision, claim_id=claim.id)
    computations = rows(Computation, claim_version_id=version.id)
    targets: dict[tuple[str, str, str], dict[str, Any]] = {}
    target_ids: set[str] = set()

    def add_target(value: dict[str, Any]) -> None:
        sv, kind, identity = (
            str(value.get(key, "")) for key in ("source_version_id", "target_type", "target_id")
        )
        if not sv or not identity:
            return
        target_ids.add(identity)
        try:
            resolved = target(session, ctx, sv, kind, identity)
            targets[(sv, kind, identity)] = resolved
        except IntegrityError as exc:
            # Invalid evidence cannot disappear from the snapshot or become trusted.
            targets[(sv, kind, identity)] = {
                "invalid": exc.code,
                "source_version_id": sv,
                "target_type": kind,
                "target_id": identity,
            }

    for link in links:
        add_target(
            {
                "source_version_id": link.source_version_id,
                "target_type": link.target_type,
                "target_id": link.target_id,
            }
        )
    for computation in computations:
        for value in (computation.inputs or {}).values():
            if isinstance(value, dict):
                add_target(value)
    for decision in decisions:
        if isinstance(decision.selected_target, dict):
            add_target(
                {**decision.selected_target, "source_version_id": decision.selected_version_id}
            )
    corrections = rows(CorrectionAnnotation)
    corrections = [row for row in corrections if row.region_id in target_ids]
    policy = (
        session.query(ApprovalPolicy)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    template = (
        session.query(ClaimTemplate)
        .filter_by(id=claim.template_id, workspace_id=ctx.workspace_id)
        .one_or_none()
    )
    versions = rows(SourceVersion)
    corpus = []
    for source_version in versions:
        original = (
            session.query(OriginalArtifact).filter_by(id=source_version.artifact_id).one_or_none()
        )
        corpus.append(
            {"version": facts(source_version), "original": facts(original) if original else None}
        )
    from civictrace.infrastructure.models_export import RedactionProposal

    all_bindings = rows(IntegrityBinding, claim_id=claim.id, claim_version_id=version.id)
    used_kinds = {"link", "control", "computation"}
    verification_ids = {
        str(value.get("verification_id"))
        for computation in computations
        for value in (computation.inputs or {}).values()
        if isinstance(value, dict) and value.get("verification_id")
    }
    verification_ids.update(
        str(row.payload["verification_id"])
        for row in all_bindings
        if row.kind == "link" and row.payload.get("verification_id")
    )
    authors = {claim.created_by, version.created_by}
    authors.update(
        row.created_by
        for row in rows(ClaimVersion, claim_id=claim.id)
        if row.version_no <= version.version_no
    )
    authors.update(row.proposed_by for row in corrections if row.status == "accepted")
    authors.update(row.created_by for row in computations)
    authors.update(row.reviewer for row in decisions if row.status == "confirmed")
    return {
        "schema": MATERIAL_SCHEMA,
        "case": facts(case, exclude=("status", "updated_at")),
        "claim": facts(claim, exclude=("state", "updated_at")),
        "version": facts(version),
        "template": facts(template) if template else None,
        "requirements": [facts(row) for row in rows(EvidenceRequirement, claim_id=claim.id)],
        "coverage": [facts(row) for row in rows(CoverageEntry, claim_id=claim.id)],
        "policy": {**DEFAULT_POLICY, **(policy.policy if policy else {})},
        "policy_record": facts(policy) if policy else None,
        "links": [facts(row) for row in links],
        "targets": [targets[key] for key in sorted(targets)],
        "controls": [facts(row) for row in decisions],
        "computations": [facts(row) for row in computations],
        "recipes": [
            facts(row)
            for row in session.query(Recipe)
            .filter(Recipe.id.in_([c.recipe_id for c in computations]))
            .order_by(Recipe.id)
        ],
        "bindings": [facts(row) for row in all_bindings if row.kind in used_kinds],
        "value_verifications": [
            facts(row)
            for row in session.query(EvidenceValueVerification)
            .filter(
                EvidenceValueVerification.workspace_id == ctx.workspace_id,
                EvidenceValueVerification.case_id == ctx.case_id,
                EvidenceValueVerification.id.in_(verification_ids),
            )
            .order_by(EvidenceValueVerification.id)
        ],
        "corrections": [facts(row) for row in corrections],
        "claim_corrections": [facts(row) for row in rows(Correction, claim_id=claim.id)],
        "retractions": [facts(row) for row in rows(Retraction, claim_id=claim.id)],
        "alternatives": [facts(row) for row in rows(AlternativeExplanation, claim_id=claim.id)],
        "disputes": [facts(row) for row in rows(Dispute, claim_id=claim.id)],
        "sources": [facts(row) for row in rows(Source)],
        "corpus": corpus,
        "processing": [facts(row, exclude=("updated_at",)) for row in rows(ProcessingRun)],
        "supersession": [facts(row) for row in rows(SupersessionRelationship)],
        "redactions": [facts(row) for row in rows(RedactionProposal)],
        "authors": sorted(authors - {""}),
    }


def material_hash(session: Session, ctx: ActorContext, claim_id: str) -> str:
    return digest(material(session, ctx, claim_id))


def current_computations(session: Session, ctx: ActorContext, version_id: str) -> list[Computation]:
    """One immutable head per recipe/version, preserving superseded runs as history."""
    heads: dict[str, Computation] = {}
    for row in (
        session.query(Computation)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_version_id=version_id,
        )
        .order_by(Computation.created_at, Computation.id)
    ):
        heads[row.recipe_id] = row
    return list(heads.values())


def computation_problems(session: Session, ctx: ActorContext, row: Computation) -> list[str]:
    """Re-establish current proof rather than trusting a persisted status label."""
    if row.workspace_id != ctx.workspace_id or row.case_id != ctx.case_id:
        return ["computation scope mismatch"]
    proof = binding(session, ctx, "computation", row.id)
    if proof is None:
        return ["computation has no P1 provenance binding"]
    if row.state == "invalidated":
        return ["computation is invalidated"]
    if row.state != "complete":
        return list(row.provisional_reasons or ["computation remains provisional"])
    if proof.claim_id != row.claim_id or proof.claim_version_id != row.claim_version_id:
        return ["computation claim-version binding mismatch"]
    from civictrace.application.reconcile import validate_computation
    from civictrace.domain.reconcile import CODE_VERSION

    recipe = (
        session.query(Recipe)
        .filter_by(id=row.recipe_id, workspace_id=ctx.workspace_id)
        .one_or_none()
    )
    if recipe is None or row.code_version != CODE_VERSION:
        return ["computation recipe/code is unavailable or changed"]
    payload = proof.payload
    expected = {
        "inputs": row.inputs,
        "outputs": row.outputs,
        "tolerance": row.tolerance,
        "assumptions": row.assumptions,
        "params": payload.get("params", {}),
        "result_digest": row.result_digest,
        "recipe_version": recipe.version,
        "code_version": row.code_version,
    }
    if proof.material_digest != digest(expected):
        return ["computation content differs from its immutable provenance binding"]
    try:
        result = validate_computation(
            session,
            ctx,
            recipe_key=recipe.recipe_key,
            claim_id=row.claim_id,
            claim_version_id=row.claim_version_id,
            inputs=dict(row.inputs or {}),
            tolerance=dict(row.tolerance or {}),
            params=computation_parameters(session, ctx, row.id),
            assumptions=[str(value) for value in (row.assumptions or [])],
        )
    except (IntegrityError, ValueError) as exc:
        return [f"computation proof failed: {getattr(exc, 'code', type(exc).__name__)}"]
    if result["result_digest"] != row.result_digest or result["outputs"] != row.outputs:
        return ["computation no longer replays against its bound inputs/rules"]
    return list(result.get("provisional", []))


def invalidate_claim(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    reason: str,
    *,
    preserve_state: bool = False,
) -> bool:
    """Flush-only revocation; immutable decision/binding contents remain unchanged."""
    claim = (
        session.query(Claim)
        .filter_by(
            id=claim_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if claim is None:
        raise IntegrityError("not_found", "Claim not found in this scope.", 404)
    changed = False
    for snapshot in (
        session.query(ChallengeSnapshot)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_id=claim.id,
        )
        .filter(ChallengeSnapshot.status.in_(["active", "decided"]))
    ):
        snapshot.status = "superseded"
        changed = True
    if not preserve_state and claim.state not in (
        "draft",
        "evidence_gathering",
        "corrected",
        "retracted",
    ):
        claim.state = "evidence_gathering"
        changed = True
    if changed:
        from civictrace.application.cases import _audit

        _audit(
            session,
            ctx.workspace_id,
            ctx.user_id,
            "review.invalidate",
            "claim",
            claim.id,
            after={"reason": reason},
            case_id=ctx.case_id,
        )
    session.flush()
    return changed


def invalidate_case(session: Session, ctx: ActorContext, reason: str) -> None:
    for claim in session.query(Claim).filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id):
        invalidate_claim(session, ctx, claim.id, reason)


def invalidate_target(
    session: Session,
    ctx: ActorContext,
    target_id: str,
    reason: str,
    *,
    invalidate_computations: bool = False,
) -> None:
    claims = {
        row.claim_id
        for row in session.query(EvidenceLink).filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            target_id=target_id,
        )
    }
    for row in session.query(Computation).filter_by(
        workspace_id=ctx.workspace_id, case_id=ctx.case_id
    ):
        if any(
            isinstance(value, dict) and value.get("target_id") == target_id
            for value in (row.inputs or {}).values()
        ):
            claims.add(row.claim_id)
            if invalidate_computations and row.state in ("complete", "provisional"):
                row.state = "invalidated"
    for decision in session.query(ControllingSourceDecision).filter_by(
        workspace_id=ctx.workspace_id, case_id=ctx.case_id
    ):
        if (decision.selected_target or {}).get("target_id") == target_id:
            claims.add(decision.claim_id)
    for claim_id in claims:
        invalidate_claim(session, ctx, claim_id, reason)
