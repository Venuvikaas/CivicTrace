"""ADR024 secure disclosure: exact approvals, passive reports and signed v2 inventory."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import wraps
from html import escape
from typing import Any, TypeVar, cast

from sqlalchemy import update
from sqlalchemy.orm import Session

from civictrace.application import disclosure
from civictrace.application.authz import (
    ActorContext,
    require_case_capability,
    require_workspace_capability,
)
from civictrace.application.cases import _audit
from civictrace.application.integrity import (
    binding,
    current_version,
    eligible_reviewer,
    guarded,
    material,
    material_hash,
    require_scope,
)
from civictrace.application.review import (
    _bound_decisions,
    get_policy,
    review_eligibility,
    review_status,
)
from civictrace.application.transactions import command_commit, rollback_on_error
from civictrace.domain import new_id
from civictrace.domain.export_pkg import EXPORT_STATES
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.integrity import IntegrityError, digest
from civictrace.domain.package_contract import (
    SCHEMA_DOCUMENT,
    canonical_bytes,
    parse_json,
    validate_snapshot,
)
from civictrace.domain.package_integrity import assemble_package as assemble_signed
from civictrace.domain.package_integrity import load_trust_policy
from civictrace.domain.package_integrity import verify_package_bytes as verify_signed
from civictrace.infrastructure.models_claims import Claim
from civictrace.infrastructure.models_disclosure import DisclosureBinding
from civictrace.infrastructure.models_export import ExportKey, ExportPackage, RedactionProposal
from civictrace.infrastructure.models_identity import User, Workspace
from civictrace.infrastructure.report_renderer import ReportRenderError, render_report_pdf
from civictrace.infrastructure.storage import ObjectStore, default_store


class ExportError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(detail or code)


F = TypeVar("F", bound=Callable[..., Any])


def _export_command(capability: str) -> Callable[[F], F]:
    def decorate(function: F) -> F:
        protected = guarded(capability, schema=True)(function)

        @wraps(function)
        def command(session: Session, ctx: ActorContext, *args: Any, **kwargs: Any) -> Any:
            try:
                require_case_capability(session, ctx, capability)
                disclosure.require_schema(session)
                return protected(session, ctx, *args, **kwargs)
            except Exception:
                session.rollback()
                raise

        return cast(F, command)

    return decorate


def _lock_key_registry(session: Session, ctx: ActorContext) -> None:
    require_workspace_capability(session, ctx, "membership_manage")
    disclosure.require_schema(session)
    if session.query(User).filter_by(id=ctx.user_id, status="active").one_or_none() is None:
        raise DomainError("forbidden")
    session.execute(
        update(Workspace).where(Workspace.id == ctx.workspace_id).values(status=Workspace.status)
    )
    require_workspace_capability(session, ctx, "membership_manage")


def _key_command[T: Callable[..., Any]](function: T) -> T:
    @rollback_on_error
    @wraps(function)
    def command(session: Session, ctx: ActorContext, *args: Any, **kwargs: Any) -> Any:
        try:
            return function(session, ctx, *args, **kwargs)
        except Exception:
            session.rollback()
            raise

    return cast(T, command)


@_key_command
def register_key(session: Session, ctx: ActorContext, *, public_key_hex: str) -> ExportKey:
    _lock_key_registry(session, ctx)
    if len(public_key_hex) != 64 or public_key_hex.lower() != public_key_hex:
        raise ExportError("invalid_key", "Ed25519 public key must be lowercase 32-byte hex.")
    try:
        raw = bytes.fromhex(public_key_hex)
    except ValueError:
        raise ExportError("invalid_key", "Invalid public key encoding.") from None
    history = (
        session.query(ExportKey)
        .filter_by(workspace_id=ctx.workspace_id, public_key_hex=public_key_hex)
        .all()
    )
    if any(not key.active for key in history):
        raise ExportError(
            "signing_key_revoked",
            "Revoked public key material cannot be registered again; rotate to a new key pair.",
        )
    if history:
        return history[0]
    row = ExportKey(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        key_id="ed25519-" + hashlib.sha256(raw).hexdigest(),
        public_key_hex=public_key_hex,
        algorithm="Ed25519",
        active=True,
        created_by=ctx.user_id,
    )
    session.add(row)
    session.flush()
    _audit(session, ctx.workspace_id, ctx.user_id, "export.key_register", "export_key", row.id)
    command_commit(session)
    return row


def generate_keypair(session: Session, ctx: ActorContext) -> dict[str, str]:
    require_workspace_capability(session, ctx, "membership_manage")
    from civictrace.infrastructure.auth_config import AuthConfigurationError, auth_settings

    try:
        config = auth_settings()
        development = config.profile in {"development", "test"} and config.mode == "fake"
    except AuthConfigurationError:
        development = False
    if not development:
        raise ExportError(
            "production_key_generation_disabled",
            "Provision production signing keys through operator key management.",
        )
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    private = Ed25519PrivateKey.generate()
    key = register_key(session, ctx, public_key_hex=private.public_key().public_bytes_raw().hex())
    return {
        "key_id": key.key_id,
        "public_key_hex": key.public_key_hex,
        "private_key_hex": private.private_bytes_raw().hex(),
        "warning": "Development key only; returned once. Store it outside source control. "
        "Not external signer trust.",
    }


@_key_command
def revoke_key(session: Session, ctx: ActorContext, key_id: str, *, reason: str) -> None:
    _lock_key_registry(session, ctx)
    if not reason.strip():
        raise ExportError("invalid_key", "Key revocation requires a reason.")
    rows = (
        session.query(ExportKey)
        .filter_by(workspace_id=ctx.workspace_id, key_id=key_id, active=True)
        .all()
    )
    if not rows:
        raise DomainError("export key not found")
    for row in rows:
        row.active = False
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.key_revoke",
        "export_key",
        rows[0].id,
        after={"reason_digest": digest(reason)},
    )
    command_commit(session)


def _signing_key(session: Session, ctx: ActorContext) -> tuple[bytes, ExportKey]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = os.environ.get("CIVICTRACE_EXPORT_PRIVATE_KEY", "")
    try:
        if len(raw) != 64:
            raise ValueError
        private = bytes.fromhex(raw)
        public = Ed25519PrivateKey.from_private_bytes(private).public_key().public_bytes_raw().hex()
    except ValueError:
        raise ExportError(
            "signing_key_unavailable",
            "Configure a valid operator signing key; unsigned disclosure is disabled.",
        ) from None
    if (
        session.query(ExportKey)
        .filter_by(workspace_id=ctx.workspace_id, public_key_hex=public, active=False)
        .first()
    ):
        raise ExportError("signing_key_revoked", "The configured signing key has been revoked.")
    row = (
        session.query(ExportKey)
        .filter_by(
            workspace_id=ctx.workspace_id, public_key_hex=public, active=True, algorithm="Ed25519"
        )
        .order_by(ExportKey.id)
        .first()
    )
    if row is None:
        raise ExportError(
            "signing_key_unregistered", "Signing key must match an active workspace registration."
        )
    return private, row


def _prevent_signing_secret_echo(public: dict[str, Any]) -> None:
    """Configured signing material is never permissible disclosed case content."""
    configured = os.environ.get("CIVICTRACE_EXPORT_PRIVATE_KEY", "")
    try:
        private = bytes.fromhex(configured) if len(configured) == 64 else b""
    except ValueError:
        private = b""
    if len(private) != 32:
        return  # Missing/malformed configuration is rejected by the signing gate.
    text = canonical_bytes(public).decode("utf8")
    if any(
        disclosure.contains(text, value)
        for value in (private.hex(), base64.b64encode(private).decode("ascii"))
    ):
        raise ExportError(
            "signing_secret_disclosure_blocked", "Signing secret material cannot be disclosed."
        )


def verify_package_bytes(
    data: bytes, *, trust_policy: dict[str, Any] | None = None
) -> dict[str, Any]:
    from civictrace.infrastructure.processing_runner import package_inflate

    try:
        if trust_policy is None and os.environ.get("CIVICTRACE_EXPORT_TRUST_POLICY_FILE"):
            trust_policy = load_trust_policy(os.environ["CIVICTRACE_EXPORT_TRUST_POLICY_FILE"])
    except (ValueError, OSError):
        return verify_signed(data, trust_policy={"invalid_policy": True})
    return verify_signed(data, trust_policy=trust_policy, inflate=package_inflate)


def detect_case_redactions(session: Session, ctx: ActorContext) -> list[RedactionProposal]:
    return disclosure.detect(session, ctx)


def propose_custom_redaction(
    session: Session,
    ctx: ActorContext,
    *,
    target_type: str,
    target_id: str,
    literal: str,
    reason: str = "",
) -> RedactionProposal:
    return disclosure.propose(
        session, ctx, target_type=target_type, target_id=target_id, literal=literal, reason=reason
    )


def approve_redaction(
    session: Session, ctx: ActorContext, proposal_id: str, *, reason: str = ""
) -> RedactionProposal:
    return disclosure.approve(session, ctx, proposal_id, reason=reason)


def build_snapshot(
    session: Session, ctx: ActorContext, claim_id: str, supersedes: dict[str, Any] | None = None
) -> dict[str, Any]:
    require_scope(session, ctx, "export_request")
    public, _, _ = disclosure.transform(
        session, ctx, disclosure.raw_snapshot(session, ctx, claim_id, supersedes)
    )
    return public


def render_report_html(snapshot: dict[str, Any]) -> str:
    validate_snapshot(snapshot)
    claim = snapshot["claims"][0]
    lines = [
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
        "<title>CivicTrace evidence report</title></head><body>",
        "<h1>" + escape(claim["title"], quote=True) + "</h1>",
        "<p>Package integrity and signer trust do not establish factual truth.</p>",
    ]
    # Render every inventoried public leaf as passive text, preserving complete
    # citation IDs, narrative/reasons, arithmetic and explicit redaction markers.
    for field in disclosure.fields(snapshot):
        value = field["value"]
        text = (
            value
            if isinstance(value, str)
            else json.dumps(value, ensure_ascii=False, allow_nan=False)
        )
        lines.append(
            "<p><strong>"
            + escape(field["path"], quote=True)
            + "</strong>: "
            + escape(text, quote=True)
            + "</p>"
        )
    lines.append("</body></html>")
    return "\n".join(lines)


def _freeze(session: Session, ctx: ActorContext, claim_id: str) -> dict[str, Any]:
    current = current_version(session, ctx, claim_id)
    status = review_status(session, ctx, claim_id)
    material_digest = material_hash(session, ctx, claim_id)
    excluded = set(material(session, ctx, claim_id)["authors"]) | set(status["quorum"]["reviewers"])
    ids = []
    for record in _bound_decisions(
        session, ctx, current, material_digest, "export_approval", "export_approved"
    ):
        proof = binding(session, ctx, "decision", record.id)
        if (
            proof
            and record.snapshot_id == status["snapshot_id"]
            and record.reviewer not in excluded
        ):
            ids.append(proof.id)
    return {
        "schema": "export-review-freeze-v1",
        "claim_version_id": current.id,
        "material_digest": material_digest,
        "snapshot_id": status["snapshot_id"],
        "approval_binding_ids": sorted(ids),
    }


def _package(session: Session, ctx: ActorContext, identity: str) -> ExportPackage:
    row = (
        session.query(ExportPackage)
        .filter_by(id=identity, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if row is None:
        raise DomainError("export package not found")
    return row


def _withdrawn(session: Session, ctx: ActorContext, package_id: str) -> bool:
    return (
        session.query(DisclosureBinding)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id, target_id=package_id)
        .filter(DisclosureBinding.kind.in_(["retraction", "supersession"]))
        .first()
        is not None
    )


def _supersedes(session: Session, ctx: ActorContext, package: ExportPackage) -> dict[str, Any]:
    if not package.supersedes_package_id:
        return {}
    prior = _package(session, ctx, package.supersedes_package_id)
    if prior.claim_id != package.claim_id:
        raise ExportError("invalid_supersession", "Prior package must belong to the same claim.")
    return {"package_id": prior.id, "package_hash": prior.package_hash}


def _profile(session: Session, ctx: ActorContext, claim_id: str) -> str:
    claim = (
        session.query(Claim)
        .filter_by(id=claim_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if claim is None:
        raise ExportError("not_approved", "Current claim not found in this disclosure scope.")
    if claim.state in ("approved_for_export", "corrected"):
        return "standard"
    if claim.state in ("disputed", "unresolved") and get_policy(session, ctx).get(
        "allow_disputed_export", False
    ):
        return claim.state
    raise ExportError("not_approved", "The current claim state is not approved for disclosure.")


@_export_command("export_request")
def request_export(
    session: Session, ctx: ActorContext, claim_id: str, *, supersedes_package_id: str = ""
) -> ExportPackage:
    current_version(session, ctx, claim_id)
    problems = review_eligibility(session, ctx, claim_id, require_export_approval=True)
    if problems:
        raise ExportError(
            "not_approved", "Current evidence, control, quorum and review approval required."
        )
    row = ExportPackage(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        claim_id=claim_id,
        profile=_profile(session, ctx, claim_id),
        status="requested",
        requested_by=ctx.user_id,
        supersedes_package_id=supersedes_package_id,
    )
    session.add(row)
    session.flush()
    _supersedes(session, ctx, row)
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.request",
        "export_package",
        row.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return row


@_export_command("export_approve")
def approve_export_package(
    session: Session, ctx: ActorContext, package_id: str, *, reason: str = ""
) -> ExportPackage:
    package = _package(session, ctx, package_id)
    if _withdrawn(session, ctx, package.id):
        raise ExportError(
            "disclosure_withdrawn",
            "An immutable withdrawal prevents reusing this disclosure approval.",
        )
    if package.status != "requested" or package.approved_by or package.approval_freeze:
        raise IntegrityError("duplicate_approval", "Package already disposed or approved.", 409)
    if ctx.user_id == package.requested_by:
        raise ExportError("self_approval", "Requester cannot approve their own disclosure.")
    if not reason.strip():
        raise ExportError("invalid_approval", "Disclosure approval requires a reason.")
    if package.profile != _profile(session, ctx, package.claim_id):
        raise ExportError("not_approved", "The claim disclosure profile changed.")
    problems = review_eligibility(session, ctx, package.claim_id, require_export_approval=True)
    if problems:
        raise ExportError(
            "not_approved", "Current evidence, control, quorum and review approval required."
        )
    status = review_status(session, ctx, package.claim_id)
    if ctx.user_id in set(material(session, ctx, package.claim_id)["authors"]) | set(
        status["quorum"]["reviewers"]
    ):
        raise ExportError(
            "self_approval", "Material authors and challengers cannot approve disclosure."
        )
    raw = disclosure.raw_snapshot(
        session, ctx, package.claim_id, _supersedes(session, ctx, package)
    )
    public, protected, proof_ids = disclosure.transform(session, ctx, raw)
    _prevent_signing_secret_echo(public)
    freeze = _freeze(session, ctx, package.claim_id)
    proof = disclosure.bind(
        session,
        ctx,
        "package",
        package.id,
        {
            "schema": "secure-disclosure-freeze-v2",
            "raw": raw,
            "public": public,
            "protected": protected,
            "redaction_binding_ids": proof_ids,
            "review_freeze": freeze,
            "approved_by": ctx.user_id,
            "reason": reason.strip(),
        },
    )
    package.approved_by = ctx.user_id
    package.approval_freeze = {
        "schema": "secure-disclosure-freeze-v2",
        "record_id": proof.id,
        "content_digest": proof.content_digest,
    }
    package.updated_at = utcnow()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.approve",
        "export_package",
        package.id,
        after={"binding_id": proof.id, "reason_digest": digest(reason)},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return package


def _approved_payload(
    session: Session, ctx: ActorContext, package: ExportPackage
) -> dict[str, Any]:
    proof = disclosure.binding(session, ctx, "package", package.id)
    expected = {
        "schema": "secure-disclosure-freeze-v2",
        "record_id": proof.id if proof else "",
        "content_digest": proof.content_digest if proof else "",
    }
    if (
        proof is None
        or package.approval_freeze != expected
        or proof.content_digest != digest(proof.payload)
    ):
        raise ExportError(
            "legacy_or_unbound_disclosure",
            "A current immutable v2 disclosure approval is required.",
        )
    payload = dict(proof.payload)
    if proof.created_by != package.approved_by or payload.get("approved_by") != package.approved_by:
        raise ExportError("stale_disclosure", "Disclosure approver binding changed.")
    return payload


def _readiness(session: Session, ctx: ActorContext, package: ExportPackage) -> list[str]:
    require_scope(session, ctx)
    disclosure.require_schema(session)
    if _withdrawn(session, ctx, package.id):
        return ["disclosure_withdrawn"]
    try:
        if package.profile != _profile(session, ctx, package.claim_id):
            return ["claim_state_not_exportable"]
    except ExportError:
        return ["claim_state_not_exportable"]
    problems = review_eligibility(session, ctx, package.claim_id, require_export_approval=True)
    if problems:
        return ["current_review_stale"]
    if not package.approved_by or not eligible_reviewer(
        session, ctx, package.approved_by, "export_approve"
    ):
        return ["disclosure_approver_ineligible"]
    excluded = (
        set(material(session, ctx, package.claim_id)["authors"])
        | set(review_status(session, ctx, package.claim_id)["quorum"]["reviewers"])
        | {package.requested_by}
    )
    if package.approved_by in excluded:
        return ["disclosure_independence_failed"]
    try:
        payload = _approved_payload(session, ctx, package)
        if payload["review_freeze"] != _freeze(session, ctx, package.claim_id):
            return ["current_review_stale"]
        raw = disclosure.raw_snapshot(
            session, ctx, package.claim_id, _supersedes(session, ctx, package)
        )
        if raw != payload["raw"]:
            return ["disclosure_content_changed"]
        public, protected, proof_ids = disclosure.transform(session, ctx, raw)
        if (
            public != payload["public"]
            or protected != payload["protected"]
            or proof_ids != payload["redaction_binding_ids"]
        ):
            return ["stale_redaction"]
    except (IntegrityError, ExportError, ValueError) as exc:
        return [getattr(exc, "code", "disclosure_contract_invalid")]
    return []


def disclosure_state(session: Session, ctx: ActorContext, package: ExportPackage) -> dict[str, Any]:
    try:
        disclosure.require_schema(session)
        problems = _readiness(session, ctx, package)
    except (IntegrityError, ExportError):
        problems = ["disclosure_schema_required"]
    return {
        "disclosure_current": not problems,
        "disclosure_problems": problems,
        "disclosure_blocked": bool(problems),
        "current_review_stale": "current_review_stale" in problems,
    }


def _fail(
    session: Session, ctx: ActorContext, package: ExportPackage, code: str, detail: str = ""
) -> ExportPackage:
    package.status, package.error_code, package.updated_at = "failed", code, utcnow()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.failed",
        "export_package",
        package.id,
        after={"code": code},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return package


@_export_command("export_request")
def build_export(
    session: Session, ctx: ActorContext, package_id: str, store: ObjectStore | None = None
) -> ExportPackage:
    package = _package(session, ctx, package_id)
    if package.status != "requested" or not package.approved_by:
        raise ExportError("not_approved", "Package needs disclosure approval first.")
    problems = _readiness(session, ctx, package)
    if problems:
        return _fail(session, ctx, package, "readiness_blocked")
    payload = _approved_payload(session, ctx, package)
    public = cast(dict[str, Any], payload["public"])
    try:
        private, key = _signing_key(session, ctx)
        _prevent_signing_secret_echo(public)
        html_report = render_report_html(public)
        pdf, renderer = render_report_pdf(html_report, public["claims"][0]["title"])
        # Signing material is a non-disclosable secret, not a public redaction
        # decision. Keep these extra scan needles in process memory only.
        protected = [
            *cast(list[str], payload["protected"]),
            private.hex(),
            base64.b64encode(private).decode("ascii"),
        ]
        disclosure.final_scan(public, html_report, pdf, protected)
        assembled = assemble_signed(
            public,
            html=html_report.encode(),
            pdf=pdf,
            pdf_renderer=renderer,
            private_key=private,
            signer_id="workspace:" + ctx.workspace_id,
            key_id=key.key_id,
        )
        disclosure.scan_envelope(
            protected,
            [
                canonical_bytes(assembled.manifest),
                canonical_bytes(assembled.signature),
                canonical_bytes(SCHEMA_DOCUMENT),
                " ".join(assembled.manifest["authentication"]).encode(),
                " ".join(item["path"] for item in assembled.manifest["files"]).encode(),
            ],
        )
        verification = verify_package_bytes(assembled.data)
        expected_files = {
            "snapshot.json": hashlib.sha256(canonical_bytes(public)).hexdigest(),
            "report.html": hashlib.sha256(html_report.encode()).hexdigest(),
            "report.pdf": hashlib.sha256(pdf).hexdigest(),
            "schemas/disclosure-v2.json": hashlib.sha256(
                canonical_bytes(SCHEMA_DOCUMENT)
            ).hexdigest(),
        }
        if not verification["ok"] or any(
            expected_files.get(entry["path"]) != entry["sha256"]
            for entry in assembled.manifest["files"]
        ):
            return _fail(session, ctx, package, "verifier_failed")
    except (ExportError, IntegrityError, ReportRenderError, ValueError) as exc:
        return _fail(session, ctx, package, getattr(exc, "code", "disclosure_contract_invalid"))
    store = store or default_store()
    object_key = f"exports/v2/{package.id}.zip"
    try:
        if not store.put_if_absent(object_key, assembled.data):
            raise ValueError("immutable destination exists")
    except Exception:
        return _fail(session, ctx, package, "store_failure")
    package.status, package.object_key = "ready", object_key
    package.snapshot_digest, package.manifest_digest = (
        assembled.snapshot_digest,
        assembled.manifest_digest,
    )
    package.package_hash, package.signature = (
        hashlib.sha256(assembled.data).hexdigest(),
        assembled.signature,
    )
    package.expires_at, package.updated_at = utcnow() + timedelta(minutes=15), utcnow()
    if package.supersedes_package_id:
        prior = _package(session, ctx, package.supersedes_package_id)
        if not _withdrawn(session, ctx, prior.id):
            disclosure.bind(
                session,
                ctx,
                "supersession",
                prior.id,
                {
                    "schema": "disclosure-disposition-v1",
                    "action": "superseded",
                    "package_hash": prior.package_hash,
                    "replacement_package_id": package.id,
                    "replacement_package_hash": package.package_hash,
                    "replacement_approval": package.approval_freeze,
                },
            )
            prior.status = "superseded"
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.build",
        "export_package",
        package.id,
        after={"package_hash": package.package_hash, "schema": "civictrace-evidence-package-v2"},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return package


@_export_command("export_download")
def download_export(
    session: Session, ctx: ActorContext, package_id: str, store: ObjectStore | None = None
) -> bytes:
    package = _package(session, ctx, package_id)
    if package.status != "ready":
        raise DomainError("export package not found")
    if _readiness(session, ctx, package):
        raise ExportError(
            "stale_disclosure", "Current disclosure or independent review is no longer applicable."
        )
    expires = package.expires_at
    if expires and (expires if expires.tzinfo else expires.replace(tzinfo=UTC)) < datetime.now(UTC):
        raise ExportError("expired", "Download authorization expired.")
    signer = package.signature.get("signer", {}) if isinstance(package.signature, dict) else {}
    if (
        not isinstance(signer, dict)
        or session.query(ExportKey)
        .filter_by(
            workspace_id=ctx.workspace_id, public_key_hex=signer.get("public_key_hex"), active=False
        )
        .first()
        is not None
        or not session.query(ExportKey)
        .filter_by(
            workspace_id=ctx.workspace_id,
            key_id=signer.get("key_id"),
            public_key_hex=signer.get("public_key_hex"),
            active=True,
        )
        .first()
    ):
        raise ExportError(
            "signing_key_revoked", "The local disclosure signing key is no longer active."
        )
    try:
        content = (store or default_store()).get(package.object_key)
    except Exception:
        raise ExportError("store_failure", "Approved package bytes are unavailable.") from None
    if (
        not isinstance(content, bytes)
        or hashlib.sha256(content).hexdigest() != package.package_hash
        or not verify_package_bytes(content)["ok"]
    ):
        raise ExportError(
            "package_integrity_failed", "Stored package integrity verification failed."
        )
    # The signed inventory authenticates bytes, but a different legitimately
    # signed package is not this immutable disclosure approval. Never trust only
    # the mutable storage key/digests/status when releasing approved content.
    payload = _approved_payload(session, ctx, package)
    expected_snapshot = hashlib.sha256(canonical_bytes(payload["public"])).hexdigest()
    # The defensive verifier above has already bounded and validated this ZIP.
    from civictrace.domain.package_integrity import _read_contents

    # Builder emits ZIP_STORED; bounded six-entry framing needs no archive decoder.
    envelope = _read_contents(content)
    manifest = parse_json(envelope["manifest.json"], canonical=True, floats=False)
    signature = parse_json(envelope["signature.json"], canonical=True, floats=False)
    if (
        manifest["snapshot_digest"] != expected_snapshot
        or package.snapshot_digest != expected_snapshot
        or manifest["signer"]["signer_id"] != "workspace:" + ctx.workspace_id
        or signature != package.signature
        or hashlib.sha256(canonical_bytes(manifest)).hexdigest() != package.manifest_digest
    ):
        raise ExportError(
            "package_integrity_failed",
            "Stored package does not match its immutable disclosure approval.",
        )
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.download",
        "export_package",
        package.id,
        case_id=ctx.case_id,
    )
    command_commit(session)
    return content


@_export_command("export_approve")
def retract_export(
    session: Session, ctx: ActorContext, package_id: str, *, reason: str = ""
) -> ExportPackage:
    package = _package(session, ctx, package_id)
    if _withdrawn(session, ctx, package.id):
        raise ExportError(
            "disclosure_withdrawn", "Disclosure is already withdrawn by an immutable disposition."
        )
    if package.status != "ready" or not reason.strip():
        raise ExportError(
            "invalid_retraction", "A ready package and retraction reason are required."
        )
    package.status, package.updated_at = "retracted", utcnow()
    disclosure.bind(
        session,
        ctx,
        "retraction",
        package.id,
        {
            "schema": "disclosure-disposition-v1",
            "action": "retracted",
            "package_hash": package.package_hash,
            "reason": reason.strip(),
        },
    )
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "export.retract",
        "export_package",
        package.id,
        after={"reason_digest": digest(reason)},
        case_id=ctx.case_id,
    )
    command_commit(session)
    return package


__all__ = ["ExportError", "EXPORT_STATES"]
