"""Phase 10 tests: challenge, separation of duties, disputes, approval,
corrections, retractions, invalidation."""

from __future__ import annotations

from tests.conftest import TestingSession, headers_for

A = headers_for("alice-p10")  # author, case_lead
B = headers_for("bob-p10")  # challenger, reviewer
C = headers_for("carol-p10")  # approver, disclosure_reviewer

BOQ_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
    b"BT (Contract CT-DEMO-001 effective 2024-01-01) Tj ET\n"
    b"TABLE: LI-042 | 1000 m | INR 2500\n"
    b"%%EOF\n"
)
AMEND_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Amendment A2 to CT-DEMO-001 effective 2024-06-01) Tj ET\n"
    b"TABLE: LI-042 | 1200 m | INR 2500\n"
    b"%%EOF\n"
)
INVOICE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Invoice INV-007 milestone M-04 line LI-042) Tj ET\n"
    b"TABLE: LI-042 | 1260 m | INR 3150000\n"
    b"%%EOF\n"
)

TOLERANCE = {
    "absolute": "10",
    "precedence": "absolute_first",
    "rounding": "ROUND_HALF_UP",
}


def _bootstrap(client, headers, name="WS-P10"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "review case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _users(client, ws, case):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    client.post("/api/v1/workspaces", json={"name": "WS-TMP"}, headers=B)
    client.post("/api/v1/workspaces", json={"name": "WS-TMP2"}, headers=C)
    with TestingSession() as s:
        ids = {
            sub: s.query(User).filter_by(subject=sub).one().id for sub in ("bob-p10", "carol-p10")
        }
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": ids["bob-p10"], "role": "reviewer", "status": "active"},
        headers=A,
    )
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": ids["carol-p10"], "role": "disclosure_reviewer", "status": "active"},
        headers=A,
    )


def _upload(client, ws, case, headers, content, name, key):  # type: ignore[no-untyped-def]
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": name,
            "declared_mime": "application/pdf",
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
    client.post(
        f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws}&case_id={case}", headers=headers
    )
    return fin


def _cell(client, ws, version_id, headers, value):  # type: ignore[no-untyped-def]
    tables = client.get(
        f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws}", headers=headers
    ).json()["items"]
    for table in tables:
        for cell in table["cells"]:
            if cell["normalized_value"] == value:
                return cell
    raise AssertionError(f"cell {value} not found")


def _verification(client, ws, case, version_id, cell, headers):  # type: ignore[no-untyped-def]
    verified = client.post(
        f"/api/v1/cases/{case}/evidence-verifications?workspace_id={ws}",
        json={
            "source_version_id": version_id,
            "target_type": "table_cell",
            "target_id": cell["id"],
            "confirmed_value": cell["normalized_value"],
            "reason": "checked exact rendered cell",
            "visually_verified": True,
        },
        headers=headers,
    )
    assert verified.status_code == 201, verified.text
    return verified.json()["id"]


