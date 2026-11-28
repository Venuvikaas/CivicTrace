"""Phase 4 tests: templates/packs, claims/versions, coverage ledger,
records/assignments, manual citations, readiness gates."""

from __future__ import annotations

import pytest

from tests.conftest import TestingSession, headers_for
from tests.evidence_fixtures import verify_input

pytestmark = pytest.mark.usefixtures("store_dir")

A = headers_for("alice-p4")
B = headers_for("bob-p4")

DIGITAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
    b"BT (Drainage channel lining LI-042) Tj ET\n"
    b"TABLE: LI-042 | 1200 m | INR 2500\n"
    b"%%EOF\n"
)
SCAN_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

ASSERTION = {
    "line_item_ref": "LI-042",
    "permitted_quantity": "1200 m",
    "invoiced_quantity": "1260 m",
    "unit": "m",
}


def _bootstrap(client, headers):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": "WS-P4"}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "claims case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _seed(client, ws, headers):  # type: ignore[no-untyped-def]
    r = client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _upload(client, ws, case, headers, content, mime, name="f.pdf", key="k"):  # type: ignore[no-untyped-def]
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
        json={},
        headers=headers,
    ).json()
    run = client.post(
        f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws}&case_id={case}", headers=headers
    ).json()
    return fin, run


def _claim(client, ws, case, headers, template="quantity-variance-v1"):  # type: ignore[no-untyped-def]
    r = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": template,
            "title": "LI-042 variance",
            "wording": "The invoiced quantity differs from the schedule by an amount under review.",
            "assertion": ASSERTION,
            "scope": "M-04 / LI-042",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _regions(client, ws, version_id, headers):  # type: ignore[no-untyped-def]
    pages = client.get(
        f"/api/v1/sources/versions/{version_id}/pages?workspace_id={ws}", headers=headers
    ).json()["items"]
    regions = client.get(
        f"/api/v1/pages/{pages[0]['id']}/regions?workspace_id={ws}", headers=headers
    ).json()["items"]
    tables = client.get(
        f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws}", headers=headers
    ).json()["items"]
    cells = tables[0]["cells"] if tables else []
    return regions, cells


def test_pack_seed_deterministic_four_templates(client):  # type: ignore[no-untyped-def]
    ws, _ = _bootstrap(client, A)
    first = _seed(client, ws, A)
    second = _seed(client, ws, A)
    assert first["id"] == second["id"]  # no duplicates on reload
    assert first["signature"] == "dev-unsigned"  # activation recorded honestly
    packs = client.get(f"/api/v1/packs?workspace_id={ws}", headers=A).json()["items"]
    assert packs[0]["authority"] and packs[0]["limitations"]
    assert "Non-legal" in packs[0]["authority"] or "not" in packs[0]["authority"].lower()
    templates = client.get(f"/api/v1/templates?workspace_id={ws}", headers=A).json()["items"]
    keys = {t["template_key"] for t in templates}
    assert keys == {
        "quantity-variance-v1",
        "payment-support-v1",
        "milestone-timing-v1",
        "evidence-completeness-v1",
    }
    qv = next(t for t in templates if t["claim_type"] == "quantity_variance")
    assert qv["recipe_refs"] == ["quantity_permitted_vs_invoiced"]
    assert "supports" in qv["valid_roles"] and qv["review_policy"]


def test_claim_create_builds_requirements_and_coverage(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    assert claim["state"] == "draft" and claim["version_no"] == 1
    reqs = client.get(
        f"/api/v1/claims/{claim['id']}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    assert len(reqs) == 6  # template evidence classes
    assert all(r["coverage"]["state"] == "not_searched" for r in reqs)
    assert any(r["required"] for r in reqs)


def test_invalid_assertion_and_wording_policy(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    bad = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "x",
            "wording": "neutral",
            "assertion": {"line_item_ref": "LI-042"},
        },
        headers=A,
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_assertion"
    accusing = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "fraud found",
            "wording": "neutral",
            "assertion": ASSERTION,
        },
        headers=A,
    )
    assert accusing.status_code == 422 and accusing.json()["code"] == "wording_policy"


