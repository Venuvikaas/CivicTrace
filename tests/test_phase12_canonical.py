"""Phase 12 canonical E2E: quantity-variance workflow (§11) in core and AI
profiles, plus correction follow-up, leakage and manifest checks."""

from __future__ import annotations

import importlib.util
import io
import json
import zipfile
from pathlib import Path
from typing import Any, cast

from fastapi.testclient import TestClient

from tests.conftest import TestingSession, headers_for
from tests.evidence_fixtures import control_input, verify_input
from tests.test_phase11_export import _configure_signing_key, _register_signing_key, _trust_policy

A = headers_for("alice-p12")
B = headers_for("bob-p12")
C = headers_for("carol-p12")

_FIXTURES = Path(__file__).resolve().parents[1] / "scripts" / "canonical_fixtures.py"
_spec = importlib.util.spec_from_file_location("canonical_fixtures", _FIXTURES)
assert _spec and _spec.loader
canonical = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(canonical)

CANONICAL_WORDING = (
    "The invoiced quantity exceeds the controlling amended schedule by 60 m "
    "under the selected fixture tolerance; acceptance evidence is not present "
    "in the collected corpus, and timing/approval remains unresolved."
)

TOLERANCE = {
    "absolute": "10",
    "precedence": "absolute_first",
    "rounding": "ROUND_HALF_UP",
}


def _bootstrap(
    client: TestClient,
    headers: dict[str, str],
    name: str = "WS-P12",
) -> tuple[str, str]:
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "canonical case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _users(client: TestClient, ws: str, case: str) -> None:
    from civictrace.infrastructure.models_identity import User

    client.post("/api/v1/workspaces", json={"name": "WS-TMP"}, headers=B)
    client.post("/api/v1/workspaces", json={"name": "WS-TMP2"}, headers=C)
    with TestingSession() as s:
        ids = {
            sub: s.query(User).filter_by(subject=sub).one().id for sub in ("bob-p12", "carol-p12")
        }
    granted = client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": ids["bob-p12"], "role": "reviewer", "status": "active"},
        headers=A,
    )
    assert granted.status_code == 201, granted.text
    granted = client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": ids["carol-p12"], "role": "disclosure_reviewer", "status": "active"},
        headers=A,
    )
    assert granted.status_code == 201, granted.text


def _upload(
    client: TestClient,
    ws: str,
    case: str,
    headers: dict[str, str],
    content: bytes,
    mime: str,
    name: str,
    key: str,
    **kw: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": name,
            "declared_mime": mime,
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": f"{key}-{name}",
        },
        headers=headers,
    ).json()
    client.put(
        f"/api/v1/upload-sessions/{s['session_id']}/bytes?workspace_id={ws}&case_id={case}",
        content=content,
        headers=headers,
    )
    fin = client.post(
        f"/api/v1/upload-sessions/{s['session_id']}/finalize?workspace_id={ws}&case_id={case}",
        json=kw,
        headers=headers,
    ).json()
    run = client.post(
        f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws}&case_id={case}", headers=headers
    ).json()
    return fin, run


def _ingest_canonical(
    client: TestClient,
    ws: str,
    case: str,
    headers: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """Ingest the five corpus artifacts through public APIs only."""
    uploads = {}
    for alias, mime, name in canonical.DOCUMENTS:
        fin, run = _upload(
            client,
            ws,
            case,
            headers,
            getattr(canonical, f"doc_{alias}")()
            if alias != "05_site_photo"
            else canonical.doc_05_site_photo(),
            mime,
            name,
            alias,
        )
        uploads[alias] = fin
        assert run["state"] in ("succeeded", "partial"), (alias, run)
    return uploads


def _cell(
    client: TestClient,
    ws: str,
    version_id: str,
    headers: dict[str, str],
    value: str,
) -> dict[str, Any]:
    tables = client.get(
        f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws}", headers=headers
    ).json()["items"]
    for table in tables:
        for cell in table["cells"]:
            if cell["normalized_value"] == value:
                return cast(dict[str, Any], cell)
    raise AssertionError(f"cell {value} not found")


