"""Explicit internal disclosure projection; unlisted ORM columns are excluded."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext
from civictrace.application.integrity import (
    computation_parameters,
    current_computations,
    current_version,
    material_hash,
    require_scope,
)
from civictrace.application.review import review_status
from civictrace.domain.integrity import IntegrityError
from civictrace.domain.package_contract import (
    DISCLOSURE_POLICY,
    INVENTORY_VERSION,
    PACKAGE_SCHEMA,
    canonical_bytes,
)
from civictrace.infrastructure.models_claims import (
    Claim,
    ClaimVersion,
    CoverageEntry,
    EvidenceLink,
    EvidenceRequirement,
)
from civictrace.infrastructure.models_control import ControllingSourceDecision
from civictrace.infrastructure.models_corpus import OriginalArtifact, Source, SourceVersion
from civictrace.infrastructure.models_processing import (
    CorrectionAnnotation,
    ImageRegion,
    ProcessingRun,
    Region,
    TableCell,
)
from civictrace.infrastructure.models_reconcile import Recipe
from civictrace.infrastructure.models_review import (
    AlternativeExplanation,
    Correction,
    Dispute,
    Retraction,
    ReviewDecision,
)


def raw_snapshot(
    session: Session, ctx: ActorContext, claim_id: str, supersedes: dict[str, Any] | None = None
) -> dict[str, Any]:
    case = require_scope(session, ctx)
    version = current_version(session, ctx, claim_id)
    claim = (
        session.query(Claim)
        .filter_by(id=claim_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one()
    )

    remaining = 8192
    deadline = time.monotonic() + 30
    cpu_deadline = time.process_time() + 8

    def rows(model: Any, **filters: Any) -> list[Any]:
        nonlocal remaining
        if time.monotonic() > deadline or time.process_time() > cpu_deadline:
            raise IntegrityError(
                "disclosure_projection_limit",
                "The disclosure projection exceeds its processing limit.",
            )
        result = list(
            session.query(model)
            .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id, **filters)
            .order_by(model.id)
            .limit(remaining + 1)
            .all()
        )
        remaining -= len(result)
        if remaining < 0:
            raise IntegrityError(
                "disclosure_projection_limit", "The disclosure projection exceeds its row limit."
            )
        return result

    sources = []
    for source in rows(Source):
        versions = []
        for item in rows(SourceVersion, source_id=source.id):
            artifact = session.query(OriginalArtifact).filter_by(id=item.artifact_id).one()
            versions.append(
                {
                    "version_id": item.id,
                    "version_no": item.version_no,
                    "artifact_sha256": artifact.sha256,
                    "size_bytes": artifact.size_bytes,
                    "detected_mime": artifact.detected_mime,
                    "acquired_at": item.acquired_at.isoformat(),
                    "asserted_publisher_date": item.asserted_publisher_date,
                    "asserted_effective_date": item.asserted_effective_date,
                    "status": item.status,
                    "processing_status": item.processing_status,
                }
            )
        sources.append(
            {
                "source_id": source.id,
                "source_type": source.source_type,
                "access_basis": source.access_basis,
                "original_filename": source.original_filename,
                "publisher_uri": source.publisher_uri,
                "duplicate_bytes": bool(source.duplicate_of_artifact_id),
                "versions": sorted(
                    versions, key=lambda value: (value["version_no"], value["version_id"])
                ),
            }
        )
    latest_runs: dict[str, str] = {}
    for run in sorted(rows(ProcessingRun), key=lambda item: (item.created_at, item.id)):
        latest_runs[run.source_version_id] = run.id
    targets: dict[str, Any] = {}
    for model, kind in (
        (Region, "region"),
        (TableCell, "table_cell"),
        (ImageRegion, "image_region"),
    ):
        for item in rows(model):
            if latest_runs.get(item.source_version_id) != item.run_id:
                continue  # Prior extraction generations are internal history, not disclosure.
            text = ""
            if kind == "region":
                text = item.normalized_text or ""
                corrections = sorted(
                    rows(CorrectionAnnotation, region_id=item.id, status="accepted"),
                    key=lambda row: (row.updated_at, row.id),
                )
                if corrections:
                    text = corrections[-1].proposed_text
                extra = {
                    "confidence": item.confidence,
                    "bbox": [item.x0, item.y0, item.x1, item.y1],
                }
            elif kind == "table_cell":
                text = item.normalized_value or ""
                extra = {"confidence": item.confidence, "row": item.row, "col": item.col}
            else:
                extra = {"perceptual_hash": item.perceptual_hash or ""}
            targets[f"{kind}:{item.id}"] = {
                "target_type": kind,
                "target_id": item.id,
                "source_version_id": item.source_version_id,
                "text": text,
                **extra,
            }
    requirements = []
    for requirement in rows(EvidenceRequirement, claim_id=claim.id):
        coverage = rows(CoverageEntry, requirement_id=requirement.id)
        entry = coverage[0] if coverage else None
        requirements.append(
            {
                "key": requirement.requirement_key,
                "expected_class": requirement.expected_class,
                "required": requirement.required,
                "rationale": requirement.rationale,
                "coverage": entry.state if entry else "not_searched",
                "search_scope": entry.search_scope if entry else "",
            }
        )
    links = [
        {
            key: getattr(link, key)
            for key in (
                "id",
                "role",
                "status",
                "target_type",
                "target_id",
                "source_version_id",
                "reviewer",
                "visual_verified",
            )
        }
        for link in rows(EvidenceLink, claim_version_id=version.id)
    ]
    computations = []
    for computation in current_computations(session, ctx, version.id):
        recipe = (
            session.query(Recipe)
            .filter_by(id=computation.recipe_id, workspace_id=ctx.workspace_id)
            .one()
        )
        computations.append(
            {
                "id": computation.id,
                "recipe": recipe.recipe_key,
                "recipe_version": recipe.version,
                "code_version": computation.code_version,
                "state": computation.state,
                "inputs": computation.inputs,
                "tolerance": computation.tolerance,
                "outputs": computation.outputs,
                "warnings": computation.warnings,
                "result_digest": computation.result_digest,
                "params": computation_parameters(session, ctx, computation.id),
                "assumptions": computation.assumptions,
            }
        )
    status = review_status(session, ctx, claim.id)
    snapshot = {
        "schema": PACKAGE_SCHEMA,
        "inventory_version": INVENTORY_VERSION,
        "disclosure_policy": DISCLOSURE_POLICY,
        "material_digest": material_hash(session, ctx, claim.id),
        "review_snapshot_id": status["snapshot_id"] or "not-prepared",
        "package_profile": claim.state if claim.state in ("disputed", "unresolved") else "standard",
        "case": {
            "id": case.id,
            "title": case.title,
            "purpose": case.purpose,
            "period": [case.period_start, case.period_end],
            "jurisdiction_pack": case.jurisdiction_pack,
            "access_basis": case.access_basis,
            "disclosure_status": case.disclosure_status,
            "status": case.status,
        },
        "corpus_manifest": sources,
        "claims": [
            {
                "claim_id": claim.id,
                "title": claim.title,
                "state": claim.state,
                "version_no": claim.version_no,
                "wording": version.wording,
                "versions": [
                    {"id": item.id, "version_no": item.version_no}
                    for item in rows(ClaimVersion, claim_id=claim.id)
                ],
                "requirements": requirements,
                "links": links,
                "computations": computations,
                "alternatives": [
                    {key: getattr(item, key) for key in ("id", "text", "category", "status")}
                    for item in rows(AlternativeExplanation, claim_id=claim.id)
                ],
                "reviews": [
                    {
                        key: getattr(item, key)
                        for key in ("id", "review_type", "decision", "reviewer", "reasons")
                    }
                    for item in rows(ReviewDecision, claim_id=claim.id)
                ],
                "disputes": [
                    {key: getattr(item, key) for key in ("id", "statement", "status")}
                    for item in rows(Dispute, claim_id=claim.id)
                ],
            }
        ],
        "targets": targets,
        "source_control": [
            {
                "id": item.id,
                "claim_id": item.claim_id,
                "input_role": item.input_role,
                "status": item.status,
                "selected": item.selected_version_id,
                "reviewer": item.reviewer,
            }
            for item in rows(ControllingSourceDecision, claim_id=claim.id)
        ],
        "redactions": [],
        "limitations": [
            "Acceptance evidence is not present in the collected corpus where noted.",
            "Uncited extraction is context, not confirmed evidence or independent corroboration.",
            "Original document and image bytes are excluded; "
            "only hashes and text derivatives are disclosed.",
            "Package integrity and signer trust do not establish factual truth.",
            "Offline verification does not prove current disclosure approval "
            "or later withdrawal status.",
        ],
        "provenance": {
            "processing_profile": "per-computation-run-references",
            "router": "not-packaged",
            "reconciliation_code": "reconcile-code-v1",
            "models": "No model judgment is authenticated as fact.",
        },
        "audit_excerpt": [],
        "corrections": [
            {key: getattr(item, key) for key in ("prior_version_id", "new_version_id", "reason")}
            for item in rows(Correction, claim_id=claim.id)
        ],
        "retractions": [
            {key: getattr(item, key) for key in ("id", "target_type", "reason", "authority")}
            for item in rows(Retraction, claim_id=claim.id)
        ],
        "supersedes": supersedes or {},
        "disclosure": {
            "policy": DISCLOSURE_POLICY,
            "redacted_fields": 0,
            "excluded": [
                "claims.assertion",
                "internal_audit",
                "raw_processing",
                "originals",
                "image_bytes",
                "attachments",
                "storage_paths",
                "redaction_literals",
                "private_keys",
                "prior_processing",
                "superseded_computations",
            ],
        },
    }
    # Material schema permits finite geometry only; no object coercion/default=str.
    return json_snapshot(snapshot)


def json_snapshot(value: dict[str, Any]) -> dict[str, Any]:
    import json

    return dict(json.loads(canonical_bytes(value)))