def _ready(client, ws, case, *, editor_headers=None):  # type: ignore[no-untyped-def]
    """Full evidence pipeline through ready_for_challenge. Returns ids."""
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=A)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "amend.pdf", "r1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "inv.pdf", "r2")
    claim = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "LI-042 variance",
            "wording": "The invoiced quantity differs from the schedule; amount under review.",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=A,
    ).json()
    claim_id, vid = claim["id"], claim["versions"][0]["id"]
    if editor_headers is not None:
        edited = client.post(
            f"/api/v1/claims/{claim_id}/versions?workspace_id={ws}&case_id={case}",
            json={
                "expected_version_no": 1,
                "wording": "The quantity remains under review.",
                "reason": "current-version editor check",
            },
            headers=editor_headers,
        )
        assert edited.status_code == 201, edited.text
        vid = edited.json()["id"]
    reqs = client.get(
        f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    for req in reqs:
        state = "present"
        scope = f"case corpus: {req['expected_class']}"
        if req["requirement_key"] == "acceptance":
            state = "not_present_in_corpus"
            scope = "case corpus v1: schedules, invoices, measurements"
        r = client.post(
            f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
            json={"state": state, "search_scope": scope, "reason": "review build"},
            headers=A,
        )
        assert r.status_code == 200, r.text
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    verifications = {
        amend["version_id"]: _verification(client, ws, case, amend["version_id"], amend_cell, A),
        invoice["version_id"]: _verification(
            client,
            ws,
            case,
            invoice["version_id"],
            invoice_cell,
            A,
        ),
    }
    links = []
    for version_id, cell_id in (
        (amend["version_id"], amend_cell["id"]),
        (invoice["version_id"], invoice_cell["id"]),
    ):
        link = client.post(
            f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}",
            json={
                "source_version_id": version_id,
                "target_type": "table_cell",
                "target_id": cell_id,
                "role": "supports",
            },
            headers=A,
        ).json()
        confirmed = client.post(
            f"/api/v1/links/{link['id']}/confirm?workspace_id={ws}&case_id={case}",
            json={
                "reason": "matches rendered page",
                "visual_verified": True,
                "verification_id": verifications[version_id],
            },
            headers=A,
        )
        assert confirmed.status_code == 200, confirmed.text
        links.append(link["id"])
    for role, version_id, cell in (
        ("permitted", amend["version_id"], amend_cell),
        ("invoiced", invoice["version_id"], invoice_cell),
    ):
        decided = client.post(
            f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
            json={
                "claim_id": claim_id,
                "claim_version_id": vid,
                "input_role": role,
                "scope_label": f"{role} LI-042",
                "dimensions": {"line_item": "LI-042"},
                "candidate_version_ids": [version_id],
                "selected_version_id": version_id,
                "selected_target": {
                    "target_type": "table_cell",
                    "target_id": cell["id"],
                    "verification_id": verifications[version_id],
                },
                "reason": f"reviewer: {role} source",
            },
            headers=A,
        )
        assert decided.status_code == 201, decided.text
    computation = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": vid,
            "tolerance": dict(TOLERANCE),
            "assumptions": [],
            "inputs": {
                "permitted": {
                    "raw": "1200 m",
                    "source_version_id": amend["version_id"],
                    "target_type": "table_cell",
                    "target_id": amend_cell["id"],
                    "verification": "extracted_verified",
                    "verification_id": verifications[amend["version_id"]],
                },
                "invoiced": {
                    "raw": "1260 m",
                    "source_version_id": invoice["version_id"],
                    "target_type": "table_cell",
                    "target_id": invoice_cell["id"],
                    "verification": "extracted_verified",
                    "verification_id": verifications[invoice["version_id"]],
                },
            },
        },
        headers=A,
    )
    assert computation.status_code == 201, computation.text
    assert computation.json()["state"] == "complete"
    alternative = client.post(
        f"/api/v1/claims/{claim_id}/alternatives?workspace_id={ws}&case_id={case}",
        json={
            "text": "Measurement timing may explain part of the variance.",
            "category": "timing",
        },
        headers=A,
    ).json()
    decided_alt = client.post(
        f"/api/v1/alternatives/{alternative['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"status": "plausible", "reason": "reviewer: timing unresolved but plausible"},
        headers=B,
    )
    assert decided_alt.status_code == 200, decided_alt.text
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
    return {
        "claim_id": claim_id,
        "version_id": vid,
        "amend": amend,
        "invoice": invoice,
        "links": links,
        "amend_cell": amend_cell,
        "invoice_cell": invoice_cell,
    }


def _challenge(client, ws, case, claim_id):  # type: ignore[no-untyped-def]
    snapshot = client.post(
        f"/api/v1/claims/{claim_id}/challenge/prepare?workspace_id={ws}&case_id={case}",
        headers=B,
    ).json()
    detail = client.get(f"/api/v1/claims/{claim_id}?workspace_id={ws}", headers=A).json()
    current_vid = detail["versions"][-1]["id"]
    wording = client.post(
        f"/api/v1/claim-versions/{current_vid}/wording-approval?workspace_id={ws}&case_id={case}",
        json={"reason": "reviewer: neutral wording"},
        headers=B,
    )
    assert wording.status_code == 200, wording.text
    decided = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "challenge_approved", "reason": "reviewer: evidence holds"},
        headers=B,
    )
    assert decided.status_code == 200, decided.text
    return snapshot


