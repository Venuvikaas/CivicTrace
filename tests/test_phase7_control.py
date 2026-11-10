"""Phase 7 tests: amendment rules, supersession review, controlling
decisions, invalidation, benchmark."""

from __future__ import annotations

from tests.conftest import TestingSession, headers_for
from tests.evidence_fixtures import verify_input

A = headers_for("alice-p7")
B = headers_for("bob-p7")

ORIGINAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
    b"BT (Contract CT-DEMO-001 effective 2024-01-01) Tj ET\n"
    b"BT (Drainage channel lining LI-042) Tj ET\n"
    b"TABLE: LI-042 | 1000 m | INR 2500\n"
    b"%%EOF\n"
)
AMEND_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Amendment A2 to CT-DEMO-001 effective 2024-06-01) Tj ET\n"
    b"TABLE: LI-042 | 1200 m | INR 2500\n"
    b"TABLE: LI-099 | 10 m | INR 100\n"
    b"%%EOF\n"
)
AMEND_NODATE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Amendment A9 to CT-DEMO-001) Tj ET\n"
    b"TABLE: LI-042 | 1300 m | INR 2500\n"
    b"%%EOF\n"
)
OTHER_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Contract CT-OTHER-9 effective 2024-03-01) Tj ET\n"
    b"TABLE: LI-001 | 5 m | INR 10\n"
    b"%%EOF\n"
)

SCOPE = {"line_item": "LI-042", "milestone": "M-04"}


def _bootstrap(client, headers, name="WS-P7"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "control case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _upload(client, ws, case, headers, content, name, key, **finalize):  # type: ignore[no-untyped-def]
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
        json=finalize,
        headers=headers,
    ).json()
    client.post(
        f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws}&case_id={case}", headers=headers
    )
    return fin


def _contract(client, ws, case, headers, identifier="CT-DEMO-001"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/cases/{case}/contracts?workspace_id={ws}",
        json={"identifier": identifier, "title": "Demo drainage contract"},
        headers=headers,
    ).json()


def _claim(client, ws, case, headers):  # type: ignore[no-untyped-def]
    seeded = client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=headers)
    assert seeded.status_code == 200, seeded.text
    response = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "LI-042 variance",
            "wording": "The invoiced quantity differs from the schedule under review.",
            "assertion": {
                "line_item_ref": "LI-042",
                "milestone_ref": "M-04",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
            "scope": "M-04 / LI-042",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _target(version_id):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_processing import TableCell

    with TestingSession() as session:
        cell = session.query(TableCell).filter_by(source_version_id=version_id, row=0, col=1).one()
        return {"target_type": "table_cell", "target_id": cell.id}


def _reviewed_target(client, ws, case, headers, version_id):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_processing import TableCell

    citation = _target(version_id)
    with TestingSession() as session:
        raw = session.get(TableCell, citation["target_id"]).raw_value
    return verify_input(
        client,
        ws,
        case,
        headers,
        {**citation, "source_version_id": version_id, "raw": raw},
        visually_verified=True,
    )


def _propose(client, ws, case, headers, earlier, later, scope=None):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/supersession/propose?workspace_id={ws}&case_id={case}",
        json={
            "earlier_version_id": earlier,
            "later_version_id": later,
            "applicability": scope if scope is not None else dict(SCOPE),
            # The fixture owner reviews the basis; investigators still cannot confirm it.
            "basis_earlier": _reviewed_target(client, ws, case, A, earlier),
            "basis_later": _reviewed_target(client, ws, case, A, later),
        },
        headers=headers,
    )


def _confirm(client, ws, case, headers, rel_id, reason="reviewer: A2 controls LI-042"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/supersession/{rel_id}/review?workspace_id={ws}&case_id={case}",
        json={"action": "confirm", "reason": reason},
        headers=headers,
    )


