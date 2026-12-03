"""Phase 7 commands: contracts, assertions, supersession proposals/decisions,
controlling-source decisions, dependency invalidation.

Rules propose; reviewers dispose. No confirmed ambiguous/conflicted/stale
decision may silently control a computation — Phase 8 enforces that gate.
New source versions invalidate affected decisions through explicit
dependency records; history is never rewritten.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, cast

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.application.evidence_verification import verification_for_citation
from civictrace.application.integrity import (
    bind,
    binding,
    current_version,
    eligible_reviewer,
    guarded,
    invalidate_claim,
    require_scope,
    target,
)
from civictrace.application.transactions import command_commit
from civictrace.domain import new_id
from civictrace.domain.control import (
    DECISION_STATUSES,
    REL_STATUSES,
    RULE_VERSION,
    evaluate_pair,
)
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.integrity import IntegrityError, digest
from civictrace.infrastructure.models_claims import Claim, ClaimTemplate, ClaimVersion, EvidenceLink
from civictrace.infrastructure.models_control import (
    ClauseAssertion,
    Contract,
    ContractDocumentAssertion,
    ControllingSourceDecision,
    DependencyRecord,
    SupersessionRelationship,
)
from civictrace.infrastructure.models_corpus import SourceVersion
from civictrace.infrastructure.models_processing import Region, TableCell
from civictrace.infrastructure.models_reconcile import Computation

CONTRACT_RE = re.compile(r"\bCT-[A-Z0-9-]+\b")
LINE_RE = re.compile(r"\bLI-\d+\b")
MILESTONE_RE = re.compile(r"\bM-\d+\b")
DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


class ControlError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def extract_facts(session: Session, ctx: ActorContext, version_id: str) -> dict[str, Any]:
    """Explicit structured facts for the deterministic rules. Everything is
    cited to extracted text or asserted metadata with provenance."""
    version = (
        session.query(SourceVersion).filter_by(id=version_id, case_id=ctx.case_id).one_or_none()
    )
    if version is None:
        raise DomainError("source version not found")
    regions = session.query(Region).filter_by(source_version_id=version.id).all()
    texts = [r.normalized_text or "" for r in regions]
    blob = "\n".join(texts)
    contract_ids = sorted(set(CONTRACT_RE.findall(blob)))
    milestones: dict[str, list[str]] = {}
    for ref in sorted(set(LINE_RE.findall(blob))):
        milestones[ref] = sorted(set(MILESTONE_RE.findall(blob)))
    line_items: dict[str, list[str]] = {}
    cells = session.query(TableCell).filter_by(source_version_id=version.id).all()
    by_row: dict[str, list[str]] = {}
    for cell in sorted(cells, key=lambda c: (c.table_id, c.row, c.col)):
        by_row.setdefault(f"{cell.table_id}:{cell.row}", []).append(cell.normalized_value or "")
    for values in by_row.values():
        ref_match = LINE_RE.search(values[0]) if values else None
        ref = ref_match.group(0) if ref_match else f"row:{len(line_items)}"
        line_items.setdefault(ref, []).extend(v for v in values[1:] if v)
    for ref in sorted(set(LINE_RE.findall(blob))):
        line_items.setdefault(ref, [])
    extracted_dates = DATE_RE.findall(blob)
    effective_date = extracted_dates[0] if extracted_dates else version.asserted_effective_date
    return {
        "contract_ids": contract_ids,
        "line_items": line_items,
        "milestones": milestones,
        "effective_date": effective_date,
        "date_provenance": "extracted" if extracted_dates else "asserted",
        "amendment_marker": "amendment" in blob.lower(),
        "readable": version.processing_status in ("succeeded", "partial") and bool(regions),
    }


@guarded("source_write")
def create_contract(
    session: Session,
    ctx: ActorContext,
    *,
    identifier: str,
    title: str = "",
) -> Contract:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    if not identifier.strip():
        raise ControlError("invalid_contract", "identifier is required")
    existing = (
        session.query(Contract)
        .filter_by(case_id=ctx.case_id, identifier=identifier.strip())
        .one_or_none()
    )
    if existing is not None:
        return existing
    contract = Contract(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        identifier=identifier.strip(),
        title=title[:512],
        status="active",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(contract)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "contract.create",
        "contract",
        contract.id,
        after={"identifier": contract.identifier},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return contract


@guarded("source_write")
def assert_document(
    session: Session,
    ctx: ActorContext,
    contract_id: str,
    *,
    source_version_id: str,
    role: str,
    asserted_effective_date: str = "",
    asserted_identifier: str = "",
) -> ContractDocumentAssertion:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    contract = session.query(Contract).filter_by(id=contract_id, case_id=ctx.case_id).one_or_none()
    if contract is None:
        raise DomainError("contract not found")
    version = (
        session.query(SourceVersion)
        .filter_by(id=source_version_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("source version not found")
    if role not in ("original", "amendment"):
        raise ControlError("invalid_role", f"unknown document role {role}")
    row = ContractDocumentAssertion(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        contract_id=contract.id,
        source_version_id=version.id,
        role=role,
        asserted_effective_date=asserted_effective_date,
        asserted_identifier=asserted_identifier or contract.identifier,
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "contract.assert_document",
        "contract_document_assertion",
        row.id,
        after={"role": role, "version": version.id},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return row


@guarded("source_write")
def assert_clause(
    session: Session,
    ctx: ActorContext,
    contract_id: str,
    *,
    source_version_id: str,
    clause_ref: str = "",
    line_item_ref: str = "",
    asserted_value: str = "",
    milestone: str = "",
    period_start: str = "",
    period_end: str = "",
) -> ClauseAssertion:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    contract = session.query(Contract).filter_by(id=contract_id, case_id=ctx.case_id).one_or_none()
    if contract is None:
        raise DomainError("contract not found")
    version = (
        session.query(SourceVersion)
        .filter_by(id=source_version_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("source version not found")
    row = ClauseAssertion(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        contract_id=contract.id,
        source_version_id=version.id,
        clause_ref=clause_ref[:256],
        line_item_ref=line_item_ref[:128],
        asserted_value=asserted_value[:4000],
        milestone=milestone[:128],
        period_start=period_start[:32],
        period_end=period_end[:32],
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    command_commit(session)
    return row


@guarded("source_write")
def propose_supersession(
    session: Session,
    ctx: ActorContext,
    *,
    earlier_version_id: str,
    later_version_id: str,
    applicability: dict[str, Any],
    basis_earlier: dict[str, Any] | None = None,
    basis_later: dict[str, Any] | None = None,
) -> SupersessionRelationship:
    if earlier_version_id == later_version_id:
        raise ControlError("invalid_proposal", "earlier and later must differ")
    for version_id in (earlier_version_id, later_version_id):
        _source(session, ctx, version_id)
    earlier_facts = extract_facts(session, ctx, earlier_version_id)
    later_facts = extract_facts(session, ctx, later_version_id)
    verdict = evaluate_pair(earlier_facts, later_facts)
    if verdict["outcome"] == "no_auto_proposal":
        raise ControlError("no_proposal", f"no deterministic rule fires: {verdict['reason']}")
    status = {"proposed": "proposed", "ambiguous": "ambiguous", "conflicted": "conflicted"}[
        str(verdict["outcome"])
    ]
    relationship = SupersessionRelationship(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        earlier_version_id=earlier_version_id,
        later_version_id=later_version_id,
        applicability=dict(applicability),
        basis_earlier=dict(basis_earlier or {}),
        basis_later=dict(basis_later or {}),
        rule_version=RULE_VERSION,
        confidence=str(verdict["confidence"]),
        status=status,
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(relationship)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "supersession.propose",
        "supersession_relationship",
        relationship.id,
        after={"status": status, "rules": verdict["rules"]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return relationship


@guarded("controlling_source_confirm", schema=True)
def review_relationship(
    session: Session,
    ctx: ActorContext,
    relationship_id: str,
    *,
    action: str,
    reason: str = "",
) -> SupersessionRelationship:
    relationship = (
        session.query(SupersessionRelationship)
        .filter_by(id=relationship_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if relationship is None:
        raise IntegrityError("not_found", "Relationship not found in this scope.", 404)
    if not reason.strip():
        raise ControlError("invalid_confirmation", "A reviewer reason is required")
    if action == "confirm":
        if relationship.earlier_version_id == relationship.later_version_id:
            raise ControlError("invalid_confirmation", "Earlier and later versions must differ")
        if relationship.status == "confirmed":
            raise ControlError("unsupported_type", "relationship already confirmed")
        if relationship.status == "conflicted":
            raise ControlError(
                "conflicted", "A conflicted relationship cannot silently be resolved"
            )
        applicability = _dimensions(relationship.applicability)
        if not applicability:
            raise ControlError(
                "invalid_confirmation", "confirmation requires an applicability scope"
            )
        relationship.basis_earlier = _exact_target(
            session, ctx, relationship.earlier_version_id, relationship.basis_earlier
        )
        relationship.basis_later = _exact_target(
            session, ctx, relationship.later_version_id, relationship.basis_later
        )
        relationship.applicability = cast(dict[str, object], applicability)
        relationship.status = "confirmed"
    elif action in ("reject", "mark_ambiguous", "mark_conflicted"):
        relationship.status = {
            "reject": "rejected",
            "mark_ambiguous": "ambiguous",
            "mark_conflicted": "conflicted",
        }[action]
    else:
        raise ControlError("unsupported_type", f"unknown review action {action}")
    relationship.reviewer = ctx.user_id
    relationship.review_reason = reason[:2000]
    relationship.updated_at = utcnow()
    for decision in session.query(ControllingSourceDecision).filter_by(
        workspace_id=ctx.workspace_id, case_id=ctx.case_id
    ):
        proof = binding(session, ctx, "control", decision.id)
        dimensions = _dimensions(proof.payload.get("dimensions", {}) if proof else {})
        if _scope_match(relationship.applicability, dimensions) == "disjoint":
            continue
        candidates = list(decision.candidate_version_ids or []) + [decision.selected_version_id]
        # Include a competing successor reached through a shared earlier version.
        related = _related_relationships(session, ctx, candidates, dimensions)
        connected = set(candidates)
        for row, _ in related:
            connected.update((row.earlier_version_id, row.later_version_id))
        if not connected.intersection(
            (relationship.earlier_version_id, relationship.later_version_id)
        ):
            continue
        _stale_decision(session, ctx, decision, f"supersession {action}: {relationship.id}")
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        f"supersession.{action}",
        "supersession_relationship",
        relationship.id,
        after={"status": relationship.status},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return relationship


SCOPE_DIMENSIONS = frozenset(
    {"project", "milestone", "line_item", "clause", "period_start", "period_end"}
)


def _dimensions(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) - SCOPE_DIMENSIONS:
        raise ControlError("invalid_scope", "Unknown applicability dimensions")
    if any(not isinstance(v, str) or not v.strip() for v in value.values()):
        raise ControlError("invalid_scope", "Dimensions must be nonempty strings")
    result = {k: v.strip() for k, v in value.items()}
    for key in ("period_start", "period_end"):
        if key in result:
            try:
                if date.fromisoformat(result[key]).isoformat() != result[key]:
                    raise ValueError
            except ValueError as exc:
                raise ControlError("invalid_scope", "Scope dates must be valid YYYY-MM-DD") from exc
    if result.get("period_start", "") > result.get("period_end", "9999-12-31"):
        raise ControlError("invalid_scope", "Scope interval is reversed")
    return result


def _scope_match(first: Any, second: Any) -> str:
    """Disjoint known values win; omitted dimensions never mean universal authority."""
    try:
        a, b = _dimensions(first), _dimensions(second)
    except ControlError:
        return "unknown"
    for key in SCOPE_DIMENSIONS - {"period_start", "period_end"}:
        if key in a and key in b and a[key] != b[key]:
            return "disjoint"
    if a.get("period_start", "") > b.get("period_end", "9999-12-31") or b.get(
        "period_start", ""
    ) > a.get("period_end", "9999-12-31"):
        return "disjoint"
    if not a or not b or set(a) != set(b):
        return "unknown"
    # A relationship must cover the whole selected interval, not merely intersect it.
    if a.get("period_start", "") > b.get("period_start", "") or a.get(
        "period_end", "9999-12-31"
    ) < b.get("period_end", "9999-12-31"):
        return "unknown"
    return "matching"


def _claim_scope(
    session: Session, ctx: ActorContext, version: ClaimVersion, dimensions: dict[str, str]
) -> bool:
    assertion = version.structured_assertion or {}
    if not isinstance(assertion, dict):
        return False
    claim = (
        session.query(Claim)
        .filter_by(id=version.claim_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one()
    )
    template = (
        session.query(ClaimTemplate)
        .filter_by(id=claim.template_id, workspace_id=ctx.workspace_id)
        .one_or_none()
    )
    aliases = {
        "line_item": ("line_item_ref",),
        "milestone": ("milestone_ref", "milestone"),
        "project": ("project_ref", "project_id", "project"),
        "clause": ("clause_ref", "clause"),
        "period_start": ("period_start",),
        "period_end": ("period_end",),
    }
    known = True
    for dimension, keys in aliases.items():
        values = [assertion[key] for key in keys if key in assertion]
        if any(not isinstance(value, str) or not value.strip() for value in values):
            known = False
            continue
        values = [cast(str, value).strip() for value in values]
        if dimension in dimensions:
            if any(value != dimensions[dimension] for value in values):
                raise ControlError(
                    "scope_mismatch", f"{dimension} differs from the current assertion"
                )
            if not values:
                known = False
        elif values:
            known = False
    if template is None or (
        template.claim_type == "quantity_variance"
        and (not assertion.get("line_item_ref") or "line_item" not in dimensions)
    ):
        known = False
    return bool(dimensions) and known


def _source(session: Session, ctx: ActorContext, version_id: str) -> SourceVersion:
    row = (
        session.query(SourceVersion)
        .filter_by(id=version_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if row is None:
        raise IntegrityError("invalid_target", "Source version is not in this case.")
    return row


def _exact_target(
    session: Session, ctx: ActorContext, version_id: str, citation: Any
) -> dict[str, Any]:
    if not isinstance(citation, dict) or citation.get("target_type") not in (
        "region",
        "table_cell",
    ):
        raise IntegrityError("invalid_target", "An exact region or table cell is required.")
    if citation.get("source_version_id", version_id) != version_id:
        raise IntegrityError("invalid_target", "Target source version differs from the selection.")
    if not isinstance(citation.get("target_id"), str) or not citation["target_id"]:
        raise IntegrityError("invalid_target", "Target identity must be a nonempty string.")
    if "verification_id" in citation and not isinstance(citation["verification_id"], str):
        raise IntegrityError("invalid_verification", "Verification identity must be a string.")
    resolved = target(
        session, ctx, version_id, citation["target_type"], str(citation.get("target_id", ""))
    )
    if not resolved["processable"]:
        raise IntegrityError("unavailable_extraction", "Target processing/lineage is incomplete.")
    normalized = {
        key: resolved[key]
        for key in ("source_version_id", "target_type", "target_id", "processing_run_id")
    }
    normalized["target_digest"] = resolved["digest"]
    normalized["low_confidence"] = resolved["low_confidence"]
    if citation.get("verification_id"):
        # The record supplies its confirmed value; caller flags/names supply no authority.
        from civictrace.infrastructure.models_integrity import EvidenceValueVerification

        record = (
            session.query(EvidenceValueVerification)
            .filter_by(
                id=citation["verification_id"], workspace_id=ctx.workspace_id, case_id=ctx.case_id
            )
            .one_or_none()
        )
        if record is None:
            raise IntegrityError("invalid_verification", "Verification not found in this scope.")
        verification_for_citation(
            session,
            ctx,
            {**normalized, "verification_id": record.id, "raw": record.confirmed_value},
        )
        normalized["verification_id"] = record.id
    return normalized


def _related_relationships(
    session: Session, ctx: ActorContext, candidates: list[str], dimensions: dict[str, str]
) -> list[tuple[SupersessionRelationship, str]]:
    pending = []
    for row in session.query(SupersessionRelationship).filter_by(
        workspace_id=ctx.workspace_id, case_id=ctx.case_id
    ):
        if row.status == "rejected":
            continue
        match = _scope_match(row.applicability, dimensions)
        if match != "disjoint":
            pending.append((row, match))
    connected = set(candidates)
    related = []
    while pending:
        remaining = []
        for row, match in pending:
            if connected.intersection((row.earlier_version_id, row.later_version_id)):
                related.append((row, match))
                connected.update((row.earlier_version_id, row.later_version_id))
            else:
                remaining.append((row, match))
        if len(remaining) == len(pending):
            break
        pending = remaining
    return related


def _relationship_problems(
    session: Session,
    ctx: ActorContext,
    selected: str,
    candidates: list[str],
    dimensions: dict[str, str],
) -> list[str]:
    relevant = []
    for row, match in _related_relationships(session, ctx, candidates, dimensions):
        if match == "unknown":
            return ["unknown relationship applicability"]
        if row.status != "confirmed" or row.confidence == "ambiguous":
            return ["conflicted or unconfirmed relationship applicability"]
        for version_id, basis in (
            (row.earlier_version_id, row.basis_earlier),
            (row.later_version_id, row.basis_later),
        ):
            try:
                exact = _exact_target(session, ctx, version_id, basis)
            except IntegrityError:
                return ["relationship basis is unavailable or lacks exact provenance"]
            if any(
                basis.get(key) != exact[key]
                for key in ("source_version_id", "target_digest", "processing_run_id")
            ) or (exact["low_confidence"] and not exact.get("verification_id")):
                return ["relationship basis is unbound, changed or unverified"]
        relevant.append(row)
    if any(row.earlier_version_id == selected for row in relevant):
        return ["superseded for the selected scope"]
    successors: dict[str, set[str]] = {}
    for row in relevant:
        successors.setdefault(row.earlier_version_id, set()).add(row.later_version_id)
    if any(len(values) > 1 for values in successors.values()):
        return ["conflicted confirmed relationships cover this selection"]
    return []


def _invalidate_control_claim(
    session: Session, ctx: ActorContext, claim_id: str, reason: str
) -> None:
    # Historical unbound decisions may contain non-claim IDs; never invent claims for them.
    if (
        session.query(Claim)
        .filter_by(id=claim_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
        is None
    ):
        return
    invalidate_claim(session, ctx, claim_id, reason)
    for computation in (
        session.query(Computation)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id, claim_id=claim_id)
        .filter(Computation.state.in_(["complete", "provisional"]))
    ):
        computation.state = "invalidated"
        _audit(
            session,
            ctx.workspace_id,
            ctx.user_id,
            "computation.invalidate",
            "computation",
            computation.id,
            after={"reason": reason},
            case_id=ctx.case_id,
        )
    session.flush()


def _stale_decision(
    session: Session, ctx: ActorContext, decision: ControllingSourceDecision, reason: str
) -> None:
    if decision.status in ("cleared", "stale"):
        return
    decision.status = "stale"
    decision.updated_at = utcnow()
    source = decision.selected_version_id or next(iter(decision.candidate_version_ids or []), "")
    if source:
        session.add(
            DependencyRecord(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                source_version_id=source,
                dependent_type="controlling_decision",
                dependent_id=decision.id,
                status="invalidated",
                reason=reason,
            )
        )
    _invalidate_control_claim(session, ctx, decision.claim_id, reason)
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "control.invalidate",
        "controlling_source_decision",
        decision.id,
        after={"reason": reason},
        case_id=ctx.case_id,
    )


@guarded("controlling_source_confirm", schema=True)
def set_controlling_decision(
    session: Session,
    ctx: ActorContext,
    *,
    claim_id: str = "",
    claim_version_id: str | None = None,
    input_role: str = "",
    scope_label: str = "",
    dimensions: dict[str, Any] | None = None,
    candidate_version_ids: list[str] | None = None,
    selected_version_id: str = "",
    selected_target: dict[str, Any] | None = None,
    reason: str = "",
) -> ControllingSourceDecision:
    version = current_version(session, ctx, claim_id)
    if claim_version_id is not None and claim_version_id != version.id:
        raise IntegrityError(
            "claim_version_mismatch", "Control must name the current scoped claim version."
        )
    candidates = list(candidate_version_ids or [])
    if not candidates or any(not isinstance(v, str) or not v for v in candidates):
        raise ControlError("invalid_decision", "A nonempty candidate set is required")
    if len(candidates) != len(set(candidates)):
        raise ControlError("invalid_decision", "Candidates must be unique")
    for version_id in candidates:
        _source(session, ctx, version_id)
    dimensions = _dimensions({} if dimensions is None else dimensions)
    known_scope = _claim_scope(session, ctx, version, dimensions)
    if not reason.strip() or not input_role.strip() or len(input_role) > 128:
        raise ControlError("invalid_decision", "A role and reviewer reason are required")
    input_role = input_role.strip()
    normalized: dict[str, Any] = {}
    if not selected_version_id:
        if selected_target:
            raise ControlError("invalid_decision", "An empty selection cannot name a target")
        status = "ambiguous"  # explicit no_controlling_source_confirmed
    else:
        if selected_version_id not in candidates:
            raise ControlError("invalid_decision", "selected source must be a candidate")
        normalized = _exact_target(session, ctx, selected_version_id, selected_target)
        problems = _relationship_problems(session, ctx, selected_version_id, candidates, dimensions)
        if problems and problems[0].startswith("superseded"):
            raise ControlError("superseded", problems[0])
        if problems and "conflicted" in problems[0]:
            raise ControlError("conflicted", problems[0])
        status = (
            "confirmed"
            if known_scope
            and not problems
            and (not normalized["low_confidence"] or normalized.get("verification_id"))
            else "ambiguous"
        )
    rejected = [
        {"version_id": v, "status": "rejected"} for v in candidates if v != selected_version_id
    ]
    decision = ControllingSourceDecision(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim_id,
        input_role=input_role[:128],
        scope_label=scope_label[:2000],
        candidate_version_ids=candidates,
        selected_version_id=selected_version_id,
        selected_target=normalized,
        rejected=rejected,
        rule_version=RULE_VERSION,
        status=status,
        reviewer=ctx.user_id,
        reason=reason[:2000],
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(decision)
    session.flush()
    payload = {
        "source_version_id": selected_version_id,
        "target_type": normalized.get("target_type", ""),
        "target_id": normalized.get("target_id", ""),
        "target_digest": normalized.get("target_digest", ""),
        "processing_run_id": normalized.get("processing_run_id", ""),
        "input_role": input_role,
        "dimensions": dimensions,
        "scope_label": decision.scope_label,
        "candidate_version_ids": candidates,
    }
    if normalized.get("verification_id"):
        payload["verification_id"] = normalized["verification_id"]
    bind(session, ctx, "control", decision.id, version, payload)
    for prior in session.query(ControllingSourceDecision).filter_by(
        workspace_id=ctx.workspace_id, case_id=ctx.case_id, claim_id=claim_id, input_role=input_role
    ):
        if prior.id == decision.id:
            continue
        proof = binding(session, ctx, "control", prior.id)
        if proof is not None and proof.claim_version_id == version.id:
            _stale_decision(session, ctx, prior, f"replaced by control {decision.id}")
    _invalidate_control_claim(session, ctx, claim_id, "controlling source changed")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "control.decide",
        "controlling_source_decision",
        decision.id,
        after={"status": status, "selected": selected_version_id},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return decision


@guarded("controlling_source_confirm", schema=True)
def clear_decision(
    session: Session, ctx: ActorContext, decision_id: str
) -> ControllingSourceDecision:
    decision = (
        session.query(ControllingSourceDecision)
        .filter_by(id=decision_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if decision is None:
        raise IntegrityError("not_found", "Decision not found in this scope.", 404)
    decision.status = "cleared"
    decision.updated_at = utcnow()
    _invalidate_control_claim(session, ctx, decision.claim_id, "controlling source cleared")
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "control.clear",
        "controlling_source_decision",
        decision.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return decision


def control_problems(
    session: Session,
    ctx: ActorContext,
    claim_version_id: str,
    inputs: dict[str, Any],
    roles: list[str],
    params: dict[str, Any],
) -> list[str]:
    """Flush/commit-free proof for the exact inputs being reconciled, never latest labels."""
    require_scope(session, ctx)
    version = (
        session.query(ClaimVersion)
        .filter_by(id=claim_version_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise IntegrityError("not_found", "Claim version not found in this case.", 404)
    if current_version(session, ctx, version.claim_id).id != version.id:
        return ["control claim version is not current"]
    reasons: list[str] = []
    supplied_scope = None
    if "scope_dimensions" in params:
        supplied_scope = _dimensions(params["scope_dimensions"])
    for role in roles:
        citation = inputs.get(role)
        if not isinstance(citation, dict) or not all(
            isinstance(citation.get(key), str) and citation[key]
            for key in ("source_version_id", "target_type", "target_id")
        ):
            reasons.append(f"{role}: control input lacks an exact source/target")
            continue
        resolved = target(
            session,
            ctx,
            citation["source_version_id"],
            citation["target_type"],
            citation["target_id"],
        )
        if citation["target_type"] not in ("region", "table_cell"):
            reasons.append(f"{role}: unsupported controlling target")
            continue
        if not resolved["processable"]:
            reasons.append(f"{role}: controlling extraction is unavailable")
        for key, expected_value in (
            ("processing_run_id", resolved["processing_run_id"]),
            ("target_digest", resolved["digest"]),
        ):
            if key in citation and citation[key] != expected_value:
                reasons.append(f"{role}: input {key} differs from the current target")
        current = []
        for decision in session.query(ControllingSourceDecision).filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_id=version.claim_id,
            input_role=role,
        ):
            proof = binding(session, ctx, "control", decision.id)
            if (
                proof is not None
                and proof.claim_id == version.claim_id
                and (proof.claim_version_id == version.id)
                and decision.status not in ("stale", "cleared")
            ):
                current.append((decision, proof))
        if len(current) != 1 or current[0][0].status != "confirmed":
            reasons.append(
                f"{role}: no unique current confirmed controlling source "
                "(missing, legacy/unbound, old version, ambiguous, stale or cleared)"
            )
            continue
        decision, proof = current[0]
        payload = proof.payload
        if proof.material_digest != digest(payload):
            reasons.append(f"{role}: controlling binding content changed")
            continue
        if decision.reviewer != proof.created_by or not eligible_reviewer(
            session, ctx, decision.reviewer, "controlling_source_confirm"
        ):
            reasons.append(f"{role}: controlling reviewer is no longer eligible")
        if (
            session.query(DependencyRecord)
            .filter_by(
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                dependent_type="controlling_decision",
                dependent_id=decision.id,
                status="invalidated",
            )
            .first()
            is not None
        ):
            reasons.append(f"{role}: controlling decision has invalidated dependencies")
        expected = {
            "source_version_id": resolved["source_version_id"],
            "target_type": resolved["target_type"],
            "target_id": resolved["target_id"],
            "target_digest": resolved["digest"],
            "processing_run_id": resolved["processing_run_id"],
            "input_role": role,
            "scope_label": decision.scope_label,
        }
        if any(payload.get(key) != value for key, value in expected.items()):
            reasons.append(f"{role}: input source/target/run differs from its controlling binding")
        selected = decision.selected_target or {}
        if decision.selected_version_id != payload.get("source_version_id") or any(
            selected.get(key) != payload.get(key)
            for key in (
                "source_version_id",
                "target_type",
                "target_id",
                "target_digest",
                "processing_run_id",
                "verification_id",
            )
        ):
            reasons.append(f"{role}: decision differs from its immutable controlling binding")
        candidates = decision.candidate_version_ids or []
        if payload.get("candidate_version_ids") != candidates:
            reasons.append(f"{role}: candidate set differs from its controlling binding")
        if (
            not candidates
            or len(candidates) != len(set(candidates))
            or (decision.selected_version_id not in candidates)
        ):
            reasons.append(f"{role}: invalid controlling candidate set")
        for candidate in candidates:
            _source(session, ctx, candidate)
        try:
            dimensions = _dimensions(payload.get("dimensions"))
            if not _claim_scope(session, ctx, version, dimensions):
                reasons.append(f"{role}: controlling applicability is unknown")
        except ControlError:
            reasons.append(
                f"{role}: controlling applicability does not match the current assertion"
            )
            continue
        if supplied_scope is not None and supplied_scope != dimensions:
            reasons.append(f"{role}: computation scope differs from controlling applicability")
        reasons.extend(
            f"{role}: {problem}"
            for problem in _relationship_problems(
                session, ctx, decision.selected_version_id, candidates, dimensions
            )
        )
        selected_proof = payload.get("verification_id")
        input_proof = citation.get("verification_id")
        if selected_proof != input_proof and (selected_proof or input_proof):
            from civictrace.infrastructure.models_integrity import EvidenceValueVerification

            # A different reviewer may verify the same occurrence. The span
            # digest, rather than the record ID, is what the decision binds.
            spans = {
                proof_id: proof_digest
                for proof_id, proof_digest in (
                    session.query(
                        EvidenceValueVerification.id, EvidenceValueVerification.target_digest
                    )
                    .filter(
                        EvidenceValueVerification.workspace_id == ctx.workspace_id,
                        EvidenceValueVerification.case_id == ctx.case_id,
                        EvidenceValueVerification.id.in_([selected_proof, input_proof]),
                        EvidenceValueVerification.text_span.is_not(None),
                    )
                    .all()
                )
            }
            if spans.get(selected_proof) != spans.get(input_proof):
                reasons.append(f"{role}: quantity span differs from the controlling decision")
        if resolved["low_confidence"] or payload.get("verification_id"):
            try:
                exact = _exact_target(
                    session,
                    ctx,
                    resolved["source_version_id"],
                    {**citation, "verification_id": payload.get("verification_id", "")},
                )
            except IntegrityError as exc:
                if exc.code in ("invalid_target", "invalid_verification"):
                    raise
                reasons.append(f"{role}: controlling verification is unavailable ({exc.code})")
                continue
            if not exact.get("verification_id"):
                reasons.append(f"{role}: low-confidence control has no durable verification")
    return reasons


def impact_preview(
    session: Session,
    ctx: ActorContext,
    version_id: str,
) -> dict[str, Any]:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    version = (
        session.query(SourceVersion).filter_by(id=version_id, case_id=ctx.case_id).one_or_none()
    )
    if version is None:
        raise DomainError("source version not found")
    relationships = session.query(SupersessionRelationship).filter_by(case_id=ctx.case_id).all()
    touched_relationships = [
        r
        for r in relationships
        if r.earlier_version_id == version_id or r.later_version_id == version_id
    ]
    decisions = session.query(ControllingSourceDecision).filter_by(case_id=ctx.case_id).all()
    touched_decisions = [
        d
        for d in decisions
        if d.status in ("confirmed", "stale")
        and (d.selected_version_id == version_id or version_id in (d.candidate_version_ids or []))
    ]
    links = (
        session.query(EvidenceLink)
        .filter_by(case_id=ctx.case_id, source_version_id=version_id)
        .all()
    )
    touched_ids = {d.id for d in touched_decisions} | {lnk.id for lnk in links}
    dependencies = [
        d
        for d in session.query(DependencyRecord).filter_by(case_id=ctx.case_id).all()
        if d.source_version_id == version_id or d.dependent_id in touched_ids
    ]
    return {
        "relationships": [
            {
                "id": r.id,
                "status": r.status,
                "earlier": r.earlier_version_id,
                "later": r.later_version_id,
            }
            for r in touched_relationships
        ],
        "decisions": [
            {"id": d.id, "status": d.status, "selected": d.selected_version_id}
            for d in touched_decisions
        ],
        "links": [
            {"id": lnk.id, "status": lnk.status, "target": f"{lnk.target_type}:{lnk.target_id}"}
            for lnk in links
        ],
        "dependencies": [
            {
                "id": d.id,
                "dependent_type": d.dependent_type,
                "dependent_id": d.dependent_id,
                "status": d.status,
            }
            for d in dependencies
        ],
    }


def invalidate_on_new_version(
    session: Session,
    *,
    workspace_id: str,
    case_id: str,
    actor: str,
    new_version_id: str,
    earlier_version_id: str = "",
) -> int:
    """Flush-only (no commit): the caller owns the transaction. Marks
    confirmed decisions that depend on the superseded version stale and
    records dependency rows for affected links. Never switches anything
    silently."""
    invalidated = 0
    session.add(
        DependencyRecord(
            id=new_id(),
            workspace_id=workspace_id,
            case_id=case_id,
            source_version_id=new_version_id,
            dependent_type="corpus_snapshot",
            dependent_id=new_version_id,
            status="active",
            reason="new source version entered the corpus",
            created_at=utcnow(),
        )
    )
    if not earlier_version_id:
        session.flush()
        return 0
    from civictrace.application.reconcile import invalidate_computations_for_version

    invalidated += invalidate_computations_for_version(
        session,
        case_id=case_id,
        earlier_version_id=earlier_version_id,
        new_version_id=new_version_id,
        workspace_id=workspace_id,
        actor=actor,
    )
    for decision in (
        session.query(ControllingSourceDecision)
        .filter_by(case_id=case_id, status="confirmed")
        .all()
    ):
        candidates = decision.candidate_version_ids or []
        if decision.selected_version_id == earlier_version_id or earlier_version_id in candidates:
            decision.status = "stale"
            decision.updated_at = utcnow()
            session.add(
                DependencyRecord(
                    id=new_id(),
                    workspace_id=workspace_id,
                    case_id=case_id,
                    source_version_id=new_version_id,
                    dependent_type="controlling_decision",
                    dependent_id=decision.id,
                    status="invalidated",
                    reason=f"new version {new_version_id} may succeed {earlier_version_id}; "
                    "re-confirmation required",
                    created_at=utcnow(),
                )
            )
            invalidated += 1
    for link in (
        session.query(EvidenceLink)
        .filter_by(case_id=case_id, source_version_id=earlier_version_id)
        .all()
    ):
        if link.status in ("proposed", "confirmed"):
            session.add(
                DependencyRecord(
                    id=new_id(),
                    workspace_id=workspace_id,
                    case_id=case_id,
                    source_version_id=new_version_id,
                    dependent_type="evidence_link",
                    dependent_id=link.id,
                    status="invalidated",
                    reason="citation target may have a newer version; review required",
                    created_at=utcnow(),
                )
            )
            invalidated += 1
    session.flush()
    _audit(
        session,
        workspace_id,
        actor,
        "control.invalidate",
        "source_version",
        new_version_id,
        after={"invalidated": invalidated},
        case_id=case_id,
    )
    return invalidated


BENCHMARK_CASES: list[dict[str, Any]] = [
    {
        "name": "explicit_full_replacement",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"]},
            "milestones": {},
            "effective_date": "2024-01-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["120 m"]},
            "milestones": {},
            "effective_date": "2024-06-01",
            "amendment_marker": True,
            "readable": True,
        },
        "expect_outcome": "proposed",
        "expect_confidence": "exact",
    },
    {
        "name": "partial_row_replacement",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"], "LI-2": ["50 m"]},
            "milestones": {},
            "effective_date": "2024-01-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["110 m"], "LI-2": ["50 m"]},
            "milestones": {},
            "effective_date": "2024-06-01",
            "amendment_marker": True,
            "readable": True,
        },
        "expect_outcome": "proposed",
        "expect_confidence": "exact",
    },
    {
        "name": "conflicting_dates",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"]},
            "milestones": {},
            "effective_date": "2024-06-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["120 m"]},
            "milestones": {},
            "effective_date": "2024-01-01",
            "amendment_marker": True,
            "readable": True,
        },
        "expect_outcome": "conflicted",
        "expect_confidence": "ambiguous",
    },
    {
        "name": "missing_effective_date",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"]},
            "milestones": {},
            "effective_date": "2024-01-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["120 m"]},
            "milestones": {},
            "effective_date": "",
            "amendment_marker": True,
            "readable": True,
        },
        "expect_outcome": "ambiguous",
        "expect_confidence": "ambiguous",
    },
    {
        "name": "later_unrelated_amendment",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"]},
            "milestones": {},
            "effective_date": "2024-01-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": ["CT-999"],
            "line_items": {"LI-1": ["120 m"]},
            "milestones": {},
            "effective_date": "2024-06-01",
            "amendment_marker": True,
            "readable": True,
        },
        "expect_outcome": "no_auto_proposal",
        "expect_confidence": "ambiguous",
    },
    {
        "name": "scan_error",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"]},
            "milestones": {},
            "effective_date": "2024-01-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": [],
            "line_items": {},
            "milestones": {},
            "effective_date": "",
            "amendment_marker": False,
            "readable": False,
        },
        "expect_outcome": "no_auto_proposal",
        "expect_confidence": "ambiguous",
    },
    {
        "name": "two_plausible_scopes",
        "earlier": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["100 m"]},
            "milestones": {"LI-1": ["M-01"]},
            "effective_date": "2024-01-01",
            "amendment_marker": False,
            "readable": True,
        },
        "later": {
            "contract_ids": ["CT-001"],
            "line_items": {"LI-1": ["120 m"]},
            "milestones": {"LI-1": ["M-02"]},
            "effective_date": "2024-06-01",
            "amendment_marker": True,
            "readable": True,
        },
        "expect_outcome": "ambiguous",
        "expect_confidence": "ambiguous",
    },
]


def run_amendment_benchmark() -> dict[str, Any]:
    results = []
    for case in BENCHMARK_CASES:
        verdict = evaluate_pair(case["earlier"], case["later"])
        results.append(
            {
                "name": case["name"],
                "outcome": verdict["outcome"],
                "confidence": verdict["confidence"],
                "rules": verdict["rules"],
                "expected_outcome": case["expect_outcome"],
                "expected_confidence": case["expect_confidence"],
                "pass": verdict["outcome"] == case["expect_outcome"]
                and verdict["confidence"] == case["expect_confidence"],
            }
        )
    return {"rule_version": RULE_VERSION, "cases": results, "pass": all(r["pass"] for r in results)}


__all__ = ["ControlError", "REL_STATUSES", "DECISION_STATUSES", "control_problems"]