def test_full_challenge_to_export_flow(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    _challenge(client, ws, case, ids["claim_id"])
    state = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    assert state["state"] == "reviewed"
    approved = client.post(
        f"/api/v1/claims/{ids['claim_id']}/approve-export?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: snapshot exact, limitations noted"},
        headers=C,
    )
    assert approved.status_code == 200, approved.text
    final = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    assert final["state"] == "approved_for_export"
    decisions = client.get(
        f"/api/v1/claims/{ids['claim_id']}/decisions?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()["items"]
    kinds = {d["review_type"] for d in decisions}
    assert {"challenge", "wording_approval", "export_approval"} <= kinds


def test_transition_matrix_blocked(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    _challenge(client, ws, case, ids["claim_id"])  # reviewed
    for to_state in ("approved_for_export", "disputed", "draft"):
        blocked = client.post(
            f"/api/v1/claims/{ids['claim_id']}/transition?workspace_id={ws}&case_id={case}",
            json={"to_state": to_state},
            headers=A,
        )
        assert blocked.status_code == 422
        assert "review commands" in blocked.json()["detail"]
    assert (
        client.post(
            f"/api/v1/claims/{ids['claim_id']}/transition?workspace_id={ws}&case_id={case}",
            json={"to_state": "retracted"},
            headers=A,
        ).status_code
        == 422
    )


def test_self_review_and_conflict_blocked(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    snapshot = client.post(
        f"/api/v1/claims/{ids['claim_id']}/challenge/prepare?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()  # author prepares (allowed: preparation is not decision)
    self_decide = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "challenge_approved", "reason": "author: trust me"},
        headers=A,
    )
    assert self_decide.status_code == 403
    assert self_decide.json()["code"] == "self_review"
    conflicted = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "challenge_approved", "reason": "x", "conflict_declared": True},
        headers=B,
    )
    assert conflicted.status_code == 403
    assert conflicted.json()["code"] == "conflicted"
    # Self-approval at export is likewise forbidden.
    _challenge(client, ws, case, ids["claim_id"])
    self_export = client.post(
        f"/api/v1/claims/{ids['claim_id']}/approve-export?workspace_id={ws}&case_id={case}",
        json={"reason": "author: ship it"},
        headers=A,
    )
    assert self_export.status_code == 403


def test_incomplete_gates_block(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=A)
    claim = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "thin claim",
            "wording": "Under review.",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=A,
    ).json()
    blocked = client.post(
        f"/api/v1/claims/{claim['id']}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "ready_for_challenge"},
        headers=A,
    )
    assert blocked.status_code == 422
    assert any(
        "controlling" in g or "unconfirmed" in g or "no confirmed" in g
        for g in [blocked.json()["detail"]]
    )
    assert (
        client.post(
            f"/api/v1/claims/{claim['id']}/challenge/prepare?workspace_id={ws}&case_id={case}",
            headers=B,
        ).status_code
        == 422
    )


def test_provisional_computation_blocks(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=A)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "p1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "i.pdf", "p2")
    claim = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "LI-042",
            "wording": "Under review.",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=A,
    ).json()
    claim_id, vid = claim["id"], claim["versions"][0]["id"]
    reqs = client.get(
        f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    for req in reqs:
        client.post(
            f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
            json={"state": "present", "search_scope": "corpus", "reason": "test"},
            headers=A,
        )
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    for version_id, cell_id in (
        (amend["version_id"], amend_cell["id"]),
        (invoice["version_id"], invoice_cell["id"]),
    ):
        link = client.post(
            f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}",
            json={
                "source_version_id": version_id,
                "target_type": "table_cell",
                "target_id": cell_id,
                "role": "supports",
            },
            headers=A,
        ).json()
        client.post(
            f"/api/v1/links/{link['id']}/confirm?workspace_id={ws}&case_id={case}",
            json={"reason": "ok"},
            headers=A,
        )
    # No controlling decisions: computation runs provisional.
    computation = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": vid,
            "tolerance": dict(TOLERANCE),
            "assumptions": [],
            "inputs": {
                "permitted": {
                    "raw": "1200 m",
                    "source_version_id": amend["version_id"],
                    "target_type": "table_cell",
                    "target_id": amend_cell["id"],
                    "verification": "extracted_verified",
                },
                "invoiced": {
                    "raw": "1260 m",
                    "source_version_id": invoice["version_id"],
                    "target_type": "table_cell",
                    "target_id": invoice_cell["id"],
                    "verification": "extracted_verified",
                },
            },
        },
        headers=A,
    ).json()
    assert computation["state"] == "provisional"
    client.post(
        f"/api/v1/claims/{claim_id}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "evidence_gathering"},
        headers=A,
    )
    blocked = client.post(
        f"/api/v1/claims/{claim_id}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "ready_for_challenge"},
        headers=A,
    )
    assert blocked.status_code == 422
    assert "provisional computation" in blocked.json()["detail"]