def test_benchmark_all_cases_pass(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    report = client.post(
        f"/api/v1/cases/{case}/amendment-benchmark?workspace_id={ws}", headers=A
    ).json()
    assert report["rule_version"] == "amendment-rules-v1"
    assert len(report["cases"]) == 7
    assert report["pass"] is True, report["cases"]
    by_name = {c["name"]: c for c in report["cases"]}
    assert by_name["explicit_full_replacement"]["confidence"] == "exact"
    assert by_name["conflicting_dates"]["outcome"] == "conflicted"
    assert by_name["later_unrelated_amendment"]["outcome"] == "no_auto_proposal"
    assert by_name["two_plausible_scopes"]["outcome"] == "ambiguous"


def test_interval_and_date_boundary_rules():  # type: ignore[no-untyped-def]
    from civictrace.domain.control import parse_date, periods_overlap

    assert parse_date("2024-06-01") == (2024, 6, 1)
    assert parse_date("06/01/2024") is None
    assert parse_date("") is None
    assert periods_overlap({"line_item": "LI-042"}, {"line_item": "LI-042"})
    assert periods_overlap({"line_item": "LI-042"}, {})  # unbounded overlaps
    assert not periods_overlap({"line_item": "LI-042"}, {"line_item": "LI-043"})
    assert not periods_overlap({"milestone": "M-01"}, {"milestone": "M-02"})
    assert periods_overlap(
        {"period_start": "2024-01-01", "period_end": "2024-12-31"},
        {"period_start": "2024-06-01", "period_end": "2024-06-30"},
    )
    assert not periods_overlap(
        {"period_start": "2024-01-01", "period_end": "2024-02-01"},
        {"period_start": "2024-06-01", "period_end": "2024-07-01"},
    )
    # Adjacent periods touch but do not overlap.
    assert not periods_overlap(
        {"period_start": "2024-01-01", "period_end": "2024-06-01"},
        {"period_start": "2024-06-02", "period_end": "2024-12-31"},
    )


def test_explicit_amendment_propose_and_confirm(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "contract.pdf", "o")
    v2 = _upload(client, ws, case, A, AMEND_PDF, "amendment.pdf", "a")
    contract = _contract(client, ws, case, A)
    for version, role, date in (
        (v1["version_id"], "original", "2024-01-01"),
        (v2["version_id"], "amendment", "2024-06-01"),
    ):
        r = client.post(
            f"/api/v1/contracts/{contract['id']}/documents?workspace_id={ws}&case_id={case}",
            json={"source_version_id": version, "role": role, "asserted_effective_date": date},
            headers=A,
        )
        assert r.status_code == 201, r.text
    clause = client.post(
        f"/api/v1/contracts/{contract['id']}/clauses?workspace_id={ws}&case_id={case}",
        json={
            "source_version_id": v2["version_id"],
            "clause_ref": "BOQ-7",
            "line_item_ref": "LI-042",
            "asserted_value": "1200 m",
            "milestone": "M-04",
        },
        headers=A,
    )
    assert clause.status_code == 201, clause.text
    proposed = _propose(client, ws, case, A, v1["version_id"], v2["version_id"])
    assert proposed.status_code == 201, proposed.text
    body = proposed.json()
    assert body["status"] == "proposed" and body["confidence"] == "exact"
    assert body["rule_version"] == "amendment-rules-v1"
    # Confirmation requires a reason and exact basis citations.
    assert _confirm(client, ws, case, A, body["id"], reason="").status_code == 422
    confirmed = _confirm(client, ws, case, A, body["id"])
    assert confirmed.json()["status"] == "confirmed"
    # Double confirmation is rejected; timeline shows badges.
    assert _confirm(client, ws, case, A, body["id"]).status_code == 422
    timeline = client.get(
        f"/api/v1/contracts/{contract['id']}/timeline?workspace_id={ws}", headers=A
    ).json()
    assert len(timeline["documents"]) == 2 and len(timeline["clauses"]) == 1
    assert timeline["relationships"][0]["status"] == "confirmed"


def test_unrelated_and_self_proposal_rejected(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "u1")
    other = _upload(client, ws, case, A, OTHER_PDF, "o.pdf", "u2")
    unrelated = _propose(client, ws, case, A, v1["version_id"], other["version_id"])
    assert unrelated.status_code == 422
    assert unrelated.json()["code"] == "no_proposal"
    same = _propose(client, ws, case, A, v1["version_id"], v1["version_id"])
    assert same.status_code == 422


def test_missing_date_proposal_is_ambiguous(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "m1")
    v2 = _upload(client, ws, case, A, AMEND_NODATE_PDF, "a.pdf", "m2")
    proposed = _propose(client, ws, case, A, v1["version_id"], v2["version_id"])
    assert proposed.json()["status"] == "ambiguous"
    assert proposed.json()["confidence"] == "ambiguous"


def test_controlling_decision_happy_path_and_ambiguous(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "d1")
    v2 = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "d2")
    rel = _propose(client, ws, case, A, v1["version_id"], v2["version_id"]).json()
    _confirm(client, ws, case, A, rel["id"])
    decision = client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": _claim(client, ws, case, A),
            "input_role": "permitted_quantity",
            "scope_label": "M-04 / LI-042 permitted quantity",
            "dimensions": dict(SCOPE),
            "candidate_version_ids": [v1["version_id"], v2["version_id"]],
            "selected_version_id": v2["version_id"],
            "selected_target": _reviewed_target(client, ws, case, A, v2["version_id"]),
            "reason": "reviewer: A2 explicitly replaces the BOQ row",
        },
        headers=A,
    )
    assert decision.status_code == 201, decision.text
    body = decision.json()
    assert body["status"] == "confirmed" and body["selected"] == v2["version_id"]
    listed = client.get(
        f"/api/v1/cases/{case}/controlling-decisions?workspace_id={ws}", headers=A
    ).json()["items"]
    assert listed[0]["reviewer"] != ""
    # Explicit ambiguity records no_controlling_source_confirmed.
    ambiguous = client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": _claim(client, ws, case, A),
            "input_role": "acceptance",
            "scope_label": "acceptance evidence",
            "dimensions": dict(SCOPE),
            "candidate_version_ids": [v1["version_id"]],
            "selected_version_id": "",
            "reason": "reviewer: no source confirms acceptance",
        },
        headers=A,
    ).json()
    assert ambiguous["status"] == "ambiguous" and ambiguous["selected"] == ""


