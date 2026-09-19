"""Phase 8 tests: deterministic reconciliation, gates, replay, properties."""

from __future__ import annotations

from tests.conftest import TestingSession, headers_for

A = headers_for("alice-p8")
B = headers_for("bob-p8")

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
SCAN_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"

TOLERANCE = {
    "absolute": "10",
    "relative": "0.05",
    "precedence": "absolute_first",
    "rounding": "ROUND_HALF_UP",
}


def _bootstrap(client, headers, name="WS-P8"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "reconcile case", "access_basis": "public records"},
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


def _cell(client, ws, version_id, headers, value):  # type: ignore[no-untyped-def]
    tables = client.get(
        f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws}", headers=headers
    ).json()["items"]
    for table in tables:
        for cell in table["cells"]:
            if cell["normalized_value"] == value:
                return cell
    raise AssertionError(f"cell {value} not found")


def _region(client, ws, version_id, headers, index=0):  # type: ignore[no-untyped-def]
    pages = client.get(
        f"/api/v1/sources/versions/{version_id}/pages?workspace_id={ws}", headers=headers
    ).json()["items"]
    regions = client.get(
        f"/api/v1/pages/{pages[0]['id']}/regions?workspace_id={ws}", headers=headers
    ).json()["items"]
    return regions[index]


def _input(version_id, target_type, target_id, raw, verification="extracted_verified"):  # type: ignore[no-untyped-def]
    return {
        "raw": raw,
        "source_version_id": version_id,
        "target_type": target_type,
        "target_id": target_id,
        "verification": verification,
    }


def _setup_claim(client, ws, case, headers):  # type: ignore[no-untyped-def]
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=headers)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=headers)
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
        headers=headers,
    ).json()
    return claim["id"], claim["versions"][0]["id"]


def _decide(client, ws, case, headers, claim_id, role, version_id):  # type: ignore[no-untyped-def]
    return client.post(
        f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
        json={
            "claim_id": claim_id,
            "input_role": role,
            "scope_label": f"{role} for LI-042",
            "dimensions": {},
            "candidate_version_ids": [version_id],
            "selected_version_id": version_id,
            "reason": f"reviewer: {version_id[:8]} controls {role}",
        },
        headers=headers,
    ).json()


def test_seed_recipes_and_registry(client):  # type: ignore[no-untyped-def]
    ws, _ = _bootstrap(client, A)
    first = client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=A).json()
    second = client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=A).json()
    assert len(first["items"]) == 4
    assert len(second["items"]) == 4  # idempotent
    catalog = client.get(f"/api/v1/recipes?workspace_id={ws}", headers=A).json()
    keys = {r["recipe_key"] for r in catalog["items"]}
    assert keys == {
        "quantity_permitted_vs_invoiced",
        "amount_line_recomputation",
        "milestone_date_comparison",
        "identifier_equality",
    }
    assert all(r["code_version"] == "reconcile-code-v1" for r in catalog["items"])
    assert {"mm->m", "cm->m", "km->m", "g->kg", "t->kg"} == {
        f"{c['from']}->{c['to']}" for c in catalog["unit_conversions"]
    }