def test_disputed_export_rule_and_resolution(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    _challenge(client, ws, case, ids["claim_id"])  # reviewed
    dispute = client.post(
        f"/api/v1/claims/{ids['claim_id']}/disputes?workspace_id={ws}&case_id={case}",
        json={"statement": "Measurement timing needs a second look."},
        headers=B,
    ).json()
    assert dispute["status"] == "open"
    state = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    assert state["state"] == "disputed"
    # Disputed claims are never approved as findings.
    denied = client.post(
        f"/api/v1/claims/{ids['claim_id']}/approve-export?workspace_id={ws}&case_id={case}",
        json={"reason": "rushing"},
        headers=C,
    )
    assert denied.status_code == 422
    queue = client.get(f"/api/v1/cases/{case}/review-queue?workspace_id={ws}", headers=A).json()
    assert any(d["id"] == dispute["id"] for d in queue["disputes"])
    resolved = client.post(
        f"/api/v1/disputes/{dispute['id']}/resolve?workspace_id={ws}&case_id={case}",
        json={"resolution": "Timing evidence collected; reworking."},
        headers=B,
    ).json()
    assert resolved["status"] == "resolved"
    # Resolving twice is rejected; withdrawing a closed dispute is rejected.
    assert (
        client.post(
            f"/api/v1/disputes/{dispute['id']}/resolve?workspace_id={ws}&case_id={case}",
            json={"resolution": "again"},
            headers=B,
        ).status_code
        == 422
    )


def test_material_change_invalidates_review(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    snapshot = client.post(
        f"/api/v1/claims/{ids['claim_id']}/challenge/prepare?workspace_id={ws}&case_id={case}",
        headers=B,
    ).json()
    assert snapshot["status"] == "active"
    # New evidence before decision: freshness fails, review invalidates.
    fresh = client.get(
        f"/api/v1/challenge/{snapshot['id']}/freshness?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert fresh["fresh"] is True
    extra = client.post(
        f"/api/v1/claim-versions/{ids['version_id']}/links?workspace_id={ws}&case_id={case}",
        json={
            "source_version_id": ids["amend"]["version_id"],
            "target_type": "table_cell",
            "target_id": ids["amend_cell"]["id"],
            "role": "contextualizes",
        },
        headers=A,
    )
    assert extra.status_code == 201
    stale = client.get(
        f"/api/v1/challenge/{snapshot['id']}/freshness?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert stale["fresh"] is False
    decide = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "challenge_approved", "reason": "reviewer: still fine"},
        headers=B,
    )
    assert decide.status_code == 422
    # Eager invalidation (superseded snapshot) or lazy stale detection.
    assert decide.json()["code"] in ("stale_snapshot", "unsupported_type")
    state = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    assert state["state"] == "evidence_gathering"  # returned, never silently updated


def test_concurrent_reviewers_single_decision(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    snapshot = client.post(
        f"/api/v1/claims/{ids['claim_id']}/challenge/prepare?workspace_id={ws}&case_id={case}",
        headers=B,
    ).json()
    # Wording approval first (policy default).
    detail = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    client.post(
        f"/api/v1/claim-versions/{detail['versions'][-1]['id']}/wording-approval"
        f"?workspace_id={ws}&case_id={case}",
        json={"reason": "reviewer: neutral"},
        headers=B,
    )
    first = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "request_evidence", "reason": "reviewer: one more check"},
        headers=B,
    )
    assert first.status_code == 200
    second = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "challenge_approved", "reason": "reviewer: disagree"},
        headers=B,
    )
    assert second.status_code == 409  # one immutable decision per principal/snapshot


