"""Release-gap security suite (Phase-12 task T7): app-level authorization.

Proves the authorization boundary at the HTTP layer with real principals,
real workspaces/cases, and real capabilities — complementing scripts/
security.py, which only scans dependencies and code. Every case here
exercises cross-principal or cross-scope abuse through public endpoints:

- callers with no membership get no data (fail closed, never empty
  success; exercised as an anonymous fake-mode principal — the real OIDC
  401 path requires a live issuer and is untested);
- cross-workspace reads do not leak claim data (404, never the record);
- cross-case evidence citations of a real foreign-case source version are
  rejected (source_version_mismatch) with no link created;
- capabilities gate export/redaction actions per role (403, never applied);
- claim lifecycle states cannot be jumped directly (review commands own
  all consequential transitions);
- missing packages/downloads fail as not-found, never as empty success.
"""

from __future__ import annotations

from tests.conftest import TestingSession, headers_for

A = headers_for("alice-sec")  # case_lead: source_write, review, export_request
B = headers_for("bob-sec")  # reviewer: source_read, review (no redact_approve)
C = headers_for("carol-sec")  # disclosure_reviewer (redact/export approve)
V = headers_for("vic-sec")  # viewer: source_read only
OUTSIDER = headers_for("mallory-sec")  # no workspace membership anywhere


def _bootstrap(client, headers, name="WS-SEC"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "security case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _add_member(client, ws, case, headers, subject, role):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    client.post(
        "/api/v1/workspaces", json={"name": f"WS-TMP-{subject}"}, headers=headers_for(subject)
    )
    with TestingSession() as s:
        user_id = s.query(User).filter_by(subject=subject).one().id
    r = client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": user_id, "role": role, "status": "active"},
        headers=headers,
    )
    assert r.status_code == 201, r.text


def _claim(client, ws, case, headers):  # type: ignore[no-untyped-def]
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=headers)
    r = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "LI-042 variance",
            "wording": "The invoiced quantity differs from the schedule by an amount under review.",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
            "scope": "M-04 / LI-042",
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_principal_without_membership_gets_no_claim_data(client):  # type: ignore[no-untyped-def]
    # Fake-mode naming honesty: AUTH_MODE=fake always resolves a principal,
    # so a headerless request exercises the *anonymous* fake principal, not
    # a real OIDC 401 path (which needs a live issuer and is untested).
    # What this proves: a principal with no membership learns no claim data.
    ws, case = _bootstrap(client, A)
    r = client.get(f"/api/v1/cases/{case}/claims?workspace_id={ws}")
    # Fail closed either way (403 no membership, or 404 hiding existence);
    # what matters is that no claim data is returned.
    assert r.status_code in (401, 403, 404)
    assert "items" not in r.json()


def test_cross_workspace_claim_read_does_not_leak(client):  # type: ignore[no-untyped-def]
    ws, _ = _bootstrap(client, A)
    claim = _claim(client, ws, _second_case(client, A, ws), A)
    # A principal with no membership in this workspace learns nothing.
    r = client.get(f"/api/v1/claims/{claim['id']}?workspace_id={ws}", headers=OUTSIDER)
    assert r.status_code in (403, 404)
    assert claim["title"] not in r.text


def _second_case(client, headers, ws):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/workspaces/{ws}/cases",
        json={"title": "second case", "access_basis": "public records"},
        headers=headers,
    ).json()["id"]


def _upload_csv_version(client, ws, case, headers, name="foreign.csv"):  # type: ignore[no-untyped-def]
    """Ingest a tiny CSV through public endpoints; return its source version id."""
    content = b"col_a,col_b\n1,2\n"
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": name,
            "declared_mime": "text/csv",
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": f"sec-{case}-{name}",
        },
        headers=headers,
    )
    assert s.status_code == 201, s.text
    put = client.put(
        f"/api/v1/upload-sessions/{s.json()['session_id']}/bytes?workspace_id={ws}&case_id={case}",
        content=content,
        headers=headers,
    )
    assert put.status_code == 200, put.text
    fin = client.post(
        f"/api/v1/upload-sessions/{s.json()['session_id']}/finalize?workspace_id={ws}&case_id={case}",
        json={},
        headers=headers,
    )
    assert fin.status_code == 200, fin.text
    body = fin.json()
    assert body["status"] == "accepted", body
    return body["version_id"]