def test_golden_quantity_variance(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "amend.pdf", "g1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "inv.pdf", "g2")
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    _decide(client, ws, case, A, claim_id, "permitted", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", invoice["version_id"])
    body = {
        "recipe_key": "quantity_permitted_vs_invoiced",
        "claim_id": claim_id,
        "claim_version_id": version_id,
        # Fixture policy pack: absolute-only tolerance; 60 m exceeds 10 m.
        "tolerance": {
            "absolute": "10",
            "precedence": "absolute_first",
            "rounding": "ROUND_HALF_UP",
        },
        "assumptions": ["metres normalized; fixture tolerance 10 m absolute"],
        "inputs": {
            "permitted": _input(amend["version_id"], "table_cell", amend_cell["id"], "1200 m"),
            "invoiced": _input(invoice["version_id"], "table_cell", invoice_cell["id"], "1260 m"),
        },
    }
    preview = client.post(
        f"/api/v1/cases/{case}/computations/validate?workspace_id={ws}", json=body, headers=A
    ).json()
    assert preview["state"] == "complete"
    assert preview["outputs"]["delta"] == "60"
    assert preview["outputs"]["relative"] == "0.0500"
    assert preview["outputs"]["exceeds_tolerance"] is True
    assert preview["outputs"]["permitted"] == "1200 m"
    ran = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A
    ).json()
    assert ran["state"] == "complete"
    assert ran["result_digest"] == preview["result_digest"]  # validate/run agree
    assert ran["warnings"] == [] and ran["provisional_reasons"] == []
    listed = client.get(f"/api/v1/cases/{case}/computations?workspace_id={ws}", headers=A).json()[
        "items"
    ]
    assert len(listed) == 1  # validate persisted nothing


def test_golden_amount_line(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "inv.pdf", "m1")
    qty = _cell(client, ws, invoice["version_id"], A, "1260 m")
    amount = _cell(client, ws, invoice["version_id"], A, "INR 3150000")
    _decide(client, ws, case, A, claim_id, "quantity", invoice["version_id"])
    _decide(client, ws, case, A, claim_id, "rate", invoice["version_id"])
    body = {
        "recipe_key": "amount_line_recomputation",
        "claim_id": claim_id,
        "claim_version_id": version_id,
        "assumptions": [],
        "inputs": {
            "quantity": _input(invoice["version_id"], "table_cell", qty["id"], "1260 m"),
            "rate": _input(invoice["version_id"], "table_cell", amount["id"], "INR 2500.00"),
            "tax": _input(invoice["version_id"], "table_cell", amount["id"], "INR 10000.00"),
            "retention": _input(invoice["version_id"], "table_cell", amount["id"], "INR 50000.00"),
        },
    }
    ran = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A
    ).json()
    assert ran["outputs"]["gross"] == "3150000.00"
    assert ran["outputs"]["net"] == "3090000.00"
    assert ran["outputs"]["currency"] == "INR"
    # Currency mismatch is rejected: no implicit conversion.
    body["inputs"]["tax"] = _input(invoice["version_id"], "table_cell", amount["id"], "USD 10.00")
    bad = client.post(f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A)
    assert bad.status_code == 422 and bad.json()["code"] == "currency_mismatch"


def test_milestone_and_identifier_recipes(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "d1")
    region = _region(client, ws, amend["version_id"], A)
    _decide(client, ws, case, A, claim_id, "planned", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "actual", amend["version_id"])
    base = {
        "claim_id": claim_id,
        "claim_version_id": version_id,
        "assumptions": [],
        "inputs": {
            "planned": _input(amend["version_id"], "region", region["id"], "2024-06-01"),
            "actual": _input(amend["version_id"], "region", region["id"], "2024-06-03"),
        },
    }
    calendar = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={"recipe_key": "milestone_date_comparison", **base},
        headers=A,
    ).json()
    assert calendar["outputs"]["variance_days"] == 2  # Sat -> Mon calendar days
    business = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "milestone_date_comparison",
            "params": {"calendar": "business-day-v1"},
            **base,
        },
        headers=A,
    ).json()
    assert business["outputs"]["variance_days"] == 1  # weekend skipped
    inclusive = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "milestone_date_comparison",
            "params": {"calendar": "business-day-v1", "inclusive": True},
            **base,
        },
        headers=A,
    ).json()
    assert inclusive["outputs"]["variance_days"] == 2
    equality = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "identifier_equality",
            "claim_id": claim_id,
            "claim_version_id": version_id,
            "assumptions": [],
            "inputs": {
                "first": _input(amend["version_id"], "region", region["id"], "LI-042"),
                "second": _input(amend["version_id"], "region", region["id"], "li 042"),
            },
        },
        headers=A,
    ).json()
    assert equality["outputs"]["equal"] is True
    assert equality["outputs"]["first"] == "LI042"


