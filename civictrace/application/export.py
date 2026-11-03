"""Phase 11 commands: disclosure redaction, reproducible export packages,
offline verification.

Originals are never modified and never packaged — only hashes travel.
Redaction applies to packaged derivative copies with rescan proof. Signing
uses an operator-held Ed25519 key (env); without it, packages are clearly
labeled unsigned development artifacts.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import wraps
from typing import Any, TypeVar, cast

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.application.integrity import (
    binding,
    current_version,
    eligible_reviewer,
    guarded,
    material,
    material_hash,
    require_scope,
    schema_available,
)
from civictrace.application.review import _bound_decisions, review_eligibility, review_status
from civictrace.domain import new_id
from civictrace.domain.export_pkg import (
    EXPORT_STATES,
    MAX_ZIP_FILE_BYTES,
    MAX_ZIP_FILES,
    MAX_ZIP_TOTAL_BYTES,
    PACKAGE_FILES,
    PACKAGE_SCHEMA,
    REDACTION_PATTERNS,
    REQUIRED_SNAPSHOT_KEYS,
    SNAPSHOT_TIME,
    ZIP_DATE,
    apply_redactions,
    detect_redactions,
    rescan_clean,
)
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_claims import (
    Claim,
    ClaimVersion,
    CoverageEntry,
    EvidenceLink,
    EvidenceRequirement,
)
from civictrace.infrastructure.models_control import ControllingSourceDecision
from civictrace.infrastructure.models_corpus import OriginalArtifact, Source, SourceVersion
from civictrace.infrastructure.models_export import ExportKey, ExportPackage, RedactionProposal
from civictrace.infrastructure.models_identity import AuditEvent
from civictrace.infrastructure.models_identity import Case as CaseRow
from civictrace.infrastructure.models_processing import ImageRegion, Region, TableCell
from civictrace.infrastructure.models_reconcile import Computation, Recipe
from civictrace.infrastructure.models_review import (
    AlternativeExplanation,
    Correction,
    Dispute,
    Retraction,
    ReviewDecision,
)
from civictrace.infrastructure.storage import ObjectStore, default_store


class ExportError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


F = TypeVar("F", bound=Callable[..., Any])


def _export_command(capability: str) -> Callable[[F], F]:
    """Preserve existence-hiding authorization before the shared transaction guard."""

    def decorate(function: F) -> F:
        protected = guarded(capability, schema=True)(function)

        @wraps(function)
        def command(session: Session, ctx: ActorContext, *args: Any, **kwargs: Any) -> Any:
            try:
                require_case_capability(session, ctx, capability)
                return protected(session, ctx, *args, **kwargs)
            except Exception:
                session.rollback()
                raise

        return cast(F, command)

    return decorate


# --- Signing (Ed25519, operator-held key) ---


def _private_key_bytes() -> bytes | None:
    raw = os.environ.get("CIVICTRACE_EXPORT_PRIVATE_KEY", "")
    if not raw:
        return None
    try:
        return bytes.fromhex(raw)
    except ValueError:
        return None


def register_key(session: Session, ctx: ActorContext, *, public_key_hex: str) -> ExportKey:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    if len(public_key_hex) != 64:
        raise ExportError("invalid_key", "Ed25519 public key must be 32 bytes hex")
    try:
        bytes.fromhex(public_key_hex)
    except ValueError:
        raise ExportError("invalid_key", "public key is not hex") from None
    key = ExportKey(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        key_id=f"key-{public_key_hex[:12]}",
        public_key_hex=public_key_hex,
        algorithm="Ed25519",
        active=True,
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(key)
    session.flush()
    session.commit()
    return key


def generate_keypair(session: Session, ctx: ActorContext) -> dict[str, str]:
    """Dev convenience: generate a keypair, register the public half, and
    return the private half ONCE. Operators must store it outside the repo."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    public_hex = private.public_key().public_bytes_raw().hex()
    private_hex = private.private_bytes_raw().hex()
    key = register_key(session, ctx, public_key_hex=public_hex)
    return {
        "key_id": key.key_id,
        "public_key_hex": public_hex,
        "private_key_hex": private_hex,
        "warning": "store the private key outside the repository; it is shown once",
    }


def _sign_digest(snapshot_digest_hex: str) -> dict[str, Any]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = _private_key_bytes()
    if raw is None:
        return {"unsigned": True, "reason": "no operator key configured; development package"}
    try:
        private = Ed25519PrivateKey.from_private_bytes(raw)
    except ValueError:
        return {"unsigned": True, "reason": "operator key malformed"}
    public_hex = private.public_key().public_bytes_raw().hex()
    signature = private.sign(bytes.fromhex(snapshot_digest_hex)).hex()
    return {
        "alg": "Ed25519",
        "key_id": f"key-{public_hex[:12]}",
        "public_key_hex": public_hex,
        "value": signature,
    }


def _active_key(session: Session, workspace_id: str) -> ExportKey | None:
    return (
        session.query(ExportKey)
        .filter_by(workspace_id=workspace_id, active=True)
        .order_by(ExportKey.created_at.desc())
        .first()
    )


# --- Redaction workflow (proposals only; reviewer approves) ---