def test_cross_case_evidence_link_rejected(client):  # type: ignore[no-untyped-def]
    ws, case1 = _bootstrap(client, A)
    case2 = _second_case(client, A, ws)
    claim = _claim(client, ws, case1, A)
    version_id = claim["versions"][-1]["id"]
    # A REAL source version row belonging to case2 (ingested through public
    # endpoints above): the guard must reject on case scope, not on id shape.
    # A regression that dropped the case_id filter would accept this row while
    # still rejecting a nonexistent id, so only a real foreign row proves it.
    foreign_version_id = _upload_csv_version(client, ws, case2, A)
    assert foreign_version_id
    r = client.post(
        f"/api/v1/claim-versions/{version_id}/links?workspace_id={ws}&case_id={case1}",
        json={
            "source_version_id": foreign_version_id,
            "target_type": "region",
            "target_id": "00000000-0000-0000-0000-000000000000",
            "role": "supports",
        },
        headers=A,
    )
    assert r.status_code == 422
    assert r.json()["code"] == "source_version_mismatch"
    # The rejected proposal mutated nothing: no link exists on the version.
    links = client.get(
        f"/api/v1/claim-versions/{version_id}/links?workspace_id={ws}&case_id={case1}",
        headers=A,
    ).json()
    assert links["items"] == []


def _redaction_body(client, ws, case):  # type: ignore[no-untyped-def]
    """Actual ADR024 narrative field; no nonexistent reg-1/v1 approval shortcut."""
    claim = _claim(client, ws, case, A)
    response = client.get(
        f"/api/v1/claims/{claim['id']}/disclosure-inventory?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert response.status_code == 200, response.text
    field = next(item for item in response.json()["fields"] if item["path"] == "/claims/0/wording")
    assert field["redactable"] and "under review" in field["value"]
    return {
        "target_type": "field",
        "target_id": field["field_id"],
        "literal": "under review",
        "reason": "Protect explicitly classified synthetic narrative",
    }


def test_reviewer_without_redact_approve_cannot_approve_redaction(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _add_member(client, ws, case, A, "bob-sec", "reviewer")
    row = client.post(
        f"/api/v1/cases/{case}/redactions/custom?workspace_id={ws}",
        json=_redaction_body(client, ws, case),
        headers=A,
    )
    assert row.status_code == 201, row.text
    r = client.post(
        f"/api/v1/redactions/{row.json()['id']}/approve?workspace_id={ws}&case_id={case}",
        json={"reason": "Reviewed exact proposed narrative removal"},
        headers=B,
    )
    assert r.status_code == 403
    # Still proposed: the failed approval applied nothing.
    rows = client.get(f"/api/v1/cases/{case}/redactions?workspace_id={ws}", headers=A).json()[
        "items"
    ]
    assert rows[0]["status"] == "proposed"


def test_viewer_cannot_propose_redactions(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _add_member(client, ws, case, A, "vic-sec", "viewer")
    r = client.post(
        f"/api/v1/cases/{case}/redactions/custom?workspace_id={ws}",
        json=_redaction_body(client, ws, case),
        headers=V,
    )
    assert r.status_code == 403


def test_claim_state_cannot_jump_to_approved_for_export(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim = _claim(client, ws, case, A)
    r = client.post(
        f"/api/v1/claims/{claim['id']}/transition?workspace_id={ws}&case_id={case}",
        json={"to_state": "approved_for_export"},
        headers=A,
    )
    assert r.status_code == 422
    detail = client.get(f"/api/v1/claims/{claim['id']}?workspace_id={ws}", headers=A).json()
    assert detail["state"] == "draft"


def test_missing_package_download_is_not_found(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    r = client.get(
        "/api/v1/exports/00000000-0000-0000-0000-000000000000/download"
        f"?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert r.status_code == 404


def test_disclosure_reviewer_can_approve_redaction(client):  # type: ignore[no-untyped-def]
    # Positive control: the authorized path still works end to end.
    ws, case = _bootstrap(client, A)
    _add_member(client, ws, case, A, "carol-sec", "disclosure_reviewer")
    row = client.post(
        f"/api/v1/cases/{case}/redactions/custom?workspace_id={ws}",
        json=_redaction_body(client, ws, case),
        headers=A,
    ).json()
    r = client.post(
        f"/api/v1/redactions/{row['id']}/approve?workspace_id={ws}&case_id={case}",
        json={"reason": "Authorized reviewer checked exact whole-field disclosure redaction"},
        headers=C,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