def test_unit_conversion_registry_and_human_rule(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "u1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "i.pdf", "u2")
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    _decide(client, ws, case, A, claim_id, "permitted", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", invoice["version_id"])

    def _run(permitted_raw, invoiced_raw, params=None):  # type: ignore[no-untyped-def]
        return client.post(
            f"/api/v1/cases/{case}/computations?workspace_id={ws}",
            json={
                "recipe_key": "quantity_permitted_vs_invoiced",
                "claim_id": claim_id,
                "claim_version_id": version_id,
                "tolerance": dict(TOLERANCE),
                "assumptions": [],
                "params": params or {},
                "inputs": {
                    "permitted": _input(
                        amend["version_id"], "table_cell", amend_cell["id"], permitted_raw
                    ),
                    "invoiced": _input(
                        invoice["version_id"], "table_cell", invoice_cell["id"], invoiced_raw
                    ),
                },
            },
            headers=A,
        )

    mm = _run("1200 m", "1260000 mm")
    assert mm.json()["outputs"]["delta"] == "60.000"  # mm scale preserved
    assert mm.json()["outputs"]["invoiced"] == "1260.000 m"
    assert "mm" in mm.json()["outputs"]["conversion"]["before"]
    unknown = _run("5 furlongs", "1260 m")
    assert unknown.status_code == 422 and unknown.json()["code"] == "unknown_unit"
    # Human rule bridges known-dimension gaps absent from the registry.
    days = _run(
        "2 days",
        "2 day",
        params={
            "conversion_rule": {
                "factor": "1",
                "authority": "reviewer conversion sheet",
                "reviewer": "alice",
            }
        },
    )
    assert days.json()["state"] == "complete"
    assert days.json()["outputs"]["delta"] == "0"
    assert days.json()["outputs"]["conversion"]["reviewer"] == "alice"
    norule = _run("2 days", "2 day")
    assert norule.status_code == 422
    assert norule.json()["code"] == "unsupported_conversion"
    # Human rule bridges known-dimension gaps absent from the registry.
    kg = _run("1200 m", "1500 cm")
    assert kg.json()["outputs"]["delta"] == "-1185.00"  # cm scale preserved
    bad_human = _run("1200 m", "1500 cm", params={"conversion_rule": {"factor": "2"}})
    assert bad_human.json()["outputs"]["delta"] == "-1185.00"  # registry wins; rule unused
    incompatible = _run("1200 m", "5 kg")
    assert incompatible.status_code == 422
    assert incompatible.json()["code"] == "incompatible_dimensions"


def test_float_and_tolerance_validation(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "f1")
    cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    _decide(client, ws, case, A, claim_id, "permitted", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", amend["version_id"])
    body = {
        "recipe_key": "quantity_permitted_vs_invoiced",
        "claim_id": claim_id,
        "claim_version_id": version_id,
        "tolerance": dict(TOLERANCE),
        "assumptions": [],
        "inputs": {
            "permitted": _input(amend["version_id"], "table_cell", cell["id"], "1200 m"),
            "invoiced": _input(amend["version_id"], "table_cell", cell["id"], 1260.5),
        },
    }
    bad = client.post(f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A)
    assert bad.status_code == 422 and bad.json()["code"] == "float_rejected"
    body["inputs"]["invoiced"] = _input(amend["version_id"], "table_cell", cell["id"], "1260 m")
    body["tolerance"] = {}
    missing_tol = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A
    )
    assert missing_tol.status_code == 422


def test_unverified_input_provisional_then_corrected(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "p1")
    scan = _upload(client, ws, case, A, SCAN_PDF, "s.pdf", "p2")
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    scan_region = _region(client, ws, scan["version_id"], A)
    assert scan_region["needs_visual_verification"] is True
    _decide(client, ws, case, A, claim_id, "permitted", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", scan["version_id"])
    body = {
        "recipe_key": "quantity_permitted_vs_invoiced",
        "claim_id": claim_id,
        "claim_version_id": version_id,
        "tolerance": dict(TOLERANCE),
        "assumptions": [],
        "inputs": {
            "permitted": _input(amend["version_id"], "table_cell", amend_cell["id"], "1200 m"),
            "invoiced": _input(
                scan["version_id"], "region", scan_region["id"], "1260 m", "extracted_unverified"
            ),
        },
    }
    ran = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A
    ).json()
    assert ran["state"] == "provisional"  # never complete on unverified input
    assert any("unverified" in r for r in ran["provisional_reasons"])
    # Reviewer correction path: propose + accept, then verify input anew.
    prop = client.post(
        f"/api/v1/regions/{scan_region['id']}/corrections?workspace_id={ws}&case_id={case}",
        json={"proposed_text": "1260 m", "reason": "visual check"},
        headers=A,
    ).json()
    client.post(
        f"/api/v1/corrections/{prop['id']}/accept?workspace_id={ws}&case_id={case}",
        json={"reason": "matches scan"},
        headers=A,
    )
    verified = client.post(
        f"/api/v1/computations/{ran['id']}/inputs/verify?workspace_id={ws}&case_id={case}",
        json={
            "role": "invoiced",
            "verification": "corrected",
            "reviewer": "alice",
            "correction_annotation_id": prop["id"],
        },
        headers=A,
    ).json()
    assert verified["state"] == "complete"
    assert verified["supersedes_id"] == ran["id"]


def test_ambiguous_and_stale_control_provisional(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "c1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "i.pdf", "c2")
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")

    def _run():  # type: ignore[no-untyped-def]
        return client.post(
            f"/api/v1/cases/{case}/computations?workspace_id={ws}",
            json={
                "recipe_key": "quantity_permitted_vs_invoiced",
                "claim_id": claim_id,
                "claim_version_id": version_id,
                "tolerance": dict(TOLERANCE),
                "assumptions": [],
                "inputs": {
                    "permitted": _input(
                        amend["version_id"], "table_cell", amend_cell["id"], "1200 m"
                    ),
                    "invoiced": _input(
                        invoice["version_id"], "table_cell", invoice_cell["id"], "1260 m"
                    ),
                },
            },
            headers=A,
        ).json()

    first = _run()
    assert first["state"] == "provisional"  # no controlling decisions at all
    assert any("controlling" in r for r in first["provisional_reasons"])
    _decide(client, ws, case, A, claim_id, "permitted", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", invoice["version_id"])
    second = _run()
    assert second["state"] == "complete"
    # A newer version stales the decision: control can no longer be complete.
    _upload(
        client, ws, case, A, AMEND_PDF, "a3.pdf", "c3", supersedes_version_id=amend["version_id"]
    )
    third = _run()
    assert third["state"] == "provisional"
    assert any("invalidated" in r or "controlling" in r for r in third["provisional_reasons"])


def test_superseded_and_duplicate_warnings(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    boq = _upload(client, ws, case, A, BOQ_PDF, "boq.pdf", "w1")
    amend = _upload(client, ws, case, A, AMEND_PDF, "a2.pdf", "w2")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "i.pdf", "w3")
    # Decisions predate the amendment confirmation; citing the old schedule
    # afterwards must warn and stay provisional, never silently complete.
    _decide(client, ws, case, A, claim_id, "permitted", boq["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", invoice["version_id"])
    rel = client.post(
        f"/api/v1/supersession/propose?workspace_id={ws}&case_id={case}",
        json={
            "earlier_version_id": boq["version_id"],
            "later_version_id": amend["version_id"],
            "applicability": {"line_item": "LI-042"},
            "basis_earlier": {"target_type": "table_cell"},
            "basis_later": {"target_type": "table_cell"},
        },
        headers=A,
    ).json()
    client.post(
        f"/api/v1/supersession/{rel['id']}/review?workspace_id={ws}&case_id={case}",
        json={"action": "confirm", "reason": "reviewer: A2 replaces BOQ row"},
        headers=A,
    )
    boq_cell = _cell(client, ws, boq["version_id"], A, "1000 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    ran = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": version_id,
            "tolerance": dict(TOLERANCE),
            "assumptions": [],
            "inputs": {
                "permitted": _input(boq["version_id"], "table_cell", boq_cell["id"], "1000 m"),
                "invoiced": _input(
                    invoice["version_id"], "table_cell", invoice_cell["id"], "1260 m"
                ),
            },
        },
        headers=A,
    ).json()
    assert ran["state"] == "provisional"  # superseded input cannot be complete
    assert any("superseded" in w for w in ran["warnings"])
    # Duplicate bytes: same content re-acquired; warning recorded, still complete.
    dup = _upload(client, ws, case, A, INVOICE_PDF, "copy.pdf", "w4")
    assert dup["duplicate_within_case"] is True
    dup_cell = _cell(client, ws, dup["version_id"], A, "1260 m")
    _decide(client, ws, case, A, claim_id, "invoiced_dup", dup["version_id"])
    dup_run = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "amount_line_recomputation",
            "claim_id": claim_id,
            "claim_version_id": version_id,
            "assumptions": [],
            "inputs": {
                "quantity": _input(dup["version_id"], "table_cell", dup_cell["id"], "1260 m"),
                "rate": _input(
                    dup["version_id"],
                    "table_cell",
                    dup_cell["id"],
                    "INR 2500.00",
                ),
            },
        },
        headers=A,
    )
    # Quantity/rate roles lack decisions -> provisional, but duplicate warning present.
    assert any("duplicate" in w for w in dup_run.json()["warnings"])


def test_replay_identical_digest(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "r1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "i.pdf", "r2")
    amend_cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    _decide(client, ws, case, A, claim_id, "permitted", amend["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", invoice["version_id"])
    body = {
        "recipe_key": "quantity_permitted_vs_invoiced",
        "claim_id": claim_id,
        "claim_version_id": version_id,
        "tolerance": dict(TOLERANCE),
        "assumptions": ["canonical"],
        "inputs": {
            "permitted": _input(amend["version_id"], "table_cell", amend_cell["id"], "1200 m"),
            "invoiced": _input(invoice["version_id"], "table_cell", invoice_cell["id"], "1260 m"),
        },
    }
    ran = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=A
    ).json()
    replay = client.post(
        f"/api/v1/computations/{ran['id']}/replay?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert replay["match"] is True
    assert replay["code_drift"] is False
    assert replay["stored_digest"] == ran["result_digest"]
    assert len(replay["stored_digest"]) == 64


def test_outdated_computation_invalidated(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    boq = _upload(client, ws, case, A, BOQ_PDF, "b.pdf", "o1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "i.pdf", "o2")
    boq_cell = _cell(client, ws, boq["version_id"], A, "1000 m")
    invoice_cell = _cell(client, ws, invoice["version_id"], A, "1260 m")
    _decide(client, ws, case, A, claim_id, "permitted", boq["version_id"])
    _decide(client, ws, case, A, claim_id, "invoiced", invoice["version_id"])
    ran = client.post(
        f"/api/v1/cases/{case}/computations?workspace_id={ws}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": version_id,
            "tolerance": dict(TOLERANCE),
            "assumptions": [],
            "inputs": {
                "permitted": _input(boq["version_id"], "table_cell", boq_cell["id"], "1000 m"),
                "invoiced": _input(
                    invoice["version_id"], "table_cell", invoice_cell["id"], "1260 m"
                ),
            },
        },
        headers=A,
    ).json()
    assert ran["state"] == "complete"
    _upload(client, ws, case, A, AMEND_PDF, "a2.pdf", "o3", supersedes_version_id=boq["version_id"])
    fetched = client.get(f"/api/v1/computations/{ran['id']}?workspace_id={ws}", headers=A).json()
    assert fetched["state"] == "invalidated"  # history retained, flagged
    deps = client.get(f"/api/v1/cases/{case}/dependencies?workspace_id={ws}", headers=A).json()[
        "items"
    ]
    assert any(
        d["dependent_type"] == "computation" and d["dependent_id"] == ran["id"] for d in deps
    )
    blocked = client.post(
        f"/api/v1/computations/{ran['id']}/inputs/verify?workspace_id={ws}&case_id={case}",
        json={"role": "permitted", "verification": "extracted_verified"},
        headers=A,
    )
    assert blocked.status_code == 422


def test_decimal_date_and_conversion_properties():  # type: ignore[no-untyped-def]
    from decimal import Decimal

    from civictrace.domain.reconcile import (
        compute_milestone_variance,
        compute_quantity_variance,
        convert,
        quantize,
    )

    # Decimal arithmetic: zero, negative, large, rounding half-up.
    for text, places, expected in [
        ("0", 2, "0.00"),
        ("-5.5", 2, "-5.50"),
        ("999999999999.99", 2, "999999999999.99"),
        ("0.005", 2, "0.01"),
        ("2.675", 2, "2.68"),
        ("-2.675", 2, "-2.68"),
    ]:
        assert str(quantize(Decimal(text), places)) == expected
    # Large-quantity variance stays exact.
    out = compute_quantity_variance(
        "999999999 m",
        "1000000001 m",
        {"absolute": "10", "relative": "0.00000001"},
        {},
    )
    assert out["delta"] == "2" and out["exceeds_tolerance"] is False
    # Date boundaries: leap day, month ends, business weekends.
    assert compute_milestone_variance("2024-02-28", "2024-02-29")["variance_days"] == 1
    assert compute_milestone_variance("2024-02-29", "2024-03-04")["variance_days"] == 4
    business = compute_milestone_variance("2024-02-29", "2024-03-04", calendar="business-day-v1")
    assert business["variance_days"] == 2  # Fri + Mon
    assert (
        compute_milestone_variance("2024-03-04", "2024-02-29", calendar="business-day-v1")[
            "variance_days"
        ]
        == -2
    )
    # Conversion round trip through registry + human rule.
    forward, _ = convert(Decimal("1500"), "mm", "m", {("mm", "m"): "0.001"})
    assert forward == Decimal("1.500")
    backward, provenance = convert(
        forward,
        "m",
        "mm",
        {},
        {"factor": "1000", "authority": "reviewer sheet", "reviewer": "alice"},
    )
    assert backward == Decimal("1500.000")
    assert provenance["reviewer"] == "alice"
    # Deterministic replay: same inputs, same digest.
    first = compute_quantity_variance("1200 m", "1260 m", dict(TOLERANCE), {})
    second = compute_quantity_variance("1200 m", "1260 m", dict(TOLERANCE), {})
    assert first == second


def test_authorization_matrix(client, store_dir):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    ws, case = _bootstrap(client, A)
    claim_id, version_id = _setup_claim(client, ws, case, A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "a.pdf", "z1")
    cell = _cell(client, ws, amend["version_id"], A, "1200 m")
    client.post("/api/v1/workspaces", json={"name": "WS-BOB"}, headers=B)
    with TestingSession() as s:
        bob = s.query(User).filter_by(subject="bob-p8").one()
        bob_id = bob.id
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": bob_id, "role": "viewer", "status": "active"},
        headers=A,
    )
    body = {
        "recipe_key": "identifier_equality",
        "claim_id": claim_id,
        "claim_version_id": version_id,
        "assumptions": [],
        "inputs": {
            "first": _input(amend["version_id"], "table_cell", cell["id"], "LI-042"),
            "second": _input(amend["version_id"], "table_cell", cell["id"], "LI-042"),
        },
    }
    assert (
        client.post(
            f"/api/v1/cases/{case}/computations/validate?workspace_id={ws}",
            json=body,
            headers=B,
        ).status_code
        == 200
    )  # validate is a read
    assert (
        client.post(
            f"/api/v1/cases/{case}/computations?workspace_id={ws}", json=body, headers=B
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/computations/00000000-0000-0000-0000-000000000000?workspace_id={ws}",
            headers=headers_for("stranger-p8"),
        ).status_code
        == 404
    )
    _ = version_id
