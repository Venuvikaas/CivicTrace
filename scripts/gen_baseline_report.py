"""Generate the Phase 5 baseline retrieval report (committed evidence).

Builds the canonical synthetic corpus through public APIs, runs the gold
evaluation, and writes evals/reports/retrieval_baseline_v1.json with model/
router/index provenance. Re-run after any retrieval change; release gates on
the exact/table recall gates reported here.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

os.environ["AUTH_MODE"] = "fake"
os.environ["CIVICTRACE_ENV"] = "test"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import civictrace.infrastructure.models_claims  # noqa: E402,F401
import civictrace.infrastructure.models_corpus  # noqa: E402,F401
import civictrace.infrastructure.models_processing  # noqa: E402,F401
import civictrace.infrastructure.models_retrieval  # noqa: E402,F401
from apps.api.deps import get_session  # noqa: E402
from apps.api.main import app  # noqa: E402
from civictrace.domain.retrieval import (  # noqa: E402
    FUSION_VERSION,
    INDEX_VERSION,
    ROUTER_VERSION,
)
from civictrace.infrastructure.models_identity import Base  # noqa: E402

CONTRACT_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
    b"BT (Contract CT-DEMO-001 Drainage channel lining LI-042) Tj ET\n"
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

HEADERS = {"x-test-issuer": "test-issuer", "x-test-subject": "baseline-reporter"}
ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    def _override_session():  # type: ignore[no-untyped-def]
        session = testing_session()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _override_session
    with tempfile.TemporaryDirectory() as store:
        os.environ["CIVICTRACE_STORE_PATH"] = str(Path(store) / "store")
        client = TestClient(app, raise_server_exceptions=False)
        ws = client.post("/api/v1/workspaces", json={"name": "WS-BASELINE"}, headers=HEADERS).json()
        case = client.post(
            f"/api/v1/workspaces/{ws['id']}/cases",
            json={"title": "baseline", "access_basis": "public records"},
            headers=HEADERS,
        ).json()
        for name, content in (("contract.pdf", CONTRACT_PDF), ("invoice.pdf", INVOICE_PDF)):
            s = client.post(
                f"/api/v1/cases/{case['id']}/upload-sessions?workspace_id={ws['id']}",
                json={
                    "filename": name,
                    "declared_mime": "application/pdf",
                    "declared_size": len(content),
                    "source_type": "uploaded",
                    "access_basis": "public records",
                    "idempotency_key": f"baseline-{name}",
                },
                headers=HEADERS,
            ).json()
            client.put(
                f"/api/v1/upload-sessions/{s['session_id']}/bytes"
                f"?workspace_id={ws['id']}&case_id={case['id']}",
                content=content,
                headers=HEADERS,
            )
            fin = client.post(
                f"/api/v1/upload-sessions/{s['session_id']}/finalize"
                f"?workspace_id={ws['id']}&case_id={case['id']}",
                json={},
                headers=HEADERS,
            ).json()
            client.post(
                f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws['id']}&case_id={case['id']}",
                headers=HEADERS,
            )
        client.post(f"/api/v1/gold-queries/seed?workspace_id={ws['id']}", headers=HEADERS)
        report = client.post(
            f"/api/v1/cases/{case['id']}/retrieval-eval?workspace_id={ws['id']}",
            headers=HEADERS,
        ).json()
        evidence = {
            "report": "retrieval baseline (exact/metadata/lexical/table; no embeddings)",
            "generated_at": datetime.now(UTC).isoformat(),
            "router_version": ROUTER_VERSION,
            "fusion_version": FUSION_VERSION,
            "index_version": INDEX_VERSION,
            "corpus": "canonical synthetic fixture: contract CT-DEMO-001, invoice INV-007",
            "slices": ["identifiers", "punctuation", "numeric/table", "multilingual"],
            **report,
        }
        out = ROOT / "evals" / "reports" / "retrieval_baseline_v1.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"baseline report written to {out}")
        print(json.dumps(report.get("gates", {}), indent=2))


if __name__ == "__main__":
    main()