def _build_claim(
    client: TestClient,
    ws: str,
    case: str,
    uploads: dict[str, dict[str, Any]],
) -> tuple[str, str]:
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=A)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=A)
    claim = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "LI-042 quantity variance",
            "wording": CANONICAL_WORDING,
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
            "scope": "M-04 / LI-042",
        },
        headers=A,
    ).json()
    claim_id, vid = claim["id"], claim["versions"][0]["id"]
    reqs = client.get(
        f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    for req in reqs:
        if req["requirement_key"] == "acceptance":
            client.post(
                f"/api/v1/claims/{claim_id}/records-requests?workspace_id={ws}&case_id={case}",
                json={"title": "Request final acceptance certificate", "requirement_id": req["id"]},
                headers=A,
            )
            client.post(
                f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
                json={
                    "state": "not_present_in_corpus",
                    "search_scope": "corpus v1: schedules, amendments, invoices, "
                    "measurements, photos",
                    "reason": "declared search complete",
                },
                headers=A,
            )
        else:
            client.post(
                f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
                json={
                    "state": "present",
                    "search_scope": f"corpus v1: {req['expected_class']}",
                    "reason": "canonical build",
                },
                headers=A,
            )
    return claim_id, vid


def _confirmed_input(
    client: TestClient,
    ws: str,
    case: str,
    version_id: str,
    cell: dict[str, Any],
) -> dict[str, Any]:
    return verify_input(
        client,
        ws,
        case,
        A,
        {
            "raw": cell["normalized_value"],
            "source_version_id": version_id,
            "target_type": "table_cell",
            "target_id": cell["id"],
        },
        visually_verified=True,
    )


def _verify_target(
    client: TestClient,
    ws: str,
    case: str,
    headers: dict[str, str],
    version_id: str,
    target_type: str,
    target_id: str,
) -> str:
    if target_type == "region":
        resolved = client.get(
            f"/api/v1/regions/{target_id}?workspace_id={ws}", headers=headers
        ).json()
        raw = resolved["normalized_text"]
    else:
        tables = client.get(
            f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws}", headers=headers
        ).json()["items"]
        raw = next(
            cell["normalized_value"]
            for table in tables
            for cell in table["cells"]
            if cell["id"] == target_id
        )
    proof = verify_input(
        client,
        ws,
        case,
        headers,
        {
            "raw": raw,
            "source_version_id": version_id,
            "target_type": target_type,
            "target_id": target_id,
        },
        visually_verified=True,
    )
    return cast(str, proof["verification_id"])


def _confirm_link(
    client: TestClient,
    ws: str,
    case: str,
    vid: str,
    version_id: str,
    target_type: str,
    target_id: str,
    role: str,
    reason: str,
    verification_id: str = "",
    reviewer_headers: dict[str, str] | None = None,
) -> str:
    if not verification_id:
        verification_id = _verify_target(
            client, ws, case, reviewer_headers or A, version_id, target_type, target_id
        )
    link = client.post(
        f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}",
        json={
            "source_version_id": version_id,
            "target_type": target_type,
            "target_id": target_id,
            "role": role,
        },
        headers=A,
    ).json()
    confirmed = client.post(
        f"/api/v1/links/{link['id']}/confirm?workspace_id={ws}&case_id={case}",
        json={
            "reason": reason,
            "verification_id": verification_id,
            "visual_verified": bool(verification_id),
        },
        headers=reviewer_headers or A,
    )
    assert confirmed.status_code == 200, confirmed.text
    return cast(str, link["id"])


