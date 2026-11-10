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
from civictrace.application.integrity import (
    bind,
    binding,
    computation_problems,
    current_computations,
    current_version,
    eligible_reviewer,
    facts,
    guarded,
    invalidate_case,
    invalidate_claim,
    material,
    material_hash,
    require_scope,
    schema_available,
    target,
)
from civictrace.application.transactions import command_commit
from civictrace.domain import new_id
from civictrace.domain.claims import REVIEW_TRANSITIONS, check_wording
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.integrity import IntegrityError, digest
from civictrace.domain.review import check_certainty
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
    ReviewDecision,
)


class ReviewError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def get_policy(session: Session, ctx: ActorContext) -> dict[str, Any]:
    """A scoped query: reading defaults must never create authoritative state."""
    require_scope(session, ctx)
    row = (
        session.query(ApprovalPolicy)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    policy = row.policy if row is not None and isinstance(row.policy, dict) else {}
    return {**DEFAULT_POLICY, **policy}


@guarded("membership_manage", schema=True)
def set_policy(session: Session, ctx: ActorContext, policy: dict[str, Any]) -> ApprovalPolicy:
    merged = get_policy(session, ctx)
    for key, value in policy.items():
        if key == "min_reviewers":
            if type(value) is not int or not 1 <= value <= 32:
                raise ReviewError("invalid_policy", "min_reviewers must be an integer from 1 to 32")
        elif key in merged or key == "allow_disputed_export":
            if type(value) is not bool:
                raise ReviewError("invalid_policy", f"{key} must be a boolean")
        else:
            raise ReviewError("invalid_policy", f"unknown approval policy field: {key}")
        merged[key] = value
    row = (
        session.query(ApprovalPolicy)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    changed = merged != get_policy(session, ctx)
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
        changed = True  # The explicit policy record is itself part of material.
    elif not changed:
        return row
    row.policy = merged
    row.updated_by = ctx.user_id
    row.updated_at = utcnow()
    session.flush()
    if changed:
        invalidate_case(session, ctx, "approval policy changed")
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
    command_commit(session)
    return row


def _claim(session: Session, ctx: ActorContext, claim_id: str) -> Claim:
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
    return claim


def _current_version(session: Session, claim: Claim) -> ClaimVersion:
    return (
        session.query(ClaimVersion)
        .filter_by(
            claim_id=claim.id,
            version_no=claim.version_no,
            workspace_id=claim.workspace_id,
            case_id=claim.case_id,
        )
        .one()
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


def _control_problems(
    session: Session,
    ctx: ActorContext,
    version: ClaimVersion,
    role: str,
) -> list[str]:
    from civictrace.application.control import control_problems

    for decision in session.query(ControllingSourceDecision).filter_by(
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id,
        claim_id=version.claim_id,
        input_role=role,
        status="confirmed",
    ):
        proof = binding(session, ctx, "control", decision.id)
        if proof is not None and proof.claim_version_id == version.id:
            try:
                return control_problems(
                    session,
                    ctx,
                    version.id,
                    {role: decision.selected_target},
                    [role],
                    {},
                )
            except (IntegrityError, DomainError) as exc:
                return [f"controlling source for {role}: {exc}"]
    return [f"no current bound confirmed controlling source for {role}"]


def _link_problems(
    session: Session,
    ctx: ActorContext,
    version: ClaimVersion,
    link: EvidenceLink,
) -> list[str]:
    proof = binding(session, ctx, "link", link.id)
    if proof is None or proof.claim_id != version.claim_id or proof.claim_version_id != version.id:
        return ["confirmed evidence link lacks a current immutable binding"]
    try:
        resolved = target(session, ctx, link.source_version_id, link.target_type, link.target_id)
        expected = {
            "source_version_id": link.source_version_id,
            "target_type": link.target_type,
            "target_id": link.target_id,
            "target_digest": resolved["digest"],
            "role": link.role,
            "reviewer": link.reviewer,
            "visual_verified": link.visual_verified,
        }
        if proof.material_digest != digest(proof.payload) or any(
            proof.payload.get(key) != value for key, value in expected.items()
        ):
            return ["confirmed evidence link differs from its bound target/review proof"]
        if not resolved["processable"]:
            return ["confirmed evidence target processing/lineage is unavailable"]
        if not eligible_reviewer(session, ctx, link.reviewer):
            return ["evidence confirmation reviewer is no longer eligible"]
        if resolved["low_confidence"] and not link.visual_verified:
            return ["low-confidence evidence lacks bound visual confirmation"]
        if (
            resolved["low_confidence"]
            and link.target_type in ("region", "table_cell")
            and not proof.payload.get("verification_id")
        ):
            return ["low-confidence evidence has no durable target-specific value verification"]
        if proof.payload.get("verification_id"):
            from civictrace.application.evidence_verification import verification_for_citation
            from civictrace.infrastructure.models_integrity import EvidenceValueVerification

            verified = (
                session.query(EvidenceValueVerification)
                .filter_by(
                    id=proof.payload["verification_id"],
                    workspace_id=ctx.workspace_id,
                    case_id=ctx.case_id,
                )
                .one_or_none()
            )
            if verified is None:
                return ["evidence confirmation value verification is missing"]
            verification_for_citation(
                session,
                ctx,
                {
                    **expected,
                    "verification_id": verified.id,
                    "raw": verified.confirmed_value,
                },
            )
    except IntegrityError as exc:
        return [f"confirmed evidence target proof failed: {exc.code}"]
    return []


def full_gates(session: Session, ctx: ActorContext, claim_id: str) -> list[str]:
    """Pre-challenge readiness. Completed review is deliberately not a gate here."""
    claim = _claim(session, ctx, claim_id)
    gates: list[str] = []
    if not schema_available(session):
        return ["P1 integrity schema required: evidence/review proof is unavailable"]
    if claim.state == "draft":
        gates.append("claim is draft: move to evidence_gathering to begin")
    current = current_version(session, ctx, claim.id)
    scope = {"workspace_id": ctx.workspace_id, "case_id": ctx.case_id}
    requirements = session.query(EvidenceRequirement).filter_by(**scope, claim_id=claim.id).all()
    for req in requirements:
        entry = session.query(CoverageEntry).filter_by(**scope, requirement_id=req.id).one_or_none()
        state = entry.state if entry else "not_searched"
        if req.required and state in (None, "not_searched"):
            gates.append(f"required evidence class unsearched: {req.requirement_key}")
        if req.required and state == "rejected":
            gates.append(f"required evidence rejected, new evidence needed: {req.requirement_key}")
    links = session.query(EvidenceLink).filter_by(**scope, claim_version_id=current.id).all()
    confirmed = [lnk for lnk in links if lnk.status == "confirmed"]
    if not confirmed:
        gates.append("no confirmed evidence links on the current version")
    for link in confirmed:
        gates.extend(_link_problems(session, ctx, current, link))
    if any(lnk.status == "proposed" and lnk.role == "contradicts" for lnk in links):
        gates.append("proposed contradictory evidence awaits review")
    # Controlling decisions for template-declared needs.
    template = (
        session.query(ClaimTemplate)
        .filter_by(
            id=claim.template_id,
            workspace_id=ctx.workspace_id,
        )
        .one_or_none()
    )
    needs: list[str] = []
    if template is not None and isinstance(template.controlling_source_needs, list):
        needs = [str(n) for n in template.controlling_source_needs]
    # Only current heads matter; replaced provisional runs remain immutable history.
    computations = current_computations(session, ctx, current.id)
    recipes = {
        recipe.id: recipe
        for recipe in session.query(Recipe).filter_by(
            workspace_id=ctx.workspace_id,
        )
    }
    heads = {recipes[c.recipe_id].recipe_key: c for c in computations if c.recipe_id in recipes}
    for recipe_key in template.recipe_refs if template else []:
        if recipe_key not in heads:
            gates.append(f"required recipe has no current complete computation: {recipe_key}")
    for computation in computations:
        if computation.state != "complete":
            reasons = computation.provisional_reasons or []
            gates.append(f"provisional computation: {reasons[0] if reasons else 'unresolved'}")
        gates.extend(computation_problems(session, ctx, computation))
        warnings = computation.warnings or []
        if any("duplicate" in str(w) or "superseded" in str(w) for w in warnings):
            gates.append("computation cites duplicate/superseded input")
        recipe = recipes.get(computation.recipe_id)
        roles: list[str] = []
        if recipe is not None and isinstance(recipe.schema, dict):
            controlled = recipe.schema.get("controlled_roles", [])
            roles = [str(r) for r in controlled] if isinstance(controlled, list) else []
        needs.extend(roles)
    for role in sorted(set(needs)):
        gates.extend(_control_problems(session, ctx, current, role))
    # Alternatives must all be decided.
    undecided = (
        session.query(AlternativeExplanation)
        .filter_by(**scope, claim_id=claim.id)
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
        .filter_by(**scope, operation="citation_support_check", status="proposed")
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
    open_disputes = (
        session.query(Dispute)
        .filter_by(
            **scope,
            claim_id=claim.id,
            status="open",
        )
        .count()
    )
    if open_disputes:
        gates.append(f"{open_disputes} open dispute(s)")
    from civictrace.infrastructure.models_processing import CorrectionAnnotation

    target_ids = {lnk.target_id for lnk in links}
    for computation in computations:
        target_ids.update(
            str(value.get("target_id", ""))
            for value in (computation.inputs or {}).values()
            if isinstance(value, dict)
        )
    for control in session.query(ControllingSourceDecision).filter_by(**scope, claim_id=claim.id):
        target_ids.add(str((control.selected_target or {}).get("target_id", "")))
    if target_ids and (
        session.query(CorrectionAnnotation)
        .filter_by(**scope, status="proposed")
        .filter(CorrectionAnnotation.region_id.in_(target_ids))
        .count()
    ):
        gates.append("pending material correction awaits review")
    # Neutral wording policy: accusation + unsupported certainty.
    hit = check_wording(f"{claim.title} {current.wording}")
    if hit:
        gates.append(f"wording policy: consequential wording '{hit}'")
    certain = check_certainty(current.wording)
    if certain:
        gates.append(f"wording policy: unsupported certainty '{certain}'")
    return list(dict.fromkeys(gates))


def invalidate_active_snapshots(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    reason: str,
) -> int:
    """Compatibility hook; revoke decided approvals as well as active snapshots."""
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
        return 0
    count = (
        session.query(ChallengeSnapshot)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_id=claim.id,
        )
        .filter(ChallengeSnapshot.status.in_(["active", "decided"]))
        .count()
    )
    invalidate_claim(session, ctx, claim.id, reason)
    return count


@guarded("review", schema=True)
def prepare_challenge(session: Session, ctx: ActorContext, claim_id: str) -> ChallengeSnapshot:
    claim = _claim(session, ctx, claim_id)
    if claim.state != "ready_for_challenge":
        raise ReviewError(
            "transition_blocked", f"challenge requires ready_for_challenge (state={claim.state})"
        )
    current = current_version(session, ctx, claim.id)
    gates = full_gates(session, ctx, claim.id)
    if gates:
        raise ReviewError("transition_blocked", f"unmet gates: {gates}")
    payload = material(session, ctx, claim.id)
    material_digest = digest(payload)
    for existing in session.query(ChallengeSnapshot).filter_by(
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id,
        claim_id=claim.id,
        status="active",
    ):
        fresh, _ = snapshot_freshness(session, ctx, existing)
        if fresh:
            return existing
        existing.status = "superseded"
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
    bind(session, ctx, "snapshot", snapshot.id, current, payload, material_digest=material_digest)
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
    command_commit(session)
    return snapshot


def snapshot_freshness(
    session: Session,
    ctx: ActorContext,
    snapshot: ChallengeSnapshot,
) -> tuple[bool, list[str]]:
    require_scope(session, ctx)
    if snapshot.workspace_id != ctx.workspace_id or snapshot.case_id != ctx.case_id:
        raise IntegrityError("not_found", "Challenge snapshot not found in this case.", 404)
    if not schema_available(session):
        return False, ["P1 integrity schema required"]
    current = current_version(session, ctx, snapshot.claim_id)
    reasons: list[str] = []
    if snapshot.status not in ("active", "decided"):
        reasons.append(f"challenge snapshot is {snapshot.status}")
    if current.id != snapshot.claim_version_id or current.version_no != snapshot.version_no:
        reasons.append("challenge snapshot targets a stale claim version")
    proof = binding(session, ctx, "snapshot", snapshot.id)
    if proof is None:
        reasons.append("challenge snapshot has no immutable material binding")
    elif proof.claim_id != current.claim_id or proof.claim_version_id != current.id:
        reasons.append("challenge material binding targets a stale claim version")
    elif proof.material_digest != digest(proof.payload):
        reasons.append("challenge material binding is invalid")
    elif proof.material_digest != material_hash(session, ctx, current.claim_id):
        reasons.append("material changed since challenge freeze")
    return not reasons, reasons


def _bind_decision(
    session: Session,
    ctx: ActorContext,
    record: ReviewDecision,
    version: ClaimVersion,
    material_digest: str,
) -> None:
    session.add(record)
    session.flush()
    bind(
        session, ctx, "decision", record.id, version, facts(record), material_digest=material_digest
    )


def _bound_decisions(
    session: Session,
    ctx: ActorContext,
    version: ClaimVersion,
    material_digest: str,
    review_type: str,
    decision: str,
) -> list[ReviewDecision]:
    """Only immutable, exact-material decisions by still-eligible principals apply."""
    capability = "export_approve" if review_type == "export_approval" else "review"
    records = []
    for record in (
        session.query(ReviewDecision)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_id=version.claim_id,
            target_version_id=version.id,
            review_type=review_type,
            decision=decision,
            conflict_declared=False,
        )
        .order_by(ReviewDecision.created_at, ReviewDecision.id)
    ):
        proof = binding(session, ctx, "decision", record.id)
        if (
            proof is not None
            and proof.claim_id == version.claim_id
            and proof.claim_version_id == version.id
            and proof.material_digest == material_digest
            and proof.payload == facts(record)
            and proof.created_by == record.reviewer
            and eligible_reviewer(session, ctx, record.reviewer, capability)
        ):
            records.append(record)
    return records


def _qualifying_challenges(
    session: Session,
    ctx: ActorContext,
    snapshot: ChallengeSnapshot,
    version: ClaimVersion,
    payload: dict[str, Any],
    material_digest: str,
) -> list[ReviewDecision]:
    authors = set(payload["authors"]) if payload["policy"]["independent_challenge"] else set()
    return [
        record
        for record in _bound_decisions(
            session,
            ctx,
            version,
            material_digest,
            "challenge",
            "challenge_approved",
        )
        if record.snapshot_id == snapshot.id and record.reviewer not in authors
    ]


def review_status(session: Session, ctx: ActorContext, claim_id: str) -> dict[str, Any]:
    """Additive query data for freshness/readiness; never mutates a frozen payload."""
    version = current_version(session, ctx, claim_id)
    policy = get_policy(session, ctx)
    result: dict[str, Any] = {
        "policy": policy,
        "material_digest": None,
        "snapshot_id": None,
        "quorum": {"required": policy["min_reviewers"], "eligible": 0, "reviewers": []},
    }
    if not schema_available(session):
        return result
    payload = material(session, ctx, claim_id)
    material_digest = digest(payload)
    result["material_digest"] = material_digest
    for snapshot in (
        session.query(ChallengeSnapshot)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            claim_id=claim_id,
            claim_version_id=version.id,
        )
        .filter(ChallengeSnapshot.status.in_(["active", "decided"]))
        .order_by(
            ChallengeSnapshot.created_at.desc(),
            ChallengeSnapshot.id.desc(),
        )
    ):
        if not snapshot_freshness(session, ctx, snapshot)[0]:
            continue
        records = _qualifying_challenges(session, ctx, snapshot, version, payload, material_digest)
        reviewers = sorted({record.reviewer for record in records})
        result.update(snapshot_id=snapshot.id, snapshot_status=snapshot.status)
        result["quorum"] = {
            "required": policy["min_reviewers"],
            "eligible": len(reviewers),
            "reviewers": reviewers,
        }
        break
    return result


def review_eligibility(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    require_export_approval: bool = False,
) -> list[str]:
    """Shared approval authority: labels and historical decisions never grant trust."""
    gates = full_gates(session, ctx, claim_id)
    if not schema_available(session):
        return gates
    version = current_version(session, ctx, claim_id)
    status = review_status(session, ctx, claim_id)
    material_digest = status["material_digest"]
    quorum = status["quorum"]
    if (
        not status["snapshot_id"]
        or status.get("snapshot_status") != "decided"
        or quorum["eligible"] < quorum["required"]
    ):
        gates.append(
            f"current exact-material challenge quorum required: "
            f"{quorum['eligible']}/{quorum['required']} eligible distinct reviewers"
        )
    if status["policy"]["require_wording_approval"] and not _bound_decisions(
        session,
        ctx,
        version,
        material_digest,
        "wording_approval",
        "wording_approved",
    ):
        gates.append("current exact-material wording approval required")
    if require_export_approval:
        authors = set(material(session, ctx, claim_id)["authors"])
        challengers = set(quorum["reviewers"])
        approved = [
            record
            for record in _bound_decisions(
                session,
                ctx,
                version,
                material_digest,
                "export_approval",
                "export_approved",
            )
            if record.snapshot_id == status["snapshot_id"]
            and record.reviewer not in authors | challengers
        ]
        if not approved:
            gates.append("current exact-material independent export approval required")
    return list(dict.fromkeys(gates))


@guarded("review", schema=True)
def challenge_decide(
    session: Session,
    ctx: ActorContext,
    snapshot_id: str,
    *,
    decision: str,
    reason: str = "",
    conflict_declared: bool = False,
) -> ReviewDecision:
    if decision not in ("challenge_approved", "request_evidence"):
        raise ReviewError("unsupported_type", f"unknown challenge decision {decision}")
    snapshot = (
        session.query(ChallengeSnapshot)
        .filter_by(id=snapshot_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if snapshot is None:
        raise IntegrityError("not_found", "Challenge snapshot not found.", 404)
    if (
        session.query(ReviewDecision)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            snapshot_id=snapshot.id,
            review_type="challenge",
            reviewer=ctx.user_id,
        )
        .count()
    ):
        raise IntegrityError(
            "duplicate_decision",
            "One challenge decision per principal/snapshot.",
            409,
        )
    if snapshot.status != "active":
        raise ReviewError("unsupported_type", f"snapshot is {snapshot.status}")
    claim = _claim(session, ctx, snapshot.claim_id)
    current = current_version(session, ctx, claim.id)
    payload = material(session, ctx, claim.id)
    material_digest = digest(payload)
    policy = get_policy(session, ctx)
    if policy["independent_challenge"] and ctx.user_id in payload["authors"]:
        raise ReviewError(
            "self_review",
            "a material author/editor cannot independently challenge this claim",
        )
    if conflict_declared:
        raise ReviewError("conflicted", "conflicted reviewer cannot decide the challenge")
    if not reason.strip():
        raise ReviewError("invalid_decision", "challenge decisions require reasons")
    fresh, reasons = snapshot_freshness(session, ctx, snapshot)
    if not fresh:
        raise ReviewError("stale_snapshot", f"material change invalidated review: {reasons[0]}")
    if decision == "challenge_approved":
        gates = full_gates(session, ctx, claim.id)
        if gates:
            raise ReviewError("transition_blocked", f"unmet gates: {gates}")
        if policy["require_wording_approval"] and not _bound_decisions(
            session,
            ctx,
            current,
            material_digest,
            "wording_approval",
            "wording_approved",
        ):
            raise ReviewError(
                "transition_blocked",
                "current exact-material wording approval required",
            )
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
    _bind_decision(session, ctx, record, current, material_digest)
    if decision == "challenge_approved":
        records = _qualifying_challenges(
            session,
            ctx,
            snapshot,
            current,
            payload,
            material_digest,
        )
        if len({record.reviewer for record in records}) >= policy["min_reviewers"]:
            _move(session, ctx, claim, "reviewed", "challenge_approved")
            snapshot.status = "decided"
    else:
        invalidate_claim(session, ctx, claim.id, "challenge requested evidence")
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
    command_commit(session)
    return record


@guarded("review", schema=True)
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
    link = (
        session.query(EvidenceLink)
        .filter_by(
            id=link_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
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
    command_commit(session)
    return link


@guarded("review", schema=True)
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
    link = (
        session.query(EvidenceLink)
        .filter_by(
            id=link_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if link is None:
        raise DomainError("evidence link not found")
    if new_role not in EVIDENCE_ROLES:
        raise ReviewError("invalid_role", f"unknown evidence role {new_role}")
    if not reason.strip():
        raise ReviewError("invalid_decision", "role change requires a reason")
    claim = _claim(session, ctx, link.claim_id)
    current = current_version(session, ctx, claim.id)
    if link.claim_version_id != current.id:
        raise ReviewError("stale_version", "role changes require a current-version link")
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
    command_commit(session)
    return new_link


@guarded("source_write", schema=True)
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
            .filter_by(
                id=str(link_id),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                claim_id=claim.id,
            )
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
    invalidate_claim(session, ctx, claim.id, "alternative proposed")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "alternative.propose",
        "alternative_explanation",
        alternative.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return alternative


@guarded("review", schema=True)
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
        .filter_by(id=alternative_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if alternative is None:
        raise DomainError("alternative not found")
    _claim(session, ctx, alternative.claim_id)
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
    invalidate_claim(session, ctx, alternative.claim_id, "alternative decided")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "alternative.decide",
        "alternative_explanation",
        alternative.id,
        after={"status": status, "reason": reason[:2000]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return alternative


@guarded("review", schema=True)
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
        .filter_by(id=claim_version_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("claim version not found")
    claim = _claim(session, ctx, version.claim_id)
    if current_version(session, ctx, claim.id).id != version.id:
        raise ReviewError("stale_version", "wording approval requires the current claim version")
    title = claim.title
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
    _bind_decision(session, ctx, record, version, material_hash(session, ctx, claim.id))
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "review.wording_approve",
        "review_decision",
        record.id,
        after={"claim_version_id": version.id},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return record


@guarded("review", schema=True)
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
    invalidate_claim(session, ctx, claim.id, "source-control review requested")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "review.source_control_request",
        "review_decision",
        record.id,
        after={"reason": reason[:2000]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return record


@guarded("review", schema=True)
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
    if claim.state not in ("ready_for_challenge", "reviewed", "approved_for_export"):
        raise ReviewError(
            "transition_blocked",
            f"disputes open from challenge/reviewed/approved states (state={claim.state})",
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
    invalidate_claim(session, ctx, claim.id, "dispute opened", preserve_state=True)
    claim.state = "disputed"
    claim.updated_at = utcnow()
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
    command_commit(session)
    return dispute


@guarded("review", schema=True)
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
    dispute = (
        session.query(Dispute)
        .filter_by(
            id=dispute_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if dispute is None:
        raise DomainError("dispute not found")
    if dispute.status != "open":
        raise ReviewError("unsupported_type", f"dispute already {dispute.status}")
    _claim(session, ctx, dispute.claim_id)
    if not resolution.strip():
        raise ReviewError("invalid_dispute", "dispute closure requires a reason")
    dispute.status = "withdrawn" if withdraw else "resolved"
    dispute.resolution = resolution[:4000]
    dispute.resolved_by = ctx.user_id
    dispute.updated_at = utcnow()
    session.flush()
    invalidate_claim(
        session,
        ctx,
        dispute.claim_id,
        "dispute withdrawn" if withdraw else "dispute resolved",
    )
    session.add(
        ReviewDecision(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=dispute.claim_id,
            review_type="dispute",
            decision="dispute_withdrawn" if withdraw else "dispute_resolved",
            reasons=resolution[:4000],
            reviewer=ctx.user_id,
            created_at=utcnow(),
        )
    )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "dispute.withdraw" if withdraw else "dispute.resolve",
        "dispute",
        dispute.id,
        after={"resolution": resolution[:4000]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return dispute


@guarded("review", schema=True)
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
    invalidate_claim(session, ctx, claim.id, "claim marked unresolved", preserve_state=True)
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "review.unresolved",
        "claim",
        claim.id,
        after={"reason": reason[:2000]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return claim


@guarded("export_approve", schema=True)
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
    payload = material(session, ctx, claim.id)
    if ctx.user_id in payload["authors"]:
        raise ReviewError("self_approval", "the author cannot approve their own claim")
    status = review_status(session, ctx, claim.id)
    challengers = set(status["quorum"]["reviewers"])
    if ctx.user_id in challengers:
        raise ReviewError("self_approval", "the challenger cannot also approve export")
    if not reason.strip():
        raise ReviewError("invalid_decision", "export approval requires a reason")
    gates = review_eligibility(session, ctx, claim.id)
    if gates:
        raise ReviewError("transition_blocked", f"unmet gates: {gates}")
    _move(session, ctx, claim, "approved_for_export", "approve_export")
    record = ReviewDecision(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        snapshot_id=status["snapshot_id"],
        review_type="export_approval",
        target_version_id=_current_version(session, claim).id,
        decision="export_approved",
        reasons=reason[:4000],
        reviewer=ctx.user_id,
        created_at=utcnow(),
    )
    _bind_decision(
        session, ctx, record, current_version(session, ctx, claim.id), status["material_digest"]
    )
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "review.export_approve",
        "review_decision",
        record.id,
        after={"snapshot_id": status["snapshot_id"]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return record


@guarded("source_write", schema=True)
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
    claim = _claim(session, ctx, claim_id)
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
    command_commit(session)
    return new_version


@guarded("export_approve", schema=True)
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
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "claim.retract",
        "retraction",
        retraction.id,
        after={"reason": reason[:2000], "authority": authority[:200]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return retraction


def review_queue(session: Session, ctx: ActorContext) -> dict[str, Any]:
    require_scope(session, ctx)
    claims = (
        session.query(Claim)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .filter(Claim.state.in_(["ready_for_challenge", "reviewed", "disputed"]))
        .all()
    )
    disputes = (
        session.query(Dispute)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            status="open",
        )
        .all()
    )
    alternatives = (
        session.query(AlternativeExplanation)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .filter(AlternativeExplanation.status.in_(["proposed", "under_review"]))
        .all()
    )
    snapshots = (
        session.query(ChallengeSnapshot)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            status="active",
        )
        .all()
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
