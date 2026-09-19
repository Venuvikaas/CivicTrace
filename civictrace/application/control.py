"""Phase 7 commands: contracts, assertions, supersession proposals/decisions,
controlling-source decisions, dependency invalidation.

Rules propose; reviewers dispose. No confirmed ambiguous/conflicted/stale
decision may silently control a computation — Phase 8 enforces that gate.
New source versions invalidate affected decisions through explicit
dependency records; history is never rewritten.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.domain import new_id
from civictrace.domain.control import (
    DECISION_STATUSES,
    REL_STATUSES,
    RULE_VERSION,
    evaluate_pair,
    periods_overlap,
)
from civictrace.domain.identity import DomainError, utcnow
from civictrace.infrastructure.models_claims import EvidenceLink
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
    session.commit()
    return contract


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
    session.commit()
    return row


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
    session.commit()
    return row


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
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    if earlier_version_id == later_version_id:
        raise ControlError("invalid_proposal", "earlier and later must differ")
    for version_id in (earlier_version_id, later_version_id):
        version = (
            session.query(SourceVersion).filter_by(id=version_id, case_id=ctx.case_id).one_or_none()
        )
        if version is None:
            raise DomainError("source version not found")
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
    session.commit()
    return relationship


def review_relationship(
    session: Session,
    ctx: ActorContext,
    relationship_id: str,
    *,
    action: str,
    reason: str = "",
) -> SupersessionRelationship:
    require_case_capability(
        session,
        ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id),
        "controlling_source_confirm",
    )
    relationship = (
        session.query(SupersessionRelationship)
        .filter_by(id=relationship_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if relationship is None:
        raise DomainError("relationship not found")
    if action == "confirm":
        if relationship.status == "confirmed":
            raise ControlError("unsupported_type", "relationship already confirmed")
        if not reason.strip():
            raise ControlError("invalid_confirmation", "confirmation requires a reason")
        if not relationship.basis_earlier or not relationship.basis_later:
            raise ControlError(
                "invalid_confirmation", "confirmation requires exact earlier/later basis citations"
            )
        if not relationship.applicability:
            raise ControlError(
                "invalid_confirmation", "confirmation requires an applicability scope"
            )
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
    session.commit()
    return relationship


def _conflicts_for_scope(
    session: Session,
    ctx: ActorContext,
    dimensions: dict[str, Any],
) -> list[SupersessionRelationship]:
    confirmed = (
        session.query(SupersessionRelationship)
        .filter_by(case_id=ctx.case_id, status="confirmed")
        .all()
    )
    return [
        r
        for r in confirmed
        if periods_overlap(r.applicability if isinstance(r.applicability, dict) else {}, dimensions)
    ]


def set_controlling_decision(
    session: Session,
    ctx: ActorContext,
    *,
    claim_id: str = "",
    input_role: str = "",
    scope_label: str = "",
    dimensions: dict[str, Any] | None = None,
    candidate_version_ids: list[str] | None = None,
    selected_version_id: str = "",
    selected_target: dict[str, Any] | None = None,
    reason: str = "",
) -> ControllingSourceDecision:
    require_case_capability(
        session,
        ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id),
        "controlling_source_confirm",
    )
    candidates = list(candidate_version_ids or [])
    if not candidates:
        raise ControlError("invalid_decision", "candidate set is required")
    for version_id in candidates:
        version = (
            session.query(SourceVersion).filter_by(id=version_id, case_id=ctx.case_id).one_or_none()
        )
        if version is None:
            raise ControlError("invalid_decision", f"candidate {version_id} not in this case")
    dimensions = dict(dimensions or {})
    if not reason.strip():
        raise ControlError("invalid_decision", "a reviewer reason is required")
    if not selected_version_id:
        status = "ambiguous"  # explicit no_controlling_source_confirmed
    else:
        if selected_version_id not in candidates:
            raise ControlError("invalid_decision", "selected source must be a candidate")
        overlapping = _conflicts_for_scope(session, ctx, dimensions)
        party = [
            r
            for r in overlapping
            if selected_version_id in (r.earlier_version_id, r.later_version_id)
        ]
        if any(
            r.confidence == "ambiguous" or r.status in ("ambiguous", "conflicted") for r in party
        ):
            raise ControlError(
                "conflicted", "ambiguous/conflicting applicability cannot silently control"
            )
        later_versions = {r.later_version_id for r in overlapping}
        if len(later_versions) > 1 and selected_version_id in later_versions:
            raise ControlError("conflicted", "conflicting confirmed relationships cover this scope")
        superseded = {r.earlier_version_id for r in overlapping}
        if selected_version_id in superseded:
            raise ControlError("superseded", "selected source is superseded for this scope")
        status = "confirmed"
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
        selected_target=dict(selected_target or {}),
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
    session.commit()
    return decision


def clear_decision(
    session: Session, ctx: ActorContext, decision_id: str
) -> ControllingSourceDecision:
    require_case_capability(
        session,
        ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id),
        "controlling_source_confirm",
    )
    decision = (
        session.query(ControllingSourceDecision)
        .filter_by(id=decision_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if decision is None:
        raise DomainError("decision not found")
    decision.status = "cleared"
    decision.updated_at = utcnow()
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
    session.commit()
    return decision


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


__all__ = ["ControlError", "REL_STATUSES", "DECISION_STATUSES"]