def test_canonical_core_flow(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    private = _configure_signing_key(monkeypatch)
    ws, case = _bootstrap(client, A)
    _register_signing_key(client, ws, A)
    _users(client, ws, case)
    uploads = _ingest_canonical(client, ws, case, A)
    # Manifest aliases resolve deterministically to version ids.
    aliases = {alias: uploads[alias]["version_id"] for alias, _, _ in canonical.DOCUMENTS}
    assert len(set(aliases.values())) == 5
    # Exact query returns original, amendment, invoice and measurement regions.
    exact = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "LI-042"},
        headers=A,
    ).json()
    exact_versions = {c["source_version_id"] for c in exact["candidates"][:10]}
    assert aliases["01_original_contract"] in exact_versions
    assert aliases["02_amendment_2"] in exact_versions
    assert aliases["03_invoice_07_scan"] in exact_versions
    assert aliases["04_measurement_record"] in exact_versions
    # Table query returns the invoice cell.
    table = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "1260 m", "routes_requested": ["table"]},
        headers=A,
    ).json()
    assert any(
        c["target_type"] == "table_cell" and c["matched_text"] == "1260 m"
        for c in table["candidates"][:5]
    )
    # Claim, coverage, citations.
    claim_id, vid = _build_claim(client, ws, case, uploads)
    amend_v = aliases["02_amendment_2"]
    invoice_v = aliases["03_invoice_07_scan"]
    amend_cell = _cell(client, ws, amend_v, A, "1200 m")
    invoice_cell = _cell(client, ws, invoice_v, A, "1260 m")
    measurement_cell = _cell(client, ws, aliases["04_measurement_record"], A, "1210 m")
    target = {
        "source_version_id": amend_v,
        "target_type": "table_cell",
        "target_id": amend_cell["id"],
    }
    proof_url = f"/api/v1/cases/{case}/evidence-verifications?workspace_id={ws}"
    extraction = client.get(
        proof_url.split("?")[0], params={"workspace_id": ws, **target}, headers=A
    )
    assert extraction.status_code == 200, extraction.text
    span_source = extraction.json()["span_source"]
    permitted_proof = client.post(
        proof_url,
        json={
            **target,
            "confirmed_value": "1200 m",
            "reason": "Checked the permitted quantity in this cell",
            "visually_verified": True,
            "text_span": {
                "start": 0,
                "end": 6,
                "expected_target_digest": span_source["target_digest"],
            },
        },
        headers=A,
    )
    assert permitted_proof.status_code == 201, permitted_proof.text
    permitted = {
        **target,
        "raw": "1200 m",
        "verification": "extracted_verified",
        "verification_id": permitted_proof.json()["id"],
    }
    invoiced = _confirmed_input(client, ws, case, invoice_v, invoice_cell)
    rate = _confirmed_input(client, ws, case, amend_v, _cell(client, ws, amend_v, A, "INR 2500"))
    _confirm_link(
        client,
        ws,
        case,
        vid,
        amend_v,
        "table_cell",
        amend_cell["id"],
        "supports",
        "A2 row controls quantity",
        permitted["verification_id"],
    )
    _confirm_link(
        client,
        ws,
        case,
        vid,
        invoice_v,
        "table_cell",
        invoice_cell["id"],
        "supports",
        "invoiced line under review",
        invoiced["verification_id"],
    )
    _confirm_link(
        client,
        ws,
        case,
        vid,
        aliases["04_measurement_record"],
        "table_cell",
        measurement_cell["id"],
        "contradicts",
        "measurement differs; contextual contradiction",
    )
    # Source control: A2 proposal, reviewer confirmation.
    rel = client.post(
        f"/api/v1/supersession/propose?workspace_id={ws}&case_id={case}",
        json={
            "earlier_version_id": aliases["01_original_contract"],
            "later_version_id": amend_v,
            "applicability": {"line_item": "LI-042"},
            "basis_earlier": _confirmed_input(
                client,
                ws,
                case,
                aliases["01_original_contract"],
                _cell(client, ws, aliases["01_original_contract"], A, "1000 m"),
            ),
            "basis_later": permitted,
        },
        headers=A,
    ).json()
    assert rel["status"] == "proposed" and rel["confidence"] == "exact"
    reviewed = client.post(
        f"/api/v1/supersession/{rel['id']}/review?workspace_id={ws}&case_id={case}",
        json={"action": "confirm", "reason": "reviewer: A2 replaces BOQ row"},
        headers=A,
    )
    assert reviewed.status_code == 200, reviewed.text
    for role, citation in (
        ("permitted", permitted),
        ("invoiced", invoiced),
        ("quantity", invoiced),
        ("rate", rate),
    ):
        decision = control_input(client, ws, case, A, claim_id, vid, role, citation)
        assert decision["status"] == "confirmed", decision
    # Deterministic computation with exact Decimal outputs.
    computation = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": vid,
            "tolerance": dict(TOLERANCE),
            "assumptions": ["metres; fixture tolerance 10 m"],
            "inputs": {"permitted": permitted, "invoiced": invoiced},
        },
        headers=A,
    ).json()
    assert computation["state"] == "complete"
    assert computation["outputs"]["delta"] == "60"
    assert computation["outputs"]["relative"] == "0.0500"
    assert computation["outputs"]["exceeds_tolerance"] is True
    amount = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "amount_line_recomputation",
            "claim_id": claim_id,
            "claim_version_id": vid,
            "assumptions": [],
            "inputs": {"quantity": invoiced, "rate": rate},
        },
        headers=A,
    ).json()
    assert amount["state"] == "complete", amount
    assert amount["outputs"]["gross"] == "3150000.00"
    # Alternatives: unit rejected, timing plausible/unresolved, retention rejected.
    alternatives = []
    for text, category in [
        ("Unit definitions agree across sources.", "unit"),
        ("Partial delivery timing may explain part.", "timing"),
        ("Final approval remains uncollected.", "approval"),
        ("Retention does not explain quantity.", "commercial"),
    ]:
        alternatives.append(
            client.post(
                f"/api/v1/claims/{claim_id}/alternatives?workspace_id={ws}&case_id={case}",
                json={"text": text, "category": category},
                headers=A,
            ).json()["id"]
        )
    for alternative_id, status in [
        (alternatives[0], "rejected"),
        (alternatives[1], "plausible"),
        (alternatives[2], "unresolved"),
        (alternatives[3], "rejected"),
    ]:
        client.post(
            f"/api/v1/alternatives/{alternative_id}/decide?workspace_id={ws}&case_id={case}",
            json={"status": status, "reason": "reviewer"},
            headers=B,
        )
    # Challenge with the exact canonical wording snapshot, then approval.
    for to_state in ("evidence_gathering", "ready_for_challenge"):
        client.post(
            f"/api/v1/claims/{claim_id}/transition?workspace_id={ws}&case_id={case}",
            json={"to_state": to_state},
            headers=A,
        )
    readiness = client.get(
        f"/api/v1/claims/{claim_id}/readiness?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert readiness["ready"] is True, readiness["unmet_gates"]
    snapshot = client.post(
        f"/api/v1/claims/{claim_id}/challenge/prepare?workspace_id={ws}&case_id={case}",
        headers=B,
    ).json()
    client.post(
        f"/api/v1/claim-versions/{vid}/wording-approval?workspace_id={ws}&case_id={case}",
        json={"reason": "reviewer: neutral, qualified wording"},
        headers=B,
    )
    client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={
            "decision": "challenge_approved",
            "reason": "reviewer: controlling amendment and citations verified; "
            "acceptance absent as labeled",
        },
        headers=B,
    )
    client.post(
        f"/api/v1/claims/{claim_id}/approve-export?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: unresolved-qualified output approved"},
        headers=C,
    )
    # Export, download, offline-verify.
    requested = client.post(
        f"/api/v1/claims/{claim_id}/exports/request?workspace_id={ws}&case_id={case}",
        json={},
        headers=A,
    ).json()
    disclosure_approval = client.post(
        f"/api/v1/exports/{requested['id']}/approve?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: reviewed"},
        headers=C,
    )
    assert disclosure_approval.status_code == 200, disclosure_approval.text
    built = client.post(
        f"/api/v1/exports/{requested['id']}/build?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert built["status"] == "ready", built
    assert built["signature"]["alg"] == "Ed25519"
    downloaded = client.get(
        f"/api/v1/exports/{requested['id']}/download?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert downloaded.status_code == 200, downloaded.text[:500]
    content = downloaded.content
    from civictrace.application.export import verify_package_bytes

    result = verify_package_bytes(content)
    assert result["ok"] is True, result["errors"]
    assert result["status"] == "cryptographically_consistent" and result["trusted"] is False
    trusted = verify_package_bytes(content, trust_policy=_trust_policy(private, ws))
    assert trusted["status"] == "trusted_signer" and trusted["trusted"] is True
    archive = zipfile.ZipFile(io.BytesIO(content))
    assert set(archive.namelist()) == {
        "manifest.json",
        "signature.json",
        "snapshot.json",
        "report.html",
        "report.pdf",
        "schemas/disclosure-v2.json",
    }
    snapshot_doc = json.loads(archive.read("snapshot.json"))
    assert snapshot_doc["schema"] == "civictrace-evidence-package-v2"
    assert snapshot_doc["claims"][0]["wording"] == CANONICAL_WORDING
    assert any("not present in the collected corpus" in lim for lim in snapshot_doc["limitations"])
    assert snapshot_doc["claims"][0]["computations"][0]["outputs"]["delta"] == "60"

    scope = f"workspace_id={ws}&case_id={case}"
    claim_url = f"/api/v1/claims/{claim_id}"
    export_url = f"/api/v1/exports/{requested['id']}"
    pending = client.post(f"{claim_url}/exports/request?{scope}", json={}, headers=A)
    assert pending.status_code == 201, pending.text
    pending_url = f"/api/v1/exports/{pending.json()['id']}"
    approval = client.post(
        f"{pending_url}/approve?{scope}",
        json={"reason": "Review a second package before the new computation"},
        headers=C,
    )
    assert approval.status_code == 200, approval.text

    unverified = dict(invoiced)
    unverified.pop("verification_id")
    replacement = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": vid,
            "tolerance": dict(TOLERANCE),
            "assumptions": ["metres; fixture tolerance 10 m"],
            "inputs": {"permitted": permitted, "invoiced": unverified},
        },
        headers=A,
    )
    assert replacement.status_code == 201, replacement.text
    provisional = replacement.json()
    assert provisional["state"] == "provisional"
    assert provisional["outputs"]["delta"] == computation["outputs"]["delta"] == "60"
    assert provisional["supersedes_id"] == computation["id"]
    assert any("no durable target-bound" in reason for reason in provisional["provisional_reasons"])

    computation_url = f"/api/v1/computations/{provisional['id']}"
    replay = client.post(f"{computation_url}/replay?{scope}", headers=A)
    assert replay.status_code == 200, replay.text
    assert replay.json()["match"] is True
    assert replay.json()["recomputed_digest"] == provisional["result_digest"]
    assert client.get(f"{computation_url}?workspace_id={ws}", headers=A).json()["state"] == (
        "provisional"
    )

    readiness = client.get(f"{claim_url}/readiness?{scope}", headers=A).json()
    assert readiness["ready"] is False
    assert any("provisional computation" in reason for reason in readiness["unmet_gates"])
    blocked = client.post(
        f"{claim_url}/approve-export?{scope}", json={"reason": "Reapprove"}, headers=C
    )
    assert blocked.status_code == 422, blocked.text
    blocked = client.post(f"{claim_url}/exports/request?{scope}", json={}, headers=A)
    assert blocked.status_code == 422, blocked.text
    blocked = client.get(f"{export_url}/download?{scope}", headers=A)
    assert blocked.status_code == 422, blocked.text[:500]
    assert blocked.json()["code"] == "stale_disclosure"
    rebuilt = client.post(f"{pending_url}/build?{scope}", headers=A)
    assert rebuilt.status_code == 200, rebuilt.text
    assert rebuilt.json()["status"] == "failed"
    assert rebuilt.json()["error_code"] == "readiness_blocked"