def test_superseded_source_cannot_control(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "s1")
    v2 = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "s2")
    rel = _propose(client, ws, case, A, v1["version_id"], v2["version_id"]).json()
    _confirm(client, ws, case, A, rel["id"])
    blocked = client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": _claim(client, ws, case, A),
            "input_role": "permitted_quantity",
            "scope_label": "LI-042",
            "dimensions": dict(SCOPE),
            "candidate_version_ids": [v1["version_id"], v2["version_id"]],
            "selected_version_id": v1["version_id"],
            "selected_target": _reviewed_target(client, ws, case, A, v1["version_id"]),
            "reason": "reviewer: trying the old schedule",
        },
        headers=A,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "superseded"


def test_conflicting_amendments_block_control(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "k1")
    v2 = _upload(client, ws, case, A, AMEND_PDF, "a2.pdf", "k2")
    v3 = _upload(client, ws, case, A, AMEND_NODATE_PDF, "a9.pdf", "k3")
    # A2 confirms cleanly; A9 is ambiguous but a reviewer confirms it anyway.
    r1 = _propose(client, ws, case, A, v1["version_id"], v2["version_id"]).json()
    _confirm(client, ws, case, A, r1["id"])
    r2 = _propose(client, ws, case, A, v1["version_id"], v3["version_id"]).json()
    assert r2["status"] == "ambiguous"
    _confirm(client, ws, case, A, r2["id"], reason="reviewer: recording conflict")
    blocked = client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": _claim(client, ws, case, A),
            "input_role": "permitted_quantity",
            "scope_label": "LI-042",
            "dimensions": dict(SCOPE),
            "candidate_version_ids": [v1["version_id"], v2["version_id"], v3["version_id"]],
            "selected_version_id": v2["version_id"],
            "selected_target": _reviewed_target(client, ws, case, A, v2["version_id"]),
            "reason": "reviewer: picking A2",
        },
        headers=A,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "conflicted"


