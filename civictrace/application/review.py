"""Phase 10 commands: challenge snapshots, review decisions with separation
of duties, disputes, approval gates, corrections, retractions.

Material changes invalidate review eagerly (version bumps, link/coverage/
computation changes mark active snapshots superseded and return the claim
to evidence gathering) and lazily at decision time (stale snapshots fail
closed). Forbidden transitions fail with explicit unmet gates.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.domain import new_id
from civictrace.domain.claims import REVIEW_TRANSITIONS, check_wording
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.review import (
    CERTAINTY_WORDING,
    check_certainty,
)
from civictrace.infrastructure.models_claims import (
    Claim,
    ClaimVersion,
    CoverageEntry,
    EvidenceLink,
    EvidenceRequirement,
)
from civictrace.infrastructure.models_control import (
    ControllingSourceDecision,
)
from civictrace.infrastructure.models_reconcile import Computation, Recipe
from civictrace.infrastructure.models_review import (
    AlternativeExplanation,
    ApprovalPolicy,
    ChallengeSnapshot,
    Correction,
    Dispute,
    Retraction,
    ReviewDecision,
)


class ReviewError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def get_policy(session: Session, ctx: ActorContext) -> dict[str, Any]:
    from civictrace.infrastructure.models_review import DEFAULT_POLICY

    row = session.query(ApprovalPolicy).filter_by(case_id=ctx.case_id).one_or_none()
    if row is None:
        row = ApprovalPolicy(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            policy=dict(DEFAULT_POLICY),
            updated_by="system",
            updated_at=utcnow(),
        )
        session.add(row)
        session.flush()
        session.commit()
    policy = row.policy if isinstance(row.policy, dict) else {}
    return {**DEFAULT_POLICY, **policy}


def set_policy(session: Session, ctx: ActorContext, policy: dict[str, Any]) -> ApprovalPolicy:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    row = session.query(ApprovalPolicy).filter_by(case_id=ctx.case_id).one_or_none()
    if row is None:
        row = ApprovalPolicy(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            policy={},
            updated_by=ctx.user_id,
            updated_at=utcnow(),
        )
        session.add(row)
    merged = dict(get_policy(session, ctx))
    merged.update({k: v for k, v in policy.items() if k in merged})
    row.policy = merged
    row.updated_by = ctx.user_id
    row.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "policy.update",
        "approval_policy",
        row.id,
        after={"policy": merged},
        case_id=ctx.case_id,
    )
    session.commit()
    return row


def _claim(session: Session, ctx: ActorContext, claim_id: str) -> Claim:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    return claim


def _current_version(session: Session, claim: Claim) -> ClaimVersion:
    return (
        session.query(ClaimVersion).filter_by(claim_id=claim.id, version_no=claim.version_no).one()
    )


def _move(
    session: Session,
    ctx: ActorContext,
    claim: Claim,
    to_state: str,
    action: str,
) -> None:
    allowed = REVIEW_TRANSITIONS.get(claim.state, frozenset())
    if to_state not in allowed:
        raise ReviewError(
            "transition_blocked", f"cannot move {claim.state} -> {to_state} by {action}"
        )
    claim.state = to_state
    claim.updated_at = utcnow()
    session.flush()


def full_gates(session: Session, ctx: ActorContext, claim_id: str) -> list[str]:
    """Task-2 readiness validator: exact version, frozen set, coverage,
    contradictory review, control, computations, duplicates, alternatives,
    citation disposition, disputes, wording."""
    claim = _claim(session, ctx, claim_id)
    gates: list[str] = []
    if claim.state == "draft":
        gates.append("claim is draft: move to evidence_gathering to begin")
    current = _current_version(session, claim)
    requirements = session.query(EvidenceRequirement).filter_by(claim_id=claim.id).all()
    for req in requirements:
        entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
        state = entry.state if entry else "not_searched"
        if req.required and state in (None, "not_searched"):
            gates.append(f"required evidence class unsearched: {req.requirement_key}")
        if req.required and state == "rejected":
            gates.append(f"required evidence rejected, new evidence needed: {req.requirement_key}")
    links = session.query(EvidenceLink).filter_by(claim_version_id=current.id).all()
    confirmed = [lnk for lnk in links if lnk.status == "confirmed"]
    if not confirmed:
        gates.append("no confirmed evidence links on the current version")
    if any(lnk.status == "proposed" and lnk.role == "contradicts" for lnk in links):
        gates.append("proposed contradictory evidence awaits review")
    # Controlling decisions for template-declared needs.
    from civictrace.infrastructure.models_claims import ClaimTemplate

    template = session.query(ClaimTemplate).filter_by(id=claim.template_id).one_or_none()
    needs: list[str] = []
    if template is not None and isinstance(template.controlling_source_needs, list):
        needs = [str(n) for n in template.controlling_source_needs]
    for need in needs:
        decision = (
            session.query(ControllingSourceDecision)
            .filter_by(case_id=ctx.case_id, claim_id=claim.id, input_role=need)
            .order_by(ControllingSourceDecision.created_at.desc())
            .first()
        )
        if decision is None or decision.status != "confirmed":
            gates.append(f"no confirmed controlling source for {need}")
    # Computations on the current version must be complete and cited cleanly.
    computations = session.query(Computation).filter_by(claim_version_id=current.id).all()
    live = [c for c in computations if c.state != "invalidated"]
    for computation in live:
        if computation.state == "provisional":
            reasons = computation.provisional_reasons or []
            gates.append(f"provisional computation: {reasons[0] if reasons else 'unresolved'}")
        warnings = computation.warnings or []
        if any("duplicate" in str(w) or "superseded" in str(w) for w in warnings):
            gates.append("computation cites duplicate/superseded input")
        recipe = session.query(Recipe).filter_by(id=computation.recipe_id).one_or_none()
        roles: list[str] = []
        if recipe is not None and isinstance(recipe.schema, dict):
            controlled = recipe.schema.get("controlled_roles", [])
            roles = [str(r) for r in controlled] if isinstance(controlled, list) else []
        for role in roles:
            decision = (
                session.query(ControllingSourceDecision)
                .filter_by(case_id=ctx.case_id, claim_id=claim.id, input_role=role)
                .order_by(ControllingSourceDecision.created_at.desc())
                .first()
            )
            if decision is None or decision.status != "confirmed":
                gates.append(f"no confirmed controlling source for computation role {role}")
    # Alternatives must all be decided.
    undecided = (
        session.query(AlternativeExplanation)
        .filter_by(claim_id=claim.id)
        .filter(AlternativeExplanation.status.in_(["proposed", "under_review"]))
        .count()
    )
    if undecided:
        gates.append(f"{undecided} alternative explanation(s) undecided")
    # Citation-support disposition for this version's targets.
    from civictrace.infrastructure.models_ai import AIProposal

    version_targets = {(lnk.target_type, lnk.target_id) for lnk in links}
    for proposal in (
        session.query(AIProposal)
        .filter_by(case_id=ctx.case_id, operation="citation_support_check", status="proposed")
        .all()
    ):
        handles = proposal.input_handles if isinstance(proposal.input_handles, dict) else {}
        cited = {
            (str(h.get("target_type", "")), str(h.get("target_id", "")))
            for h in handles.values()
            if isinstance(h, dict)
        }
        if cited and cited <= version_targets:
            gates.append("unreviewed citation-support check on current evidence")
            break
    # Open disputes block everything consequential.
    open_disputes = session.query(Dispute).filter_by(claim_id=claim.id, status="open").count()
    if open_disputes:
        gates.append(f"{open_disputes} open dispute(s)")
    # Neutral wording policy: accusation + unsupported certainty.
    hit = check_wording(f"{claim.title} {current.wording}")
    if hit:
        gates.append(f"wording policy: consequential wording '{hit}'")
    certain = check_certainty(current.wording)
    if certain:
        gates.append(f"wording policy: unsupported certainty '{certain}'")
    _ = CERTAINTY_WORDING
    return gates


def invalidate_active_snapshots(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    reason: str,
) -> int:
    """Eager material-change invalidation: active snapshots go superseded
    and in-pipeline claims return to evidence gathering. Flush-only; the
    caller owns the transaction."""
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        return 0
    count = 0
    for snapshot in (
        session.query(ChallengeSnapshot).filter_by(claim_id=claim.id, status="active").all()
    ):
        snapshot.status = "superseded"
        count += 1
    if count and claim.state in ("ready_for_challenge", "reviewed", "disputed"):
        claim.state = "evidence_gathering"
        claim.updated_at = utcnow()
    if count:
        session.flush()
        _audit(
            session,
            ctx.workspace_id,
            ctx.user_id,
            "challenge.invalidate",
            "claim",
            claim.id,
            after={"reason": reason[:500]},
            case_id=ctx.case_id,
        )
    return count


def prepare_challenge(session: Session, ctx: ActorContext, claim_id: str) -> ChallengeSnapshot:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    claim = _claim(session, ctx, claim_id)
    if claim.state != "ready_for_challenge":
        raise ReviewError(
            "transition_blocked", f"challenge requires ready_for_challenge (state={claim.state})"
        )
    current = _current_version(session, claim)
    existing = (
        session.query(ChallengeSnapshot)
        .filter_by(claim_id=claim.id, claim_version_id=current.id, status="active")
        .one_or_none()
    )
    if existing is not None:
        return existing  # idempotent prepare per claim version
    from civictrace.application.retrieval import corpus_snapshot

    links = session.query(EvidenceLink).filter_by(claim_version_id=current.id).all()
    requirements = session.query(EvidenceRequirement).filter_by(claim_id=claim.id).all()
    coverage = {}
    for req in requirements:
        entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
        coverage[req.id] = entry.state if entry else "not_searched"
    computations = session.query(Computation).filter_by(claim_version_id=current.id).all()
    snapshot = ChallengeSnapshot(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        claim_version_id=current.id,
        version_no=current.version_no,
        link_ids=[lnk.id for lnk in links],
        coverage=coverage,
        corpus_snapshot={"snapshot_id": corpus_snapshot(session, ctx)["snapshot_id"]},
        computation_digests={c.id: c.result_digest for c in computations},
        status="active",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(snapshot)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "challenge.prepare",
        "challenge_snapshot",
        snapshot.id,
        after={"claim_version": current.version_no},
        case_id=ctx.case_id,
    )
    session.commit()
    return snapshot


def snapshot_freshness(
    session: Session,
    ctx: ActorContext,
    snapshot: ChallengeSnapshot,
) -> tuple[bool, list[str]]:
    claim = session.query(Claim).filter_by(id=snapshot.claim_id).one_or_none()
    if claim is None:
        return False, ["claim not found"]
    reasons: list[str] = []
    if claim.version_no != snapshot.version_no:
        reasons.append(f"claim version moved {snapshot.version_no} -> {claim.version_no}")
    current = (
        session.query(ClaimVersion)
        .filter_by(claim_id=claim.id, version_no=claim.version_no)
        .one_or_none()
    )
    if current is None or current.id != snapshot.claim_version_id:
        reasons.append("challenge snapshot targets a stale claim version")
    else:
        links = session.query(EvidenceLink).filter_by(claim_version_id=current.id).all()
        if {lnk.id for lnk in links} != set(snapshot.link_ids or []):
            reasons.append("evidence set changed since freeze")
        requirements = session.query(EvidenceRequirement).filter_by(claim_id=claim.id).all()
        coverage = snapshot.coverage if isinstance(snapshot.coverage, dict) else {}
        for req in requirements:
            entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
            state = entry.state if entry else "not_searched"
            if coverage.get(req.id) != state:
                reasons.append(f"coverage changed for {req.requirement_key}")
                break
        computations = session.query(Computation).filter_by(claim_version_id=current.id).all()
        digests = (
            snapshot.computation_digests if isinstance(snapshot.computation_digests, dict) else {}
        )
        if {c.id: c.result_digest for c in computations} != digests:
            reasons.append("computations changed since freeze")
    return (len(reasons) == 0), reasons


def challenge_decide(
    session: Session,
    ctx: ActorContext,
    snapshot_id: str,
    *,
    decision: str,
    reason: str = "",
    conflict_declared: bool = False,
) -> ReviewDecision:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    if decision not in ("challenge_approved", "request_evidence"):
        raise ReviewError("unsupported_type", f"unknown challenge decision {decision}")
    snapshot = (
        session.query(ChallengeSnapshot)
        .filter_by(id=snapshot_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if snapshot is None:
        raise DomainError("challenge snapshot not found")
    if snapshot.status != "active":
        raise ReviewError("unsupported_type", f"snapshot is {snapshot.status}")
    claim = session.query(Claim).filter_by(id=snapshot.claim_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    if ctx.user_id == claim.created_by:
        raise ReviewError("self_review", "the author cannot challenge their own claim")
    if conflict_declared:
        raise ReviewError("conflicted", "conflicted reviewer cannot decide the challenge")
    if not reason.strip():
        raise ReviewError("invalid_decision", "challenge decisions require reasons")
    fresh, reasons = snapshot_freshness(session, ctx, snapshot)
    if not fresh:
        snapshot.status = "superseded"
        if claim.state in ("ready_for_challenge", "reviewed", "disputed"):
            claim.state = "evidence_gathering"
            claim.updated_at = utcnow()
        session.flush()
        _audit(
            session,
            ctx.workspace_id,
            ctx.user_id,
            "challenge.stale",
            "challenge_snapshot",
            snapshot.id,
            after={"reasons": reasons},
            case_id=ctx.case_id,
        )
        session.commit()
        raise ReviewError("stale_snapshot", f"material change invalidated review: {reasons[0]}")
    policy = get_policy(session, ctx)
    if decision == "challenge_approved":
        gates = full_gates(session, ctx, claim.id)
        if gates:
            raise ReviewError("transition_blocked", f"unmet gates: {gates}")
        if policy.get("require_wording_approval"):
            wording_ok = (
                session.query(ReviewDecision)
                .filter_by(
                    claim_id=claim.id,
                    target_version_id=snapshot.claim_version_id,
                    review_type="wording_approval",
                    decision="wording_approved",
                )
                .count()
            )
            if not wording_ok:
                raise ReviewError(
                    "transition_blocked", "wording approval required before challenge approval"
                )
        _move(session, ctx, claim, "reviewed", "challenge_approved")
        snapshot.status = "decided"
    else:
        _move(session, ctx, claim, "evidence_gathering", "request_evidence")
        snapshot.status = "superseded"
    record = ReviewDecision(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        snapshot_id=snapshot.id,
        review_type="challenge",
        target_version_id=snapshot.claim_version_id,
        decision=decision,
        reasons=reason[:4000],
        reviewer=ctx.user_id,
        conflict_declared=conflict_declared,
        created_at=utcnow(),
    )
    session.add(record)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "challenge.decide",
        "review_decision",
        record.id,
        after={"decision": decision},
        case_id=ctx.case_id,
    )
    session.commit()
    return record


def review_reject_link(
    session: Session,
    ctx: ActorContext,
    link_id: str,
    *,
    reason: str = "",
) -> EvidenceLink:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    link = session.query(EvidenceLink).filter_by(id=link_id, case_id=ctx.case_id).one_or_none()
    if link is None:
        raise DomainError("evidence link not found")
    if link.status == "rejected":
        raise ReviewError("unsupported_type", "link already rejected")
    if not reason.strip():
        raise ReviewError("invalid_decision", "citation rejection requires a reason")
    link.status = "rejected"
    link.reviewer = ctx.user_id
    link.review_reason = reason[:2000]
    link.updated_at = utcnow()
    session.flush()
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=link.claim_id,
            review_type="citation_rejection",
            target_version_id=link.claim_version_id,
            decision="citation_rejected",
            reasons=reason[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    invalidate_active_snapshots(session, ctx, link.claim_id, "citation rejected")
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "review.citation_reject",
        "evidence_link",
        link.id,
        case_id=ctx.case_id,
    )
    session.commit()
    return link


def review_change_role(
    session: Session,
    ctx: ActorContext,
    link_id: str,
    *,
    new_role: str,
    reason: str = "",
) -> EvidenceLink:
    from civictrace.domain.claims import EVIDENCE_ROLES

    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    link = session.query(EvidenceLink).filter_by(id=link_id, case_id=ctx.case_id).one_or_none()
    if link is None:
        raise DomainError("evidence link not found")
    if new_role not in EVIDENCE_ROLES:
        raise ReviewError("invalid_role", f"unknown evidence role {new_role}")
    if not reason.strip():
        raise ReviewError("invalid_decision", "role change requires a reason")
    claim = session.query(Claim).filter_by(id=link.claim_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    current = (
        session.query(ClaimVersion).filter_by(claim_id=claim.id, version_no=claim.version_no).one()
    )
    claim.version_no += 1
    claim.updated_at = utcnow()
    new_version = ClaimVersion(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        version_no=claim.version_no,
        wording=current.wording,
        structured_assertion=dict(current.structured_assertion),
        scope=current.scope,
        template_version=current.template_version,
        reason=f"reviewer role change: {reason[:500]}",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(new_version)
    session.flush()
    link.status = "rejected"
    link.review_reason = f"superseded by role change: {reason[:500]}"
    link.updated_at = utcnow()
    new_link = EvidenceLink(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        claim_version_id=new_version.id,
        source_version_id=link.source_version_id,
        target_type=link.target_type,
        target_id=link.target_id,
        role=new_role,
        status="proposed",
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(new_link)
    session.flush()
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            review_type="role_change",
            target_version_id=new_version.id,
            decision="role_changed",
            reasons=reason[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    invalidate_active_snapshots(session, ctx, claim.id, "evidence role changed")
    if claim.state in ("ready_for_challenge", "reviewed", "disputed"):
        claim.state = "evidence_gathering"
        claim.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "review.role_change",
        "evidence_link",
        new_link.id,
        case_id=ctx.case_id,
    )
    session.commit()
    return new_link


def propose_alternative(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    text: str,
    category: str = "",
    supporting: list[str] | None = None,
    contradicting: list[str] | None = None,
) -> AlternativeExplanation:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    claim = _claim(session, ctx, claim_id)
    for link_id in list(supporting or []) + list(contradicting or []):
        link = (
            session.query(EvidenceLink)
            .filter_by(id=str(link_id), case_id=ctx.case_id)
            .one_or_none()
        )
        if link is None:
            raise ReviewError("invalid_alternative", "alternative link not in this case")
    alternative = AlternativeExplanation(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        text=text[:4000],
        category=category[:64],
        supporting_links=list(supporting or []),
        contradicting_links=list(contradicting or []),
        status="proposed",
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(alternative)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "alternative.propose",
        "alternative_explanation",
        alternative.id,
        case_id=ctx.case_id,
    )
    session.commit()
    return alternative


def decide_alternative(
    session: Session,
    ctx: ActorContext,
    alternative_id: str,
    *,
    status: str,
    reason: str = "",
) -> AlternativeExplanation:
    from civictrace.domain.review import ALTERNATIVE_STATUSES

    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    alternative = (
        session.query(AlternativeExplanation)
        .filter_by(id=alternative_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if alternative is None:
        raise DomainError("alternative not found")
    if status not in ("rejected", "plausible", "unresolved"):
        raise ReviewError("unsupported_type", f"unknown alternative status {status}")
    if alternative.status not in ("proposed", "under_review"):
        raise ReviewError("unsupported_type", f"alternative already {alternative.status}")
    if not reason.strip():
        raise ReviewError("invalid_decision", "alternative decisions require reasons")
    _ = ALTERNATIVE_STATUSES
    alternative.status = status
    alternative.decided_by = ctx.user_id
    alternative.decision_reason = reason[:2000]
    alternative.updated_at = utcnow()
    session.flush()
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=alternative.claim_id,
            review_type="alternative",
            decision=f"alternative_{status}",
            reasons=reason[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    session.flush()
    session.commit()
    return alternative


def approve_wording(
    session: Session,
    ctx: ActorContext,
    claim_version_id: str,
    *,
    reason: str = "",
) -> ReviewDecision:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    version = (
        session.query(ClaimVersion)
        .filter_by(id=claim_version_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("claim version not found")
    claim = session.query(Claim).filter_by(id=version.claim_id).one_or_none()
    title = claim.title if claim else ""
    hit = check_wording(f"{title} {version.wording}")
    if hit:
        raise ReviewError(
            "wording_policy", f"consequential wording blocked: '{hit}' — revise, never auto-rewrite"
        )
    certain = check_certainty(version.wording)
    if certain:
        raise ReviewError("wording_policy", f"unsupported certainty blocked: '{certain}'")
    if not reason.strip():
        raise ReviewError("invalid_decision", "wording approval requires a reason")
    record = ReviewDecision(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=version.claim_id,
        review_type="wording_approval",
        target_version_id=version.id,
        decision="wording_approved",
        reasons=reason[:4000],
        reviewer=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(record)
    session.flush()
    session.commit()
    return record


def request_source_control_review(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    reason: str = "",
) -> ReviewDecision:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    claim = _claim(session, ctx, claim_id)
    current = _current_version(session, claim)
    if not reason.strip():
        raise ReviewError("invalid_decision", "source-control review needs a reason")
    record = ReviewDecision(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        review_type="source_control_request",
        target_version_id=current.id,
        decision="source_control_requested",
        reasons=reason[:4000],
        reviewer=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(record)
    session.flush()
    session.commit()
    return record


def open_dispute(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    statement: str,
) -> Dispute:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    claim = _claim(session, ctx, claim_id)
    if claim.state not in ("ready_for_challenge", "reviewed"):
        raise ReviewError(
            "transition_blocked",
            f"disputes open from ready_for_challenge/reviewed (state={claim.state})",
        )
    if not statement.strip():
        raise ReviewError("invalid_dispute", "dispute needs a statement")
    dispute = Dispute(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        statement=statement[:4000],
        status="open",
        raised_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(dispute)
    session.flush()
    for snapshot in (
        session.query(ChallengeSnapshot).filter_by(claim_id=claim.id, status="active").all()
    ):
        snapshot.status = "decided"
    if claim.state == "ready_for_challenge":
        allowed = REVIEW_TRANSITIONS.get(claim.state, frozenset())
        if "disputed" not in allowed:
            raise ReviewError("transition_blocked", "dispute not allowed from this state")
        claim.state = "disputed"
        claim.updated_at = utcnow()
    else:
        _move(session, ctx, claim, "disputed", "dispute")
    session.flush()
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            review_type="dispute",
            decision="dispute_opened",
            reasons=statement[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "dispute.open",
        "dispute",
        dispute.id,
        case_id=ctx.case_id,
    )
    session.commit()
    return dispute


def resolve_dispute(
    session: Session,
    ctx: ActorContext,
    dispute_id: str,
    *,
    resolution: str = "",
    withdraw: bool = False,
) -> Dispute:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    dispute = session.query(Dispute).filter_by(id=dispute_id, case_id=ctx.case_id).one_or_none()
    if dispute is None:
        raise DomainError("dispute not found")
    if dispute.status != "open":
        raise ReviewError("unsupported_type", f"dispute already {dispute.status}")
    dispute.status = "withdrawn" if withdraw else "resolved"
    dispute.resolution = resolution[:4000]
    dispute.resolved_by = ctx.user_id
    dispute.updated_at = utcnow()
    session.flush()
    claim = session.query(Claim).filter_by(id=dispute.claim_id).one_or_none()
    if claim is not None and claim.state == "disputed":
        if withdraw:
            claim.state = "reviewed"
            claim.updated_at = utcnow()
        else:
            gates = full_gates(session, ctx, claim.id)
            claim.state = "reviewed" if not gates else "evidence_gathering"
            claim.updated_at = utcnow()
    session.flush()
    session.commit()
    return dispute


def mark_unresolved(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    reason: str = "",
) -> Claim:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "review"
    )
    claim = _claim(session, ctx, claim_id)
    if claim.state not in ("reviewed", "disputed"):
        raise ReviewError(
            "transition_blocked", f"unresolved marks reviewed/disputed claims (state={claim.state})"
        )
    if not reason.strip():
        raise ReviewError("invalid_decision", "unresolved requires a reason")
    _move(session, ctx, claim, "unresolved", "mark_unresolved")
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            review_type="unresolved",
            decision="marked_unresolved",
            reasons=reason[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    session.flush()
    session.commit()
    return claim


def approve_export(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    reason: str = "",
) -> ReviewDecision:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_approve"
    )
    claim = _claim(session, ctx, claim_id)
    if claim.state != "reviewed":
        raise ReviewError(
            "transition_blocked", f"export approval needs reviewed claims (state={claim.state})"
        )
    if ctx.user_id == claim.created_by:
        raise ReviewError("self_approval", "the author cannot approve their own claim")
    challengers = {
        d.reviewer
        for d in session.query(ReviewDecision)
        .filter_by(claim_id=claim.id, review_type="challenge", decision="challenge_approved")
        .all()
    }
    if ctx.user_id in challengers:
        raise ReviewError("self_approval", "the challenger cannot also approve export")
    if not reason.strip():
        raise ReviewError("invalid_decision", "export approval requires a reason")
    gates = full_gates(session, ctx, claim.id)
    if gates:
        raise ReviewError("transition_blocked", f"unmet gates: {gates}")
    policy = get_policy(session, ctx)
    if policy.get("require_wording_approval"):
        current = _current_version(session, claim)
        wording_ok = (
            session.query(ReviewDecision)
            .filter_by(
                claim_id=claim.id,
                target_version_id=current.id,
                review_type="wording_approval",
                decision="wording_approved",
            )
            .count()
        )
        if not wording_ok:
            raise ReviewError(
                "transition_blocked", "wording approval required before export approval"
            )
    _move(session, ctx, claim, "approved_for_export", "approve_export")
    record = ReviewDecision(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        review_type="export_approval",
        target_version_id=_current_version(session, claim).id,
        decision="export_approved",
        reasons=reason[:4000],
        reviewer=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(record)
    session.flush()
    session.commit()
    return record


def correct_claim(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    reason: str = "",
    wording: str = "",
    assertion: dict[str, Any] | None = None,
) -> ClaimVersion:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    if claim.state in ("retracted", "draft", "evidence_gathering", "ready_for_challenge"):
        raise ReviewError(
            "transition_blocked", f"corrections link reviewed outputs (state={claim.state})"
        )
    if not reason.strip():
        raise ReviewError("invalid_correction", "corrections require a reason")
    current = _current_version(session, claim)
    if wording:
        hit = check_wording(wording)
        if hit:
            raise ReviewError("wording_policy", f"consequential wording blocked: '{hit}'")
    claim.version_no += 1
    claim.state = "corrected"
    claim.updated_at = utcnow()
    new_version = ClaimVersion(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        version_no=claim.version_no,
        wording=wording or current.wording,
        structured_assertion=dict(assertion)
        if assertion is not None
        else dict(current.structured_assertion),
        scope=current.scope,
        template_version=current.template_version,
        reason=f"correction: {reason[:500]}",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(new_version)
    session.flush()
    session.add(
        Correction(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            prior_version_id=current.id,
            new_version_id=new_version.id,
            reason=reason[:4000],
            created_by=ctx.user_id,
            created_at=utcnow(),
        )
    )
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            review_type="correction",
            target_version_id=new_version.id,
            decision="corrected",
            reasons=reason[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    invalidate_active_snapshots(session, ctx, claim.id, "claim corrected")
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "claim.correct",
        "claim",
        claim.id,
        after={"version_no": claim.version_no},
        case_id=ctx.case_id,
    )
    session.commit()
    return new_version


def retract_claim(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    reason: str = "",
    authority: str = "",
) -> Retraction:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_approve"
    )
    claim = _claim(session, ctx, claim_id)
    if claim.state not in ("approved_for_export", "corrected"):
        raise ReviewError(
            "transition_blocked", f"retraction ends approved/corrected claims (state={claim.state})"
        )
    if not reason.strip() or not authority.strip():
        raise ReviewError("invalid_retraction", "retraction needs reason and authority")
    _move(session, ctx, claim, "retracted", "retract")
    retraction = Retraction(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        target_type="claim",
        target_id=claim.id,
        reason=reason[:4000],
        authority=authority[:200],
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(retraction)
    session.flush()
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            review_type="retraction",
            decision="retracted",
            reasons=reason[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    invalidate_active_snapshots(session, ctx, claim.id, "claim retracted")
    session.flush()
    session.commit()
    return retraction


def review_queue(session: Session, ctx: ActorContext) -> dict[str, Any]:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    claims = (
        session.query(Claim)
        .filter_by(case_id=ctx.case_id)
        .filter(Claim.state.in_(["ready_for_challenge", "reviewed", "disputed"]))
        .all()
    )
    disputes = session.query(Dispute).filter_by(case_id=ctx.case_id, status="open").all()
    alternatives = (
        session.query(AlternativeExplanation)
        .filter_by(case_id=ctx.case_id)
        .filter(AlternativeExplanation.status.in_(["proposed", "under_review"]))
        .all()
    )
    snapshots = (
        session.query(ChallengeSnapshot).filter_by(case_id=ctx.case_id, status="active").all()
    )
    return {
        "claims": [
            {"id": c.id, "title": c.title, "state": c.state, "version_no": c.version_no}
            for c in claims
        ],
        "disputes": [
            {"id": d.id, "claim_id": d.claim_id, "statement": d.statement} for d in disputes
        ],
        "alternatives": [
            {"id": a.id, "claim_id": a.claim_id, "status": a.status} for a in alternatives
        ],
        "snapshots": [
            {"id": s.id, "claim_id": s.claim_id, "version_no": s.version_no} for s in snapshots
        ],
    }


__all__ = ["ReviewError"]