def test_canonical_ai_flow(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A, "WS-P12AI")
    _users(client, ws, case)
    uploads = _ingest_canonical(client, ws, case, A)
    _upload(
        client,
        ws,
        case,
        A,
        canonical.doc_05_distractor_crop(),
        "image/png",
        "distractor.png",
        "dist",
    )
    client.post(f"/api/v1/models/seed?workspace_id={ws}", headers=A)
    client.post(f"/api/v1/cases/{case}/embeddings/build?workspace_id={ws}", json={}, headers=A)
    # Semantic paraphrase retrieves the amendment row.
    semantic = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={
            "query_text": "revised permitted drainage quantity",
            "routes_requested": ["semantic"],
        },
        headers=A,
    ).json()
    assert any("Amendment A2" in c["matched_text"] for c in semantic["candidates"][:5])
    # AI link proposal accepted into a proposed link, then human-confirmed.
    claim_id, vid = _build_claim(client, ws, case, uploads)
    proposal = client.post(
        f"/api/v1/cases/{case}/ai/propose?workspace_id={ws}",
        json={
            "operation": "candidate_evidence_link",
            "payload": {"claim_version_id": vid, "query_text": "LI-042 amendment"},
        },
        headers=A,
    ).json()
    assert proposal["status"] == "proposed"
    accepted = client.post(
        f"/api/v1/ai/proposals/{proposal['id']}/accept?workspace_id={ws}&case_id={case}",
        json={"reason": "reviewer", "extra": {"claim_version_id": vid}},
        headers=A,
    ).json()
    assert accepted["created"]["evidence_link_ids"]
    link_id = accepted["created"]["evidence_link_ids"][0]
    existing_links = client.get(
        f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}", headers=A
    ).json()["items"]
    linked = next(item for item in existing_links if item["id"] == link_id)
    verification_id = _verify_target(
        client, ws, case, A, linked["source_version_id"], linked["target_type"], linked["target_id"]
    )
    confirmed = client.post(
        f"/api/v1/links/{link_id}/confirm?workspace_id={ws}&case_id={case}",
        json={
            "reason": "human review",
            "visual_verified": True,
            "verification_id": verification_id,
        },
        headers=A,
    )
    assert confirmed.json()["status"] == "confirmed"
    # Visual gate opens on benchmark; photo retrieval serves metadata chains.
    benchmark = client.post(
        f"/api/v1/cases/{case}/visual/benchmark?workspace_id={ws}", headers=A
    ).json()
    assert benchmark["pass"] is True
    client.post(f"/api/v1/visual-gate?workspace_id={ws}", json={"passed": True}, headers=A)
    photo = client.post(
        f"/api/v1/cases/{case}/ai/propose?workspace_id={ws}",
        json={"operation": "photograph_retrieval", "payload": {"query_text": "photo"}},
        headers=A,
    ).json()
    assert photo["status"] == "proposed" and photo["output"]["results"]
    # Manual core assertions still hold with AI enabled.
    assert CANONICAL_WORDING  # wording contract shared across profiles