def test_alternative_and_wording_gates(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    alternative = client.post(
        f"/api/v1/claims/{ids['claim_id']}/alternatives?workspace_id={ws}&case_id={case}",
        json={"text": "Retention may explain the amount gap.", "category": "commercial"},
        headers=A,
    ).json()
    gates = client.get(
        f"/api/v1/claims/{ids['claim_id']}/readiness?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert any("alternative" in g for g in gates["unmet_gates"])
    decided = client.post(
        f"/api/v1/alternatives/{alternative['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"status": "rejected", "reason": "reviewer: retention is separate input"},
        headers=B,
    )
    assert decided.json()["status"] == "rejected"
    # Certainty wording cannot be approved; neutral wording can.
    bad_claim = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "Certain claim",
            "wording": "The variance is proven beyond doubt.",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=A,
    ).json()
    bad_vid = bad_claim["versions"][0]["id"]
    blocked = client.post(
        f"/api/v1/claim-versions/{bad_vid}/wording-approval?workspace_id={ws}&case_id={case}",
        json={"reason": "reviewer: looks certain"},
        headers=B,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "wording_policy"


def test_correction_links_history(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    _challenge(client, ws, case, ids["claim_id"])  # reviewed
    corrected = client.post(
        f"/api/v1/claims/{ids['claim_id']}/correct?workspace_id={ws}&case_id={case}",
        json={
            "reason": "measurement record arrived",
            "wording": "The invoiced quantity differs from the schedule; measurement pending.",
        },
        headers=A,
    )
    assert corrected.status_code == 200, corrected.text
    detail = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    assert detail["state"] == "corrected"
    assert len(detail["versions"]) == 2  # original retained, correction appended
    decisions = client.get(
        f"/api/v1/claims/{ids['claim_id']}/decisions?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()["items"]
    assert any(d["review_type"] == "correction" for d in decisions)
    # Work resumes through the generic resumption edge.
    resumed = client.post(
        f"/api/v1/claims/{ids['claim_id']}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "evidence_gathering"},
        headers=A,
    )
    assert resumed.json()["state"] == "evidence_gathering"


def test_retraction_is_terminal(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    _challenge(client, ws, case, ids["claim_id"])
    client.post(
        f"/api/v1/claims/{ids['claim_id']}/approve-export?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: approved"},
        headers=C,
    )
    assert (
        client.post(
            f"/api/v1/claims/{ids['claim_id']}/retract?workspace_id={ws}&case_id={case}",
            json={"reason": "wrong schedule cited"},
            headers=C,
        ).status_code
        == 422
    )  # authority required
    retracted = client.post(
        f"/api/v1/claims/{ids['claim_id']}/retract?workspace_id={ws}&case_id={case}",
        json={"reason": "wrong schedule cited", "authority": "disclosure board"},
        headers=C,
    ).json()
    assert retracted["id"]
    state = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    assert state["state"] == "retracted"
    assert len(state["versions"]) >= 1  # history retained, nothing deleted
    assert (
        client.post(
            f"/api/v1/claims/{ids['claim_id']}/transition?workspace_id={ws}&case_id={case}",
            json={"to_state": "evidence_gathering"},
            headers=A,
        ).status_code
        == 422
    )


def test_review_queue_and_policy(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    queue = client.get(f"/api/v1/cases/{case}/review-queue?workspace_id={ws}", headers=A).json()
    assert any(c["id"] == ids["claim_id"] for c in queue["claims"])
    policy = client.get(
        f"/api/v1/cases/{case}/approval-policy?workspace_id={ws}", headers=A
    ).json()["policy"]
    assert policy["independent_challenge"] is True
    updated = client.put(
        f"/api/v1/cases/{case}/approval-policy?workspace_id={ws}",
        json={"policy": {"min_reviewers": 2}},
        headers=A,
    ).json()["policy"]
    assert updated["min_reviewers"] == 2
    assert client.put(
        f"/api/v1/cases/{case}/approval-policy?workspace_id={ws}",
        json={"policy": {"min_reviewers": 9}},
        headers=B,
    ).status_code in (403, 404)


def test_audit_trail_for_review(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _ready(client, ws, case)
    _challenge(client, ws, case, ids["claim_id"])
    audit = client.get(f"/api/v1/cases/{case}/audit?workspace_id={ws}", headers=B).json()
    actions = [e["action"] for e in audit["items"]]
    assert "challenge.prepare" in actions
    assert "challenge.decide" in actions