def test_template_adaptation_appends_version_and_requirements(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    before = client.get(
        f"/api/v1/claims/{claim['id']}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    # Unknown template and reasonless adaptation are rejected.
    assert (
        client.post(
            f"/api/v1/claims/{claim['id']}/adapt?workspace_id={ws}&case_id={case}",
            json={"template_key": "nope-v1", "reason": "why"},
            headers=A,
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/claims/{claim['id']}/adapt?workspace_id={ws}&case_id={case}",
            json={"template_key": "payment-support-v1", "reason": "  "},
            headers=A,
        ).status_code
        == 422
    )
    adapted = client.post(
        f"/api/v1/claims/{claim['id']}/adapt?workspace_id={ws}&case_id={case}",
        json={"template_key": "payment-support-v1", "reason": "reviewer: scope is payment"},
        headers=A,
    )
    assert adapted.status_code == 200, adapted.text
    assert adapted.json()["version_no"] == 2
    detail = client.get(f"/api/v1/claims/{claim['id']}?workspace_id={ws}", headers=A).json()
    assert len(detail["versions"]) == 2  # old wording preserved
    assert "adapt to payment-support-v1" in detail["versions"][1]["reason"]
    after = client.get(
        f"/api/v1/claims/{claim['id']}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    assert len(after) > len(before)  # new classes added, none deleted


def test_stale_edits_conflict_and_versions_preserved(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    stale = client.post(
        f"/api/v1/claims/{claim['id']}/versions?workspace_id={ws}&case_id={case}",
        json={"expected_version_no": 99, "wording": "late edit", "reason": "oops"},
        headers=A,
    )
    assert stale.status_code == 409 and stale.json()["code"] == "version_conflict"
    ok = client.post(
        f"/api/v1/claims/{claim['id']}/versions?workspace_id={ws}&case_id={case}",
        json={
            "expected_version_no": 1,
            "wording": "Revised neutral wording.",
            "reason": "reviewer feedback",
        },
        headers=A,
    )
    assert ok.json()["version_no"] == 2
    detail = client.get(f"/api/v1/claims/{claim['id']}?workspace_id={ws}", headers=A).json()
    assert [v["wording"] for v in detail["versions"]][0] != "Revised neutral wording."


def test_coverage_vocabulary_and_history(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    reqs = client.get(
        f"/api/v1/claims/{claim['id']}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    rid = reqs[0]["id"]
    url = f"/api/v1/requirements/{rid}/coverage?workspace_id={ws}&case_id={case}"
    assert client.post(url, json={"state": "bogus"}, headers=A).status_code == 422
    # not_present_in_corpus requires a recorded search scope.
    assert (
        client.post(
            url, json={"state": "not_present_in_corpus", "reason": "looked"}, headers=A
        ).status_code
        == 422
    )
    ok = client.post(
        url,
        json={
            "state": "not_present_in_corpus",
            "search_scope": "case corpus v1: schedules, invoices, measurements",
            "reason": "declared search complete",
        },
        headers=A,
    )
    assert ok.json()["state"] == "not_present_in_corpus"
    hist = client.get(
        f"/api/v1/requirements/{rid}/coverage/history?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()["items"]
    assert hist[0] == {
        "from": "not_searched",
        "to": "not_present_in_corpus",
        "actor": hist[0]["actor"],
        "reason": "declared search complete",
    }


def test_pending_request_needs_records_request(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    reqs = client.get(
        f"/api/v1/claims/{claim['id']}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    rid = reqs[0]["id"]
    url = f"/api/v1/requirements/{rid}/coverage?workspace_id={ws}&case_id={case}"
    assert client.post(url, json={"state": "pending_request"}, headers=A).status_code == 422
    rr = client.post(
        f"/api/v1/claims/{claim['id']}/records-requests?workspace_id={ws}&case_id={case}",
        json={
            "title": "Request acceptance certificate",
            "requirement_id": rid,
            "assignee": "records-team",
        },
        headers=A,
    ).json()
    ok = client.post(
        url,
        json={"state": "pending_request", "request_id": rr["id"], "reason": "awaiting records"},
        headers=A,
    )
    assert ok.json()["state"] == "pending_request"
    resolved = client.post(
        f"/api/v1/records-requests/{rr['id']}/resolve?workspace_id={ws}&case_id={case}",
        json={"fulfilled": True},
        headers=A,
    ).json()
    assert resolved["status"] == "fulfilled"
    again = client.post(
        f"/api/v1/records-requests/{rr['id']}/resolve?workspace_id={ws}&case_id={case}",
        json={"fulfilled": True},
        headers=A,
    )
    assert again.status_code == 422


def test_manual_region_cell_and_metadata_citations(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    fin, _ = _upload(client, ws, case, A, DIGITAL_PDF, "application/pdf", "c.pdf", "cite")
    claim = _claim(client, ws, case, A)
    vid = claim["versions"][0]["id"]
    regions, cells = _regions(client, ws, fin["version_id"], A)
    assert regions and cells
    base = f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}"
    region_link = client.post(
        base,
        json={
            "source_version_id": fin["version_id"],
            "target_type": "region",
            "target_id": regions[0]["id"],
            "role": "supports",
        },
        headers=A,
    )
    assert region_link.status_code == 201, region_link.text
    cell_link = client.post(
        base,
        json={
            "source_version_id": fin["version_id"],
            "target_type": "table_cell",
            "target_id": cells[0]["id"],
            "role": "supports",
        },
        headers=A,
    )
    assert cell_link.status_code == 201, cell_link.text
    meta_link = client.post(
        base,
        json={
            "source_version_id": fin["version_id"],
            "target_type": "metadata_field",
            "target_id": "asserted_effective_date",
            "role": "contextualizes",
        },
        headers=A,
    )
    assert meta_link.status_code == 201, meta_link.text
    # Wrong source version, foreign target, bad role are rejected.
    assert (
        client.post(
            base,
            json={
                "source_version_id": "00000000-0000-0000-0000-000000000000",
                "target_type": "region",
                "target_id": regions[0]["id"],
                "role": "supports",
            },
            headers=A,
        ).status_code
        == 422
    )
    assert (
        client.post(
            base,
            json={
                "source_version_id": fin["version_id"],
                "target_type": "region",
                "target_id": "00000000-0000-0000-0000-000000000000",
                "role": "supports",
            },
            headers=A,
        ).status_code
        == 422
    )
    assert (
        client.post(
            base,
            json={
                "source_version_id": fin["version_id"],
                "target_type": "region",
                "target_id": regions[0]["id"],
                "role": "proves",
            },
            headers=A,
        ).status_code
        == 422
    )


def test_confirm_reject_and_low_confidence_gate(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    fin, _ = _upload(client, ws, case, A, DIGITAL_PDF, "application/pdf", "d.pdf", "conf")
    claim = _claim(client, ws, case, A)
    vid = claim["versions"][0]["id"]
    regions, _ = _regions(client, ws, fin["version_id"], A)
    mk = f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}"
    l1 = client.post(
        mk,
        json={
            "source_version_id": fin["version_id"],
            "target_type": "region",
            "target_id": regions[0]["id"],
            "role": "supports",
        },
        headers=A,
    ).json()
    l2 = client.post(
        mk,
        json={
            "source_version_id": fin["version_id"],
            "target_type": "region",
            "target_id": regions[0]["id"],
            "role": "contextualizes",
        },
        headers=A,
    ).json()
    proof = verify_input(
        client,
        ws,
        case,
        A,
        {
            "source_version_id": fin["version_id"],
            "target_type": "region",
            "target_id": regions[0]["id"],
            "raw": regions[0]["raw_text"],
        },
        visually_verified=True,
    )
    confirmed = client.post(
        f"/api/v1/links/{l1['id']}/confirm?workspace_id={ws}&case_id={case}",
        json={
            "reason": "matches rendered page",
            "verification_id": proof["verification_id"],
            "visual_verified": True,
        },
        headers=A,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "confirmed"
    assert (
        client.post(
            f"/api/v1/links/{l1['id']}/confirm?workspace_id={ws}&case_id={case}",
            json={"reason": "twice"},
            headers=A,
        ).status_code
        == 409
    )
    rejected = client.post(
        f"/api/v1/links/{l2['id']}/reject?workspace_id={ws}&case_id={case}",
        json={"reason": "duplicate citation"},
        headers=A,
    )
    assert rejected.json()["status"] == "rejected"

    # Low-confidence scan region: a caller flag alone cannot confirm evidence.
    scan = SCAN_PDF.replace(b"%%EOF", b"TABLE: LI-042 | 1200 m\n%%EOF")
    sfin, _ = _upload(client, ws, case, A, scan, "application/pdf", "s.pdf", "low")
    sregions, _ = _regions(client, ws, sfin["version_id"], A)
    assert sregions[0]["needs_visual_verification"] is True
    low = client.post(
        mk,
        json={
            "source_version_id": sfin["version_id"],
            "target_type": "region",
            "target_id": sregions[0]["id"],
            "role": "supports",
        },
        headers=A,
    ).json()
    blocked = client.post(
        f"/api/v1/links/{low['id']}/confirm?workspace_id={ws}&case_id={case}",
        json={"reason": "looks fine"},
        headers=A,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "visual_verification_required"
    flag_only = client.post(
        f"/api/v1/links/{low['id']}/confirm?workspace_id={ws}&case_id={case}",
        json={"reason": "visually checked against scan", "visual_verified": True},
        headers=A,
    )
    assert flag_only.status_code == 422
    assert flag_only.json()["code"] == "visual_verification_required"
    # The heuristic OCR region is blank: transcribe and accept it before value verification.
    correction = client.post(
        f"/api/v1/regions/{sregions[0]['id']}/corrections?workspace_id={ws}&case_id={case}",
        json={"proposed_text": "1200 m", "reason": "Transcribed synthetic scan quantity"},
        headers=A,
    )
    assert correction.status_code == 200, correction.text
    accepted = client.post(
        f"/api/v1/corrections/{correction.json()['id']}/accept?workspace_id={ws}&case_id={case}",
        json={"reason": "Checked against synthetic source quantity"},
        headers=A,
    )
    assert accepted.status_code == 200, accepted.text
    citation = verify_input(
        client,
        ws,
        case,
        A,
        {
            "source_version_id": sfin["version_id"],
            "target_type": "region",
            "target_id": sregions[0]["id"],
            "raw": "1200 m",
        },
        visually_verified=True,
        correction_annotation_id=correction.json()["id"],
    )
    verified = client.post(
        f"/api/v1/links/{low['id']}/confirm?workspace_id={ws}&case_id={case}",
        json={
            "reason": "visually checked against scan",
            "visual_verified": True,
            "verification_id": citation["verification_id"],
        },
        headers=A,
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["status"] == "confirmed"


def test_readiness_gates_block_challenge(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    readiness = client.get(
        f"/api/v1/claims/{claim['id']}/readiness?workspace_id={ws}&case_id={case}", headers=A
    ).json()
    assert readiness["ready"] is False
    # Full Phase 10 validator: draft state, unsearched requirements, no links.
    assert any("draft" in g for g in readiness["unmet_gates"])
    assert any("unconfirmed" in g or "no confirmed" in g for g in readiness["unmet_gates"])
    blocked = client.post(
        f"/api/v1/claims/{claim['id']}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "ready_for_challenge"},
        headers=A,
    )
    assert blocked.status_code == 422
    assert "unmet gates" in blocked.json()["detail"]
    ok = client.post(
        f"/api/v1/claims/{claim['id']}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "evidence_gathering"},
        headers=A,
    )
    assert ok.json()["state"] == "evidence_gathering"


def test_role_matrix_and_assignments_comments(client):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    ws, case = _bootstrap(client, A)
    _seed(client, ws, A)
    claim = _claim(client, ws, case, A)
    # Touch the API as Bob first so the fake-OIDC user row exists.
    client.post("/api/v1/workspaces", json={"name": "WS-BOB"}, headers=B)
    with TestingSession() as s:
        bob = s.query(User).filter_by(subject="bob-p4").one()
        bob_id = bob.id
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": bob_id, "role": "viewer", "status": "active"},
        headers=A,
    )
    # Viewer reads but cannot create claims or propose links.
    assert (
        client.get(f"/api/v1/cases/{case}/claims?workspace_id={ws}", headers=B).status_code == 200
    )
    assert (
        client.post(
            f"/api/v1/cases/{case}/claims?workspace_id={ws}",
            json={
                "template_key": "quantity-variance-v1",
                "title": "t",
                "wording": "w",
                "assertion": ASSERTION,
            },
            headers=B,
        ).status_code
        == 403
    )
    # Outsider sees nothing.
    assert (
        client.get(
            f"/api/v1/claims/{claim['id']}?workspace_id={ws}", headers=headers_for("stranger-p4")
        ).status_code
        == 404
    )
    # Assignments + comments round-trip.
    assignment = client.post(
        f"/api/v1/claims/{claim['id']}/assignments?workspace_id={ws}&case_id={case}",
        json={"target_type": "claim", "assignee": "reviewer-1"},
        headers=A,
    ).json()
    assert assignment["status"] == "open"
    listed = client.get(
        f"/api/v1/claims/{claim['id']}/assignments?workspace_id={ws}", headers=A
    ).json()
    assert len(listed["items"]) == 1
    comment = client.post(
        f"/api/v1/claims/{claim['id']}/comments?workspace_id={ws}&case_id={case}",
        json={"body": "Awaiting measurement record."},
        headers=A,
    )
    assert comment.status_code == 201
    comments = client.get(
        f"/api/v1/claims/{claim['id']}/comments?workspace_id={ws}", headers=A
    ).json()
    assert comments["items"][0]["body"] == "Awaiting measurement record."