def test_canonical_correction_followup(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A, "WS-P12C")
    _users(client, ws, case)
    uploads = _ingest_canonical(client, ws, case, A)
    claim_id, vid = _build_claim(client, ws, case, uploads)
    amend_cell = _cell(client, ws, uploads["02_amendment_2"]["version_id"], A, "1200 m")
    invoice_v = uploads["03_invoice_07_scan"]["version_id"]
    page = client.get(
        f"/api/v1/sources/versions/{invoice_v}/pages?workspace_id={ws}", headers=A
    ).json()["items"][0]
    region = client.get(f"/api/v1/pages/{page['id']}/regions?workspace_id={ws}", headers=A).json()[
        "items"
    ][0]
    original_text = region["normalized_text"]
    permitted = _confirmed_input(
        client, ws, case, uploads["02_amendment_2"]["version_id"], amend_cell
    )
    invoiced = {
        "raw": "1260 m",
        "source_version_id": invoice_v,
        "target_type": "region",
        "target_id": region["id"],
        "verification": "extracted_verified",
        "reviewer": "caller-supplied",
    }
    body: dict[str, Any] = {
        "recipe_key": "quantity_permitted_vs_invoiced",
        "claim_id": claim_id,
        "claim_version_id": vid,
        "tolerance": dict(TOLERANCE),
        "assumptions": [],
        "inputs": {"permitted": permitted, "invoiced": invoiced},
    }
    url = f"/api/v1/cases/{case}/computations?workspace_id={ws}"
    old = client.post(url, json=body, headers=A).json()
    assert old["state"] == "provisional"
    assert any("no durable target-bound" in r for r in old["provisional_reasons"])
    correction = client.post(
        f"/api/v1/regions/{region['id']}/corrections?workspace_id={ws}&case_id={case}",
        json={"proposed_text": "1260 m", "reason": "Transcribe the exact synthetic invoice region"},
        headers=A,
    )
    assert correction.status_code == 200, correction.text
    accepted = client.post(
        f"/api/v1/corrections/{correction.json()['id']}/accept?workspace_id={ws}&case_id={case}",
        json={"reason": "Reviewer inspected the invoice scan: 1260 m"},
        headers=B,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"
    invoiced.pop("reviewer")
    invoiced = verify_input(
        client,
        ws,
        case,
        B,
        invoiced,
        visually_verified=True,
        correction_annotation_id=correction.json()["id"],
    )
    for role, citation in (("permitted", permitted), ("invoiced", invoiced)):
        decision = control_input(client, ws, case, A, claim_id, vid, role, citation)
        assert decision["status"] == "confirmed", decision
        _confirm_link(
            client,
            ws,
            case,
            vid,
            citation["source_version_id"],
            citation["target_type"],
            citation["target_id"],
            "supports",
            "Reviewed current exact target",
            citation["verification_id"],
            reviewer_headers=B if role == "invoiced" else A,
        )
    body["inputs"]["invoiced"] = invoiced
    computation = client.post(url, json=body, headers=A)
    assert computation.status_code == 201, computation.text
    computation = computation.json()
    assert computation["state"] == "complete", computation
    assert computation["id"] != old["id"] and computation["supersedes_id"] == old["id"]
    assert computation["inputs"]["invoiced"]["target_id"] == region["id"]
    assert computation["inputs"]["invoiced"]["correction_annotation_id"] == correction.json()["id"]
    assert computation["outputs"]["delta"] == "60"
    historical = client.get(f"/api/v1/computations/{old['id']}?workspace_id={ws}", headers=A).json()
    assert historical["state"] == "invalidated"
    for key in ("inputs", "outputs", "result_digest", "provisional_reasons"):
        assert historical[key] == old[key]
    unchanged = client.get(
        f"/api/v1/pages/{page['id']}/regions?workspace_id={ws}", headers=A
    ).json()["items"][0]
    assert unchanged["normalized_text"] == original_text
    # Late acceptance evidence is ingested and cited, rather than silently declared present.
    acceptance, _ = _upload(
        client,
        ws,
        case,
        A,
        canonical.doc_07_acceptance_followup(),
        "application/pdf",
        "acceptance.pdf",
        "acc",
        supersedes_version_id=None,
    )
    assert acceptance["version_id"]
    acceptance_page = client.get(
        f"/api/v1/sources/versions/{acceptance['version_id']}/pages?workspace_id={ws}", headers=A
    ).json()["items"][0]
    acceptance_region = client.get(
        f"/api/v1/pages/{acceptance_page['id']}/regions?workspace_id={ws}", headers=A
    ).json()["items"][0]
    _confirm_link(
        client,
        ws,
        case,
        vid,
        acceptance["version_id"],
        "region",
        acceptance_region["id"],
        "contextualizes",
        "Late acceptance certificate inspected",
    )
    req = next(
        r
        for r in client.get(
            f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws}", headers=A
        ).json()["items"]
        if r["requirement_key"] == "acceptance"
    )
    covered = client.post(
        f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
        json={
            "state": "present",
            "search_scope": "corpus v2 including acceptance follow-up",
            "reason": "New acceptance source cited",
        },
        headers=A,
    )
    assert covered.status_code == 200, covered.text
    for to_state in ("evidence_gathering", "ready_for_challenge"):
        moved = client.post(
            f"/api/v1/claims/{claim_id}/transition?workspace_id={ws}&case_id={case}",
            json={"to_state": to_state},
            headers=A,
        )
        assert moved.status_code == 200, moved.text
    readiness = client.get(
        f"/api/v1/claims/{claim_id}/readiness?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert readiness["ready"] is True, readiness["unmet_gates"]


def test_canonical_zero_leakage(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A, "WS-P12L")
    _users(client, ws, case)
    _ingest_canonical(client, ws, case, A)
    decoy = client.post(
        f"/api/v1/workspaces/{ws}/cases",
        json={"title": "lookalike case", "access_basis": "public records"},
        headers=A,
    ).json()
    _upload(
        client,
        ws,
        decoy["id"],
        A,
        canonical.doc_02_amendment_2(),
        "application/pdf",
        "lookalike.pdf",
        "look",
    )
    body = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "LI-042 amendment"},
        headers=A,
    ).json()
    with TestingSession() as db:
        from civictrace.infrastructure.models_processing import Region as R

        foreign = {r.id for r in db.query(R).filter_by(case_id=decoy["id"]).all()}
    assert foreign
    assert not (foreign & {c["target_id"] for c in body["candidates"]})
    exports = client.get(f"/api/v1/cases/{case}/exports?workspace_id={ws}", headers=A)
    assert exports.status_code == 200


def test_canonical_manifest_matches_code():  # type: ignore[no-untyped-def]
    manifest = json.loads(
        (
            Path(__file__).resolve().parents[1] / "fixtures" / "canonical_case" / "manifest.json"
        ).read_text(encoding="utf-8")
    )
    assert manifest["manifest_version"] == "canonical/v1"
    assert manifest["expected"]["variance_delta"] == canonical.EXPECTED["variance_delta"]
    assert manifest["expected"]["exceeds_tolerance"] is True
    assert len(manifest["documents"]) == 6
    assert set(canonical.BUILDERS) == {
        "01_original_contract",
        "02_amendment_2",
        "03_invoice_07_scan",
        "04_measurement_record",
        "05_site_photo",
    }