def test_unauthorized_confirmation_forbidden(client, store_dir):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "x1")
    v2 = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "x2")
    rel = _propose(client, ws, case, A, v1["version_id"], v2["version_id"]).json()
    client.post("/api/v1/workspaces", json={"name": "WS-BOB"}, headers=B)
    with TestingSession() as s:
        bob = s.query(User).filter_by(subject="bob-p7").one()
        bob_id = bob.id
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": bob_id, "role": "investigator", "status": "active"},
        headers=A,
    )
    # Investigator may propose (source_write) but never confirm control.
    assert _propose(client, ws, case, B, v1["version_id"], v2["version_id"]).status_code == 201
    assert _confirm(client, ws, case, B, rel["id"]).status_code == 403
    outsider = client.post(
        f"/api/v1/supersession/{rel['id']}/review?workspace_id={ws}&case_id={case}",
        json={"action": "confirm", "reason": "x"},
        headers=headers_for("stranger-p7"),
    )
    assert outsider.status_code == 404


def test_new_version_invalidates_decision_and_links(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "n1")
    decision = client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": _claim(client, ws, case, A),
            "input_role": "permitted_quantity",
            "scope_label": "LI-042",
            "dimensions": dict(SCOPE),
            "candidate_version_ids": [v1["version_id"]],
            "selected_version_id": v1["version_id"],
            "selected_target": _reviewed_target(client, ws, case, A, v1["version_id"]),
            "reason": "reviewer: only schedule on file",
        },
        headers=A,
    ).json()
    assert decision["status"] == "confirmed"
    # A newer version superseding v1 invalidates — never silently switches.
    v2 = _upload(
        client,
        ws,
        case,
        A,
        AMEND_PDF,
        "a2.pdf",
        "n2",
        supersedes_version_id=v1["version_id"],
    )
    assert v2["version_id"] != v1["version_id"]
    decisions = client.get(
        f"/api/v1/cases/{case}/controlling-decisions?workspace_id={ws}", headers=A
    ).json()["items"]
    assert decisions[0]["status"] == "stale"  # history retained, flagged
    deps = client.get(f"/api/v1/cases/{case}/dependencies?workspace_id={ws}", headers=A).json()[
        "items"
    ]
    assert any(
        d["dependent_type"] == "controlling_decision"
        and d["dependent_id"] == decision["id"]
        and d["status"] == "invalidated"
        for d in deps
    )
    impact = client.get(
        f"/api/v1/sources/versions/{v1['version_id']}/impact?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert impact["decisions"] and impact["dependencies"]
    # Search labels the superseded source; the original stays visible.
    search = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "LI-042"},
        headers=A,
    ).json()
    old = [c for c in search["candidates"] if c["source_version_id"] == v1["version_id"]]
    assert old and all(c["superseded_warning"] for c in old)


def test_clear_decision_retains_history(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, ORIGINAL_PDF, "c.pdf", "c1")
    decision = client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": _claim(client, ws, case, A),
            "input_role": "permitted_quantity",
            "scope_label": "LI-042",
            "dimensions": dict(SCOPE),
            "candidate_version_ids": [v1["version_id"]],
            "selected_version_id": v1["version_id"],
            "selected_target": _reviewed_target(client, ws, case, A, v1["version_id"]),
            "reason": "reviewer: initial",
        },
        headers=A,
    ).json()
    cleared = client.post(
        f"/api/v1/controlling-decisions/{decision['id']}/clear?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert cleared["status"] == "cleared"
    listed = client.get(
        f"/api/v1/cases/{case}/controlling-decisions?workspace_id={ws}", headers=A
    ).json()["items"]
    assert len(listed) == 1 and listed[0]["status"] == "cleared"
