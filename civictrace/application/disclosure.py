"""Scoped, whole-field disclosure policy and immutable internal approvals (ADR 024)."""

from __future__ import annotations

import base64
import binascii
import html
import json
import re
import unicodedata
from copy import deepcopy
from typing import Any
from urllib.parse import unquote

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext
from civictrace.application.cases import _audit
from civictrace.application.integrity import (
    eligible_reviewer,
    facts,
    guarded,
    invalidate_case,
    require_scope,
    target,
)
from civictrace.application.transactions import command_commit
from civictrace.domain import new_id
from civictrace.domain.export_pkg import detect_redactions
from civictrace.domain.identity import utcnow
from civictrace.domain.integrity import IntegrityError, digest
from civictrace.domain.package_contract import (
    DISCLOSURE_POLICY,
    INVENTORY_VERSION,
    canonical_bytes,
    validate_snapshot,
)
from civictrace.infrastructure.models_claims import Claim
from civictrace.infrastructure.models_disclosure import DISCLOSURE_TABLES, DisclosureBinding
from civictrace.infrastructure.models_export import RedactionProposal
from civictrace.infrastructure.models_processing import CorrectionAnnotation

PLACEHOLDER = "[REDACTED]"
NARRATIVE = re.compile(
    r"^/(?:case/(?:title|purpose|access_basis)|"
    r"corpus_manifest/\d+/(?:access_basis|original_filename|publisher_uri)|"
    r"claims/\d+/(?:title|wording|requirements/\d+/(?:rationale|search_scope)|"
    r"alternatives/\d+/(?:text|category)|reviews/\d+/reasons|disputes/\d+/statement|"
    r"computations/\d+/(?:warnings|assumptions)/\d+)|targets/[^/]+/text|"
    r"corrections/\d+/reason|retractions/\d+/(?:reason|authority))$"
)


def require_schema(session: Session) -> None:
    if not DISCLOSURE_TABLES.issubset(inspect(session.connection()).get_table_names()):
        raise IntegrityError(
            "disclosure_schema_required",
            "Secure disclosure schema required; source browsing remains available.",
            503,
        )


def normalize(value: str, *, fold: bool = True) -> str:
    if len(value) > 524_288:
        raise IntegrityError("disclosure_text_limit", "Disclosure text exceeds the policy bound.")
    text = value
    escapes = {
        '"': '"',
        "\\": "\\",
        "/": "/",
        "b": "\b",
        "f": "\f",
        "n": "\n",
        "r": "\r",
        "t": "\t",
    }

    def json_escape(match: re.Match[str]) -> str:
        return chr(int(match[1], 16)) if match[1] is not None else escapes[match[2]]

    for _ in range(8):
        decoded = re.sub(r'\\(?:u([0-9a-fA-F]{4})|(["\\/bfnrt]))', json_escape, text)
        decoded = html.unescape(unquote(decoded))
        decoded = unicodedata.normalize("NFKC", decoded)
        decoded = "".join(c for c in decoded if unicodedata.category(c) != "Cf")
        if decoded == text:
            return decoded.casefold() if fold else decoded
        text = decoded
    raise IntegrityError(
        "unsupported_text_encoding", "Disclosure text has excessive nested encoding."
    )


