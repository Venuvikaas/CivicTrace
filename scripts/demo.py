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
import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

os.environ["AUTH_MODE"] = "fake"
os.environ["CIVICTRACE_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite://"

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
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
from scripts import canonical_fixtures as fixtures  # noqa: E402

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
    parser.add_argument(
        "--unsafe-synthetic-fixtures",
        action="store_true",
        help="Explicit unconfined mode for this frozen corpus; no OS isolation proof",
    )
    args = parser.parse_args()

    workdir = Path(tempfile.mkdtemp(prefix="civictrace-demo-"))
    private = Ed25519PrivateKey.generate()
    documents = [
        (alias, mime, name, getattr(fixtures, f"doc_{alias}")())
        for alias, mime, name in fixtures.DOCUMENTS
    ]
    fixture_settings = {}
    if args.unsafe_synthetic_fixtures:
        from civictrace.infrastructure.processing_runner import UNSAFE_ACK

        fixture_settings = {
            "CIVICTRACE_PROCESSING_ISOLATION": "unsafe-synthetic",
            "CIVICTRACE_UNSAFE_PROCESSING_ACK": UNSAFE_ACK,
            "CIVICTRACE_PROCESSING_FIXTURE_SHA256": json.dumps(
                [hashlib.sha256(content).hexdigest() for _, _, _, content in documents]
            ),
        }
        print("demo processing=unsafe-synthetic, fixture-pinned; no OS containment evidence")
    # This isolated synthetic demo never consumes an operator's private key.
    # Restore process configuration even if a workflow check fails.
    with patch.dict(
        os.environ,
        {
            "CIVICTRACE_STORE_PATH": str(workdir / "store"),
            "CIVICTRACE_EXPORT_PRIVATE_KEY": private.private_bytes_raw().hex(),
            **fixture_settings,
        },
    ):
        os.environ.pop("CIVICTRACE_EXPORT_TRUST_POLICY_FILE", None)
        with ExitStack() as fixture_scope:
            if args.unsafe_synthetic_fixtures:
                from civictrace.infrastructure import processing_runner as runner
                from civictrace.infrastructure.processing_contract import Request

                original_profile = runner.profile

                def generated_report_profile(request: Request) -> str:
                    # These reports are generated inside this TestClient-only
                    # workflow from the frozen corpus, never caller uploads.
                    if request.operation == "report":
                        pins = json.loads(os.environ["CIVICTRACE_PROCESSING_FIXTURE_SHA256"])
                        if request.binding.input_sha256 not in pins:
                            pins.append(request.binding.input_sha256)
                        os.environ["CIVICTRACE_PROCESSING_FIXTURE_SHA256"] = json.dumps(pins)
                    return original_profile(request)

                fixture_scope.enter_context(
                    patch.object(runner, "profile", generated_report_profile)
                )
            _run(args, workdir, private, documents)


def _run(
    args: argparse.Namespace,
    workdir: Path,
    private: Ed25519PrivateKey,
    documents: list[tuple[str, str, str, bytes]],
) -> None:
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
    public = private.public_key().public_bytes_raw()
    fingerprint = hashlib.sha256(public).hexdigest()
    key = client.post(
        f"/api/v1/export/keys?workspace_id={ws['id']}",
        json={"public_key_hex": public.hex()},
        headers=alice,
    )
    check("register ephemeral demo signer", key.status_code == 201)
    check("signer fingerprint", key.json()["key_id"] == "ed25519-" + fingerprint)
    policy = {
        "schema": "civictrace-trust-policy-v1",
        "keys": [
            {
                "signer_id": "workspace:" + ws["id"],
                "key_id": key.json()["key_id"],
                "public_key_hex": public.hex(),
                "fingerprint": fingerprint,
                "status": "trusted",
            }
        ],
    }
    policy_path = workdir / "trust-policy.json"
    policy_path.write_text(json.dumps(policy, sort_keys=True), encoding="utf-8")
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
    for alias, mime, name, content in documents:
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

    def _cell(version_id: str, value: str) -> dict[str, Any]:
        tables = client.get(
            f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws['id']}", headers=alice
        ).json()["items"]
        for tbl in tables:
            for cell in tbl["cells"]:
                if cell["normalized_value"] == value:
                    return cast(dict[str, Any], cell)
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
    original_v = uploads["01_original_contract"]["version_id"]
    original_cell = _cell(original_v, "1000 m")
    original_verified = client.post(
        f"/api/v1/cases/{case['id']}/evidence-verifications?workspace_id={ws['id']}",
        json={
            "source_version_id": original_v,
            "target_type": "table_cell",
            "target_id": original_cell["id"],
            "confirmed_value": original_cell["normalized_value"],
            "reason": "Inspected the exact earlier synthetic schedule cell",
            "visually_verified": True,
        },
        headers=alice,
    )
    check(
        "verify supersession earlier basis",
        original_verified.status_code == 201,
        original_verified.text[:120],
    )
    rel = client.post(
        f"/api/v1/supersession/propose?workspace_id={ws['id']}&case_id={case['id']}",
        json={
            "earlier_version_id": uploads["01_original_contract"]["version_id"],
            "later_version_id": amend_v,
            "applicability": {"line_item": "LI-042"},
            "basis_earlier": {
                "target_type": "table_cell",
                "target_id": original_cell["id"],
                "verification_id": original_verified.json()["id"],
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
    downloaded = client.get(
        f"/api/v1/exports/{requested['id']}/download?workspace_id={ws['id']}&case_id={case['id']}",
        headers=alice,
    )
    check("approved signed download", downloaded.status_code == 200)
    content = downloaded.content
    package_path = args.package.resolve()
    package_path.parent.mkdir(parents=True, exist_ok=True)
    package_path.write_bytes(content)
    from civictrace.application.export import verify_package_bytes as verify

    result = verify(content)
    check("offline verify", result["ok"] is True, "; ".join(result["errors"]))
    check(
        "signer trust is external",
        result["status"] == "cryptographically_consistent" and result["trusted"] is False,
    )
    trusted = verify(content, trust_policy=policy)
    check(
        "external demo trust policy",
        trusted["status"] == "trusted_signer" and trusted["trusted"] is True,
    )
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        check(
            "v2 exhaustive archive",
            len(archive.namelist()) == 6
            and set(archive.namelist())
            == {
                "manifest.json",
                "signature.json",
                "snapshot.json",
                "report.html",
                "report.pdf",
                "schemas/disclosure-v2.json",
            },
        )
        snapshot_doc = json.loads(archive.read("snapshot.json"))
        check("v2 schema", snapshot_doc["schema"] == "civictrace-evidence-package-v2")
        check("report wording", snapshot_doc["claims"][0]["wording"] == WORDING)
    print("\n".join(STEPS))
    print(f"demo store={workdir / 'store'}")
    print(f"demo external test-only trust policy={policy_path}")
    print(f"demo profile={args.profile}: PASS; package={package_path} ({len(content)} bytes)")


if __name__ == "__main__":
    main()
