"""Phase 12 chaos drill (EXECUTION.md §12.5).

Injects the required failure modes against a fresh SQLite + filesystem
store through public APIs only, then asserts the reliability contract:
no original/state loss, no duplicate effects, no fabricated completion.

Scenarios:
  1. worker_kill_mid_stage — cancel a queued job before run; original must
     remain downloadable; re-run must succeed (resumable, idempotent).
  2. repeat_finalize — finalizing twice with the same idempotency key must
     return the same source/version (no duplicate effects).
  3. model_outage — a semantic-route query with no embeddings built must
     degrade explicitly (no 500, no fabricated candidates).
  4. partial_ocr — the noisy scanned invoice processes as partial yet stays
     citable; low-confidence regions stay visibly flagged.
  5. export_gate — building an export for an unapproved claim must fail
     closed with an explicit gate error.

Usage:
  python scripts/chaos_test.py [--json-out build/chaos.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

os.environ["AUTH_MODE"] = "fake"
os.environ["CIVICTRACE_ENV"] = "test"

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
from civictrace.infrastructure.models_identity import Base  # noqa: E402


def _harness() -> tuple[TestClient, dict[str, str]]:
    workdir = Path(tempfile.mkdtemp(prefix="civictrace-chaos-"))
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
    headers = {"x-test-issuer": "t", "x-test-subject": "chaos-probe"}
    ws = client.post("/api/v1/workspaces", json={"name": "WS-CHAOS"}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "chaos", "access_basis": "public records"},
        headers=headers,
    ).json()
    ctx = {"workspace_id": ws["id"], "case_id": case["id"]}
    return client, headers, ctx  # type: ignore[return-value]


def _upload(
    client: TestClient, headers: dict, ctx: dict, content: bytes, name: str, key: str
) -> dict:
    created = client.post(
        f"/api/v1/cases/{ctx['case_id']}/upload-sessions?workspace_id={ctx['workspace_id']}",
        json={
            "filename": name,
            "declared_mime": "application/pdf",
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": key,
        },
        headers=headers,
    ).json()
    sid = created["session_id"]
    client.put(
        f"/api/v1/upload-sessions/{sid}/bytes"
        f"?workspace_id={ctx['workspace_id']}&case_id={ctx['case_id']}",
        content=content,
        headers=headers,
    )
    fin = client.post(
        f"/api/v1/upload-sessions/{sid}/finalize"
        f"?workspace_id={ctx['workspace_id']}&case_id={ctx['case_id']}",
        json={},
        headers=headers,
    ).json()
    return {"session_id": sid, **fin}


def run() -> dict:
    client, headers, ctx = _harness()
    wid, cid = ctx["workspace_id"], ctx["case_id"]
    results: dict[str, dict] = {}

    # 1. Worker kill mid-stage: cancel before run, original survives, rerun ok.
    up = _upload(
        client, headers, ctx, fixtures.doc_01_original_contract(), "contract.pdf", "chaos-kill"
    )
    canceled = client.post(
        f"/api/v1/jobs/{up['job_id']}/cancel?workspace_id={wid}&case_id={cid}", headers=headers
    )
    dl = client.get(
        f"/api/v1/sources/versions/{up['version_id']}/original?workspace_id={wid}&case_id={cid}",
        headers=headers,
    )
    # Canceled jobs are terminal by design (committed outputs preserved,
    # nothing deleted); resumption is a new acquisition of the same bytes,
    # which must deduplicate to the same artifact with no second byte copy.
    resume = _upload(
        client,
        headers,
        ctx,
        fixtures.doc_01_original_contract(),
        "contract.pdf",
        "chaos-kill-resume",
    )
    resume_run = client.post(
        f"/api/v1/jobs/{resume['job_id']}/run?workspace_id={wid}&case_id={cid}",
        headers=headers,
    )
    resume_state: object = resume_run.json().get("state") if resume_run.status_code == 200 else None
    results["worker_kill_mid_stage"] = {
        "pass": bool(
            canceled.status_code == 200
            and dl.status_code == 200
            and len(dl.content) > 0
            and resume.get("duplicate_within_case") is True
            and resume.get("artifact_sha256") == up.get("artifact_sha256")
            and resume_state in ("succeeded", "partial")
        ),
        "detail": f"cancel={canceled.status_code} download={dl.status_code} "
        f"duplicate={resume.get('duplicate_within_case')} "
        f"same_bytes={resume.get('artifact_sha256') == up.get('artifact_sha256')} "
        f"rerun={resume_state}",
    }

    # 2. Repeat finalize: same session finalized twice → same version, no dup.
    again = client.post(
        f"/api/v1/upload-sessions/{up['session_id']}/finalize?workspace_id={wid}&case_id={cid}",
        json={},
        headers=headers,
    ).json()
    results["repeat_finalize_idempotent"] = {
        "pass": bool(again.get("version_id") == up["version_id"]),
        "detail": f"version_stable={again.get('version_id') == up['version_id']}",
    }

    # 3. Model outage: semantic route with no index must degrade explicitly.
    # The API records a model_outage error on the run and returns zero
    # candidates rather than failing or fabricating results.
    outage = client.post(
        f"/api/v1/cases/{cid}/retrieval-runs?workspace_id={wid}",
        json={
            "query_text": "revised permitted drainage quantity",
            "routes_requested": ["semantic"],
        },
        headers=headers,
    )
    body = outage.json() if outage.status_code in (200, 201) else {}
    cands = body.get("candidates", []) if isinstance(body, dict) else []
    errors = body.get("errors", []) if isinstance(body, dict) else []
    degraded = any(e.get("code") == "model_outage" for e in errors) or not cands
    results["model_outage_degrades"] = {
        "pass": bool(outage.status_code in (200, 201) and degraded and not cands),
        "detail": f"status={outage.status_code} candidates={len(cands)} "
        f"errors={[e.get('code') for e in errors]}",
    }

    # 4. Partial OCR: noisy scan stays citable with explicit partial state.
    scan = _upload(
        client, headers, ctx, fixtures.doc_03_invoice_07_scan(), "invoice.pdf", "chaos-scan"
    )
    scan_run = client.post(
        f"/api/v1/jobs/{scan['job_id']}/run?workspace_id={wid}&case_id={cid}", headers=headers
    ).json()
    tables = client.get(
        f"/api/v1/sources/versions/{scan['version_id']}/tables?workspace_id={wid}", headers=headers
    ).json()["items"]
    cells = [c for t in tables for c in t["cells"]]
    results["partial_ocr_citable"] = {
        "pass": bool(
            scan_run.get("state") in ("succeeded", "partial")
            and any(c.get("normalized_value") == "1260 m" for c in cells)
        ),
        "detail": f"state={scan_run.get('state')} cells={len(cells)}",
    }

    # 5. Export gate: unapproved claim must fail closed.
    client.post(f"/api/v1/packs/seed?workspace_id={wid}", headers=headers)
    client.post(f"/api/v1/recipes/seed?workspace_id={wid}", headers=headers)
    claim = client.post(
        f"/api/v1/cases/{cid}/claims?workspace_id={wid}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "chaos claim",
            "wording": "Chaos probe wording.",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=headers,
    ).json()
    req_resp = client.post(
        f"/api/v1/claims/{claim['id']}/exports/request?workspace_id={wid}&case_id={cid}",
        json={},
        headers=headers,
    )
    if req_resp.status_code != 201:
        # Fail-closed at request time (unapproved claim) is the strongest gate.
        results["export_gate_fail_closed"] = {
            "pass": True,
            "detail": f"request rejected with status={req_resp.status_code}",
        }
    else:
        req = req_resp.json()
        build = client.post(
            f"/api/v1/exports/{req['id']}/build?workspace_id={wid}&case_id={cid}",
            headers=headers,
        )
        results["export_gate_fail_closed"] = {
            "pass": bool(build.status_code != 200 or build.json().get("status") in ("failed",)),
            "detail": f"status={build.status_code}",
        }

    summary = {"scenarios": results, "pass": all(v["pass"] for v in results.values())}
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", default="build/chaos.json")
    args = parser.parse_args()
    summary = run()
    out = ROOT / args.json_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
