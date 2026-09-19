"""Phase 8 commands: recipe catalog, unit registry, deterministic
computations with control/verification gates.

Authoritative computation never involves a model: inputs are parsed with
Decimal/date arithmetic only, every conversion cites its authority, and
ambiguous control or unverified required inputs yield provisional state —
never complete.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.domain import new_id
from civictrace.domain.claims import METADATA_FIELDS
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.reconcile import (
    CODE_VERSION,
    RECIPE_VERSIONS,
    ReconcileError,
    canonical_digest,
    compute_amount_line,
    compute_identifier_equality,
    compute_milestone_variance,
    compute_quantity_variance,
)
from civictrace.infrastructure.models_claims import ClaimVersion
from civictrace.infrastructure.models_control import (
    ControllingSourceDecision,
    DependencyRecord,
    SupersessionRelationship,
)
from civictrace.infrastructure.models_corpus import Source, SourceVersion
from civictrace.infrastructure.models_processing import (
    CorrectionAnnotation,
    ImageRegion,
    Region,
    TableCell,
)
from civictrace.infrastructure.models_reconcile import Computation, Recipe, UnitConversion

RECIPE_SCHEMAS: dict[str, dict[str, Any]] = {
    "quantity_permitted_vs_invoiced": {
        "required": ["permitted", "invoiced"],
        "optional": [],
        "needs_tolerance": True,
        "controlled_roles": ["permitted", "invoiced"],
        "outputs": [
            "permitted",
            "invoiced",
            "delta",
            "relative",
            "exceeds_tolerance",
            "tolerance",
            "conversion",
        ],
    },
    "amount_line_recomputation": {
        "required": ["quantity", "rate"],
        "optional": ["tax", "retention"],
        "needs_tolerance": False,
        "controlled_roles": ["quantity", "rate"],
        "outputs": ["quantity", "rate", "gross", "tax", "retention", "net", "currency"],
    },
    "milestone_date_comparison": {
        "required": ["planned", "actual"],
        "optional": [],
        "needs_tolerance": False,
        "controlled_roles": ["planned", "actual"],
        "outputs": ["planned", "actual", "variance_days", "calendar", "inclusive"],
    },
    "identifier_equality": {
        "required": ["first", "second"],
        "optional": [],
        "needs_tolerance": False,
        "controlled_roles": [],
        "outputs": ["first", "second", "equal"],
    },
}

REGISTRY_CONVERSIONS: list[tuple[str, str, str, str]] = [
    ("mm", "m", "0.001", "length"),
    ("cm", "m", "0.01", "length"),
    ("km", "m", "1000", "length"),
    ("g", "kg", "0.001", "mass"),
    ("t", "kg", "1000", "mass"),
]

VERIFICATION_STATES = ("extracted_verified", "extracted_unverified", "corrected", "manual")


class ComputationError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def seed_recipes(session: Session, ctx: ActorContext) -> list[Recipe]:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    rows: list[Recipe] = []
    for key, version in RECIPE_VERSIONS.items():
        existing = (
            session.query(Recipe)
            .filter_by(workspace_id=ctx.workspace_id, recipe_key=key, version=version)
            .one_or_none()
        )
        if existing is not None:
            rows.append(existing)
            continue
        row = Recipe(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            recipe_key=key,
            version=version,
            schema=dict(RECIPE_SCHEMAS[key]),
            code_version=CODE_VERSION,
            created_at=utcnow(),
        )
        session.add(row)
        rows.append(row)
    for from_unit, to_unit, factor, dimension in REGISTRY_CONVERSIONS:
        conversion_exists = (
            session.query(UnitConversion)
            .filter_by(workspace_id=ctx.workspace_id, from_unit=from_unit, to_unit=to_unit)
            .one_or_none()
        )
        if conversion_exists is None:
            session.add(
                UnitConversion(
                    id=new_id(),
                    workspace_id=ctx.workspace_id,
                    from_unit=from_unit,
                    to_unit=to_unit,
                    factor=factor,
                    dimension=dimension,
                    authority="demo-pack-v1 (fixture, non-jurisdictional)",
                    reviewer="fixture-seed",
                    status="active",
                    created_at=utcnow(),
                )
            )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "recipes.seed",
        "recipe_catalog",
        ctx.workspace_id,
        after={"recipes": len(rows)},
    )
    session.commit()
    return rows


def _registry(session: Session, workspace_id: str) -> dict[tuple[str, str], str]:
    return {
        (c.from_unit, c.to_unit): c.factor
        for c in session.query(UnitConversion)
        .filter_by(workspace_id=workspace_id, status="active")
        .all()
    }


def _check_citation(
    session: Session,
    ctx: ActorContext,
    role: str,
    citation: dict[str, Any],
) -> tuple[str, list[str]]:
    """Validate an input citation; return (target_text, warnings)."""
    warnings: list[str] = []
    for field in ("raw", "source_version_id", "target_type", "target_id", "verification"):
        if field not in citation:
            raise ComputationError("invalid_input", f"{role}: citation missing {field}")
    version = (
        session.query(SourceVersion)
        .filter_by(id=citation["source_version_id"], case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise ComputationError("invalid_input", f"{role}: source version not in this case")
    target_type, target_id = str(citation["target_type"]), str(citation["target_id"])
    text = ""
    if target_type == "region":
        region_row = (
            session.query(Region)
            .filter_by(id=target_id, source_version_id=version.id)
            .one_or_none()
        )
        if region_row is None:
            raise ComputationError("invalid_input", f"{role}: region not in cited version")
        text = region_row.normalized_text or ""
    elif target_type == "table_cell":
        cell_row = (
            session.query(TableCell)
            .filter_by(id=target_id, source_version_id=version.id)
            .one_or_none()
        )
        if cell_row is None:
            raise ComputationError("invalid_input", f"{role}: cell not in cited version")
        text = cell_row.normalized_value or ""
    elif target_type == "image_region":
        image_row = (
            session.query(ImageRegion)
            .filter_by(id=target_id, source_version_id=version.id)
            .one_or_none()
        )
        if image_row is None:
            raise ComputationError("invalid_input", f"{role}: image not in cited version")
    elif target_type == "metadata_field":
        if target_id not in METADATA_FIELDS:
            raise ComputationError("invalid_input", f"{role}: unknown metadata field")
        text = str(getattr(version, target_id, "") or "")
        source = session.query(Source).filter_by(id=version.source_id).one_or_none()
        if source is not None and target_id in ("publisher_uri", "original_filename"):
            text = str(getattr(source, target_id, "") or "")
    else:
        raise ComputationError("invalid_input", f"{role}: unknown target type")
    source = session.query(Source).filter_by(id=version.source_id).one_or_none()
    if source is not None and source.duplicate_of_artifact_id:
        warnings.append(f"{role}: duplicate acquisition bytes; not independent corroboration")
    superseded_earlier = {
        r.earlier_version_id
        for r in session.query(SupersessionRelationship)
        .filter_by(case_id=ctx.case_id, status="confirmed")
        .all()
    }
    if version.id in superseded_earlier:
        warnings.append(f"{role}: cited source is superseded")
    return text, warnings


def _check_verification(
    session: Session,
    ctx: ActorContext,
    role: str,
    citation: dict[str, Any],
    required: bool,
) -> list[str]:
    reasons: list[str] = []
    verification = str(citation.get("verification", ""))
    if verification not in VERIFICATION_STATES:
        raise ComputationError("invalid_input", f"{role}: unknown verification state")
    if verification == "corrected":
        annotation_id = str(citation.get("correction_annotation_id", ""))
        annotation = (
            session.query(CorrectionAnnotation)
            .filter_by(id=annotation_id, case_id=ctx.case_id, status="accepted")
            .one_or_none()
        )
        if annotation is None:
            raise ComputationError(
                "invalid_input", f"{role}: corrected input needs an accepted correction"
            )
    if verification == "manual" and not str(citation.get("reviewer", "")).strip():
        raise ComputationError("invalid_input", f"{role}: manual input needs a reviewer")
    if required and verification == "extracted_unverified":
        reasons.append(f"{role}: required input is unverified extraction")
    return reasons


def _check_control(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    roles: list[str],
    cited_versions: set[str],
) -> list[str]:
    reasons: list[str] = []
    for role in roles:
        decision = (
            session.query(ControllingSourceDecision)
            .filter_by(case_id=ctx.case_id, claim_id=claim_id, input_role=role)
            .order_by(ControllingSourceDecision.created_at.desc())
            .first()
        )
        if decision is None or decision.status != "confirmed":
            reasons.append(
                f"{role}: no confirmed controlling source "
                f"({'missing' if decision is None else decision.status})"
            )
            continue
        invalidated = (
            session.query(DependencyRecord)
            .filter_by(
                case_id=ctx.case_id,
                dependent_type="controlling_decision",
                dependent_id=decision.id,
                status="invalidated",
            )
            .count()
        )
        if invalidated:
            reasons.append(f"{role}: controlling decision invalidated by newer version")
    for version_id in cited_versions:
        stale = (
            session.query(DependencyRecord)
            .filter_by(case_id=ctx.case_id, status="invalidated")
            .all()
        )
        if any(d.source_version_id == version_id or version_id in str(d.reason) for d in stale):
            reasons.append(f"cited source {version_id[:8]} has invalidated dependencies")
            break
    return reasons


def _execute(
    session: Session,
    ctx: ActorContext,
    *,
    recipe_key: str,
    inputs: dict[str, Any],
    tolerance: dict[str, Any],
    params: dict[str, Any],
    claim_id: str,
) -> dict[str, Any]:
    schema = RECIPE_SCHEMAS.get(recipe_key)
    if schema is None:
        raise ComputationError("unknown_recipe", f"no recipe {recipe_key}")
    missing = [r for r in schema["required"] if r not in inputs]
    if missing:
        raise ComputationError("invalid_input", f"missing required inputs: {missing}")
    if schema.get("needs_tolerance") and not tolerance:
        raise ComputationError("invalid_tolerance", "this recipe requires a tolerance")
    warnings: list[str] = []
    provisional: list[str] = []
    raws: dict[str, Any] = {}
    cited_versions: set[str] = set()
    normalized_inputs: dict[str, Any] = {}
    for role in schema["required"] + schema["optional"]:
        if role not in inputs:
            continue
        citation = inputs[role]
        if not isinstance(citation, dict):
            raise ComputationError("invalid_input", f"{role}: citation must be an object")
        target_text, citation_warnings = _check_citation(session, ctx, role, citation)
        warnings.extend(citation_warnings)
        provisional.extend(
            _check_verification(session, ctx, role, citation, required=role in schema["required"])
        )
        cited_versions.add(str(citation["source_version_id"]))
        raw_value = citation.get("raw", "")
        if (raw_value is None or raw_value == "") and target_text:
            raw_value = target_text  # fall back to cited text deterministically
        if raw_value is None or raw_value == "":
            raise ComputationError("invalid_input", f"{role}: no value to compute")
        raws[role] = raw_value
        normalized_inputs[role] = {
            "raw": str(raw_value),
            "source_version_id": citation["source_version_id"],
            "target_type": citation["target_type"],
            "target_id": citation["target_id"],
            "verification": citation.get("verification", ""),
            "reviewer": citation.get("reviewer", ""),
            "correction_annotation_id": citation.get("correction_annotation_id", ""),
        }
    if any("superseded" in w for w in warnings):
        provisional.append("cited source is superseded")
    provisional.extend(
        _check_control(
            session, ctx, claim_id, list(schema.get("controlled_roles", [])), cited_versions
        )
    )
    try:
        if recipe_key == "quantity_permitted_vs_invoiced":
            raw_rule = params.get("conversion_rule")
            human_rule: dict[str, Any] | None = (
                {str(k): v for k, v in raw_rule.items()} if isinstance(raw_rule, dict) else None
            )
            outputs = compute_quantity_variance(
                raws["permitted"],
                raws["invoiced"],
                tolerance,
                _registry(session, ctx.workspace_id),
                human_rule,
            )
        elif recipe_key == "amount_line_recomputation":
            outputs = compute_amount_line(
                raws["quantity"],
                raws["rate"],
                raws.get("tax", "INR 0.00"),
                raws.get("retention", "INR 0.00"),
            )
        elif recipe_key == "milestone_date_comparison":
            outputs = compute_milestone_variance(
                raws["planned"],
                raws["actual"],
                str(params.get("calendar", "calendar-day-v1")),
                bool(params.get("inclusive", False)),
            )
        elif recipe_key == "identifier_equality":
            outputs = compute_identifier_equality(raws["first"], raws["second"])
        else:
            raise ComputationError("unknown_recipe", recipe_key)
    except ReconcileError as e:
        raise ComputationError(e.code, str(e)) from e
    recipe_version = RECIPE_VERSIONS[recipe_key]
    digest = canonical_digest(recipe_version, CODE_VERSION, normalized_inputs, outputs)
    return {
        "outputs": outputs,
        "warnings": warnings,
        "provisional": provisional,
        "normalized_inputs": normalized_inputs,
        "digest": digest,
        "recipe_version": recipe_version,
    }


def validate_computation(
    session: Session,
    ctx: ActorContext,
    *,
    recipe_key: str,
    claim_id: str,
    claim_version_id: str,
    inputs: dict[str, Any],
    tolerance: dict[str, Any],
    params: dict[str, Any],
    assumptions: list[str],
) -> dict[str, Any]:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    _require_claim_version(session, ctx, claim_id, claim_version_id)
    result = _execute(
        session,
        ctx,
        recipe_key=recipe_key,
        inputs=inputs,
        tolerance=tolerance,
        params=params,
        claim_id=claim_id,
    )
    result["state"] = "provisional" if result["provisional"] else "complete"
    result["result_digest"] = result["digest"]
    result["assumptions"] = list(assumptions)
    return result


def run_computation(
    session: Session,
    ctx: ActorContext,
    *,
    recipe_key: str,
    claim_id: str,
    claim_version_id: str,
    inputs: dict[str, Any],
    tolerance: dict[str, Any],
    params: dict[str, Any],
    assumptions: list[str],
) -> Computation:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    _require_claim_version(session, ctx, claim_id, claim_version_id)
    recipe = (
        session.query(Recipe)
        .filter_by(workspace_id=ctx.workspace_id, recipe_key=recipe_key)
        .one_or_none()
    )
    if recipe is None:
        raise ComputationError("unknown_recipe", f"recipe {recipe_key} not seeded")
    result = _execute(
        session,
        ctx,
        recipe_key=recipe_key,
        inputs=inputs,
        tolerance=tolerance,
        params=params,
        claim_id=claim_id,
    )
    computation = Computation(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim_id,
        claim_version_id=claim_version_id,
        recipe_id=recipe.id,
        state="provisional" if result["provisional"] else "complete",
        inputs=dict(result["normalized_inputs"]),
        assumptions=list(assumptions),
        tolerance=dict(tolerance),
        outputs=dict(result["outputs"]),
        warnings=list(result["warnings"]),
        provisional_reasons=list(result["provisional"]),
        result_digest=str(result["digest"]),
        code_version=CODE_VERSION,
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(computation)
    session.flush()
    from civictrace.application.review import invalidate_active_snapshots

    invalidate_active_snapshots(session, ctx, claim_id, "computation run")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "computation.run",
        "computation",
        computation.id,
        after={
            "recipe": recipe_key,
            "state": computation.state,
            "digest": computation.result_digest,
        },
        case_id=ctx.case_id,
    )
    session.commit()
    return computation


def _require_claim_version(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    claim_version_id: str,
) -> None:
    version = (
        session.query(ClaimVersion)
        .filter_by(id=claim_version_id, claim_id=claim_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("claim version not found")


def replay_computation(
    session: Session,
    ctx: ActorContext,
    computation_id: str,
) -> dict[str, Any]:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    computation = (
        session.query(Computation).filter_by(id=computation_id, case_id=ctx.case_id).one_or_none()
    )
    if computation is None:
        raise DomainError("computation not found")
    recipe = session.query(Recipe).filter_by(id=computation.recipe_id).one_or_none()
    if recipe is None:
        raise DomainError("recipe not found")
    inputs = computation.inputs if isinstance(computation.inputs, dict) else {}
    recomputed = _execute(
        session,
        ctx,
        recipe_key=recipe.recipe_key,
        inputs=dict(inputs),
        tolerance=dict(computation.tolerance or {}),
        params={},
        claim_id=computation.claim_id,
    )
    match = recomputed["digest"] == computation.result_digest
    return {
        "match": match,
        "stored_digest": computation.result_digest,
        "recomputed_digest": recomputed["digest"],
        "code_drift": computation.code_version != CODE_VERSION,
        "stored_code_version": computation.code_version,
        "current_code_version": CODE_VERSION,
    }


def verify_computation_input(
    session: Session,
    ctx: ActorContext,
    computation_id: str,
    *,
    role: str,
    verification: str,
    reviewer: str = "",
    corrected_raw: str = "",
    correction_annotation_id: str = "",
) -> Computation:
    """Reviewer verification creates a NEW computation version superseding
    the old one — runs are immutable."""
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    old = session.query(Computation).filter_by(id=computation_id, case_id=ctx.case_id).one_or_none()
    if old is None:
        raise DomainError("computation not found")
    if old.state == "invalidated":
        raise ComputationError("unsupported_type", "invalidated runs cannot be verified")
    recipe = session.query(Recipe).filter_by(id=old.recipe_id).one_or_none()
    if recipe is None:
        raise DomainError("recipe not found")
    raw_inputs = old.inputs if isinstance(old.inputs, dict) else {}
    inputs: dict[str, Any] = {str(k): v for k, v in raw_inputs.items()}
    if role not in inputs:
        raise ComputationError("invalid_input", f"no input {role} on this computation")
    raw_updated = inputs[role] if isinstance(inputs[role], dict) else {}
    updated: dict[str, Any] = {str(k): v for k, v in raw_updated.items()}
    updated["verification"] = verification
    updated["reviewer"] = reviewer or ctx.user_id
    if corrected_raw:
        updated["raw"] = corrected_raw
    if correction_annotation_id:
        updated["correction_annotation_id"] = correction_annotation_id
    inputs[role] = updated
    raw_assumptions = list(old.assumptions) if isinstance(old.assumptions, list) else []
    assumptions: list[str] = [str(a) for a in raw_assumptions]
    new = run_computation(
        session,
        ctx,
        recipe_key=recipe.recipe_key,
        claim_id=old.claim_id,
        claim_version_id=old.claim_version_id,
        inputs=inputs,
        tolerance=dict(old.tolerance or {}),
        params={},
        assumptions=assumptions,
    )
    new.supersedes_id = old.id
    session.flush()
    session.commit()
    return new


def invalidate_computations_for_version(
    session: Session,
    *,
    case_id: str,
    earlier_version_id: str,
    new_version_id: str,
    workspace_id: str,
    actor: str,
) -> int:
    """Flush-only helper for the Phase 7 invalidation hook."""
    from civictrace.infrastructure.models_control import DependencyRecord

    count = 0
    for computation in session.query(Computation).filter_by(case_id=case_id).all():
        if computation.state not in ("complete", "provisional"):
            continue
        inputs = computation.inputs if isinstance(computation.inputs, dict) else {}
        cited = {
            str(v.get("source_version_id", "")) for v in inputs.values() if isinstance(v, dict)
        }
        if earlier_version_id in cited:
            computation.state = "invalidated"
            session.add(
                DependencyRecord(
                    id=new_id(),
                    workspace_id=workspace_id,
                    case_id=case_id,
                    source_version_id=new_version_id,
                    dependent_type="computation",
                    dependent_id=computation.id,
                    status="invalidated",
                    reason="cited source may have a newer version; recomputation required",
                    created_at=utcnow(),
                )
            )
            count += 1
    if count:
        session.flush()
        _audit(
            session,
            workspace_id,
            actor,
            "computation.invalidate",
            "source_version",
            new_version_id,
            after={"invalidated": count},
            case_id=case_id,
        )
    return count


__all__ = ["ComputationError"]
