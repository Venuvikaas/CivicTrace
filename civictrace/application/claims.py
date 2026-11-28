"""Phase 4 commands: packs/templates, claims/versions, coverage ledger,
records requests, assignments, manual evidence links, comments.

Evidence links are manual in Phase 4 (no AI): every link targets an exact
SourceVersion plus exactly one region / table cell / image region / metadata
field. Proposed and confirmed links are distinct; confirming low-confidence
extraction requires an explicit visual-verification flag.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import (
    ActorContext,
    require_case_capability,
    scoped_resource,
)
from civictrace.application.cases import _audit, _Conflict
from civictrace.application.evidence_verification import verification_for_citation
from civictrace.application.integrity import bind, current_version, guarded, require_scope, target
from civictrace.application.transactions import command_commit, workspace_guarded
from civictrace.domain import new_id
from civictrace.domain.claims import (
    CLAIM_TRANSITIONS,
    LINK_STATUSES,
    METADATA_FIELDS,
    check_coverage_transition,
    check_wording,
)
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_claims import (
    Assignment,
    Claim,
    ClaimComment,
    ClaimTemplate,
    ClaimVersion,
    CoverageEntry,
    CoverageHistory,
    EvidenceLink,
    EvidenceRequirement,
    PolicyPack,
    RecordsRequest,
)
from civictrace.infrastructure.models_corpus import SourceVersion
from civictrace.infrastructure.models_integrity import EvidenceValueVerification
from civictrace.infrastructure.models_processing import ImageRegion, Region, TableCell

PACK_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "packs" / "demo_pack.yaml"


class ClaimsError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def _read_ctx(ctx: ActorContext) -> ActorContext:
    return ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id)


@workspace_guarded("membership_manage")
def seed_pack(session: Session, ctx: ActorContext) -> PolicyPack:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    import yaml  # type: ignore[import-untyped]

    doc = yaml.safe_load(PACK_PATH.read_text(encoding="utf-8"))
    pack_id, version = str(doc["pack_id"]), str(doc["version"])
    existing = (
        session.query(PolicyPack)
        .filter_by(workspace_id=ctx.workspace_id, pack_id=pack_id, version=version)
        .one_or_none()
    )
    if existing is not None:
        return existing  # deterministic reload: same pack, no duplicates
    pack = PolicyPack(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        pack_id=pack_id,
        version=version,
        authority=str(doc.get("authority", "")),
        limitations=str(doc.get("limitations", "")),
        status="active",
        signature_status=str(doc.get("signature", "dev-unsigned")),
        spec={"templates": len(doc.get("templates", []))},
        activated_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(pack)
    session.flush()
    for t in doc.get("templates", []):
        if not isinstance(t, dict):
            continue
        session.add(
            ClaimTemplate(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                pack_id=pack.id,
                template_key=str(t["key"]),
                version=version,
                claim_type=str(t["claim_type"]),
                assertion_schema={"required": list(t.get("assertion_required", []))},
                evidence_classes=list(t.get("evidence_classes", [])),
                valid_roles=list(t.get("valid_roles", [])),
                controlling_source_needs=list(t.get("controlling_source_needs", [])),
                recipe_refs=list(t.get("recipe_refs", [])),
                review_policy=dict(t.get("review_policy", {})),
                wording_rules=str(t.get("wording_rules", "")),
                created_at=utcnow(),
            )
        )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "pack.activate",
        "policy_pack",
        pack.id,
        after={"pack": pack_id, "version": version, "signature": pack.signature_status},
    )
    command_commit(session)
    return pack


def get_claim(session: Session, ctx: ActorContext, claim_id: str) -> Claim:
    require_scope(session, ctx)
    require_case_capability(session, _read_ctx(ctx), "source_read")
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    return claim


@guarded("source_write")
def create_claim(
    session: Session,
    ctx: ActorContext,
    *,
    template_key: str,
    title: str,
    wording: str,
    assertion: dict[str, Any],
    scope: str = "",
    owner: str = "",
    consequence_level: str = "informational",
) -> Claim:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    hit = check_wording(f"{title} {wording}")
    if hit:
        raise ClaimsError(
            "wording_policy", f"consequential wording blocked: '{hit}' — revise neutrally"
        )
    template = (
        session.query(ClaimTemplate)
        .filter_by(workspace_id=ctx.workspace_id, template_key=template_key)
        .one_or_none()
    )
    if template is None:
        raise ClaimsError("unknown_template", f"no template {template_key}")
    schema = template.assertion_schema if isinstance(template.assertion_schema, dict) else {}
    required = schema.get("required", [])
    missing = [k for k in required if k not in assertion] if isinstance(required, list) else []
    if missing:
        raise ClaimsError("invalid_assertion", f"assertion missing {missing}")
    claim = Claim(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        template_id=template.id,
        title=title[:512],
        state="draft",
        owner=owner or ctx.user_id,
        consequence_level=consequence_level,
        version_no=1,
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(claim)
    session.flush()
    session.add(
        ClaimVersion(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            version_no=1,
            wording=wording,
            structured_assertion=dict(assertion),
            scope=scope,
            template_version=template.version,
            reason="initial version",
            created_by=ctx.user_id,
            created_at=utcnow(),
        )
    )
    classes = template.evidence_classes if isinstance(template.evidence_classes, list) else []
    for ec in classes:
        if not isinstance(ec, dict):
            continue
        req = EvidenceRequirement(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            requirement_key=str(ec.get("key")),
            expected_class=str(ec.get("class")),
            cardinality="1",
            rationale=str(ec.get("rationale", "")),
            required=bool(ec.get("required", True)),
            created_at=utcnow(),
        )
        session.add(req)
        session.flush()
        session.add(
            CoverageEntry(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                claim_id=claim.id,
                requirement_id=req.id,
                state="not_searched",
                updated_by=ctx.user_id,
                updated_at=utcnow(),
            )
        )
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "claim.create",
        "claim",
        claim.id,
        after={"template": template_key, "title": title[:200]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return claim


@guarded("source_write")
def edit_claim(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    expected_version_no: int,
    wording: str = "",
    assertion: dict[str, Any] | None = None,
    reason: str = "",
) -> ClaimVersion:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    if claim.version_no != expected_version_no:
        raise _Conflict(f"stale edit: current version is {claim.version_no}", claim.version_no)
    if wording:
        hit = check_wording(wording)
        if hit:
            raise ClaimsError("wording_policy", f"consequential wording blocked: '{hit}'")
    current = (
        session.query(ClaimVersion).filter_by(claim_id=claim.id, version_no=claim.version_no).one()
    )
    claim.version_no += 1
    claim.updated_at = utcnow()
    version = ClaimVersion(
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
        reason=reason or "edit",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(version)
    session.flush()
    _invalidate_review(session, ctx, claim.id, "claim edited")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "claim.edit",
        "claim",
        claim.id,
        after={"version_no": claim.version_no, "reason": reason[:200]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return version


@guarded("source_write")
def adapt_template(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    template_key: str,
    reason: str,
) -> ClaimVersion:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    if not reason.strip():
        raise ClaimsError("invalid_adaptation", "adaptation requires a reason and reviewer")
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    template = (
        session.query(ClaimTemplate)
        .filter_by(workspace_id=ctx.workspace_id, template_key=template_key)
        .one_or_none()
    )
    if template is None:
        raise ClaimsError("unknown_template", f"no template {template_key}")
    current = (
        session.query(ClaimVersion).filter_by(claim_id=claim.id, version_no=claim.version_no).one()
    )
    claim.template_id = template.id
    claim.version_no += 1
    claim.updated_at = utcnow()
    version = ClaimVersion(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        version_no=claim.version_no,
        wording=current.wording,
        structured_assertion=dict(current.structured_assertion),
        scope=current.scope,
        template_version=template.version,
        reason=f"adapt to {template_key}: {reason[:500]}",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(version)
    session.flush()
    # Adaptation adds missing requirements visibly; never deletes history.
    existing_keys = {
        r.requirement_key
        for r in session.query(EvidenceRequirement).filter_by(claim_id=claim.id).all()
    }
    classes = template.evidence_classes if isinstance(template.evidence_classes, list) else []
    for ec in classes:
        if not isinstance(ec, dict) or str(ec.get("key")) in existing_keys:
            continue
        req = EvidenceRequirement(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            claim_id=claim.id,
            requirement_key=str(ec.get("key")),
            expected_class=str(ec.get("class")),
            rationale=str(ec.get("rationale", "")),
            required=bool(ec.get("required", True)),
            created_at=utcnow(),
        )
        session.add(req)
        session.flush()
        session.add(
            CoverageEntry(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                claim_id=claim.id,
                requirement_id=req.id,
                state="not_searched",
                updated_by=ctx.user_id,
                updated_at=utcnow(),
            )
        )
    session.flush()
    _invalidate_review(session, ctx, claim.id, "template adapted")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "claim.adapt",
        "claim",
        claim.id,
        after={"template": template_key, "version_no": claim.version_no},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return version


@guarded("source_write")
def transition_claim(session: Session, ctx: ActorContext, claim_id: str, to_state: str) -> Claim:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    allowed = CLAIM_TRANSITIONS.get(claim.state, frozenset())
    if to_state not in allowed:
        gates = get_readiness(session, ctx, claim_id)
        raise ClaimsError(
            "transition_blocked",
            f"cannot move {claim.state} -> {to_state}; use review commands; unmet gates: {gates}",
        )
    if to_state == "ready_for_challenge":
        gates = get_readiness(session, ctx, claim_id)
        if gates:
            raise ClaimsError(
                "transition_blocked",
                f"cannot move {claim.state} -> {to_state}; unmet gates: {gates}",
            )
    claim.state = to_state
    claim.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "claim.transition",
        "claim",
        claim.id,
        after={"state": to_state},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return claim


@guarded("source_write")
def set_coverage(
    session: Session,
    ctx: ActorContext,
    requirement_id: str,
    *,
    state: str,
    notes: str = "",
    search_scope: str = "",
    request_id: str = "",
    reason: str = "",
) -> CoverageEntry:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    req = (
        session.query(EvidenceRequirement)
        .filter_by(id=requirement_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if req is None:
        raise DomainError("requirement not found")
    problem = check_coverage_transition(state, search_scope=search_scope, request_id=request_id)
    if problem:
        raise ClaimsError("invalid_coverage", problem)
    if request_id:
        rr = (
            session.query(RecordsRequest)
            .filter_by(id=request_id, case_id=ctx.case_id)
            .one_or_none()
        )
        if rr is None:
            raise ClaimsError("invalid_coverage", "records request not in this case")
    entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
    if entry is None:
        raise DomainError("coverage entry not found")
    from_state = entry.state
    entry.state = state
    entry.notes = notes[:4000]
    entry.search_scope = search_scope[:4000]
    entry.request_id = request_id
    if search_scope.strip():
        entry.searched_at = utcnow().isoformat()
    entry.updated_by = ctx.user_id
    entry.updated_at = utcnow()
    session.add(
        CoverageHistory(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            entry_id=entry.id,
            from_state=from_state,
            to_state=state,
            actor=ctx.user_id,
            reason=reason[:2000],
            created_at=utcnow(),
        )
    )
    session.flush()
    _invalidate_review(session, ctx, req.claim_id, "coverage changed")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "coverage.set",
        "coverage_entry",
        entry.id,
        before={"state": from_state},
        after={"state": state},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return entry


@guarded("source_write")
def create_records_request(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    title: str,
    requirement_id: str = "",
    assignee: str = "",
) -> RecordsRequest:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    if requirement_id:
        requirement = scoped_resource(session, ctx, EvidenceRequirement, requirement_id)
        if requirement.claim_id != claim.id:
            raise DomainError("requirement not found")
    rr = RecordsRequest(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        requirement_id=requirement_id,
        title=title[:2000],
        assignee=assignee,
        status="open",
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(rr)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "records.request",
        "records_request",
        rr.id,
        after={"title": title[:200]},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return rr


@guarded("source_write")
def resolve_records_request(
    session: Session,
    ctx: ActorContext,
    request_id: str,
    *,
    fulfilled: bool,
) -> RecordsRequest:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    rr = session.query(RecordsRequest).filter_by(id=request_id, case_id=ctx.case_id).one_or_none()
    if rr is None:
        raise DomainError("records request not found")
    if rr.status != "open":
        raise ClaimsError("unsupported_type", f"request already {rr.status}")
    rr.status = "fulfilled" if fulfilled else "cancelled"
    rr.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "records.resolve",
        "records_request",
        rr.id,
        after={"status": rr.status},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return rr


@guarded("source_write")
def create_assignment(
    session: Session,
    ctx: ActorContext,
    *,
    target_type: str,
    target_id: str,
    assignee: str,
) -> Assignment:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    if target_type not in ("claim", "records_request"):
        raise ClaimsError("unsupported_type", f"unknown target {target_type}")
    scoped_resource(session, ctx, Claim if target_type == "claim" else RecordsRequest, target_id)
    assignment = Assignment(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        target_type=target_type,
        target_id=target_id,
        assignee=assignee,
        status="open",
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(assignment)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "assignment.create",
        "assignment",
        assignment.id,
        after={"target": target_id},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return assignment


@guarded("source_write")
def propose_link(
    session: Session,
    ctx: ActorContext,
    claim_version_id: str,
    *,
    source_version_id: str,
    target_type: str,
    target_id: str,
    role: str,
) -> EvidenceLink:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    version = (
        session.query(ClaimVersion)
        .filter_by(id=claim_version_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if version is None:
        raise DomainError("claim version not found")
    source = (
        session.query(SourceVersion)
        .filter_by(id=source_version_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if source is None:
        raise ClaimsError(
            "source_version_mismatch", "citation must target a source version in this case"
        )
    from civictrace.domain.claims import EVIDENCE_ROLES, LINK_TARGETS

    if target_type not in LINK_TARGETS:
        raise ClaimsError("invalid_target", f"unknown target type {target_type}")
    if role not in EVIDENCE_ROLES:
        raise ClaimsError("invalid_role", f"unknown evidence role {role}")
    _validate_target(session, ctx, source_version_id, target_type, target_id)
    link = EvidenceLink(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=version.claim_id,
        claim_version_id=version.id,
        source_version_id=source.id,
        target_type=target_type,
        target_id=target_id,
        role=role,
        status="proposed",
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(link)
    session.flush()
    _invalidate_review(session, ctx, version.claim_id, "evidence proposed")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "evidence.propose",
        "evidence_link",
        link.id,
        after={"target": f"{target_type}:{target_id}", "role": role},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return link


def _validate_target(
    session: Session,
    ctx: ActorContext,
    source_version_id: str,
    target_type: str,
    target_id: str,
) -> None:
    if target_type == "region":
        row = (
            session.query(Region)
            .filter_by(id=target_id, case_id=ctx.case_id, source_version_id=source_version_id)
            .one_or_none()
        )
        if row is None:
            raise ClaimsError("invalid_target", "region not in the cited source version")
    elif target_type == "table_cell":
        cell = (
            session.query(TableCell)
            .filter_by(id=target_id, case_id=ctx.case_id, source_version_id=source_version_id)
            .one_or_none()
        )
        if cell is None:
            raise ClaimsError("invalid_target", "table cell not in the cited source version")
    elif target_type == "image_region":
        image = (
            session.query(ImageRegion)
            .filter_by(id=target_id, case_id=ctx.case_id, source_version_id=source_version_id)
            .one_or_none()
        )
        if image is None:
            raise ClaimsError("invalid_target", "image region not in the cited source version")
    elif target_type == "metadata_field":
        if target_id not in METADATA_FIELDS:
            raise ClaimsError("invalid_target", f"unknown metadata field {target_id}")


@guarded("review", schema=True)
def confirm_link(
    session: Session,
    ctx: ActorContext,
    link_id: str,
    *,
    reason: str = "",
    visual_verified: bool = False,
    verification_id: str = "",
) -> EvidenceLink:
    from civictrace.application.authz import require_case_capability as _require

    _require(session, _read_ctx(ctx), "review")
    link = (
        session.query(EvidenceLink)
        .filter_by(id=link_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if link is None:
        raise DomainError("evidence link not found")
    if link.status != "proposed":
        raise IntegrityError(
            "state_conflict",
            f"Link is already {link.status}; propose a new link to re-review.",
            409,
        )
    if not reason.strip():
        raise ClaimsError("invalid_confirmation", "confirmation requires a reason")
    version = current_version(session, ctx, link.claim_id)
    if version.id != link.claim_version_id:
        raise IntegrityError(
            "stale_claim_version", "Evidence confirmation requires the current claim version.", 409
        )
    resolved = target(session, ctx, link.source_version_id, link.target_type, link.target_id)
    if not resolved["processable"]:
        raise IntegrityError(
            "unavailable_extraction", "Evidence extraction is incomplete or stale."
        )
    verified = None
    if verification_id:
        record = (
            session.query(EvidenceValueVerification)
            .filter_by(
                id=verification_id,
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
            )
            .one_or_none()
        )
        if record is None:
            raise IntegrityError(
                "invalid_verification", "Value verification not found in this scope."
            )
        verified = verification_for_citation(
            session,
            ctx,
            {
                "verification_id": record.id,
                "source_version_id": link.source_version_id,
                "target_type": link.target_type,
                "target_id": link.target_id,
                "raw": record.confirmed_value,
            },
        )
    if resolved["low_confidence"] and link.target_type in ("region", "table_cell"):
        if verified is None or not verified.visually_verified or not visual_verified:
            raise IntegrityError(
                "visual_verification_required",
                "Low-confidence region/cell needs durable target-specific visual verification.",
            )
    link.status = "confirmed"
    link.visual_verified = visual_verified
    link.reviewer = ctx.user_id
    link.review_reason = reason[:2000]
    link.updated_at = utcnow()
    session.flush()
    bind(
        session,
        ctx,
        "link",
        link.id,
        version,
        {
            "source_version_id": link.source_version_id,
            "target_type": link.target_type,
            "target_id": link.target_id,
            "target_digest": resolved["digest"],
            "processing_run_id": resolved["processing_run_id"],
            "role": link.role,
            "reviewer": ctx.user_id,
            "visual_verified": visual_verified,
            "verification_id": verified.id if verified else "",
        },
    )
    _invalidate_review(session, ctx, link.claim_id, "evidence confirmed")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "evidence.confirm",
        "evidence_link",
        link.id,
        after={"reviewer": ctx.user_id},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return link


@guarded("source_write")
def reject_link(
    session: Session,
    ctx: ActorContext,
    link_id: str,
    *,
    reason: str = "",
) -> EvidenceLink:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    link = session.query(EvidenceLink).filter_by(id=link_id, case_id=ctx.case_id).one_or_none()
    if link is None:
        raise DomainError("evidence link not found")
    if link.status != "proposed":
        raise ClaimsError("unsupported_type", f"link already {link.status}")
    link.status = "rejected"
    link.review_reason = reason[:2000]
    link.updated_at = utcnow()
    session.flush()
    _invalidate_review(session, ctx, link.claim_id, "evidence rejected")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "evidence.reject",
        "evidence_link",
        link.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return link


@guarded("source_write")
def add_comment(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    body: str,
) -> ClaimComment:
    require_case_capability(session, _read_ctx(ctx), "source_write")
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    comment = ClaimComment(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        author=ctx.user_id,
        body=body[:4000],
        created_at=utcnow(),
    )
    session.add(comment)
    session.flush()
    command_commit(session)
    return comment


def get_readiness(session: Session, ctx: ActorContext, claim_id: str) -> list[str]:
    """Full Phase 10 readiness validator (superset of the basic gates)."""
    get_claim(session, ctx, claim_id)  # authorization + existence first
    from civictrace.application.review import full_gates

    return full_gates(session, ctx, claim_id)


def _invalidate_review(session: Session, ctx: ActorContext, claim_id: str, reason: str) -> None:
    """Eager material-change hook: flush-only, caller owns the transaction."""
    from civictrace.application.review import invalidate_active_snapshots

    invalidate_active_snapshots(session, ctx, claim_id, reason)


__all__ = ["ClaimsError", "LINK_STATUSES"]
