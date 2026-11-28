"""ADR 024 disclosure boundary, exercised with real P1 reviews and signing.

Only temporary object storage and conftest's disposable SQLite database are used.
Direct ORM writes below seed author content *before* review, or deliberately
attack mutable legacy rows *after* approval. They never manufacture approval,
change quorum policy, or modify immutable disclosure/integrity sidecars.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from apps.api import routers_export
from apps.api.deps import get_session
from apps.api.main import app
from civictrace.application import disclosure, export
from civictrace.application.authz import ActorContext
from civictrace.application.cases import _audit
from civictrace.domain import new_id
from civictrace.domain.integrity import IntegrityError
from civictrace.domain.package_contract import PACKAGE_FILES, canonical_bytes
from civictrace.domain.package_integrity import MAX_PACKAGE_BYTES, assemble_package
from civictrace.infrastructure.models_claims import Claim, ClaimVersion
from civictrace.infrastructure.models_corpus import OriginalArtifact, Source, SourceVersion
from civictrace.infrastructure.models_disclosure import DisclosureBinding
from civictrace.infrastructure.models_export import ExportKey, ExportPackage, RedactionProposal
from civictrace.infrastructure.models_identity import (
    AuditEvent,
    Base,
    Case,
    CaseMembership,
    OutboxEvent,
    User,
)
from civictrace.infrastructure.models_processing import DerivedRepresentation, Region
from civictrace.infrastructure.models_review import ReviewDecision
from civictrace.infrastructure.report_renderer import inspect_report_pdf, render_report_pdf
from civictrace.infrastructure.storage import default_store
from tests.conftest import TestingSession, headers_for
from tests.test_phase11_export import (
    CONTACT_PDF,
    A,
    B,
    C,
    _approved,
    _bootstrap,
    _build,
    _configure_signing_key,
    _download,
    _renew_review,
    _request_approve,
    _trust_policy,
    _upload,
    _users,
)

EMAIL = "disclosure.contact@example.test"
CUSTOM = "HarborCobaltSeal"
ASSERTION_ONLY = "ASSERTION_PRIVATE_SENTINEL"
AUDIT_ONLY = "AUDIT_PRIVATE_SENTINEL"
ENGINE_ONLY = "ENGINE_PRIVATE_SENTINEL"
ATTACHMENT_ONLY = "ATTACHMENT_PRIVATE_SENTINEL"
PRIVATE_REASON = "INTERNAL_REDACTION_RATIONALE"
NARRATIVE_PREFIX = "Private narrative prefix: "


@pytest.fixture(autouse=True)
def signing_key(monkeypatch: pytest.MonkeyPatch, store_dir: Path) -> Ed25519PrivateKey:
    # test_phase11_export's autouse fixture does NOT cover this module.
    private = _configure_signing_key(monkeypatch)
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    assert store_dir != Path("var/store")
    return private


@dataclass
class World:
    client: TestClient
    ws: str
    case: str
    claim: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def scope(self) -> str:
        return f"workspace_id={self.ws}&case_id={self.case}"


def _world(
    client: TestClient,
    hook: Callable[[World, str], None] | None = None,
    *,
    workspace: str | None = None,
) -> World:
    if workspace is None:
        ws, case = _bootstrap(client, A, "secure-disclosure-integration")
    else:
        ws = workspace
        response = client.post(
            f"/api/v1/workspaces/{ws}/cases",
            json={"title": "sibling snapshot", "access_basis": "public records"},
            headers=A,
        )
        assert response.status_code == 201, response.text
        case = response.json()["id"]
    world = World(client, ws, case)
    _users(client, ws, case)

    def before_review(claim_id: str) -> None:
        world.claim = claim_id
        if hook is not None:
            hook(world, claim_id)

    world.evidence = _approved(client, ws, case, before_review=before_review)
    _assert_current_review(world)
    return world


def _assert_current_review(world: World) -> dict[str, Any]:
    response = world.client.get(
        f"/api/v1/claims/{world.claim}/readiness/full?{world.scope}", headers=A
    )
    assert response.status_code == 200, response.text
    status = response.json()
    assert status["ready"] is True, status
    assert status["unmet_gates"] == []
    assert status["snapshot_id"] and status["material_digest"]
    assert status["quorum"]["required"] >= 1
    assert status["quorum"]["eligible"] >= status["quorum"]["required"]
    with TestingSession() as db:
        bob = db.query(User).filter_by(subject="bob-p11").one()
        alice = db.query(User).filter_by(subject="alice-p11").one()
        assert bob.id in status["quorum"]["reviewers"]
        assert alice.id not in status["quorum"]["reviewers"]
    return cast(dict[str, Any], status)


def _inventory(world: World) -> list[dict[str, Any]]:
    response = world.client.get(
        f"/api/v1/claims/{world.claim}/disclosure-inventory?{world.scope}", headers=A
    )
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json()["fields"])


def _propose(world: World, target_type: str, target_id: str, literal: str) -> str:
    response = world.client.post(
        f"/api/v1/cases/{world.case}/redactions/custom?workspace_id={world.ws}",
        json={
            "target_type": target_type,
            "target_id": target_id,
            "literal": literal,
            "reason": f"{PRIVATE_REASON}: protect {literal}",
        },
        headers=A,
    )
    assert response.status_code == 201, response.text
    return cast(str, response.json()["id"])


def _approve_redaction(world: World, proposal: str) -> None:
    response = world.client.post(
        f"/api/v1/redactions/{proposal}/approve?{world.scope}",
        json={"reason": f"{PRIVATE_REASON}: whole-field removal of {EMAIL} / {CUSTOM}"},
        headers=C,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"


def _renew(world: World) -> None:
    _renew_review(world.client, world.ws, world.case, world.claim)
    _assert_current_review(world)


def _request(world: World) -> str:
    response = world.client.post(
        f"/api/v1/claims/{world.claim}/exports/request?{world.scope}", json={}, headers=A
    )
    assert response.status_code == 201, response.text
    return cast(str, response.json()["id"])


def _approval(world: World, package: str) -> Any:
    return world.client.post(
        f"/api/v1/exports/{package}/approve?{world.scope}",
        json={"reason": "Reviewed the exact disclosure inventory and current human review"},
        headers=C,
    )


def _approved_package(world: World) -> str:
    return _request_approve(world.client, world.ws, world.case, A, C, world.claim)


def _members(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert len(archive.namelist()) == len(PACKAGE_FILES)
        assert set(archive.namelist()) == set(PACKAGE_FILES)
        return {name: archive.read(name) for name in archive.namelist()}


def _pointer(value: Any, path: str) -> Any:
    for part in path.lstrip("/").split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def _variants(value: str) -> dict[str, str]:
    return {
        "repeated": f"{value}; {value}; {value.upper()}",
        "html_entity": "".join(f"&#{ord(char)};" for char in value),
        "percent": "".join(f"%{ord(char):02X}" for char in value),
        "nfkc": "".join(chr(ord(char) + 0xFEE0) for char in value),
        "zero_width": "\u200b".join(value),
        "json_escape": "".join(f"\\u{ord(char):04x}" for char in value),
        "base64": base64.b64encode(value.encode()).decode(),
    }


@pytest.mark.parametrize(
    "encoding",
    ["repeated", "html_entity", "percent", "nfkc", "zero_width", "json_escape", "base64"],
)
def test_policy_detects_encoded_sensitive_values_before_any_approval(encoding: str) -> None:
    value = _variants(EMAIL)[encoding]
    assert EMAIL in disclosure.sensitive_values(value, "email")
    assert disclosure.contains(value, EMAIL)


def test_inventory_handles_bind_record_identity_not_mutable_array_positions() -> None:
    raw: dict[str, Any] = {
        "claims": [
            {
                "claim_id": "claim-1",
                "version_no": 1,
                "versions": [{"id": "version-1", "version_no": 1}],
                "reviews": [{"id": "review-b", "reasons": EMAIL}],
            }
        ],
        "corpus_manifest": [{"source_id": "source-b", "original_filename": EMAIL}],
    }
    original = disclosure.fields(raw)
    changed = copy.deepcopy(raw)
    changed["corpus_manifest"].insert(0, {"source_id": "source-a", "original_filename": EMAIL})
    changed["claims"][0]["reviews"].insert(0, {"id": "review-a", "reasons": EMAIL})
    after = disclosure.fields(changed)
    for old in (item for item in original if item["value"] == EMAIL):
        current = next(item for item in after if item["stable_path"] == old["stable_path"])
        assert current["field_id"] == old["field_id"]
        assert current["content_digest"] == old["content_digest"]
        assert current["path"] != old["path"]
    same_text = [item["field_id"] for item in after if item["value"] == EMAIL]
    assert len(set(same_text)) == 4


def test_whitespace_is_not_an_authoritative_protected_literal() -> None:
    with pytest.raises(IntegrityError, match="nonempty"):
        disclosure.contains("A normal narrative", "   ")


def test_pdf_word_boundaries_cannot_change_report_meaning() -> None:
    expected = (
        '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Report</title></head>'
        "<body><p>The contractor is now here.</p></body></html>"
    )
    changed = expected.replace("now here", "nowhere")
    pdf, _ = render_report_pdf(changed, "Report")
    with pytest.raises(IntegrityError) as caught:
        disclosure.final_scan({}, expected, pdf, [])
    assert caught.value.code == "report_projection_mismatch"


def test_supersession_cannot_be_suppressed_by_changing_a_legacy_status(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _world(client)
    # A valid generated UUID can contain phone-shaped digit groups. Keep this
    # deterministic so operational-ID classification cannot make this gate flaky.
    with monkeypatch.context() as identifiers:
        identifiers.setattr(export, "new_id", lambda: "41555501-1990-4000-9000-123456789012")
        original = _approved_package(world)
    _build(client, world.ws, world.case, A, original)
    _download(client, world.ws, world.case, A, original)
    created = client.post(
        f"/api/v1/claims/{world.claim}/exports/request?{world.scope}",
        json={"supersedes_package_id": original},
        headers=A,
    )
    assert created.status_code == 201, created.text
    replacement = created.json()["id"]
    approval = _approval(world, replacement)
    assert approval.status_code == 200, approval.text
    with TestingSession() as db:
        db.query(ExportPackage).filter_by(id=original).one().status = "failed"
        db.commit()
    _build(client, world.ws, world.case, A, replacement)
    with TestingSession() as db:
        proof = db.query(DisclosureBinding).filter_by(kind="supersession", target_id=original).one()
        assert proof.payload["replacement_package_id"] == replacement
        db.query(ExportPackage).filter_by(id=original).one().status = "ready"
        db.commit()
    denied = client.get(f"/api/v1/exports/{original}/download?{world.scope}", headers=A)
    assert denied.status_code == 422 and denied.json()["code"] == "stale_disclosure"


def test_decimal_financial_values_are_not_automatic_phone_candidates() -> None:
    assert disclosure.sensitive_values("INR 3150000.00", "phone") == []
    assert disclosure.sensitive_values("3150000.00", "phone") == []
    assert disclosure.sensitive_values("415-555-0199", "phone") == ["415-555-0199"]
    assert disclosure.contains("INR 3150000.00", "3150000.00")


@pytest.mark.parametrize("representation", ["hex", "base64", "json-escaped"])
def test_configured_signing_material_is_never_disclosable(
    representation: str, signing_key: Ed25519PrivateKey
) -> None:
    private = signing_key.private_bytes_raw()
    value = private.hex() if representation != "base64" else base64.b64encode(private).decode()
    if representation == "json-escaped":
        value = "".join(f"\\u{ord(char):04x}" for char in value)
    with pytest.raises(export.ExportError, match="Signing secret") as caught:
        export._prevent_signing_secret_echo({"narrative": value})
    assert caught.value.code == "signing_secret_disclosure_blocked"


@pytest.mark.parametrize(
    "literal, encoded",
    [
        ("Harbor/CobaltSeal", r"Harbor\/CobaltSeal"),
        (r"Harbor\CobaltSeal", r"Harbor\\CobaltSeal"),
        ('Harbor"CobaltSeal', r"Harbor\"CobaltSeal"),
        ("Harbor\nCobaltSeal", r"Harbor\nCobaltSeal"),
        ("Harbor\rCobaltSeal", r"Harbor\rCobaltSeal"),
        ("Harbor\tCobaltSeal", r"Harbor\tCobaltSeal"),
        ("Harbor\bCobaltSeal", r"Harbor\bCobaltSeal"),
        ("Harbor\fCobaltSeal", r"Harbor\fCobaltSeal"),
    ],
)
def test_policy_handles_supported_json_string_escapes(literal: str, encoded: str) -> None:
    assert disclosure.contains(encoded, literal)


def test_json_escaped_slash_cannot_survive_a_current_redaction(client: TestClient) -> None:
    literal = "Harbor/CobaltSeal"

    def author_content(world: World, claim_id: str) -> None:
        with TestingSession() as db:
            case = db.query(Case).filter_by(id=world.case).one()
            case.title = literal
            case.purpose = r"Harbor\/CobaltSeal"
            db.commit()

    world = _world(client, author_content)
    anchor = next(item for item in _inventory(world) if item["path"] == "/case/title")
    proposal = _propose(world, "field", anchor["field_id"], literal)
    _approve_redaction(world, proposal)
    _renew(world)
    package = _approved_package(world)
    _build(client, world.ws, world.case, A, package)
    content = _download(client, world.ws, world.case, A, package)
    snapshot = json.loads(_members(content)["snapshot.json"])
    assert snapshot["case"]["title"] == "[REDACTED]"
    assert snapshot["case"]["purpose"] == "[REDACTED]"
    assert literal not in inspect_report_pdf(_members(content)["report.pdf"])["text"]


def test_detectable_phone_operational_content_blocks_disclosure(client: TestClient) -> None:
    def author_content(world: World, claim_id: str) -> None:
        with TestingSession() as db:
            db.query(Case).filter_by(id=world.case).one().jurisdiction_pack = "415-555-0199"
            db.commit()

    world = _world(client, author_content)
    response = _approval(world, _request(world))
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "protected_operational_field"


def test_revoked_public_material_cannot_be_reregistered_to_restore_downloads(
    client: TestClient, signing_key: Ed25519PrivateKey
) -> None:
    world = _world(client)
    package = _approved_package(world)
    _build(client, world.ws, world.case, A, package)
    _download(client, world.ws, world.case, A, package)
    public = signing_key.public_key().public_bytes_raw().hex()
    key_id = "ed25519-" + hashlib.sha256(bytes.fromhex(public)).hexdigest()
    revoked = client.post(
        f"/api/v1/export/keys/{key_id}/revoke?workspace_id={world.ws}",
        json={"reason": "Compromised test signing material"},
        headers=A,
    )
    assert revoked.status_code == 200, revoked.text
    again = client.post(
        f"/api/v1/export/keys?workspace_id={world.ws}", json={"public_key_hex": public}, headers=A
    )
    assert again.status_code == 422, again.text
    assert again.json()["code"] == "signing_key_revoked"
    denied = client.get(f"/api/v1/exports/{package}/download?{world.scope}", headers=A)
    assert denied.status_code == 422 and denied.json()["code"] == "signing_key_revoked"
    with TestingSession() as db:
        keys = db.query(ExportKey).filter_by(workspace_id=world.ws, public_key_hex=public).all()
        assert len(keys) == 1 and not keys[0].active


def test_withdrawal_is_terminal_even_if_legacy_package_status_is_reset(client: TestClient) -> None:
    world = _world(client)
    package = _approved_package(world)
    _build(client, world.ws, world.case, A, package)
    _download(client, world.ws, world.case, A, package)
    withdrawn = client.post(
        f"/api/v1/exports/{package}/retract?{world.scope}",
        json={"reason": "Withdraw this exact disclosed package"},
        headers=C,
    )
    assert withdrawn.status_code == 200, withdrawn.text
    with TestingSession() as db:
        proof = db.query(DisclosureBinding).filter_by(kind="retraction", target_id=package).one()
        original = copy.deepcopy(proof.payload)
        db.query(ExportPackage).filter_by(id=package).one().status = "ready"
        db.commit()
    denied = client.get(f"/api/v1/exports/{package}/download?{world.scope}", headers=A)
    assert denied.status_code == 422 and denied.json()["code"] == "stale_disclosure"
    with TestingSession() as db:
        assert (
            db.query(DisclosureBinding)
            .filter_by(kind="retraction", target_id=package)
            .one()
            .payload
            == original
        )


def test_review_reason_redaction_survives_new_independent_review_records(
    client: TestClient,
) -> None:
    def author_content(world: World, claim_id: str) -> None:
        with TestingSession() as db:
            review = (
                db.query(ReviewDecision)
                .filter_by(claim_id=claim_id, review_type="alternative")
                .first()
            )
            assert review is not None
            review.reasons = EMAIL
            db.commit()

    world = _world(client, author_content)
    field = next(
        item for item in _inventory(world) if "/reviews/" in item["path"] and item["value"] == EMAIL
    )
    proposal = _propose(world, "field", field["field_id"], EMAIL)
    _approve_redaction(world, proposal)
    _renew(world)
    again = next(item for item in _inventory(world) if item["field_id"] == field["field_id"])
    assert again["value"] == EMAIL
    listed = client.get(
        f"/api/v1/cases/{world.case}/redactions?workspace_id={world.ws}", headers=A
    ).json()["items"]
    assert next(item for item in listed if item["id"] == proposal)["current"] is True
    package = _approved_package(world)
    _build(client, world.ws, world.case, A, package)
    content = _download(client, world.ws, world.case, A, package)
    assert EMAIL.encode() not in _members(content)["snapshot.json"]


def test_sensitive_operational_metadata_blocks_without_a_narrative_occurrence(
    client: TestClient,
) -> None:
    def author_content(world: World, claim_id: str) -> None:
        with TestingSession() as db:
            db.query(Case).filter_by(id=world.case).one().jurisdiction_pack = EMAIL
            db.commit()

    world = _world(client, author_content)
    response = _approval(world, _request(world))
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "protected_operational_field"


def test_valid_but_incomplete_pdf_never_substitutes_for_the_full_approved_report(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _world(client)
    package = _approved_package(world)
    wrong, renderer = render_report_pdf(
        '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Report</title></head>'
        "<body><p>Title-only incomplete substitute</p></body></html>",
        "Report",
    )
    monkeypatch.setattr(export, "render_report_pdf", lambda html, title: (wrong, renderer))
    response = client.post(f"/api/v1/exports/{package}/build?{world.scope}", headers=A)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"
    assert response.json()["error_code"] == "report_projection_mismatch"
    assert not default_store().exists(f"exports/v2/{package}.zip")


def _sensitive_author_content(world: World, claim_id: str) -> None:
    """Install material before _approved calls the genuine independent P1 review."""

    def narrative(encoding: str) -> str:
        # Encoded-only occurrences: a plain occurrence in the same field would
        # let a broken normalizer pass by redacting on that plain occurrence.
        return (
            NARRATIVE_PREFIX
            + _variants(EMAIL)[encoding]
            + "; "
            + _variants(CUSTOM)[encoding]
            + " :unrelated suffix"
        )

    contact = _upload(
        world.client,
        world.ws,
        world.case,
        A,
        CONTACT_PDF.replace(b"engineer@example.com", f"{EMAIL} {CUSTOM}".encode()),
        f"{EMAIL}-{CUSTOM}.pdf",
        "protected-contact",
    )
    with TestingSession() as db:
        case = db.query(Case).filter_by(id=world.case).one()
        case.title = narrative("repeated")
        case.purpose = narrative("html_entity")
        case.access_basis = narrative("percent")
        claim = db.query(Claim).filter_by(id=claim_id).one()
        claim.title = narrative("nfkc")
        version = db.query(ClaimVersion).filter_by(claim_id=claim_id).one()
        version.wording = narrative("zero_width")
        version.structured_assertion = {
            **version.structured_assertion,
            "private_note": ASSERTION_ONLY,
        }
        source = db.query(Source).filter_by(id=contact["source_id"]).one()
        source.original_filename = narrative("json_escape")
        source.publisher_uri = "https://example.invalid/" + quote(EMAIL) + "/" + CUSTOM
        source.access_basis = narrative("base64")
        regions = db.query(Region).filter_by(source_version_id=contact["version_id"]).all()
        assert regions
        for region in regions:
            region.normalized_text = narrative("json_escape")
            region.raw_text += ENGINE_ONLY
        # Actual internal engine/attachment objects exist, but are not disclosure members.
        derivative = (
            db.query(DerivedRepresentation)
            .filter_by(source_version_id=contact["version_id"])
            .first()
        )
        assert derivative is not None
        derivative.processor_versions = {**derivative.processor_versions, "raw_engine": ENGINE_ONLY}
        assert default_store().put_if_absent("internal/attachment.bin", ATTACHMENT_ONLY.encode())
        _audit(
            db,
            world.ws,
            claim.created_by,
            "integration.private_evidence",
            "claim",
            claim_id,
            case_id=world.case,
            before={"raw": AUDIT_ONLY},
            after={"raw": AUDIT_ONLY},
        )
        db.commit()
    # A genuine reviewer decision, including its reasons, precedes the final review.
    alternative = world.client.post(
        f"/api/v1/claims/{claim_id}/alternatives?{world.scope}",
        json={"text": "A contact log may explain timing", "category": "timing"},
        headers=A,
    )
    assert alternative.status_code == 201, alternative.text
    decision = world.client.post(
        f"/api/v1/alternatives/{alternative.json()['id']}/decide?{world.scope}",
        json={"status": "plausible", "reason": narrative("base64")},
        headers=B,
    )
    assert decision.status_code == 200, decision.text


@pytest.mark.parametrize("target_type", ["field", "region"])
def test_approved_whole_fields_remove_all_variants_from_every_representation(
    client: TestClient, signing_key: Ed25519PrivateKey, target_type: str
) -> None:
    world = _world(client, _sensitive_author_content)
    before = _inventory(world)
    protected_fields = [
        item
        for item in before
        if item["redactable"]
        and isinstance(item["value"], str)
        and (
            item["value"].startswith(NARRATIVE_PREFIX)
            or EMAIL in item["value"]
            or CUSTOM in item["value"]
        )
    ]
    paths = {item["path"] for item in protected_fields}
    assert {"/case/title", "/case/purpose", "/claims/0/title", "/claims/0/wording"} <= paths
    for suffix in ("/original_filename", "/publisher_uri", "/access_basis", "/reasons", "/text"):
        assert any(path.endswith(suffix) for path in paths), suffix
    anchor = next(item for item in protected_fields if item["path"].startswith("/targets/"))
    target_id = anchor["field_id"]
    if target_type == "region":
        target_id = anchor["path"].split("/")[2].removeprefix("region:")
    proposals = [_propose(world, target_type, target_id, literal) for literal in (EMAIL, CUSTOM)]
    for proposal in proposals:
        _approve_redaction(world, proposal)
    _renew(world)
    reviewed = _assert_current_review(world)
    # Review history is sorted by identity; real renewed decisions can move its
    # list positions. Assert against the inventory that is actually approved.
    protected_fields = [
        item
        for item in _inventory(world)
        if item["redactable"]
        and isinstance(item["value"], str)
        and (
            item["value"].startswith(NARRATIVE_PREFIX)
            or EMAIL in item["value"]
            or CUSTOM in item["value"]
        )
    ]
    package_id = _approved_package(world)
    package = _build(client, world.ws, world.case, A, package_id)
    content = _download(client, world.ws, world.case, A, package_id)
    members = _members(content)
    snapshot = json.loads(members["snapshot.json"])
    assert canonical_bytes(snapshot) == members["snapshot.json"]
    for item in protected_fields:
        assert _pointer(snapshot, item["path"]) == "[REDACTED]", item["path"]
    assert snapshot["disclosure"]["redacted_fields"] >= len(protected_fields)
    assert snapshot["audit_excerpt"] == []
    assert "assertion" not in snapshot["claims"][0]
    assert "structured_assertion" not in snapshot["claims"][0]
    assert {"raw_processing", "attachments", "originals", "private_keys"} <= set(
        snapshot["disclosure"]["excluded"]
    )
    assert all(
        set(row) == {"target_type", "target_id", "pattern", "approved_by"}
        for row in snapshot["redactions"]
    )
    assert len(snapshot["redactions"]) == 2
    pdf = inspect_report_pdf(members["report.pdf"])
    assert pdf["pages"] > 1, "the complete inventory must reach the native PDF"
    assert "[REDACTED]" in pdf["text"]
    assert all(pdf[key] == 0 for key in ("attachments", "links", "images", "annotations"))
    public_texts = [
        *members,
        *(value.decode("latin1") for value in members.values()),
        pdf["text"],
        json.dumps(pdf["metadata"]),
    ]
    secrets = [
        EMAIL,
        CUSTOM,
        ASSERTION_ONLY,
        AUDIT_ONLY,
        ENGINE_ONLY,
        ATTACHMENT_ONLY,
        PRIVATE_REASON,
        signing_key.private_bytes_raw().hex(),
    ]
    secrets += [variant for literal in (EMAIL, CUSTOM) for variant in _variants(literal).values()]
    for text in public_texts:
        for secret in secrets:
            assert secret.casefold() not in text.casefold()
            assert "".join(secret.casefold().split()) not in "".join(text.casefold().split())
    # Redaction does not discard live evidence/control/quorum or alter arithmetic.
    assert snapshot["material_digest"] == reviewed["material_digest"]
    assert snapshot["review_snapshot_id"] == reviewed["snapshot_id"]
    assert snapshot["claims"][0]["state"] == "approved_for_export"
    assert len(snapshot["source_control"]) == 2
    assert all(item["status"] == "confirmed" for item in snapshot["source_control"])
    assert (
        len([item for item in snapshot["claims"][0]["links"] if item["status"] == "confirmed"]) == 2
    )
    computation = snapshot["claims"][0]["computations"][0]
    assert computation["state"] == "complete"
    assert computation["inputs"]["permitted"]["raw"] == "1200 m"
    assert computation["inputs"]["invoiced"]["raw"] == "1260 m"
    assert computation["outputs"]["delta"] == "60"
    assert package["snapshot_digest"] == hashlib.sha256(members["snapshot.json"]).hexdigest()
    verdict = export.verify_package_bytes(content)
    assert verdict["ok"] and not verdict["trusted"]
    assert verdict["status"] == "cryptographically_consistent"
    assert all(check["pass"] for check in verdict["checks"])
    with TestingSession() as db:
        assert (
            db.query(Region)
            .filter_by(case_id=world.case)
            .filter(Region.raw_text.contains(EMAIL))
            .count()
            > 0
        )
        assert (
            db.query(ClaimVersion)
            .filter_by(claim_id=world.claim)
            .one()
            .structured_assertion["private_note"]
            == ASSERTION_ONLY
        )
    _assert_current_review(world)


def _contact(world: World, claim_id: str) -> None:
    _upload(world.client, world.ws, world.case, A, CONTACT_PDF, "contact.pdf", "reviewed-contact")


def _redacted_world(client: TestClient) -> tuple[World, str]:
    world = _world(client, _contact)
    anchor = next(
        item
        for item in _inventory(world)
        if item["redactable"] and "engineer@example.com" in str(item["value"])
    )
    proposal = _propose(world, "field", anchor["field_id"], "engineer@example.com")
    _approve_redaction(world, proposal)
    _renew(world)
    return world, proposal


def _atomic_state(world: World) -> dict[str, Any]:
    with TestingSession() as db:
        state: dict[str, Any] = {
            model.__tablename__: db.query(model).filter_by(workspace_id=world.ws).count()
            for model in (RedactionProposal, DisclosureBinding, AuditEvent)
        }
        state["outbox"] = db.query(OutboxEvent).count()
        state["claim_state"] = db.query(Claim).filter_by(id=world.claim).one().state
    return {**state, "review": _assert_current_review(world)}


def test_encoded_only_values_use_the_real_approved_redaction_policy(client: TestClient) -> None:
    """Pure transformations of one real policy, isolated from authoritative state.

    Each test leaf contains only one encoding of one protected value. Otherwise
    a plain email or the second protected literal in the same whole field could
    hide a broken matcher. No synthetic transformed input is approved or stored.
    """
    world = _world(client, _sensitive_author_content)
    anchor = next(
        item
        for item in _inventory(world)
        if item["path"].startswith("/targets/") and str(item["value"]).startswith(NARRATIVE_PREFIX)
    )
    for literal in (EMAIL, CUSTOM):
        _approve_redaction(world, _propose(world, "field", anchor["field_id"], literal))
    _renew(world)
    with TestingSession() as db:
        alice = db.query(User).filter_by(subject="alice-p11").one()
        ctx = ActorContext(alice.id, world.ws, world.case)
        original = disclosure.raw_snapshot(db, ctx, world.claim)
        for literal in (EMAIL, CUSTOM):
            for encoding, encoded in _variants(literal).items():
                candidate = copy.deepcopy(original)
                candidate["case"]["purpose"] = "Unrelated prefix " + encoded + " suffix"
                public, protected, proofs = disclosure.transform(db, ctx, candidate)
                assert public["case"]["purpose"] == "[REDACTED]", (literal, encoding)
                assert set(protected) == {EMAIL, CUSTOM.casefold()}
                assert len(proofs) == 2
        assert disclosure.raw_snapshot(db, ctx, world.claim) == original
    _assert_current_review(world)


@pytest.mark.parametrize("pending", [False, True], ids=["unapproved-pii", "pending-decision"])
def test_unreviewed_sensitive_content_or_pending_decision_cannot_approve_disclosure(
    client: TestClient, pending: bool
) -> None:
    world = _world(client, _contact)
    if pending:
        anchor = next(
            item
            for item in _inventory(world)
            if item["redactable"] and "engineer@example.com" in str(item["value"])
        )
        _propose(world, "field", anchor["field_id"], "engineer@example.com")
        _renew(world)
    package = _request(world)
    before = _atomic_state(world)
    rejected = _approval(world, package)
    assert rejected.status_code == 422, rejected.text
    assert rejected.json()["code"] == (
        "pending_redaction" if pending else "unreviewed_sensitive_content"
    )
    assert _atomic_state(world) == before
    with TestingSession() as db:
        row = db.query(ExportPackage).filter_by(id=package).one()
        assert row.status == "requested" and not row.approved_by and not row.approval_freeze
    response = client.post(f"/api/v1/exports/{package}/build?{world.scope}", headers=A)
    assert response.status_code == 422 and response.json()["code"] == "not_approved"


@pytest.mark.parametrize(
    "attack",
    [
        "malformed-field",
        "missing-target",
        "wrong-target-type",
        "wrong-literal",
        "operational-field",
        "missing-reason",
        "blank-reason",
        "foreign-region",
    ],
)
def test_invalid_redaction_proposals_are_atomic(client: TestClient, attack: str) -> None:
    world = _world(client)
    inventory = _inventory(world)
    anchor = next(item for item in inventory if item["path"] == "/case/title")
    body = {
        "target_type": "field",
        "target_id": anchor["field_id"],
        "literal": "export case",
        "reason": "Protect this exact field",
    }
    expected = 422
    if attack == "malformed-field":
        body["target_id"] = "f:not-an-exact-inventory-handle"
    elif attack == "missing-target":
        body.update(target_type="region", target_id=new_id())
    elif attack == "wrong-target-type":
        body["target_type"] = "image_region"
    elif attack == "wrong-literal":
        body["literal"] = "absent from this exact field"
    elif attack == "operational-field":
        operational = next(item for item in inventory if item["path"] == "/case/id")
        body.update(target_id=operational["field_id"], literal=world.case)
    elif attack == "missing-reason":
        del body["reason"]
    elif attack == "blank-reason":
        body["reason"] = "   "
    else:
        foreign_ws, foreign_case = _bootstrap(client, A, "foreign redaction scope")
        uploaded = _upload(
            client, foreign_ws, foreign_case, A, CONTACT_PDF, "foreign.pdf", "foreign"
        )
        with TestingSession() as db:
            foreign = db.query(Region).filter_by(source_version_id=uploaded["version_id"]).first()
            assert foreign is not None
            body.update(target_type="region", target_id=foreign.id, literal="engineer@example.com")
    before = _atomic_state(world)
    response = client.post(
        f"/api/v1/cases/{world.case}/redactions/custom?workspace_id={world.ws}",
        json=body,
        headers=A,
    )
    assert response.status_code == expected, response.text
    assert _atomic_state(world) == before


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_redaction_approval_requires_reason_without_partial_approval(
    client: TestClient, reason: str | None
) -> None:
    world = _world(client)
    anchor = next(item for item in _inventory(world) if item["path"] == "/case/title")
    proposal = _propose(world, "field", anchor["field_id"], "export case")
    _renew(world)
    before = _atomic_state(world)
    response = client.post(
        f"/api/v1/redactions/{proposal}/approve?{world.scope}",
        json={} if reason is None else {"reason": reason},
        headers=C,
    )
    assert response.status_code == 422, response.text
    assert _atomic_state(world) == before
    with TestingSession() as db:
        row = db.query(RedactionProposal).filter_by(id=proposal).one()
        assert row.status == "proposed" and not row.approved_by


def _blocked_build_and_download(world: World, mutate: Callable[[], None]) -> None:
    unbuilt = _approved_package(world)
    ready = _approved_package(world)
    _build(world.client, world.ws, world.case, A, ready)
    assert _download(world.client, world.ws, world.case, A, ready)
    mutate()
    response = world.client.post(f"/api/v1/exports/{unbuilt}/build?{world.scope}", headers=A)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed", response.json()
    assert response.json()["error_code"] == "readiness_blocked"
    with TestingSession() as db:
        row = db.query(ExportPackage).filter_by(id=unbuilt).one()
        assert not row.object_key and not row.package_hash and not row.signature
    assert not default_store().exists(f"exports/v2/{unbuilt}.zip")
    denied = world.client.get(f"/api/v1/exports/{ready}/download?{world.scope}", headers=A)
    assert denied.status_code == 422, denied.text[:500]
    assert denied.json()["code"] == "stale_disclosure"


@pytest.mark.parametrize("attack", ["target-content", "decision-content", "unbound", "revoked"])
def test_stale_revoked_or_unbound_redaction_blocks_build_and_download(
    client: TestClient, attack: str
) -> None:
    world, proposal = _redacted_world(client)

    def mutate() -> None:
        nonlocal proposal
        with TestingSession() as db:
            row = db.query(RedactionProposal).filter_by(id=proposal).one()
            if attack == "target-content":
                region = (
                    db.query(Region)
                    .filter_by(case_id=world.case)
                    .filter(Region.normalized_text.contains("engineer@example.com"))
                    .one()
                )
                region.normalized_text += " changed after disclosure approval"
            elif attack == "decision-content":
                row.literal = "example.com"
            elif attack == "unbound":
                # Rename a genuinely approved legacy row, leaving its immutable proof alone.
                proposal = new_id()
                row.id = proposal
            else:
                carol = db.query(User).filter_by(subject="carol-p11").one()
                membership = (
                    db.query(CaseMembership).filter_by(case_id=world.case, user_id=carol.id).one()
                )
                membership.status = "revoked"
            db.commit()
        listed = client.get(
            f"/api/v1/cases/{world.case}/redactions?workspace_id={world.ws}", headers=A
        )
        assert listed.status_code == 200, listed.text
        decision = next(item for item in listed.json()["items"] if item["id"] == proposal)
        assert decision["current"] is False
        assert (
            decision["unmet_reason"]
            == {
                "target-content": "stale_redaction",
                "decision-content": "stale_redaction",
                "unbound": "redaction_unbound",
                "revoked": "redaction_reviewer_ineligible",
            }[attack]
        )

    _blocked_build_and_download(world, mutate)


@pytest.mark.parametrize("surface", ["case-purpose", "claim-wording", "review-history", "source"])
def test_postapproval_content_cannot_be_silently_incorporated_or_downloaded(
    client: TestClient, surface: str
) -> None:
    world = _world(client)

    def mutate() -> None:
        with TestingSession() as db:
            if surface == "case-purpose":
                db.query(Case).filter_by(id=world.case).one().purpose = "Unapproved new purpose"
            elif surface == "claim-wording":
                db.query(ClaimVersion).filter_by(
                    claim_id=world.claim
                ).one().wording += " New narrative"
            elif surface == "review-history":
                historical = (
                    db.query(ReviewDecision)
                    .filter_by(claim_id=world.claim, review_type="alternative")
                    .first()
                )
                assert historical is not None
                historical.reasons += " Altered historical explanation"
            else:
                db.query(Source).filter_by(
                    id=world.evidence["amend"]["source_id"]
                ).one().publisher_uri = "https://example.invalid/unapproved-acquisition"
            db.commit()

    _blocked_build_and_download(world, mutate)


def test_sibling_signed_bytes_cannot_replace_another_immutable_approved_snapshot(
    client: TestClient,
) -> None:
    target = _world(client)
    sibling = _world(client, workspace=target.ws)
    target_id, sibling_id = _approved_package(target), _approved_package(sibling)
    _build(client, target.ws, target.case, A, target_id)
    _build(client, sibling.ws, sibling.case, A, sibling_id)
    target_bytes = _download(client, target.ws, target.case, A, target_id)
    sibling_bytes = _download(client, sibling.ws, sibling.case, A, sibling_id)
    assert target_bytes != sibling_bytes
    for content in (target_bytes, sibling_bytes):
        assert export.verify_package_bytes(content)["ok"] is True
    with TestingSession() as db:
        target_row = db.query(ExportPackage).filter_by(id=target_id).one()
        sibling_row = db.query(ExportPackage).filter_by(id=sibling_id).one()
        assert target_row.signature["signer"] == sibling_row.signature["signer"]
        assert target_row.snapshot_digest != sibling_row.snapshot_digest
        proof = db.query(DisclosureBinding).filter_by(kind="package", target_id=target_id).one()
        frozen = copy.deepcopy(proof.payload)
        freeze_handle = copy.deepcopy(target_row.approval_freeze)
        for attribute in (
            "object_key",
            "package_hash",
            "snapshot_digest",
            "manifest_digest",
            "signature",
        ):
            setattr(target_row, attribute, copy.deepcopy(getattr(sibling_row, attribute)))
        db.commit()
    denied = client.get(f"/api/v1/exports/{target_id}/download?{target.scope}", headers=A)
    assert denied.status_code == 422, (
        f"Signed sibling snapshot was disclosed under target approval: HTTP {denied.status_code}"
    )
    assert denied.json()["code"] == "package_integrity_failed"
    with TestingSession() as db:
        assert (
            db.query(DisclosureBinding).filter_by(kind="package", target_id=target_id).one().payload
            == frozen
        )
        assert (
            db.query(ExportPackage).filter_by(id=target_id).one().approval_freeze == freeze_handle
        )


@pytest.mark.parametrize("representation", ["html", "pdf"])
def test_valid_but_contaminated_renderer_output_is_scanned_before_storage(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, representation: str
) -> None:
    world, _ = _redacted_world(client)
    package = _approved_package(world)
    calls: list[str] = []
    if representation == "html":
        original_html = export.render_report_html

        def contaminated_html(snapshot: dict[str, Any]) -> str:
            calls.append("html")
            return original_html(snapshot).replace(
                "</body>", "<p>engineer&#64;example.com</p></body>"
            )

        monkeypatch.setattr(export, "render_report_html", contaminated_html)
    else:
        # A real passive, valid, metadata-sanitized native PDF, just the wrong report.
        alternate = (
            '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Report</title>'
            "</head><body><p>engineer@example.com</p></body></html>"
        )
        actual_pdf, renderer = render_report_pdf(alternate, "Report")
        assert "engineer@example.com" in inspect_report_pdf(actual_pdf)["text"]

        def contaminated_pdf(html: str, title: str) -> tuple[bytes, str]:
            calls.append("pdf")
            return actual_pdf, renderer

        monkeypatch.setattr(export, "render_report_pdf", contaminated_pdf)
    response = client.post(f"/api/v1/exports/{package}/build?{world.scope}", headers=A)
    assert calls == [representation]
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed", response.json()
    assert response.json()["error_code"] == "redaction_final_scan_failed"
    with TestingSession() as db:
        row = db.query(ExportPackage).filter_by(id=package).one()
        assert not row.object_key and not row.package_hash and not row.signature
    assert not default_store().exists(f"exports/v2/{package}.zip")
    download = client.get(f"/api/v1/exports/{package}/download?{world.scope}", headers=A)
    assert download.status_code == 404


@pytest.mark.parametrize("operational", ["math", "hash", "identity"])
def test_protected_operational_fields_block_instead_of_rewriting_authority(
    client: TestClient, operational: str
) -> None:
    protected: list[str] = []

    def before_review(world: World, claim_id: str) -> None:
        with TestingSession() as db:
            if operational == "math":
                value = "1200 m"
            elif operational == "identity":
                # Protect an actual identity component without introducing a
                # phone-shaped timestamp/UUID prefix into narrative content.
                value = claim_id.rsplit("-", 1)[-1]
            else:
                version = db.query(SourceVersion).filter_by(case_id=world.case).first()
                assert version is not None
                value = db.query(OriginalArtifact).filter_by(id=version.artifact_id).one().sha256
            protected.append(value)
            db.query(Case).filter_by(id=world.case).one().title = "Private label " + value
            db.commit()

    world = _world(client, before_review)
    anchor = next(item for item in _inventory(world) if item["path"] == "/case/title")
    proposal = _propose(world, "field", anchor["field_id"], protected[0])
    _approve_redaction(world, proposal)
    _renew(world)
    package = _request(world)
    before = _atomic_state(world)
    response = _approval(world, package)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "protected_operational_field"
    assert _atomic_state(world) == before
    with TestingSession() as db:
        row = db.query(ExportPackage).filter_by(id=package).one()
        assert not row.approved_by and not row.approval_freeze and not row.package_hash
    # Re-read actual authority, rather than accepting a redacted/corrupted computation.
    after = _inventory(world)
    assert (
        next(item for item in after if item["path"] == "/claims/0/claim_id")["value"] == world.claim
    )
    assert any(item["value"] == "1200 m" and "/inputs/" in item["path"] for item in after)
    assert any(
        isinstance(item["value"], str) and protected[0] in item["value"] and not item["redactable"]
        for item in after
    )


def test_api_verification_trust_is_only_external_operator_policy(
    client: TestClient,
    signing_key: Ed25519PrivateKey,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    world = _world(client)
    package = _approved_package(world)
    _build(client, world.ws, world.case, A, package)
    content = _download(client, world.ws, world.case, A, package)
    policy = _trust_policy(signing_key, world.ws)
    url = f"/api/v1/exports/verify?workspace_id={world.ws}"
    untrusted = client.post(
        url + "&trusted=true&trust_policy=" + quote(json.dumps(policy)),
        content=content,
        headers={**A, "x-trusted": "true", "x-trust-policy": json.dumps(policy)},
    )
    assert untrusted.status_code == 200, untrusted.text
    assert untrusted.json()["ok"] is True and untrusted.json()["trusted"] is False
    assert untrusted.json()["status"] == "cryptographically_consistent"
    policy_path = tmp_path / "operator-trust.json"
    policy_path.write_bytes(canonical_bytes(policy))
    monkeypatch.setenv("CIVICTRACE_EXPORT_TRUST_POLICY_FILE", str(policy_path))
    trusted = client.post(url, content=content, headers=A)
    assert trusted.status_code == 200, trusted.text
    assert trusted.json()["ok"] is True and trusted.json()["trusted"] is True
    assert trusted.json()["status"] == "trusted_signer"
    members = _members(content)
    registered_signer = json.loads(members["manifest.json"])["signer"]
    impostor_key = Ed25519PrivateKey.generate()
    impostor = assemble_package(
        json.loads(members["snapshot.json"]),
        html=members["report.html"],
        pdf=members["report.pdf"],
        pdf_renderer=json.loads(members["manifest.json"])["pdf_renderer"],
        private_key=impostor_key.private_bytes_raw(),
        signer_id=registered_signer["signer_id"],
        key_id=registered_signer["key_id"],
    )
    client_policy = _trust_policy(impostor_key, world.ws)
    substituted = client.post(
        url + "&trusted=true&trust_policy=" + quote(json.dumps(client_policy)),
        content=impostor.data,
        headers={**A, "x-trust-policy": json.dumps(client_policy)},
    )
    assert substituted.status_code == 200, substituted.text
    assert substituted.json()["ok"] is False and substituted.json()["trusted"] is False
    assert substituted.json()["errors"] == ["trust_identity_mismatch"]


@pytest.mark.parametrize(
    "attack", ["declared", "invalid-length", "negative", "streamed", "unauthorized"]
)
def test_api_verification_bounds_and_scope_precede_package_parsing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, attack: str
) -> None:
    ws, _ = _bootstrap(client, A)

    def must_not_parse(data: bytes) -> dict[str, Any]:
        pytest.fail("Unauthorized or oversized verification reached the package parser")

    monkeypatch.setattr(routers_export, "verify_package_bytes", must_not_parse)
    length = {
        "declared": str(MAX_PACKAGE_BYTES + 1),
        "invalid-length": "not-a-number",
        "negative": "-1",
        "streamed": "1",
        "unauthorized": str(MAX_PACKAGE_BYTES + 1),
    }[attack]
    content = b"bounded-invalid-package"
    if attack == "streamed":
        monkeypatch.setattr(routers_export, "MAX_PACKAGE_BYTES", 16)
    response = client.post(
        f"/api/v1/exports/verify?workspace_id={ws}",
        content=content,
        headers={
            **(headers_for("unauthorized-disclosure") if attack == "unauthorized" else A),
            "content-length": length,
        },
    )
    assert response.status_code == (404 if attack == "unauthorized" else 413), response.text
    assert response.json()["code"] == (
        "not_found" if attack == "unauthorized" else "package_size_limit"
    )
    assert content.decode() not in response.text


@pytest.mark.parametrize("legacy", [False, True], ids=["unsigned-v2", "legacy-v1"])
def test_api_verifier_rejects_unsigned_or_legacy_packages(client: TestClient, legacy: bool) -> None:
    world = _world(client)
    package = _approved_package(world)
    _build(client, world.ws, world.case, A, package)
    members = _members(_download(client, world.ws, world.case, A, package))
    if legacy:
        del members["signature.json"]
        members["schemas/package-v1.json"] = members.pop("schemas/disclosure-v2.json")
        manifest = json.loads(members["manifest.json"])
        manifest["schema"] = "civictrace-evidence-package-v1"
        members["manifest.json"] = canonical_bytes(manifest)
    else:
        members["signature.json"] = canonical_bytes({"unsigned": True})
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, value in sorted(members.items()):
            archive.writestr(name, value)
    response = client.post(
        f"/api/v1/exports/verify?workspace_id={world.ws}", content=buffer.getvalue(), headers=A
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is False and response.json()["trusted"] is False
    assert response.json()["status"] == "invalid" and response.json()["errors"]


def test_missing_disclosure_schema_fails_closed_but_source_browsing_survives() -> None:
    # A separate in-memory engine keeps DDL away from all other tests' frozen proofs.
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(
        engine,
        tables=[
            table for table in Base.metadata.sorted_tables if table.name != "disclosure_bindings"
        ],
    )
    sessions = sessionmaker(bind=engine, expire_on_commit=False)

    def session_override() -> Iterator[Session]:
        with sessions() as session:
            yield session

    original = app.dependency_overrides[get_session]
    app.dependency_overrides[get_session] = session_override
    try:
        with TestClient(app, raise_server_exceptions=False) as local:
            ws, case = _bootstrap(local, A)
            uploaded = _upload(local, ws, case, A, CONTACT_PDF, "readable.pdf", "legacy-readable")
            scope = f"workspace_id={ws}&case_id={case}"
            pages = local.get(
                f"/api/v1/sources/versions/{uploaded['version_id']}/pages?workspace_id={ws}",
                headers=A,
            )
            assert pages.status_code == 200 and pages.json()["items"], pages.text
            regions = local.get(
                f"/api/v1/pages/{pages.json()['items'][0]['id']}/regions?workspace_id={ws}",
                headers=A,
            )
            assert regions.status_code == 200, regions.text
            assert any(
                "engineer@example.com" in item["normalized_text"]
                for item in regions.json()["items"]
            )
            for url, body in (
                (f"/api/v1/cases/{case}/redactions/detect?workspace_id={ws}", None),
                (f"/api/v1/claims/{new_id()}/exports/request?{scope}", {}),
            ):
                response = local.post(url, json=body, headers=A)
                assert response.status_code == 503, response.text
                assert response.json()["code"] == "disclosure_schema_required"
    finally:
        app.dependency_overrides[get_session] = original
        engine.dispose()
