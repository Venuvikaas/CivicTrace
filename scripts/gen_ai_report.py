"""Generate the Phase 9 AI proposal evaluation report (committed evidence).

Builds the canonical synthetic corpus through public APIs, runs the
operation-level checks plus the visual benchmark, and writes
evals/reports/ai_proposals_v1.json with model provenance.
"""

from __future__ import annotations

import json
import os
import struct
import tempfile
from datetime import UTC, datetime
from pathlib import Path

os.environ["AUTH_MODE"] = "fake"
os.environ["CIVICTRACE_ENV"] = "test"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import civictrace.infrastructure.models_ai  # noqa: E402,F401
import civictrace.infrastructure.models_claims  # noqa: E402,F401
import civictrace.infrastructure.models_control  # noqa: E402,F401
import civictrace.infrastructure.models_corpus  # noqa: E402,F401
import civictrace.infrastructure.models_processing  # noqa: E402,F401
import civictrace.infrastructure.models_reconcile  # noqa: E402,F401
import civictrace.infrastructure.models_retrieval  # noqa: E402,F401
import civictrace.infrastructure.models_semantic  # noqa: E402,F401
from apps.api.deps import get_session  # noqa: E402
from apps.api.main import app  # noqa: E402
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

HEADERS = {"x-test-issuer": "test-issuer", "x-test-subject": "ai-reporter"}
ROOT = Path(__file__).resolve().parents[1]


def _png(w: int = 320, h: int = 240) -> bytes:
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00" * 8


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
        ws = client.post(
            "/api/v1/workspaces", json={"name": "WS-AI-BASELINE"}, headers=HEADERS
        ).json()
        case = client.post(
            f"/api/v1/workspaces/{ws['id']}/cases",
            json={"title": "ai baseline", "access_basis": "public records"},
            headers=HEADERS,
        ).json()
        docs = (
            ("contract.pdf", "application/pdf", CONTRACT_PDF),
            ("photo.png", "image/png", _png()),
        )
        for name, mime, content in docs:
            s = client.post(
                f"/api/v1/cases/{case['id']}/upload-sessions?workspace_id={ws['id']}",
                json={
                    "filename": name,
                    "declared_mime": mime,
                    "declared_size": len(content),
                    "source_type": "uploaded",
                    "access_basis": "public records",
                    "idempotency_key": f"ai-{name}",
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
        operations = client.get(
            f"/api/v1/ai/operations?workspace_id={ws['id']}", headers=HEADERS
        ).json()["items"]
        evaluation = client.post(
            f"/api/v1/cases/{case['id']}/ai/eval?workspace_id={ws['id']}",
            headers=HEADERS,
        ).json()
        benchmark = client.post(
            f"/api/v1/cases/{case['id']}/visual/benchmark?workspace_id={ws['id']}",
            headers=HEADERS,
        ).json()
        evidence = {
            "report": "AI proposal operations: contracts, validation, gates, visual benchmark",
            "generated_at": datetime.now(UTC).isoformat(),
            "operations": [
                {
                    "operation": op["operation"],
                    "fallback": op["fallback"],
                    "eval_task": op["eval_task"],
                    "acceptance": op["acceptance"],
                }
                for op in operations
            ],
            "evaluation": evaluation,
            "visual_benchmark": benchmark,
            "visual_gate": "closed by default; opens only on operator decision "
            "after a passing benchmark",
        }
        out = ROOT / "evals" / "reports" / "ai_proposals_v1.json"
        out.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"AI report written to {out}")
        print(json.dumps(evaluation.get("gates", {}), indent=2))


if __name__ == "__main__":
    main()