def _base64_texts(value: str) -> list[str]:
    """One bounded textual base64 layer; never interpret decoded binary as a document."""
    texts = []
    for token in re.findall(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{12,}={0,2}(?![A-Za-z0-9+/])", value):
        if len(token) > 131_072:
            raise IntegrityError("disclosure_text_limit", "Encoded text exceeds the policy bound.")
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf8")
        except (ValueError, UnicodeError, binascii.Error):
            continue
        texts.append(normalize(decoded))
    return texts


def contains(value: str, protected: str) -> bool:
    needle = normalize(protected)
    text = normalize(value)
    if not "".join(needle.split()):
        raise IntegrityError("invalid_redaction", "A nonempty protected value is required.")
    if needle in text or "".join(needle.split()) in "".join(text.split()):
        return True
    for decoded in _base64_texts(normalize(value, fold=False)):
        if needle in decoded or "".join(needle.split()) in "".join(decoded.split()):
            return True
    return False


def sensitive_values(value: str, pattern: str | None = None) -> list[str]:
    text = normalize(value)
    values = []
    for representation in [text, *_base64_texts(normalize(value, fold=False))]:
        for finding in detect_redactions(representation):
            if pattern is None or finding["pattern"] == pattern:
                start, end = finding["span"]
                candidate = representation[start:end]
                # One decimal point in a bare numeric amount is financial data,
                # not a formatted phone. Explicit protected literals still win.
                if finding["pattern"] == "phone" and re.fullmatch(
                    r"[+-]?\d+\.\d+", candidate.strip()
                ):
                    continue
                values.append(candidate)
    return sorted(set(values))


def raw_snapshot(
    session: Session, ctx: ActorContext, claim_id: str, supersedes: dict[str, Any] | None = None
) -> dict[str, Any]:
    from civictrace.application.disclosure_snapshot import raw_snapshot as project

    return project(session, ctx, claim_id, supersedes)


def fields(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    claim = snapshot["claims"][0]
    version = next(v["id"] for v in claim["versions"] if v["version_no"] == claim["version_no"])
    result: list[dict[str, Any]] = []

    def walk(value: Any, path: str, stable_path: str) -> None:
        if len(result) >= 16_384:
            raise IntegrityError(
                "disclosure_inventory_limit", "Disclosure inventory exceeds the policy bound."
            )
        if isinstance(value, dict):
            for key in sorted(value):
                segment = key.replace("~", "~0").replace("/", "~1")
                walk(value[key], path + "/" + segment, stable_path + "/" + segment)
        elif isinstance(value, list):
            for index, item in enumerate(value):
                identity: Any = index
                if isinstance(item, dict):
                    identity = next(
                        (
                            item[key]
                            for key in ("id", "source_id", "claim_id", "version_id", "key")
                            if key in item
                        ),
                        index,
                    )
                    if "prior_version_id" in item and "new_version_id" in item:
                        identity = item["prior_version_id"] + ":" + item["new_version_id"]
                walk(item, f"{path}/{index}", f"{stable_path}/@{identity}")
        else:
            identity = f"f:{claim['claim_id']}:{digest(stable_path)}"
            result.append(
                {
                    "field_id": identity,
                    "path": path,
                    "stable_path": stable_path,
                    "value": value,
                    "redactable": isinstance(value, str) and bool(NARRATIVE.fullmatch(path)),
                    "content_digest": digest(
                        {"field_id": identity, "version": version, "value": value}
                    ),
                }
            )

    walk(snapshot, "", "")
    return result


def inventory(session: Session, ctx: ActorContext, claim_id: str) -> dict[str, Any]:
    require_scope(session, ctx)
    require_schema(session)
    raw = raw_snapshot(session, ctx, claim_id)
    return {
        "schema": INVENTORY_VERSION,
        "policy": DISCLOSURE_POLICY,
        "fields": fields(raw),
        "excluded": raw["disclosure"]["excluded"],
    }


def _anchor(session: Session, ctx: ActorContext, kind: str, identity: str) -> dict[str, Any]:
    if kind in ("field", "inventory_field"):
        match = re.fullmatch(r"f:([A-Za-z0-9_.-]{1,64}):([a-f0-9]{64})", identity)
        if not match:
            raise IntegrityError("invalid_redaction_target", "Select an exact inventory field.")
        raw = raw_snapshot(session, ctx, match[1])
        found = next((field for field in fields(raw) if field["field_id"] == identity), None)
        if found is None or not found["redactable"]:
            raise IntegrityError(
                "nonredactable_field",
                "Operational or unavailable fields cannot be safely transformed.",
            )
        anchor = {
            "target_type": kind,
            "target_id": identity,
            "value": found["value"],
            "content_digest": found["content_digest"],
            "path": found["stable_path"],
        }
        if found["path"].startswith("/targets/"):
            handle = found["path"].split("/")[2]
            cited = raw["targets"][handle]
            resolved = target(
                session, ctx, cited["source_version_id"], cited["target_type"], cited["target_id"]
            )
            if not resolved["processable"]:
                raise IntegrityError(
                    "stale_redaction_target", "Current complete target processing is required."
                )
            anchor["provenance_digest"] = resolved["digest"]
        return anchor
    if kind not in ("region", "table_cell"):
        raise IntegrityError(
            "unsupported_redaction_target",
            "Binary/image redaction is unsupported; originals and images are excluded.",
        )
    from civictrace.infrastructure.models_processing import Region, TableCell

    model: Any = Region if kind == "region" else TableCell
    row = (
        session.query(model)
        .filter_by(id=identity, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if row is None:
        raise IntegrityError("invalid_redaction_target", "Redaction target is outside this case.")
    resolved = target(session, ctx, row.source_version_id, kind, identity)
    if not resolved["processable"]:
        raise IntegrityError(
            "stale_redaction_target", "Current complete target processing is required."
        )
    value = resolved["original_value"]
    if kind == "region":
        correction = (
            session.query(CorrectionAnnotation)
            .filter_by(
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id,
                region_id=identity,
                status="accepted",
            )
            .order_by(CorrectionAnnotation.updated_at.desc(), CorrectionAnnotation.id.desc())
            .first()
        )
        if correction:
            value = correction.proposed_text
    return {
        "target_type": kind,
        "target_id": identity,
        "value": value,
        "source_version_id": row.source_version_id,
        "processing_run_id": resolved["processing_run_id"],
        "content_digest": digest({"target": resolved["digest"], "effective_value": value}),
    }


def binding(
    session: Session, ctx: ActorContext, kind: str, target_id: str
) -> DisclosureBinding | None:
    require_schema(session)
    return (
        session.query(DisclosureBinding)
        .filter_by(
            workspace_id=ctx.workspace_id, case_id=ctx.case_id, kind=kind, target_id=target_id
        )
        .one_or_none()
    )


def bind(
    session: Session, ctx: ActorContext, kind: str, target_id: str, payload: dict[str, Any]
) -> DisclosureBinding:
    require_schema(session)
    row = DisclosureBinding(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        kind=kind,
        target_id=target_id,
        payload=json.loads(canonical_bytes(payload)),
        content_digest=digest(payload),
        created_by=ctx.user_id,
    )
    session.add(row)
    session.flush()
    return row


def _decision_values(row: RedactionProposal, anchor: dict[str, Any]) -> list[str]:
    if row.pattern == "custom":
        if not row.literal or len(row.literal) > 512 or not contains(anchor["value"], row.literal):
            raise IntegrityError(
                "redaction_content_mismatch",
                "The protected value is not present on this exact target.",
            )
        return [normalize(row.literal)]
    values = sensitive_values(anchor["value"], row.pattern)
    if not values:
        raise IntegrityError(
            "redaction_content_mismatch",
            "The proposed pattern is not present on this exact target.",
        )
    return values


@guarded("source_write", schema=True)
def propose(
    session: Session,
    ctx: ActorContext,
    *,
    target_type: str,
    target_id: str,
    literal: str,
    reason: str = "",
) -> RedactionProposal:
    require_schema(session)
    if not reason.strip():
        raise IntegrityError(
            "redaction_reason_required", "A redaction proposal reason is required."
        )
    anchor = _anchor(session, ctx, target_type, target_id)
    row = RedactionProposal(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        target_type=target_type,
        target_id=target_id,
        pattern="custom",
        literal=literal,
        proposed_by=ctx.user_id,
        status="proposed",
    )
    _decision_values(row, anchor)
    session.add(row)
    session.flush()
    invalidate_case(session, ctx, "redaction proposed")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "redaction.propose",
        "redaction_proposal",
        row.id,
        reason="Protected value proposed for irreversible disclosure transformation",
        case_id=ctx.case_id,
        after={"target_type": target_type, "target_id": target_id, "reason_digest": digest(reason)},
    )
    command_commit(session)
    return row


@guarded("source_write", schema=True)
def detect(session: Session, ctx: ActorContext) -> list[RedactionProposal]:
    require_schema(session)
    claims = (
        session.query(Claim)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .order_by(Claim.id)
        .limit(129)
        .all()
    )
    if len(claims) > 128:
        raise IntegrityError("disclosure_inventory_limit", "Select a bounded disclosure corpus.")
    created = []
    for claim in claims:
        for field in fields(raw_snapshot(session, ctx, claim.id)):
            if not field["redactable"]:
                continue
            value = field["value"]
            for pattern in (name for name in ("email", "phone") if sensitive_values(value, name)):
                old = (
                    session.query(RedactionProposal)
                    .filter_by(
                        workspace_id=ctx.workspace_id,
                        case_id=ctx.case_id,
                        target_type="field",
                        target_id=field["field_id"],
                        pattern=pattern,
                    )
                    .first()
                )
                if old is None:
                    row = RedactionProposal(
                        id=new_id(),
                        workspace_id=ctx.workspace_id,
                        case_id=ctx.case_id or "",
                        target_type="field",
                        target_id=field["field_id"],
                        pattern=pattern,
                        proposed_by=ctx.user_id,
                        status="proposed",
                    )
                    session.add(row)
                    created.append(row)
    if created:
        session.flush()
        invalidate_case(session, ctx, "redaction findings proposed")
        _audit(
            session,
            ctx.workspace_id,
            ctx.user_id,
            "redaction.detect",
            "case",
            ctx.case_id or "",
            after={"findings": len(created)},
            case_id=ctx.case_id,
        )
    command_commit(session)
    return created


@guarded("redact_approve", schema=True)
def approve(
    session: Session, ctx: ActorContext, proposal_id: str, *, reason: str
) -> RedactionProposal:
    require_schema(session)
    if not reason.strip():
        raise IntegrityError(
            "redaction_reason_required", "An irreversible redaction approval reason is required."
        )
    row = (
        session.query(RedactionProposal)
        .filter_by(id=proposal_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if row is None:
        raise IntegrityError("not_found", "Redaction proposal not found.", 404)
    if row.status != "proposed":
        raise IntegrityError(
            "state_conflict", "Redaction already disposed; propose a new decision.", 409
        )
    anchor = _anchor(session, ctx, row.target_type, row.target_id)
    protected = _decision_values(row, anchor)
    row.status, row.approved_by, row.updated_at = "approved", ctx.user_id, utcnow()
    session.flush()
    bind(
        session,
        ctx,
        "redaction",
        row.id,
        {
            "proposal": facts(row),
            "anchor": anchor,
            "protected": protected,
            "reason": reason.strip(),
        },
    )
    invalidate_case(session, ctx, "redaction approved")
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "redaction.approve",
        "redaction_proposal",
        row.id,
        reason="Approved irreversible whole-field disclosure transformation",
        case_id=ctx.case_id,
        after={
            "reason_digest": digest(reason),
            "target_type": row.target_type,
            "target_id": row.target_id,
        },
    )
    command_commit(session)
    return row


def redaction_proof(
    session: Session, ctx: ActorContext, row: RedactionProposal
) -> DisclosureBinding:
    proof = binding(session, ctx, "redaction", row.id)
    if proof is None or proof.content_digest != digest(proof.payload):
        raise IntegrityError("redaction_unbound", "Redaction lacks an immutable disclosure proof.")
    if proof.created_by != row.approved_by or not eligible_reviewer(
        session, ctx, row.approved_by, "redact_approve"
    ):
        raise IntegrityError(
            "redaction_reviewer_ineligible", "Redaction approver is no longer eligible."
        )
    payload = proof.payload
    # UTC normalization is stable across legacy SQLite naive/aware reads.
    if payload.get("proposal") != facts(row) or payload.get("anchor") != _anchor(
        session, ctx, row.target_type, row.target_id
    ):
        raise IntegrityError(
            "stale_redaction", "Redaction target, content or decision changed.", 409
        )
    return proof


def redaction_status(session: Session, ctx: ActorContext, row: RedactionProposal) -> dict[str, Any]:
    if row.status != "approved":
        return {"current": False, "unmet_reason": "pending_redaction"}
    try:
        redaction_proof(session, ctx, row)
    except IntegrityError as exc:
        return {"current": False, "unmet_reason": exc.code}
    return {"current": True}


def transform(
    session: Session, ctx: ActorContext, raw: dict[str, Any]
) -> tuple[dict[str, Any], list[str], list[str]]:
    require_schema(session)
    protected: list[str] = []
    proof_ids = []
    ledger = []
    rows = (
        session.query(RedactionProposal)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .order_by(RedactionProposal.id)
        .all()
    )
    for row in rows:
        if row.status != "approved":
            raise IntegrityError(
                "pending_redaction", "Unresolved case redaction decisions block disclosure."
            )
        proof = redaction_proof(session, ctx, row)
        values = proof.payload.get("protected")
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(v, str) or not v for v in values)
        ):
            raise IntegrityError("redaction_unbound", "Invalid protected-value policy.")
        protected.extend(str(v) for v in values)
        proof_ids.append(proof.id)
        ledger.append(
            {
                "target_type": row.target_type,
                "target_id": row.target_id,
                "pattern": row.pattern,
                "approved_by": row.approved_by,
            }
        )
    public = deepcopy(raw)
    redacted = 0

    def walk(value: Any, path: str = "") -> Any:
        nonlocal redacted
        if isinstance(value, dict):
            for key in value:
                generated_target = path == "/targets" and re.fullmatch(
                    r"(?:region|table_cell|image_region):[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}",
                    key,
                )
                if not generated_target and sensitive_values(key):
                    raise IntegrityError(
                        "protected_operational_field",
                        "Sensitive operational field names cannot be safely disclosed.",
                    )
                if any(contains(key, needle) for needle in protected):
                    raise IntegrityError(
                        "protected_operational_field",
                        "Protected information occurs in an operational field name.",
                    )
            return {
                key: walk(item, path + "/" + key.replace("~", "~0").replace("/", "~1"))
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [walk(item, f"{path}/{index}") for index, item in enumerate(value)]
        if isinstance(value, str):
            narrative = bool(NARRATIVE.fullmatch(path))
            # Generated UUIDs/hashes/timestamps can contain phone-shaped runs;
            # user-controlled operational vocabulary must not get that exemption.
            identity_field = bool(
                re.search(
                    r"/(?:id|claim_id|source_id|version_id|source_version_id|target_id|reviewer|approved_by|verification_id|correction_annotation_id|processing_run_id|control_decision_id|selected|prior_version_id|new_version_id|review_snapshot_id|package_id)$",
                    path,
                )
            ) and not any(part in ("params", "outputs", "tolerance") for part in path.split("/"))
            generated = identity_field and bool(
                re.fullmatch(
                    r"(?:[A-Za-z_]+:)?[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}(?::[a-f0-9]{64})?"
                    r"|[a-f0-9]{64}|\d{4}-\d{2}-\d{2}(?:T[\d:.]+(?:Z|[+-]\d{2}:\d{2})?)?",
                    value,
                )
            )
            if not narrative and (
                sensitive_values(value, "email")
                or (not generated and sensitive_values(value, "phone"))
            ):
                raise IntegrityError(
                    "protected_operational_field",
                    "Sensitive operational content cannot be safely disclosed.",
                )
            if narrative and any(
                not any(contains(found, needle) for needle in protected)
                for found in sensitive_values(value)
            ):
                raise IntegrityError(
                    "unreviewed_sensitive_content",
                    "Sensitive disclosed content requires an approved exact-target redaction.",
                )
            if any(contains(value, needle) for needle in protected):
                if not narrative:
                    raise IntegrityError(
                        "protected_operational_field",
                        "Protected information occurs in an identity, hash, rule or computation; "
                        "disclosure is blocked.",
                    )
                redacted += 1
                return PLACEHOLDER
        return value

    public = walk(public)
    public["redactions"] = ledger
    public["disclosure"]["redacted_fields"] = redacted
    try:
        validate_snapshot(public)
    except ValueError:
        raise IntegrityError(
            "disclosure_contract_invalid", "Content is outside the explicit v2 disclosure contract."
        ) from None
    return public, sorted(set(protected)), sorted(proof_ids)


def final_scan(
    public: dict[str, Any],
    html_report: str,
    pdf: bytes,
    protected: list[str],
    other: list[bytes] | None = None,
) -> dict[str, Any]:
    from civictrace.infrastructure.report_renderer import (
        expected_report_text,
        html_text,
        inspect_report_pdf,
    )

    inspection = inspect_report_pdf(pdf)
    texts = [
        canonical_bytes(public).decode(),
        html_report,
        html_text(html_report),
        inspection["text"],
        json.dumps(inspection["metadata"], sort_keys=True),
        pdf.decode("latin1"),
    ]
    texts.extend(content.decode("utf8") for content in (other or []))
    if any(contains(text, needle) for text in texts for needle in protected):
        raise IntegrityError(
            "redaction_final_scan_failed",
            "Protected content remains in a final disclosed representation.",
        )
    if inspection["text"] != expected_report_text(html_report):
        raise IntegrityError(
            "report_projection_mismatch",
            "The complete PDF text does not match the approved report.",
        )
    return {
        "policy": DISCLOSURE_POLICY,
        "representations": ["snapshot", "html", "pdf-text", "pdf-metadata", "envelope"],
        "pdf_pages": inspection["pages"],
        "protected_values": len(protected),
        "passed": True,
    }


def scan_envelope(protected: list[str], contents: list[bytes]) -> None:
    """Scan envelope/schema/names, binding the already inspected immutable PDF.

    The builder verifies signed hashes against the exact scanned PDF, HTML and
    snapshot bytes, avoiding a second native parse of identical bytes.
    """
    if any(
        contains(content.decode("utf8"), needle) for content in contents for needle in protected
    ):
        raise IntegrityError(
            "redaction_final_scan_failed",
            "Protected content remains in a final package representation.",
        )