def detect_case_redactions(session: Session, ctx: ActorContext) -> list[RedactionProposal]:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    created: list[RedactionProposal] = []
    targets: list[tuple[str, str, str]] = [
        ("region", r.id, r.normalized_text or "")
        for r in session.query(Region).filter_by(case_id=ctx.case_id).all()
    ] + [
        ("table_cell", c.id, c.normalized_value or "")
        for c in session.query(TableCell).filter_by(case_id=ctx.case_id).all()
    ]
    for target_type, target_id, text in targets:
        for finding in detect_redactions(text):
            existing = (
                session.query(RedactionProposal)
                .filter_by(
                    case_id=ctx.case_id,
                    target_type=target_type,
                    target_id=target_id,
                    pattern=finding["pattern"],
                )
                .one_or_none()
            )
            if existing is None:
                row = RedactionProposal(
                    id=new_id(),
                    workspace_id=ctx.workspace_id,
                    case_id=ctx.case_id or "",
                    target_type=target_type,
                    target_id=target_id,
                    pattern=finding["pattern"],
                    status="proposed",
                    proposed_by="detector",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
                session.add(row)
                created.append(row)
    session.flush()
    session.commit()
    return created


def propose_custom_redaction(
    session: Session,
    ctx: ActorContext,
    *,
    target_type: str,
    target_id: str,
    literal: str,
) -> RedactionProposal:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    if not literal.strip():
        raise ExportError("invalid_redaction", "custom redaction needs a literal")
    row = RedactionProposal(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        target_type=target_type,
        target_id=target_id,
        pattern="custom",
        literal=literal,
        status="proposed",
        proposed_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(row)
    session.flush()
    session.commit()
    return row


def approve_redaction(
    session: Session,
    ctx: ActorContext,
    proposal_id: str,
) -> RedactionProposal:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "redact_approve"
    )
    row = (
        session.query(RedactionProposal)
        .filter_by(id=proposal_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if row is None:
        raise DomainError("redaction proposal not found")
    if row.status != "proposed":
        raise ExportError("unsupported_type", f"proposal already {row.status}")
    row.status = "approved"
    row.approved_by = ctx.user_id
    row.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "redaction.approve",
        "redaction_proposal",
        row.id,
        case_id=ctx.case_id,
    )
    session.commit()
    return row


def _approved_redactions(
    session: Session,
    ctx: ActorContext,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    rows = session.query(RedactionProposal).filter_by(case_id=ctx.case_id, status="approved").all()
    patterns = sorted({r.pattern for r in rows if r.pattern in REDACTION_PATTERNS})
    literals = [r.literal for r in rows if r.pattern == "custom" and r.literal]
    ledger = [
        {
            "target_type": r.target_type,
            "target_id": r.target_id,
            "pattern": r.pattern,
            "approved_by": r.approved_by,
        }
        for r in rows
    ]
    return patterns, literals, ledger


# --- Snapshot builder ---


def _redact_text(text: str, patterns: list[str], literals: list[str]) -> str:
    return apply_redactions(text, patterns, literals)


def build_snapshot(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    supersedes: dict[str, Any] | None = None,
) -> dict[str, Any]:
    claim = session.query(Claim).filter_by(id=claim_id, case_id=ctx.case_id).one_or_none()
    if claim is None:
        raise DomainError("claim not found")
    case = session.query(CaseRow).filter_by(id=ctx.case_id).one()
    current = (
        session.query(ClaimVersion).filter_by(claim_id=claim.id, version_no=claim.version_no).one()
    )
    patterns, literals, redaction_ledger = _approved_redactions(session, ctx)

    corpus_manifest = []
    for source in (
        session.query(Source).filter_by(case_id=ctx.case_id).order_by(Source.created_at).all()
    ):
        versions = []
        for version in (
            session.query(SourceVersion)
            .filter_by(source_id=source.id)
            .order_by(SourceVersion.version_no)
            .all()
        ):
            artifact = (
                session.query(OriginalArtifact).filter_by(id=version.artifact_id).one_or_none()
            )
            versions.append(
                {
                    "version_id": version.id,
                    "version_no": version.version_no,
                    "artifact_sha256": artifact.sha256 if artifact else "",
                    "size_bytes": artifact.size_bytes if artifact else 0,
                    "detected_mime": artifact.detected_mime if artifact else "",
                    "acquired_at": version.acquired_at.isoformat() if version.acquired_at else "",
                    "asserted_publisher_date": version.asserted_publisher_date,
                    "asserted_effective_date": version.asserted_effective_date,
                    "status": version.status,
                    "processing_status": version.processing_status,
                }
            )
        corpus_manifest.append(
            {
                "source_id": source.id,
                "source_type": source.source_type,
                "access_basis": source.access_basis,
                "original_filename": source.original_filename,
                "publisher_uri": source.publisher_uri,
                "duplicate_bytes": bool(source.duplicate_of_artifact_id),
                "versions": versions,
            }
        )

    targets: dict[str, dict[str, Any]] = {}

    def _register(
        target_type: str, target_id: str, version_id: str, text: str, extra: dict[str, Any]
    ) -> None:
        targets[f"{target_type}:{target_id}"] = {
            "target_type": target_type,
            "target_id": target_id,
            "source_version_id": version_id,
            "text": _redact_text(text, patterns, literals),
            **extra,
        }

    for region in session.query(Region).filter_by(case_id=ctx.case_id).all():
        _register(
            "region",
            region.id,
            region.source_version_id,
            region.normalized_text or "",
            {"confidence": region.confidence, "bbox": [region.x0, region.y0, region.x1, region.y1]},
        )
    for cell in session.query(TableCell).filter_by(case_id=ctx.case_id).all():
        _register(
            "table_cell",
            cell.id,
            cell.source_version_id,
            cell.normalized_value or "",
            {"confidence": cell.confidence, "row": cell.row, "col": cell.col},
        )
    for image in session.query(ImageRegion).filter_by(case_id=ctx.case_id).all():
        _register(
            "image_region",
            image.id,
            image.source_version_id,
            "",
            {"perceptual_hash": image.perceptual_hash},
        )

    requirements = []
    for req in session.query(EvidenceRequirement).filter_by(claim_id=claim.id).all():
        entry = session.query(CoverageEntry).filter_by(requirement_id=req.id).one_or_none()
        requirements.append(
            {
                "key": req.requirement_key,
                "expected_class": req.expected_class,
                "required": req.required,
                "rationale": req.rationale,
                "coverage": entry.state if entry else "not_searched",
                "search_scope": entry.search_scope if entry else "",
            }
        )
    links = []
    for link in (
        session.query(EvidenceLink)
        .filter_by(claim_version_id=current.id)
        .order_by(EvidenceLink.created_at)
        .all()
    ):
        links.append(
            {
                "id": link.id,
                "role": link.role,
                "status": link.status,
                "target_type": link.target_type,
                "target_id": link.target_id,
                "source_version_id": link.source_version_id,
                "reviewer": link.reviewer,
                "visual_verified": link.visual_verified,
            }
        )
    computations = []
    for computation in (
        session.query(Computation)
        .filter_by(claim_version_id=current.id)
        .order_by(Computation.created_at)
        .all()
    ):
        recipe = session.query(Recipe).filter_by(id=computation.recipe_id).one_or_none()
        computations.append(
            {
                "id": computation.id,
                "recipe": recipe.recipe_key if recipe else "",
                "recipe_version": recipe.version if recipe else "",
                "code_version": computation.code_version,
                "state": computation.state,
                "inputs": computation.inputs,
                "tolerance": computation.tolerance,
                "outputs": computation.outputs,
                "warnings": computation.warnings,
                "result_digest": computation.result_digest,
            }
        )
    alternatives = [
        {
            "id": a.id,
            "text": a.text,
            "category": a.category,
            "status": a.status,
        }
        for a in session.query(AlternativeExplanation).filter_by(claim_id=claim.id).all()
    ]
    reviews = [
        {
            "review_type": d.review_type,
            "decision": d.decision,
            "reviewer": d.reviewer,
            "reasons": d.reasons,
        }
        for d in session.query(ReviewDecision)
        .filter_by(claim_id=claim.id)
        .order_by(ReviewDecision.created_at)
        .all()
    ]
    disputes = [
        {
            "id": d.id,
            "statement": d.statement,
            "status": d.status,
        }
        for d in session.query(Dispute).filter_by(claim_id=claim.id).all()
    ]
    decisions = session.query(ControllingSourceDecision).filter_by(case_id=ctx.case_id).all()
    source_control = [
        {
            "id": d.id,
            "claim_id": d.claim_id,
            "input_role": d.input_role,
            "status": d.status,
            "selected": d.selected_version_id,
            "reviewer": d.reviewer,
        }
        for d in decisions
    ]
    corrections = [
        {
            "prior_version_id": c.prior_version_id,
            "new_version_id": c.new_version_id,
            "reason": c.reason,
        }
        for c in session.query(Correction).filter_by(claim_id=claim.id).all()
    ]
    retractions = [
        {
            "target_type": r.target_type,
            "reason": r.reason,
            "authority": r.authority,
        }
        for r in session.query(Retraction).filter_by(claim_id=claim.id).all()
    ]
    audit_rows = (
        session.query(AuditEvent)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .order_by(AuditEvent.timestamp)
        .all()
    )
    # Export-machinery events are excluded: including them would make the
    # snapshot self-referential (build N's events change build N+1's bytes).
    # They remain in the full audit log and package manifest.
    audit_rows = [e for e in audit_rows if not e.action.startswith("export.")]
    profile = "standard"
    if claim.state == "disputed":
        profile = "disputed"
    elif claim.state == "unresolved":
        profile = "unresolved"
    snapshot = {
        "schema": PACKAGE_SCHEMA,
        "package_profile": profile,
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
        "corpus_manifest": corpus_manifest,
        "claims": [
            {
                "claim_id": claim.id,
                "title": claim.title,
                "state": claim.state,
                "version_no": claim.version_no,
                "wording": current.wording,
                "assertion": current.structured_assertion,
                "versions": [
                    {"id": v.id, "version_no": v.version_no}
                    for v in session.query(ClaimVersion)
                    .filter_by(claim_id=claim.id)
                    .order_by(ClaimVersion.version_no)
                    .all()
                ],
                "requirements": requirements,
                "links": links,
                "computations": computations,
                "alternatives": alternatives,
                "reviews": reviews,
                "disputes": disputes,
            }
        ],
        "targets": targets,
        "source_control": source_control,
        "redactions": redaction_ledger,
        "limitations": [
            "Conclusions label workflow status and corpus limits; "
            "acceptance evidence is not present in the collected corpus where noted.",
            "Originals excluded by disclosure profile; only content hashes packaged.",
            "Verification attests integrity, never claim truth.",
        ],
        "provenance": {
            "processing_profile": "profile-v1",
            "router": "router-v1",
            "reconciliation_code": "reconcile-code-v1",
            "models": "fake providers unless pinned in model registry",
        },
        "audit_excerpt": [
            {
                "action": e.action,
                "actor": e.actor,
                "timestamp": e.timestamp.isoformat() if e.timestamp else "",
            }
            for e in audit_rows[-200:]
        ],
        "corrections": corrections,
        "retractions": retractions,
        "supersedes": supersedes or {},
    }
    canonical: dict[str, Any] = json.loads(json.dumps(snapshot, sort_keys=True, default=str))
    return canonical


# --- Report rendering ---


def render_report_html(snapshot: dict[str, Any]) -> str:
    claim = snapshot["claims"][0]
    lines = [
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
        f"<title>Evidence report — {claim['title']}</title></head><body>",
        f"<h1>{claim['title']}</h1>",
        f"<p>Claim state: <strong>{claim['state']}</strong> (version {claim['version_no']})</p>",
        f"<p>{claim['wording']}</p>",
        "<h2>Coverage ledger</h2><ul>",
    ]
    for req in claim["requirements"]:
        lines.append(f"<li>{req['key']} ({req['expected_class']}): {req['coverage']}</li>")
    lines.append("</ul><h2>Evidence links</h2><ul>")
    for link in claim["links"]:
        lines.append(
            f"<li>[{link['role']}/{link['status']}] "
            f"{link['target_type']}:{link['target_id'][:8]} "
            f"(source {link['source_version_id'][:8]})</li>"
        )
    lines.append("</ul><h2>Computations</h2><ul>")
    for computation in claim["computations"]:
        lines.append(
            f"<li>{computation['recipe']} [{computation['state']}]: {computation['outputs']}</li>"
        )
    lines.append("</ul><h2>Limitations</h2><ul>")
    for limitation in snapshot["limitations"]:
        lines.append(f"<li>{limitation}</li>")
    lines.append("</ul></body></html>")
    return "\n".join(lines)


def _pdf_renderer() -> str:
    try:
        import weasyprint  # noqa: F401

        return "weasyprint"
    except ImportError:
        return "minimal-fallback"


def render_report_pdf(html: str, title: str) -> tuple[bytes, str]:
    renderer = _pdf_renderer()
    if renderer == "weasyprint":
        import weasyprint as _weasyprint

        return bytes(_weasyprint.HTML(string=html).write_pdf()), "weasyprint"
    return _minimal_pdf(title), "minimal-fallback"


def _minimal_pdf(title: str) -> bytes:
    """Deterministic single-page PDF fallback when WeasyPrint is absent.
    The HTML report remains the authoritative readable artifact."""
    safe = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in title)[:80]
    text = f"({safe})"
    content = b"BT /F1 14 Tf 72 720 Td " + text.encode("latin-1", "replace") + b" Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += str(number).encode() + b" 0 obj\n" + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n"
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += str(offset).zfill(10).encode() + b" 00000 n \n"
    out += (
        b"trailer\n<< /Size "
        + str(len(objects) + 1).encode()
        + b" /Root 1 0 R >>\nstartxref\n"
        + str(xref).encode()
        + b"\n%%EOF\n"
    )
    return bytes(out)


# --- Package assembly (deterministic) ---


def _canonical_bytes(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()


def _zip_bytes(files: list[tuple[str, bytes, str]]) -> bytes:
    """Deterministic ZIP: fixed timestamps, sorted entries, no extras."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content, _media in sorted(files):
            info = zipfile.ZipInfo(path, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            archive.writestr(info, content)
    return buffer.getvalue()


PACKAGE_SCHEMA_DOC: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "civictrace-evidence-package",
    "type": "object",
    "required": list(REQUIRED_SNAPSHOT_KEYS),
}


def assemble_package(
    snapshot: dict[str, Any], signature: dict[str, Any]
) -> tuple[bytes, dict[str, Any], str, str]:
    snapshot_bytes = _canonical_bytes(snapshot)
    snapshot_digest = hashlib.sha256(snapshot_bytes).hexdigest()
    html = render_report_html(snapshot)
    html_bytes = html.encode()
    pdf_bytes, renderer = render_report_pdf(html, snapshot["claims"][0]["title"])
    schema_bytes = _canonical_bytes(PACKAGE_SCHEMA_DOC)
    entries = [
        ("snapshot.json", snapshot_bytes, "application/json"),
        ("report.html", html_bytes, "text/html"),
        ("report.pdf", pdf_bytes, "application/pdf"),
        ("schemas/package-v1.json", schema_bytes, "application/json"),
    ]
    files = [
        {
            "path": path,
            "media_type": media,
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "classification": "public",
        }
        for path, content, media in sorted(entries)
    ]
    manifest = {
        "schema": PACKAGE_SCHEMA,
        "snapshot_digest": snapshot_digest,
        "files": files,
        "signature": signature,
        "generated_at": SNAPSHOT_TIME,
        "pdf_renderer": renderer,
    }
    manifest_bytes = _canonical_bytes(manifest)
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    entries.append(("manifest.json", manifest_bytes, "application/json"))
    return _zip_bytes(entries), manifest, snapshot_digest, manifest_digest


# --- Export flow ---


def _freeze(session: Session, ctx: ActorContext, claim_id: str) -> dict[str, Any]:
    current = current_version(session, ctx, claim_id)
    status = review_status(session, ctx, claim_id)
    material_digest = material_hash(session, ctx, claim_id)
    excluded = set(material(session, ctx, claim_id)["authors"]) | set(status["quorum"]["reviewers"])
    approvals = [
        record
        for record in _bound_decisions(
            session,
            ctx,
            current,
            material_digest,
            "export_approval",
            "export_approved",
        )
        if record.snapshot_id == status["snapshot_id"] and record.reviewer not in excluded
    ]
    approval_binding_ids = []
    for record in approvals:
        proof = binding(session, ctx, "decision", record.id)
        if proof is not None:
            approval_binding_ids.append(proof.id)
    return {
        "schema": "export-review-freeze-v1",
        "claim_version_id": current.id,
        "material_digest": material_digest,
        "snapshot_id": status["snapshot_id"],
        "approval_binding_ids": sorted(approval_binding_ids),
    }


def _policy_allows_disputed(session: Session, ctx: ActorContext) -> bool:
    from civictrace.application.review import get_policy

    return bool(get_policy(session, ctx).get("allow_disputed_export", False))


@_export_command("export_request")
def request_export(
    session: Session,
    ctx: ActorContext,
    claim_id: str,
    *,
    supersedes_package_id: str = "",
) -> ExportPackage:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_request"
    )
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
        raise DomainError("claim not found")
    if claim.state == "approved_for_export":
        profile = "standard"
    elif claim.state in ("disputed", "unresolved") and _policy_allows_disputed(session, ctx):
        profile = claim.state
    elif claim.state == "corrected":
        profile = "standard"
    else:
        raise ExportError("not_approved", f"exports need approved snapshots (state={claim.state})")
    problems = review_eligibility(session, ctx, claim.id, require_export_approval=True)
    if problems:
        raise ExportError("not_approved", f"unmet review gates: {problems}")
    if supersedes_package_id:
        old = (
            session.query(ExportPackage)
            .filter_by(
                id=supersedes_package_id,
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                claim_id=claim.id,
            )
            .one_or_none()
        )
        if old is None:
            raise DomainError("superseded package not found")
    package = ExportPackage(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim.id,
        profile=profile,
        status="requested",
        requested_by=ctx.user_id,
        supersedes_package_id=supersedes_package_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(package)
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.request",
        "export_package",
        package.id,
        after={"profile": profile},
        case_id=ctx.case_id,
    )
    session.commit()
    return package


@_export_command("export_approve")
def approve_export_package(
    session: Session,
    ctx: ActorContext,
    package_id: str,
    *,
    reason: str = "",
) -> ExportPackage:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_approve"
    )
    package = (
        session.query(ExportPackage)
        .filter_by(
            id=package_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if package is None:
        raise DomainError("export package not found")
    if package.status != "requested":
        raise ExportError("unsupported_type", f"package is {package.status}")
    if package.approved_by or package.approval_freeze:
        raise IntegrityError(
            "duplicate_approval", "Export package already has disclosure approval.", 409
        )
    if ctx.user_id == package.requested_by:
        raise ExportError("self_approval", "requester cannot approve their own export")
    if not reason.strip():
        raise ExportError("invalid_approval", "export approval requires a reason")
    problems = review_eligibility(session, ctx, package.claim_id, require_export_approval=True)
    if problems:
        raise ExportError("not_approved", f"unmet review gates: {problems}")
    status = review_status(session, ctx, package.claim_id)
    excluded = set(material(session, ctx, package.claim_id)["authors"]) | set(
        status["quorum"]["reviewers"],
    )
    if ctx.user_id in excluded:
        raise ExportError(
            "self_approval", "material authors and current challengers cannot approve export"
        )
    package.approved_by = ctx.user_id
    package.approval_freeze = _freeze(session, ctx, package.claim_id)
    package.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.approve",
        "export_package",
        package.id,
        after={"reason": reason[:500]},
        case_id=ctx.case_id,
    )
    session.commit()
    return package


def _readiness(
    session: Session,
    ctx: ActorContext,
    package: ExportPackage,
) -> list[str]:
    require_scope(session, ctx)
    if package.workspace_id != ctx.workspace_id or package.case_id != ctx.case_id:
        return ["export package is outside this case"]
    problems = review_eligibility(session, ctx, package.claim_id, require_export_approval=True)
    claim = (
        session.query(Claim)
        .filter_by(
            id=package.claim_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if claim is None:
        return ["claim not found"]
    if claim.state not in ("approved_for_export", "corrected", "disputed", "unresolved"):
        problems.append(f"claim no longer exportable (state={claim.state})")
    if not schema_available(session):
        return problems
    current_freeze = _freeze(session, ctx, claim.id)
    approved_freeze = package.approval_freeze if isinstance(package.approval_freeze, dict) else {}
    if not approved_freeze or not approved_freeze.get("approval_binding_ids"):
        problems.append("missing exact-material export approval freeze")
    elif current_freeze != approved_freeze:
        problems.append("stale review: case changed since export approval")
    if not package.approved_by or not eligible_reviewer(
        session,
        ctx,
        package.approved_by,
        "export_approve",
    ):
        problems.append("disclosure approver no longer eligible")
    excluded = (
        set(material(session, ctx, claim.id)["authors"])
        | set(
            review_status(session, ctx, claim.id)["quorum"]["reviewers"],
        )
        | {package.requested_by}
    )
    if package.approved_by in excluded:
        problems.append("disclosure approval violates current separation of duties")
    pending = (
        session.query(RedactionProposal).filter_by(case_id=ctx.case_id, status="proposed").all()
    )
    cited = _cited_versions(session, ctx, claim.id)
    if any(p.target_id and _target_cited(session, p, cited) for p in pending):
        problems.append("open required redaction on cited evidence")
    for version_id in cited:
        version = session.query(SourceVersion).filter_by(id=version_id).one_or_none()
        if version is None or version.case_id != ctx.case_id:
            problems.append(f"unauthorized source in export: {version_id[:8]}")
        elif version.processing_status == "failed":
            problems.append(f"cited source failed processing: {version_id[:8]}")
    return problems


def _cited_versions(session: Session, ctx: ActorContext, claim_id: str) -> set[str]:
    versions: set[str] = set()
    for version in session.query(ClaimVersion).filter_by(claim_id=claim_id).all():
        for link in session.query(EvidenceLink).filter_by(claim_version_id=version.id).all():
            versions.add(link.source_version_id)
        for computation in session.query(Computation).filter_by(claim_version_id=version.id).all():
            inputs = computation.inputs if isinstance(computation.inputs, dict) else {}
            for value in inputs.values():
                if isinstance(value, dict) and value.get("source_version_id"):
                    versions.add(str(value["source_version_id"]))
    return versions


def _target_cited(session: Session, proposal: RedactionProposal, cited: set[str]) -> bool:
    if proposal.target_type == "region":
        region_row = session.query(Region).filter_by(id=proposal.target_id).one_or_none()
        return region_row is not None and region_row.source_version_id in cited
    if proposal.target_type == "table_cell":
        cell_row = session.query(TableCell).filter_by(id=proposal.target_id).one_or_none()
        return cell_row is not None and cell_row.source_version_id in cited
    if proposal.target_type == "image_region":
        image_row = session.query(ImageRegion).filter_by(id=proposal.target_id).one_or_none()
        return image_row is not None and image_row.source_version_id in cited
    return True


@_export_command("export_request")
def build_export(
    session: Session,
    ctx: ActorContext,
    package_id: str,
    store: ObjectStore | None = None,
) -> ExportPackage:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_request"
    )
    package = (
        session.query(ExportPackage)
        .filter_by(
            id=package_id,
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
        )
        .one_or_none()
    )
    if package is None:
        raise DomainError("export package not found")
    if package.status != "requested" or not package.approved_by:
        raise ExportError("not_approved", "package needs disclosure approval first")
    package.status = "building"
    package.updated_at = utcnow()
    session.flush()
    problems = _readiness(session, ctx, package)
    if problems:
        failed = _fail(session, ctx, package, "readiness_blocked", "; ".join(problems))
        session.commit()
        return failed
    claim = session.query(Claim).filter_by(id=package.claim_id).one()
    supersedes: dict[str, Any] = {}
    if package.supersedes_package_id:
        old = session.query(ExportPackage).filter_by(id=package.supersedes_package_id).one_or_none()
        if old is not None:
            supersedes = {"package_id": old.id, "package_hash": old.package_hash}
    snapshot = build_snapshot(session, ctx, claim.id, supersedes or None)
    rescan_targets = json.dumps(
        [snapshot["targets"], snapshot["claims"]], sort_keys=True, default=str
    )
    patterns = sorted(
        {r["pattern"] for r in snapshot["redactions"] if r["pattern"] in REDACTION_PATTERNS}
    )
    remaining = rescan_clean(rescan_targets, patterns)
    if remaining:
        failed = _fail(
            session,
            ctx,
            package,
            "redaction_rescan_failed",
            f"patterns remain visible: {remaining}",
        )
        session.commit()
        return failed
    key = _active_key(session, ctx.workspace_id)
    signature = _sign_digest(hashlib.sha256(_canonical_bytes(snapshot)).hexdigest())
    if key is not None and not signature.get("unsigned"):
        signature["key_id"] = key.key_id
        signature["public_key_hex"] = key.public_key_hex
    package_bytes, manifest, snapshot_digest, manifest_digest = assemble_package(
        snapshot, signature
    )
    verification = verify_package_bytes(package_bytes)
    if not verification["ok"]:
        failed = _fail(session, ctx, package, "verifier_failed", "; ".join(verification["errors"]))
        session.commit()
        return failed
    store = store or default_store()
    object_key = f"exports/{package.id}.zip"
    try:
        store.put_if_absent(object_key, package_bytes)
    except Exception as e:
        failed = _fail(session, ctx, package, "store_failure", str(e)[:500])
        session.commit()
        return failed
    if package.supersedes_package_id:
        old = session.query(ExportPackage).filter_by(id=package.supersedes_package_id).one_or_none()
        if old is not None and old.status == "ready":
            old.status = "superseded"
            old.updated_at = utcnow()
    package.status = "ready"
    package.object_key = object_key
    package.snapshot_digest = snapshot_digest
    package.manifest_digest = manifest_digest
    package.package_hash = hashlib.sha256(package_bytes).hexdigest()
    package.signature = signature
    package.expires_at = utcnow() + timedelta(minutes=15)
    package.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.build",
        "export_package",
        package.id,
        after={
            "package_hash": package.package_hash,
            "signed": not signature.get("unsigned", False),
        },
        case_id=ctx.case_id,
    )
    session.commit()
    return package


def _fail(
    session: Session,
    ctx: ActorContext,
    package: ExportPackage,
    code: str,
    detail: str,
) -> ExportPackage:
    package.status = "failed"
    package.error_code = code
    package.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.failed",
        "export_package",
        package.id,
        after={"code": code, "detail": detail[:500]},
        case_id=ctx.case_id,
    )
    return package


def download_export(
    session: Session,
    ctx: ActorContext,
    package_id: str,
    store: ObjectStore | None = None,
) -> bytes:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_download"
    )
    package = (
        session.query(ExportPackage).filter_by(id=package_id, case_id=ctx.case_id).one_or_none()
    )
    if package is None or package.status != "ready":
        raise DomainError("export package not found")
    now = datetime.now(UTC)
    expires = package.expires_at
    if expires is not None:
        aware = expires if expires.tzinfo else expires.replace(tzinfo=UTC)
        if aware < now:
            raise ExportError("expired", "download link expired; rebuild the export")
    store = store or default_store()
    try:
        content = store.get(package.object_key)
    except Exception as e:
        raise ExportError("store_failure", str(e)[:200]) from e
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.download",
        "export_package",
        package.id,
        case_id=ctx.case_id,
    )
    session.commit()
    return content


def retract_export(
    session: Session,
    ctx: ActorContext,
    package_id: str,
    *,
    reason: str = "",
) -> ExportPackage:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "export_approve"
    )
    package = (
        session.query(ExportPackage).filter_by(id=package_id, case_id=ctx.case_id).one_or_none()
    )
    if package is None:
        raise DomainError("export package not found")
    if package.status != "ready":
        raise ExportError("unsupported_type", f"package is {package.status}")
    if not reason.strip():
        raise ExportError("invalid_retraction", "retraction needs a reason")
    package.status = "retracted"
    package.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.retract",
        "export_package",
        package.id,
        after={"reason": reason[:500]},
        case_id=ctx.case_id,
    )
    session.commit()
    return package


# --- Offline verifier (no database; integrity only, never truth) ---


def verify_package_bytes(data: bytes) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []

    def _check(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": passed, "detail": detail})
        if not passed:
            errors.append(f"{name}: {detail}")

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = archive.namelist()
    except zipfile.BadZipFile:
        return {
            "ok": False,
            "checks": [{"name": "zip_parse", "pass": False}],
            "errors": ["unreadable ZIP"],
            "warnings": [],
            "disclaimer": "verification attests integrity, never claim truth",
        }
    _check("zip_parse", True)
    if len(names) > MAX_ZIP_FILES:
        _check("zip_limits", False, f"{len(names)} files exceed {MAX_ZIP_FILES}")
        return _verdict(checks, errors, warnings)
    total = 0
    contents: dict[str, bytes] = {}
    for name in names:
        if name.startswith("/") or ".." in name.split("/") or "\\" in name:
            _check("zip_safety", False, f"unsafe path: {name}")
            return _verdict(checks, errors, warnings)
        try:
            info = archive.getinfo(name)
            content = archive.read(name)
        except (KeyError, RuntimeError, zipfile.BadZipFile) as e:
            _check("zip_safety", False, f"unreadable entry {name}: {e}")
            return _verdict(checks, errors, warnings)
        if info.file_size > MAX_ZIP_FILE_BYTES or len(content) > MAX_ZIP_FILE_BYTES:
            _check("zip_limits", False, f"{name} exceeds per-file limit")
            return _verdict(checks, errors, warnings)
        total += len(content)
        contents[name] = content
    if total > MAX_ZIP_TOTAL_BYTES:
        _check("zip_limits", False, "archive exceeds total limit")
        return _verdict(checks, errors, warnings)
    _check("zip_safety", True)
    _check("zip_limits", True)
    if set(names) != set(PACKAGE_FILES):
        _check("layout", False, f"expected {sorted(PACKAGE_FILES)}, got {sorted(names)}")
        return _verdict(checks, errors, warnings)
    _check("layout", True)
    try:
        manifest = json.loads(contents["manifest.json"])
        snapshot = json.loads(contents["snapshot.json"])
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        _check("json_parse", False, str(e)[:200])
        return _verdict(checks, errors, warnings)
    _check("json_parse", True)
    for entry in manifest.get("files", []):
        actual = contents.get(entry.get("path", ""), b"")
        if hashlib.sha256(actual).hexdigest() != entry.get("sha256"):
            _check("file_hashes", False, f"hash mismatch: {entry.get('path')}")
            return _verdict(checks, errors, warnings)
    _check("file_hashes", True)
    if hashlib.sha256(_canonical(snapshot)).hexdigest() != manifest.get("snapshot_digest"):
        _check("snapshot_digest", False, "snapshot digest mismatch (tampered content?)")
        return _verdict(checks, errors, warnings)
    _check("snapshot_digest", True)
    if not isinstance(snapshot, dict) or snapshot.get("schema") != PACKAGE_SCHEMA:
        _check("schema", False, "unknown package schema")
        return _verdict(checks, errors, warnings)
    missing = [k for k in REQUIRED_SNAPSHOT_KEYS if k not in snapshot]
    if missing:
        _check("schema", False, f"missing keys: {missing}")
        return _verdict(checks, errors, warnings)
    _check("schema", True)
    signature = manifest.get("signature", {})
    if signature.get("unsigned"):
        warnings.append(f"unsigned development package: {signature.get('reason', '')}")
    else:
        try:
            from cryptography.exceptions import InvalidSignature  # noqa: F401
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )

            public = Ed25519PublicKey.from_public_bytes(
                bytes.fromhex(signature.get("public_key_hex", ""))
            )
            public.verify(
                bytes.fromhex(signature.get("value", "")),
                bytes.fromhex(manifest.get("snapshot_digest", "")),
            )
            _check("signature", True)
        except Exception as e:  # noqa: BLE001 — any failure means untrusted
            _check("signature", False, f"signature invalid: {type(e).__name__}")
            return _verdict(checks, errors, warnings)
    targets = snapshot.get("targets", {})
    target_ids = set(targets) if isinstance(targets, dict) else set()
    for claim in snapshot.get("claims", []):
        for link in claim.get("links", []):
            key = f"{link.get('target_type')}:{link.get('target_id')}"
            if key not in target_ids:
                _check("citation_targets", False, f"dangling citation {key}")
                return _verdict(checks, errors, warnings)
    _check("citation_targets", True)
    for claim in snapshot.get("claims", []):
        for computation in claim.get("computations", []):
            if not _replay_computation(computation):
                _check(
                    "computation_replay", False, f"digest mismatch: {computation.get('id', '')[:8]}"
                )
                return _verdict(checks, errors, warnings)
    _check("computation_replay", True)
    version_ids: set[str] = set()
    for claim in snapshot.get("claims", []):
        for version in claim.get("versions", []):
            version_ids.add(str(version.get("id", "")))
    for correction in snapshot.get("corrections", []):
        if (
            correction.get("prior_version_id") not in version_ids
            or correction.get("new_version_id") not in version_ids
        ):
            _check("correction_links", False, "correction references versions outside the snapshot")
            return _verdict(checks, errors, warnings)
    _check("correction_links", True)
    rescan_text = json.dumps(
        [snapshot.get("targets"), snapshot.get("claims")], sort_keys=True, default=str
    )
    patterns = sorted(
        {
            r["pattern"]
            for r in snapshot.get("redactions", [])
            if r.get("pattern") in REDACTION_PATTERNS
        }
    )
    remaining = rescan_clean(rescan_text, patterns)
    if remaining:
        _check("redaction_rescan", False, f"patterns remain: {remaining}")
        return _verdict(checks, errors, warnings)
    _check("redaction_rescan", True)
    return _verdict(checks, errors, warnings)


def _canonical(payload: object) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()


def _replay_computation(computation: dict[str, Any]) -> bool:
    from civictrace.domain.reconcile import (
        CODE_VERSION,
        RECIPE_VERSIONS,
        canonical_digest,
        compute_amount_line,
        compute_identifier_equality,
        compute_milestone_variance,
        compute_quantity_variance,
    )

    try:
        recipe = computation.get("recipe", "")
        version = RECIPE_VERSIONS.get(recipe, "")
        inputs = computation.get("inputs", {})
        raws = {
            role: value.get("raw", "") for role, value in inputs.items() if isinstance(value, dict)
        }
        tolerance = computation.get("tolerance", {})
        if recipe == "quantity_permitted_vs_invoiced":
            outputs = compute_quantity_variance(
                raws.get("permitted", ""), raws.get("invoiced", ""), tolerance, {}
            )
        elif recipe == "amount_line_recomputation":
            outputs = compute_amount_line(
                raws.get("quantity", ""),
                raws.get("rate", ""),
                raws.get("tax", "INR 0.00"),
                raws.get("retention", "INR 0.00"),
            )
        elif recipe == "milestone_date_comparison":
            outputs = compute_milestone_variance(raws.get("planned", ""), raws.get("actual", ""))
        elif recipe == "identifier_equality":
            outputs = compute_identifier_equality(raws.get("first", ""), raws.get("second", ""))
        else:
            return False
        normalized = {
            role: dict(value) for role, value in inputs.items() if isinstance(value, dict)
        }
        digest = canonical_digest(version, CODE_VERSION, normalized, outputs)
        return digest == computation.get("result_digest")
    except Exception:  # noqa: BLE001 — replay failure is a verification finding
        return False


def _verdict(
    checks: list[dict[str, Any]],
    errors: list[str],
    warnings: list[str],
) -> dict[str, Any]:
    return {
        "ok": not errors,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "disclaimer": "verification attests integrity, never claim truth",
    }


__all__ = ["ExportError", "EXPORT_STATES"]
