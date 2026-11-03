"""Canonical one-command demo (EXECUTION.md §11, Phase 12).

Runs the complete quantity-variance workflow through public APIs against a
fresh SQLite + filesystem store: users/roles, five corpus artifacts,
processing, claim/templates/coverage, retrieval, controlling amendment,
variance computation, challenge, unresolved-qualified approval, export and
offline verification. Writes build/canonical.zip and verifies it.

Profiles: core (manual only) and ai (semantic + proposals + visual gate).
Both assert identical deterministic outcomes.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

os.environ["AUTH_MODE"] = "fake"
os.environ["DATABASE_URL"] = "sqlite://"

import canonical_fixtures as fixtures  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import civictrace.infrastructure.models_ai  # noqa: E402,F401
import civictrace.infrastructure.models_claims  # noqa: E402,F401
import civictrace.infrastructure.models_control  # noqa: E402,F401
import civictrace.infrastructure.models_corpus  # noqa: E402,F401
import civictrace.infrastructure.models_export  # noqa: E402,F401
import civictrace.infrastructure.models_processing  # noqa: E402,F401
import civictrace.infrastructure.models_reconcile  # noqa: E402,F401
import civictrace.infrastructure.models_retrieval  # noqa: E402,F401
import civictrace.infrastructure.models_review  # noqa: E402,F401
import civictrace.infrastructure.models_semantic  # noqa: E402,F401
from apps.api.deps import get_session  # noqa: E402
from apps.api.main import app  # noqa: E402
from civictrace.infrastructure.models_identity import Base, User  # noqa: E402

WORDING = (
    "The invoiced quantity exceeds the controlling amended schedule by 60 m "
    "under the selected fixture tolerance; acceptance evidence is not present "
    "in the collected corpus, and timing/approval remains unresolved."
)
TOLERANCE = {"absolute": "10", "precedence": "absolute_first", "rounding": "ROUND_HALF_UP"}

STEPS: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    STEPS.append(f"[{'ok' if condition else 'FAIL'}] {name} {detail}".rstrip())
    if not condition:
        raise SystemExit(f"demo failed at: {name} {detail}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--profile", default="core", choices=["core", "ai"])
    parser.add_argument("--package", type=Path, default=ROOT / "build" / "canonical.zip")
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="civictrace-demo-"))
    os.environ["CIVICTRACE_STORE_PATH"] = str(workdir / "store")
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():  # type: ignore[no-untyped-def]
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _override
    client = TestClient(app, raise_server_exceptions=False)
    alice = {"x-test-issuer": "t", "x-test-subject": "demo-alice"}
    bob = {"x-test-issuer": "t", "x-test-subject": "demo-bob"}
    carol = {"x-test-issuer": "t", "x-test-subject": "demo-carol"}

    ws = client.post("/api/v1/workspaces", json={"name": "WS-DEMO"}, headers=alice).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "canonical demo", "access_basis": "public records"},
        headers=alice,
    ).json()
    with factory() as session:
        user_ids = {u.subject: u.id for u in session.query(User).all()}
    for subject, headers, role in (
        ("demo-bob", bob, "reviewer"),
        ("demo-carol", carol, "disclosure_reviewer"),
    ):
        if subject not in user_ids:
            client.post("/api/v1/workspaces", json={"name": f"WS-{subject}"}, headers=headers)
            with factory() as session:
                user_ids[subject] = session.query(User).filter_by(subject=subject).one().id
        granted = client.post(
            f"/api/v1/cases/{case['id']}/members?workspace_id={ws['id']}",
            json={"user_id": user_ids[subject], "role": role, "status": "active"},
            headers=alice,
        )
        check(f"grant {subject}", granted.status_code == 201, granted.text[:120])
    check("users/roles", True, "alice=case_lead bob=reviewer carol=disclosure_reviewer")

    uploads = {}
    for alias, mime, name in fixtures.DOCUMENTS:
        content = getattr(fixtures, f"doc_{alias}")()
        created = client.post(
            f"/api/v1/cases/{case['id']}/upload-sessions?workspace_id={ws['id']}",
            json={
                "filename": name,
                "declared_mime": mime,
                "declared_size": len(content),
                "source_type": "uploaded",
                "access_basis": "public records",
                "idempotency_key": f"demo-{alias}",
            },
            headers=alice,
        ).json()
        client.put(
            f"/api/v1/upload-sessions/{created['session_id']}/bytes"
            f"?workspace_id={ws['id']}&case_id={case['id']}",
            content=content,
            headers=alice,
        )
        fin = client.post(
            f"/api/v1/upload-sessions/{created['session_id']}/finalize"
            f"?workspace_id={ws['id']}&case_id={case['id']}",
            json={},
            headers=alice,
        ).json()
        run = client.post(
            f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws['id']}&case_id={case['id']}",
            headers=alice,
        ).json()
        uploads[alias] = fin
        check(f"ingest+process {alias}", run["state"] in ("succeeded", "partial"), run["state"])

    client.post(f"/api/v1/packs/seed?workspace_id={ws['id']}", headers=alice)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws['id']}", headers=alice)
    claim = client.post(
        f"/api/v1/cases/{case['id']}/claims?workspace_id={ws['id']}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "LI-042 variance",
            "wording": WORDING,
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=alice,
    ).json()
    claim_id, vid = claim["id"], claim["versions"][0]["id"]
    reqs = client.get(
        f"/api/v1/claims/{claim_id}/requirements?workspace_id={ws['id']}", headers=alice
    ).json()["items"]
    for req in reqs:
        state, scope = "present", f"corpus v1: {req['expected_class']}"
        if req["requirement_key"] == "acceptance":
            client.post(
                f"/api/v1/claims/{claim_id}/records-requests"
                f"?workspace_id={ws['id']}&case_id={case['id']}",
                json={"title": "Request final acceptance certificate", "requirement_id": req["id"]},
                headers=alice,
            )
            state, scope = ("not_present_in_corpus", "corpus v1: schedules, amendments, invoices")
        client.post(
            f"/api/v1/requirements/{req['id']}/coverage"
            f"?workspace_id={ws['id']}&case_id={case['id']}",
            json={"state": state, "search_scope": scope, "reason": "demo"},
            headers=alice,
        )
    check("claim+coverage", True, f"{len(reqs)} requirements tracked")

    exact = client.post(
        f"/api/v1/cases/{case['id']}/retrieval-runs?workspace_id={ws['id']}",
        json={"query_text": "LI-042"},
        headers=alice,
    ).json()
    versions = {c["source_version_id"] for c in exact["candidates"][:10]}
    check(
        "retrieval exact LI-042",
        uploads["01_original_contract"]["version_id"] in versions
        and uploads["02_amendment_2"]["version_id"] in versions,
    )
    table = client.post(
        f"/api/v1/cases/{case['id']}/retrieval-runs?workspace_id={ws['id']}",
        json={"query_text": "1260 m", "routes_requested": ["table"]},
        headers=alice,
    ).json()
    check(
        "retrieval table 1260 m",
        any(
            c["target_type"] == "table_cell" and c["matched_text"] == "1260 m"
            for c in table["candidates"][:5]
        ),
    )

    def _cell(version_id: str, value: str) -> dict:
        tables = client.get(
            f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws['id']}", headers=alice
        ).json()["items"]
        for tbl in tables:
            for cell in tbl["cells"]:
                if cell["normalized_value"] == value:
                    return cell
        raise SystemExit(f"missing cell {value}")

    amend_v = uploads["02_amendment_2"]["version_id"]
    invoice_v = uploads["03_invoice_07_scan"]["version_id"]
    amend_cell = _cell(amend_v, "1200 m")
    invoice_cell = _cell(invoice_v, "1260 m")
    inputs = {}
    for role, version_id, cell in (
        ("permitted", amend_v, amend_cell),
        ("invoiced", invoice_v, invoice_cell),
    ):
        verified = client.post(
            f"/api/v1/cases/{case['id']}/evidence-verifications?workspace_id={ws['id']}",
            json={
                "source_version_id": version_id,
                "target_type": "table_cell",
                "target_id": cell["id"],
                "confirmed_value": cell["normalized_value"],
                "reason": "Inspected this exact synthetic rendered quantity cell",
                "visually_verified": True,
            },
            headers=alice,
        )
        check(f"verify {role} value", verified.status_code == 201, verified.text[:120])
        inputs[role] = {
            "raw": cell["normalized_value"],
            "source_version_id": version_id,
            "target_type": "table_cell",
            "target_id": cell["id"],
            "verification": "extracted_verified",
            "verification_id": verified.json()["id"],
        }
        link = client.post(
            f"/api/v1/claim-versions/{vid}/links?workspace_id={ws['id']}&case_id={case['id']}",
            json={
                "source_version_id": version_id,
                "target_type": "table_cell",
                "target_id": cell["id"],
                "role": "supports",
            },
            headers=alice,
        ).json()
        confirmed = client.post(
            f"/api/v1/links/{link['id']}/confirm?workspace_id={ws['id']}&case_id={case['id']}",
            json={
                "reason": "demo review",
                "visual_verified": True,
                "verification_id": verified.json()["id"],
            },
            headers=alice,
        )
        check(f"confirm {role} link", confirmed.status_code == 200, confirmed.text[:120])
    rel = client.post(
        f"/api/v1/supersession/propose?workspace_id={ws['id']}&case_id={case['id']}",
        json={
            "earlier_version_id": uploads["01_original_contract"]["version_id"],
            "later_version_id": amend_v,
            "applicability": {"line_item": "LI-042"},
            "basis_earlier": {
                "target_type": "table_cell",
                "target_id": _cell(uploads["01_original_contract"]["version_id"], "1000 m")["id"],
            },
            "basis_later": inputs["permitted"],
        },
        headers=alice,
    ).json()
    check("amendment proposal", rel["status"] == "proposed" and rel["confidence"] == "exact")
    reviewed = client.post(
        f"/api/v1/supersession/{rel['id']}/review?workspace_id={ws['id']}&case_id={case['id']}",
        json={"action": "confirm", "reason": "demo: A2 controls LI-042"},
        headers=alice,
    )
    check("amendment confirmation", reviewed.status_code == 200, reviewed.text[:120])
    # Alice owns material decisions; Bob remains eligible for independent challenge.
    for role, citation in inputs.items():
        controlled = client.post(
            f"/api/v1/controlling-decisions?workspace_id={ws['id']}&case_id={case['id']}",
            json={
                "claim_id": claim_id,
                "claim_version_id": vid,
                "input_role": role,
                "scope_label": role,
                "dimensions": {"line_item": "LI-042"},
                "candidate_version_ids": [citation["source_version_id"]],
                "selected_version_id": citation["source_version_id"],
                "selected_target": citation,
                "reason": "demo",
            },
            headers=alice,
        )
        check(f"control {role}", controlled.status_code == 201, controlled.text[:120])
        check(f"confirmed control {role}", controlled.json()["status"] == "confirmed")
    computation = client.post(
        f"/api/v1/cases/{case['id']}/computations?workspace_id={ws['id']}",
        json={
            "recipe_key": "quantity_permitted_vs_invoiced",
            "claim_id": claim_id,
            "claim_version_id": vid,
            "tolerance": dict(TOLERANCE),
            "assumptions": [],
            "inputs": inputs,
        },
        headers=alice,
    ).json()
    check(
        "variance computation",
        computation["state"] == "complete"
        and computation["outputs"]["delta"] == "60"
        and computation["outputs"]["exceeds_tolerance"] is True,
        f"delta={computation['outputs'].get('delta')}",
    )
    if args.profile == "ai":
        client.post(f"/api/v1/models/seed?workspace_id={ws['id']}", headers=alice)
        client.post(
            f"/api/v1/cases/{case['id']}/embeddings/build?workspace_id={ws['id']}",
            json={},
            headers=alice,
        )
        semantic = client.post(
            f"/api/v1/cases/{case['id']}/retrieval-runs?workspace_id={ws['id']}",
            json={
                "query_text": "revised permitted drainage quantity",
                "routes_requested": ["semantic"],
            },
            headers=alice,
        ).json()
        check(
            "semantic recall",
            any("Amendment A2" in c["matched_text"] for c in semantic["candidates"][:5]),
        )
        proposal = client.post(
            f"/api/v1/cases/{case['id']}/ai/propose?workspace_id={ws['id']}",
            json={"operation": "contradiction_suggestion", "payload": {}},
            headers=alice,
        ).json()
        check(
            "AI proposal",
            proposal["status"] == "proposed",
            proposal["operation"] if "operation" in proposal else "",
        )

    alternative = client.post(
        f"/api/v1/claims/{claim_id}/alternatives?workspace_id={ws['id']}&case_id={case['id']}",
        json={"text": "Measurement timing may explain part.", "category": "timing"},
        headers=alice,
    ).json()
    client.post(
        f"/api/v1/alternatives/{alternative['id']}/decide"
        f"?workspace_id={ws['id']}&case_id={case['id']}",
        json={"status": "unresolved", "reason": "demo: timing unresolved"},
        headers=bob,
    )
    for to_state in ("evidence_gathering", "ready_for_challenge"):
        moved = client.post(
            f"/api/v1/claims/{claim_id}/transition?workspace_id={ws['id']}&case_id={case['id']}",
            json={"to_state": to_state},
            headers=alice,
        )
        check(f"transition {to_state}", moved.status_code == 200, moved.text[:120])
    readiness = client.get(
        f"/api/v1/claims/{claim_id}/readiness?workspace_id={ws['id']}&case_id={case['id']}",
        headers=alice,
    ).json()
    check("readiness", readiness["ready"] is True, str(readiness["unmet_gates"]))
    snapshot = client.post(
        f"/api/v1/claims/{claim_id}/challenge/prepare?workspace_id={ws['id']}&case_id={case['id']}",
        headers=bob,
    ).json()
    wording = client.post(
        f"/api/v1/claim-versions/{vid}/wording-approval"
        f"?workspace_id={ws['id']}&case_id={case['id']}",
        json={"reason": "demo: neutral qualified wording"},
        headers=bob,
    )
    check("wording approval", wording.status_code == 200, wording.text[:120])
    decided = client.post(
        f"/api/v1/challenge/{snapshot['id']}/decide?workspace_id={ws['id']}&case_id={case['id']}",
        json={"decision": "challenge_approved", "reason": "demo: amendment and citations verified"},
        headers=bob,
    )
    check("challenge", decided.status_code == 200, decided.text[:120])
    approved_claim = client.post(
        f"/api/v1/claims/{claim_id}/approve-export?workspace_id={ws['id']}&case_id={case['id']}",
        json={"reason": "demo: unresolved-qualified output"},
        headers=carol,
    )
    check("approval", approved_claim.status_code == 200, approved_claim.text[:120])

    requested = client.post(
        f"/api/v1/claims/{claim_id}/exports/request?workspace_id={ws['id']}&case_id={case['id']}",
        json={},
        headers=alice,
    ).json()
    approved_package = client.post(
        f"/api/v1/exports/{requested['id']}/approve?workspace_id={ws['id']}&case_id={case['id']}",
        json={"reason": "demo disclosure"},
        headers=carol,
    )
    check("package approval", approved_package.status_code == 200, approved_package.text[:120])
    built = client.post(
        f"/api/v1/exports/{requested['id']}/build?workspace_id={ws['id']}&case_id={case['id']}",
        headers=alice,
    ).json()
    check("export build", built["status"] == "ready", built.get("error_code", ""))
    content = client.get(
        f"/api/v1/exports/{requested['id']}/download?workspace_id={ws['id']}&case_id={case['id']}",
        headers=alice,
    ).content
    package_path = args.package.resolve()
    package_path.parent.mkdir(parents=True, exist_ok=True)
    package_path.write_bytes(content)
    from civictrace.application.export import verify_package_bytes as verify

    result = verify(content)
    check("offline verify", result["ok"] is True, "; ".join(result["errors"]))
    snapshot_doc = zipfile.ZipFile(io.BytesIO(content)).read("snapshot.json").decode()
    check("report wording", WORDING[:60] in snapshot_doc)
    print("\n".join(STEPS))
    print(f"demo store={workdir / 'store'}")
    print(f"demo profile={args.profile}: PASS; package={package_path} ({len(content)} bytes)")


if __name__ == "__main__":
    main()
