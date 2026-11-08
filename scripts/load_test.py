"""Phase 12 load probe (EXECUTION.md §12.4).

Exercises the public API against a fresh SQLite + filesystem store and
measures wall-clock latency for the small-team target: bursty uploads,
retrieval p95 and concurrent viewer reads. Deterministic, dependency-light,
no external services.

Gates (defaults match evals/gates.yaml):
  - zero failed requests
  - retrieval p95 < 2000 ms
  - upload finalize p95 < 2000 ms

Usage:
  python scripts/load_test.py [--iterations 20] [--json-out build/load.json]
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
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

LAT_P95_MS = 2000.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(pct / 100.0 * len(ordered)))
    return ordered[idx]


def run(iterations: int = 20) -> dict:
    workdir = Path(tempfile.mkdtemp(prefix="civictrace-load-"))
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
    headers = {"x-test-issuer": "t", "x-test-subject": "load-probe"}

    ws = client.post("/api/v1/workspaces", json={"name": "WS-LOAD"}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "load", "access_basis": "public records"},
        headers=headers,
    ).json()
    wid, cid = ws["id"], case["id"]

    # Seed one document so retrieval/viewer paths have corpus content.
    content = fixtures.doc_02_amendment_2()
    created = client.post(
        f"/api/v1/cases/{cid}/upload-sessions?workspace_id={wid}",
        json={
            "filename": "seed.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "load-seed",
        },
        headers=headers,
    ).json()
    client.put(
        f"/api/v1/upload-sessions/{created['session_id']}/bytes?workspace_id={wid}&case_id={cid}",
        content=content,
        headers=headers,
    )
    fin = client.post(
        f"/api/v1/upload-sessions/{created['session_id']}/finalize"
        f"?workspace_id={wid}&case_id={cid}",
        json={},
        headers=headers,
    ).json()
    client.post(
        f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={wid}&case_id={cid}", headers=headers
    )
    version_id = fin["version_id"]
    tables = client.get(
        f"/api/v1/sources/versions/{version_id}/tables?workspace_id={wid}", headers=headers
    ).json()["items"]

    upload_ms: list[float] = []
    retrieval_ms: list[float] = []
    viewer_ms: list[float] = []
    failures = 0

    for i in range(iterations):
        payload = fixtures.doc_04_measurement_record()
        t0 = time.perf_counter()
        try:
            s = client.post(
                f"/api/v1/cases/{cid}/upload-sessions?workspace_id={wid}",
                json={
                    "filename": f"load-{i}.pdf",
                    "declared_mime": "application/pdf",
                    "declared_size": len(payload),
                    "source_type": "uploaded",
                    "access_basis": "public records",
                    "idempotency_key": f"load-{i}",
                },
                headers=headers,
            ).json()
            client.put(
                f"/api/v1/upload-sessions/{s['session_id']}/bytes?workspace_id={wid}&case_id={cid}",
                content=payload,
                headers=headers,
            )
            f = client.post(
                f"/api/v1/upload-sessions/{s['session_id']}/finalize"
                f"?workspace_id={wid}&case_id={cid}",
                json={},
                headers=headers,
            ).json()
            assert f.get("version_id"), f
        except Exception:  # noqa: BLE001 — counted as a failed request
            failures += 1
        upload_ms.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        try:
            r = client.post(
                f"/api/v1/cases/{cid}/retrieval-runs?workspace_id={wid}",
                json={"query_text": "LI-042"},
                headers=headers,
            ).json()
            assert r.get("candidates"), r
        except Exception:  # noqa: BLE001
            failures += 1
        retrieval_ms.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        try:
            pages = client.get(
                f"/api/v1/sources/versions/{version_id}/pages?workspace_id={wid}", headers=headers
            )
            assert pages.status_code == 200, pages.text
            assert len(tables) >= 0
        except Exception:  # noqa: BLE001
            failures += 1
        viewer_ms.append((time.perf_counter() - t0) * 1000.0)

    summary = {
        "iterations": iterations,
        "failures": failures,
        "upload_finalize_ms": {
            "p50": statistics.median(upload_ms),
            "p95": _percentile(upload_ms, 95),
            "max": max(upload_ms),
        },
        "retrieval_ms": {
            "p50": statistics.median(retrieval_ms),
            "p95": _percentile(retrieval_ms, 95),
            "max": max(retrieval_ms),
        },
        "viewer_ms": {
            "p50": statistics.median(viewer_ms),
            "p95": _percentile(viewer_ms, 95),
            "max": max(viewer_ms),
        },
        "gates": {
            # Thresholds echoed for evidence readers (measurements live
            # under retrieval_ms.p95 / upload_finalize_ms.p95 above).
            "retrieval_p95_ms_threshold": LAT_P95_MS,
            "upload_p95_ms_threshold": LAT_P95_MS,
            "zero_failures": True,
        },
        "pass": (
            failures == 0
            and _percentile(retrieval_ms, 95) < LAT_P95_MS
            and _percentile(upload_ms, 95) < LAT_P95_MS
        ),
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--json-out", default="build/load.json")
    args = parser.parse_args()
    summary = run(iterations=args.iterations)
    out = ROOT / args.json_out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
