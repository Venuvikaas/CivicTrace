"""Phase 11 tests: redaction, reproducible export, offline verification."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

from tests.conftest import TestingSession, headers_for
from tests.test_phase10_review import _verification

REPO = Path(__file__).resolve().parents[1]

A = headers_for("alice-p11")  # author/requester, case_lead
B = headers_for("bob-p11")  # challenger, reviewer
C = headers_for("carol-p11")  # disclosure approver

AMEND_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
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
CONTACT_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Contact engineer@example.com for measurement records M-04) Tj ET\n"
    b"%%EOF\n"
)

TOLERANCE = {
    "absolute": "10",
    "precedence": "absolute_first",
    "rounding": "ROUND_HALF_UP",
}


def _bootstrap(client, headers, name="WS-P11"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "export case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _users(client, ws, case):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    client.post("/api/v1/workspaces", json={"name": "WS-TMP"}, headers=B)
    client.post("/api/v1/workspaces", json={"name": "WS-TMP2"}, headers=C)
    with TestingSession() as s:
        ids = {
            sub: s.query(User).filter_by(subject=sub).one().id for sub in ("bob-p11", "carol-p11")
        }
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": ids["bob-p11"], "role": "reviewer", "status": "active"},
        headers=A,
    )
    client.post(
        f"/api/v1/cases/{case}/members?workspace_id={ws}",
        json={"user_id": ids["carol-p11"], "role": "disclosure_reviewer", "status": "active"},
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


def _approved(client, ws, case, existing_claim_id=None):  # type: ignore[no-untyped-def]
    """Evidence pipeline through approved_for_export. Returns ids."""
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=A)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws}", headers=A)
    amend = _upload(client, ws, case, A, AMEND_PDF, "amend.pdf", "e1")
    invoice = _upload(client, ws, case, A, INVOICE_PDF, "inv.pdf", "e2")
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
    if existing_claim_id is not None:
        claim = client.get(
            f"/api/v1/claims/{existing_claim_id}?workspace_id={ws}",
            headers=A,
        ).json()
        claim_id, vid = claim["id"], claim["versions"][-1]["id"]
    reqs = client.get(
        f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws}", headers=A
    ).json()["items"]
    for req in reqs:
        state, scope = "present", f"corpus: {req['expected_class']}"
        if req["requirement_key"] == "acceptance":
            state, scope = "not_present_in_corpus", "corpus v1: schedules, invoices"
        client.post(
            f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
            json={"state": state, "search_scope": scope, "reason": "export build"},
            headers=A,
        )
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
                "reason": "matches page",
                "visual_verified": True,
                "verification_id": verifications[version_id],
            },
            headers=A,
        )
        assert confirmed.status_code == 200, confirmed.text
    for role, version_id, cell in (
        ("permitted", amend["version_id"], amend_cell),
        ("invoiced", invoice["version_id"], invoice_cell),
    ):
        controlled = client.post(
            f"/api/v1/controlling-decisions?workspace_id={ws}&case_id={case}",
            json={
                "claim_id": claim_id,
                "claim_version_id": vid,
                "input_role": role,
                "scope_label": role,
                "dimensions": {"line_item": "LI-042"},
                "candidate_version_ids": [version_id],
                "selected_version_id": version_id,
                "selected_target": {
                    "target_type": "table_cell",
                    "target_id": cell["id"],
                    "verification_id": verifications[version_id],
                },
                "reason": "reviewer",
            },
            headers=A,
        )
        assert controlled.status_code == 201, controlled.text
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
    assert computation.json()["state"] == "complete"
    alternative = client.post(
        f"/api/v1/claims/{claim_id}/alternatives?workspace_id={ws}&case_id={case}",
        json={"text": "Timing may explain part.", "category": "timing"},
        headers=A,
    ).json()
    client.post(
        f"/api/v1/alternatives/{alternative['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"status": "plausible", "reason": "reviewer"},
        headers=B,
    )
    return _renew_review(client, ws, case, claim_id, amend, invoice)


def _renew_review(client, ws, case, claim_id, amend=None, invoice=None):  # type: ignore[no-untyped-def]
    detail = client.get(f"/api/v1/claims/{claim_id}?workspace_id={ws}", headers=A).json()
    # Coverage is an authenticated material command; re-review follows the new material.
    req = client.get(
        f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws}",
        headers=A,
    ).json()["items"][0]
    changed = client.post(
        f"/api/v1/requirements/{req['id']}/coverage?workspace_id={ws}&case_id={case}",
        json={"state": "present", "search_scope": "current case corpus", "reason": "renew review"},
        headers=A,
    )
    assert changed.status_code == 200, changed.text
    detail = client.get(f"/api/v1/claims/{claim_id}?workspace_id={ws}", headers=A).json()
    states = ["ready_for_challenge"]
    if detail["state"] in ("draft", "corrected", "unresolved"):
        states.insert(0, "evidence_gathering")
    for to_state in states:
        moved = client.post(
            f"/api/v1/claims/{claim_id}/transition?workspace_id={ws}&case_id={case}",
            json={"to_state": to_state},
            headers=A,
        )
        assert moved.status_code == 200, moved.text
    snapshot = client.post(
        f"/api/v1/claims/{claim_id}/challenge/prepare?workspace_id={ws}&case_id={case}",
        headers=B,
    ).json()
    detail = client.get(f"/api/v1/claims/{claim_id}?workspace_id={ws}", headers=A).json()
    wording = client.post(
        f"/api/v1/claim-versions/{detail['versions'][-1]['id']}/wording-approval"
        f"?workspace_id={ws}&case_id={case}",
        json={"reason": "reviewer: neutral"},
        headers=B,
    )
    assert wording.status_code == 200, wording.text
    challenged = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws}&case_id={case}",
        json={"decision": "challenge_approved", "reason": "reviewer: holds"},
        headers=B,
    )
    assert challenged.status_code == 200, challenged.text
    approved = client.post(
        f"/api/v1/claims/{claim_id}/approve-export?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: approved"},
        headers=C,
    )
    assert approved.status_code == 200, approved.text
    return {"claim_id": claim_id, "amend": amend, "invoice": invoice}


def _request_approve(client, ws, case, headers_req, headers_app, claim_id, **kw):  # type: ignore[no-untyped-def]
    requested = client.post(
        f"/api/v1/claims/{claim_id}/exports/request?workspace_id={ws}&case_id={case}",
        json=kw,
        headers=headers_req,
    )
    assert requested.status_code == 201, requested.text
    pkg_id = requested.json()["id"]
    approved = client.post(
        f"/api/v1/exports/{pkg_id}/approve?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: reviewed"},
        headers=headers_app,
    )
    assert approved.status_code == 200, approved.text
    return pkg_id


def _build(client, ws, case, headers, pkg_id):  # type: ignore[no-untyped-def]
    r = client.post(
        f"/api/v1/exports/{pkg_id}/build?workspace_id={ws}&case_id={case}", headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ready", r.json()
    return r.json()


def _download(client, ws, case, headers, pkg_id):  # type: ignore[no-untyped-def]
    r = client.get(
        f"/api/v1/exports/{pkg_id}/download?workspace_id={ws}&case_id={case}",
        headers=headers,
    )
    assert r.status_code == 200, r.text[:500]
    return r.content


def test_key_lifecycle(client):  # type: ignore[no-untyped-def]
    ws, _ = _bootstrap(client, A)
    generated = client.post(
        f"/api/v1/export/keys?workspace_id={ws}", json={"generate": True}, headers=A
    ).json()
    assert generated["key_id"].startswith("key-")
    assert len(generated["private_key_hex"]) == 64
    assert "once" in generated["warning"]
    bad = client.post(
        f"/api/v1/export/keys?workspace_id={ws}",
        json={"public_key_hex": "zz"},
        headers=A,
    )
    assert bad.status_code == 422


def test_golden_export_flow_and_verify(client, store_dir, tmp_path):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    package = _build(client, ws, case, A, pkg_id)
    assert package["status"] == "ready"
    assert package["package_hash"] and package["snapshot_digest"]
    assert package["signature"].get("unsigned") is True  # no operator key
    content = _download(client, ws, case, A, pkg_id)
    path = tmp_path / "golden.zip"
    path.write_bytes(content)
    from civictrace.application.export import verify_package_bytes

    result = verify_package_bytes(content)
    assert result["ok"] is True, result["errors"]
    assert all(c["pass"] for c in result["checks"])
    assert any("unsigned" in w for w in result["warnings"])
    archive = zipfile.ZipFile(io.BytesIO(content))
    assert sorted(archive.namelist()) == [
        "manifest.json",
        "report.html",
        "report.pdf",
        "schemas/package-v1.json",
        "snapshot.json",
    ]
    snapshot = json.loads(archive.read("snapshot.json"))
    assert snapshot["schema"] == "civictrace-evidence-package-v1"
    assert snapshot["claims"][0]["state"] == "approved_for_export"
    assert any("not present in the collected corpus" in lim for lim in snapshot["limitations"])
    html = archive.read("report.html").decode()
    assert "approved_for_export" in html
    assert archive.read("report.pdf")[:5] == b"%PDF-"
    _ = path


def test_signed_package_and_tamper_detection(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    private = Ed25519PrivateKey.generate()
    monkeypatch.setenv("CIVICTRACE_EXPORT_PRIVATE_KEY", private.private_bytes_raw().hex())
    client.post(
        f"/api/v1/export/keys?workspace_id={ws}",
        json={"public_key_hex": private.public_key().public_bytes_raw().hex()},
        headers=A,
    )
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    package = _build(client, ws, case, A, pkg_id)
    assert package["signature"].get("alg") == "Ed25519"
    from civictrace.application.export import verify_package_bytes

    content = _download(client, ws, case, A, pkg_id)
    assert verify_package_bytes(content)["ok"] is True
    # One-byte tamper inside a string value keeps JSON valid but breaks hashes.
    archive = zipfile.ZipFile(io.BytesIO(content))
    entries = {name: archive.read(name) for name in archive.namelist()}
    raw = bytearray(entries["snapshot.json"])
    anchor = raw.find(b"LI-042")
    assert anchor > 0
    raw[anchor] ^= 1
    entries["snapshot.json"] = bytes(raw)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as repacked:
        for name in sorted(entries):
            repacked.writestr(name, entries[name])
    tampered = verify_package_bytes(buffer.getvalue())
    assert tampered["ok"] is False
    assert any("hash" in e or "digest" in e for e in tampered["errors"])
    # Signature transplant from another package fails verification.
    forged_manifest = json.loads(entries["manifest.json"])
    forged_manifest["signature"]["value"] = "00" * 64
    entries["manifest.json"] = json.dumps(
        forged_manifest, sort_keys=True, separators=(",", ":")
    ).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as repacked:
        for name in sorted(entries):
            repacked.writestr(name, entries[name])
    forged = verify_package_bytes(buffer.getvalue())
    assert forged["ok"] is False
    assert any("signature" in e or "hash" in e for e in forged["errors"])


def test_reproducible_builds_identical_bytes(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    first_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    _build(client, ws, case, A, first_id)
    first = _download(client, ws, case, A, first_id)
    second_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    _build(client, ws, case, A, second_id)
    second = _download(client, ws, case, A, second_id)
    import hashlib

    assert hashlib.sha256(first).hexdigest() == hashlib.sha256(second).hexdigest()


def test_unsafe_archives_rejected():  # type: ignore[no-untyped-def]
    from civictrace.application.export import verify_package_bytes

    slip = io.BytesIO()
    with zipfile.ZipFile(slip, "w") as archive:
        archive.writestr("../../evil.txt", b"x")
        archive.writestr("manifest.json", b"{}")
    assert verify_package_bytes(slip.getvalue())["ok"] is False
    absolute = io.BytesIO()
    with zipfile.ZipFile(absolute, "w") as archive:
        archive.writestr("/tmp/evil.txt", b"x")  # noqa: S108 — attack fixture
    assert verify_package_bytes(absolute.getvalue())["ok"] is False
    assert verify_package_bytes(b"not a zip")["ok"] is False


def test_redaction_workflow_end_to_end(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    contact = _upload(client, ws, case, A, CONTACT_PDF, "contact.pdf", "ct")
    detected = client.post(
        f"/api/v1/cases/{case}/redactions/detect?workspace_id={ws}", headers=A
    ).json()["items"]
    emails = [d for d in detected if d["pattern"] == "email"]
    assert emails, "detector must flag the contact address"
    for proposal in emails:
        approved = client.post(
            f"/api/v1/redactions/{proposal['id']}/approve?workspace_id={ws}&case_id={case}",
            headers=C,
        )
        assert approved.status_code == 200, approved.text
    _renew_review(client, ws, case, ids["claim_id"])
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    package = _build(client, ws, case, A, pkg_id)
    assert package["status"] == "ready"
    content = _download(client, ws, case, A, pkg_id)
    archive = zipfile.ZipFile(io.BytesIO(content))
    snapshot = json.loads(archive.read("snapshot.json"))
    blob = json.dumps(snapshot, ensure_ascii=False)
    assert "engineer@example.com" not in blob
    assert "██" in blob
    assert any("██" in t["text"] for t in snapshot["targets"].values())
    assert any(r["pattern"] == "email" for r in snapshot["redactions"])
    # Originals unchanged in the database.
    pages = client.get(
        f"/api/v1/sources/versions/{contact['version_id']}/pages?workspace_id={ws}",
        headers=A,
    ).json()["items"]
    regions = client.get(
        f"/api/v1/pages/{pages[0]['id']}/regions?workspace_id={ws}", headers=A
    ).json()["items"]
    assert any("engineer@example.com" in r["normalized_text"] for r in regions)


def test_open_redaction_blocks_build(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    contact = _upload(client, ws, case, A, CONTACT_PDF, "contact.pdf", "or")
    pages = client.get(
        f"/api/v1/sources/versions/{contact['version_id']}/pages?workspace_id={ws}",
        headers=A,
    ).json()["items"]
    regions = client.get(
        f"/api/v1/pages/{pages[0]['id']}/regions?workspace_id={ws}", headers=A
    ).json()["items"]
    # Cite the contact page, then detect (proposal stays pending).
    detail = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    vid = detail["versions"][-1]["id"]
    client.post(
        f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}",
        json={
            "source_version_id": contact["version_id"],
            "target_type": "region",
            "target_id": regions[0]["id"],
            "role": "contextualizes",
        },
        headers=A,
    )
    client.post(f"/api/v1/cases/{case}/redactions/detect?workspace_id={ws}", headers=A)
    _renew_review(client, ws, case, ids["claim_id"])
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    built = client.post(
        f"/api/v1/exports/{pkg_id}/build?workspace_id={ws}&case_id={case}", headers=A
    ).json()
    assert built["status"] == "failed"
    assert built["error_code"] == "readiness_blocked"


def test_stale_review_blocks_build(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    detail = client.get(f"/api/v1/claims/{ids['claim_id']}?workspace_id={ws}", headers=A).json()
    client.post(
        f"/api/v1/claim-versions/{detail['versions'][-1]['id']}/links"
        f"?workspace_id={ws}&case_id={case}",
        json={
            "source_version_id": ids["amend"]["version_id"],
            "target_type": "table_cell",
            "target_id": _cell(client, ws, ids["amend"]["version_id"], A, "1200 m")["id"],
            "role": "contextualizes",
        },
        headers=A,
    )
    built = client.post(
        f"/api/v1/exports/{pkg_id}/build?workspace_id={ws}&case_id={case}", headers=A
    ).json()
    assert built["status"] == "failed"
    assert built["error_code"] == "readiness_blocked"


def test_failed_processing_blocks_build(client, store_dir):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_corpus import SourceVersion

    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    with TestingSession() as db:
        version = db.query(SourceVersion).filter_by(id=ids["amend"]["version_id"]).one()
        version.processing_status = "failed"
        db.commit()
    built = client.post(
        f"/api/v1/exports/{pkg_id}/build?workspace_id={ws}&case_id={case}", headers=A
    ).json()
    assert built["status"] == "failed"


def test_correction_export_links_backward(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    first_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    first = _build(client, ws, case, A, first_id)
    assert first["status"] == "ready"
    corrected = client.post(
        f"/api/v1/claims/{ids['claim_id']}/correct?workspace_id={ws}&case_id={case}",
        json={"reason": "measurement record arrived"},
        headers=A,
    )
    assert corrected.status_code == 200, corrected.text
    _approved(client, ws, case, existing_claim_id=ids["claim_id"])
    requested = client.post(
        f"/api/v1/claims/{ids['claim_id']}/exports/request?workspace_id={ws}&case_id={case}",
        json={"supersedes_package_id": first_id},
        headers=A,
    )
    assert requested.status_code == 201, requested.text
    second_id = requested.json()["id"]
    client.post(
        f"/api/v1/exports/{second_id}/approve?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosure: correction"},
        headers=C,
    )
    second = _build(client, ws, case, A, second_id)
    assert second["status"] == "ready"
    content = _download(client, ws, case, A, second_id)
    snapshot = json.loads(zipfile.ZipFile(io.BytesIO(content)).read("snapshot.json"))
    assert snapshot["supersedes"]["package_id"] == first_id
    assert snapshot["supersedes"]["package_hash"] == first["package_hash"]
    assert snapshot["corrections"], "correction linkage packaged"
    old = client.get(f"/api/v1/cases/{case}/exports?workspace_id={ws}", headers=A).json()["items"]
    assert next(p for p in old if p["id"] == first_id)["status"] == "superseded"
    _ = second_id


def test_retract_export_and_expiry(client, store_dir):  # type: ignore[no-untyped-def]
    from datetime import UTC, datetime, timedelta

    from civictrace.infrastructure.models_export import ExportPackage as EP

    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    _build(client, ws, case, A, pkg_id)
    with TestingSession() as db:
        package = db.query(EP).filter_by(id=pkg_id).one()
        package.expires_at = datetime.now(UTC) + timedelta(minutes=30)  # type: ignore[assignment]
        db.commit()
    assert _download(client, ws, case, A, pkg_id)
    with TestingSession() as db:
        package = db.query(EP).filter_by(id=pkg_id).one()
        package.expires_at = datetime.now(UTC) - timedelta(minutes=1)  # type: ignore[assignment]
        db.commit()
    expired = client.get(
        f"/api/v1/exports/{pkg_id}/download?workspace_id={ws}&case_id={case}", headers=A
    )
    assert expired.status_code == 410
    with TestingSession() as db:
        package = db.query(EP).filter_by(id=pkg_id).one()
        package.expires_at = datetime.now(UTC) + timedelta(minutes=30)  # type: ignore[assignment]
        db.commit()
    retracted = client.post(
        f"/api/v1/exports/{pkg_id}/retract?workspace_id={ws}&case_id={case}",
        json={"reason": "disclosed wrong version"},
        headers=C,
    ).json()
    assert retracted["status"] == "retracted"
    assert (
        client.get(
            f"/api/v1/exports/{pkg_id}/download?workspace_id={ws}&case_id={case}", headers=A
        ).status_code
        == 404
    )


def test_separation_of_duties_and_auth(client, store_dir):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    requested = client.post(
        f"/api/v1/claims/{ids['claim_id']}/exports/request?workspace_id={ws}&case_id={case}",
        json={},
        headers=A,
    ).json()
    self_approve = client.post(
        f"/api/v1/exports/{requested['id']}/approve?workspace_id={ws}&case_id={case}",
        json={"reason": "requester approves own"},
        headers=A,
    )
    assert self_approve.status_code == 403
    client.post("/api/v1/workspaces", json={"name": "WS-TMP"}, headers=B)
    with TestingSession() as s:
        bob = s.query(User).filter_by(subject="bob-p11").one()
        client.post(
            f"/api/v1/cases/{case}/members?workspace_id={ws}",
            json={"user_id": bob.id, "role": "viewer", "status": "active"},
            headers=A,
        )
    assert (
        client.post(
            f"/api/v1/claims/{ids['claim_id']}/exports/request?workspace_id={ws}&case_id={case}",
            json={},
            headers=B,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/claims/{ids['claim_id']}/exports/request?workspace_id={ws}&case_id={case}",
            json={},
            headers=headers_for("stranger-p11"),
        ).status_code
        == 404
    )


def test_cli_verifier_round_trip(client, store_dir, tmp_path):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    _build(client, ws, case, A, pkg_id)
    content = _download(client, ws, case, A, pkg_id)
    good = tmp_path / "good.zip"
    good.write_bytes(content)
    result = subprocess.run(  # noqa: S603 — pinned local verifier script
        [sys.executable, "scripts/verify_package.py", "--package", str(good)],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "VERIFIED" in result.stdout
    assert "never claim truth" in result.stdout
    bad = tmp_path / "bad.zip"
    mutated = bytearray(content)
    mutated[500] ^= 1
    bad.write_bytes(bytes(mutated))
    failed = subprocess.run(  # noqa: S603 — pinned local verifier script
        [sys.executable, "scripts/verify_package.py", "--package", str(bad)],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    assert failed.returncode == 1
    assert "FAILED" in failed.stdout
    missing = subprocess.run(  # noqa: S603 — pinned local verifier script
        [sys.executable, "scripts/verify_package.py", "--package", str(tmp_path / "no.zip")],
        capture_output=True,
        text=True,
        cwd=REPO,
    )
    assert missing.returncode == 2


def test_report_labels_and_audit(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _users(client, ws, case)
    ids = _approved(client, ws, case)
    pkg_id = _request_approve(client, ws, case, A, C, ids["claim_id"])
    _build(client, ws, case, A, pkg_id)
    _download(client, ws, case, A, pkg_id)
    content = _download(client, ws, case, A, pkg_id)
    html = zipfile.ZipFile(io.BytesIO(content)).read("report.html").decode()
    assert "approved_for_export" in html
    assert "not present in the collected corpus" in html or "corpus" in html
    assert "LI-042" in html or "1200" in html
    audit = client.get(f"/api/v1/cases/{case}/audit?workspace_id={ws}", headers=B).json()
    actions = [e["action"] for e in audit["items"]]
    for expected in ("export.request", "export.approve", "export.build", "export.download"):
        assert expected in actions
