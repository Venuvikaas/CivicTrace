"""Phase 2 failure-matrix + lifecycle tests (SQLite + filesystem store)."""

from __future__ import annotations

import io
import zipfile

import pytest

from civictrace.infrastructure.safety import EICAR
from tests.conftest import TestingSession, headers_for

A = headers_for("alice-p2")
B = headers_for("bob-p2")

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
EICAR_PDF = b"%PDF-1.4\n" + EICAR + b"\n%%EOF\n"
TRUNCATED_PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root"


def _make_xlsx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", "<workbook/>")
        z.writestr("[Content_Types].xml", "<types/>")
    return buf.getvalue()


def _make_bomb() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.bin", b"\x00" * (5 * 1024 * 1024))
    return buf.getvalue()


def _bootstrap(client, headers):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": "WS-P2"}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "corpus case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _upload(client, ws, case, headers, content, mime, name="f.bin", key="k"):  # type: ignore[no-untyped-def]
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": name,
            "declared_mime": mime,
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": f"{key}-{name}",
        },
        headers=headers,
    )
    assert s.status_code == 201, s.text
    sid = s.json()["session_id"]
    put = client.put(
        f"/api/v1/upload-sessions/{sid}/bytes?workspace_id={ws}&case_id={case}",
        content=content,
        headers={**headers, "Content-Type": "application/octet-stream"},
    )
    assert put.status_code == 200, put.text
    fin = client.post(
        f"/api/v1/upload-sessions/{sid}/finalize?workspace_id={ws}&case_id={case}",
        json={},
        headers=headers,
    )
    return fin


def test_clean_pdf_vertical_slice(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    fin = _upload(client, ws, case, A, PDF, "application/pdf", "contract.pdf", "clean")
    assert fin.status_code == 200, fin.text
    body = fin.json()
    assert body["status"] == "accepted" and not body["duplicate_within_case"]
    assert body["artifact_sha256"] and body["job_id"]

    # Immutable original downloadable by member; job queued with stage plan.
    dl = client.get(
        f"/api/v1/sources/versions/{body['version_id']}/original?workspace_id={ws}", headers=A
    )
    assert dl.status_code == 200 and dl.content == PDF
    job = client.get(f"/api/v1/jobs/{body['job_id']}?workspace_id={ws}", headers=A).json()
    assert job["state"] == "queued"
    assert [st["name"] for st in job["stages"]] == [
        "inspect",
        "render",
        "extract",
        "layout",
        "tables",
        "images",
        "normalize",
    ]
    # Provenance panel: source detail shows versions, no successor, no dup note.
    detail = client.get(f"/api/v1/sources/{body['source_id']}?workspace_id={ws}", headers=A).json()
    assert len(detail["versions"]) == 1 and detail["successor_links"] == []
    assert detail["acquisitions"] == []


def test_malware_quarantined_never_enters_corpus(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    fin = _upload(client, ws, case, A, EICAR_PDF, "application/pdf", "evil.pdf", "mal")
    assert fin.status_code == 422
    assert fin.json()["code"] == "malware"
    sources = client.get(f"/api/v1/cases/{case}/sources?workspace_id={ws}", headers=A).json()
    assert sources["items"] == []


def test_mime_spoof_rejected(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    fin = _upload(client, ws, case, A, PNG, "application/pdf", "spoof.pdf", "spoof")
    assert fin.status_code == 422 and fin.json()["code"] == "mime_mismatch"


def test_truncated_pdf_rejected(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    fin = _upload(client, ws, case, A, TRUNCATED_PDF, "application/pdf", "trunc.pdf", "trunc")
    assert fin.status_code == 422 and fin.json()["code"] == "truncated"


def test_zip_bomb_rejected(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    bomb = _make_bomb()
    fin = _upload(
        client,
        ws,
        case,
        A,
        bomb,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "bomb.xlsx",
        "bomb",
    )
    assert fin.status_code == 422 and fin.json()["code"] == "archive_unsafe"


def test_valid_xlsx_accepted(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    fin = _upload(
        client,
        ws,
        case,
        A,
        _make_xlsx(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "boq.xlsx",
        "xlsx",
    )
    assert fin.status_code == 200, fin.text


def test_oversized_rejected(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CIVICTRACE_MAX_UPLOAD_BYTES", "100")
    ws, case = _bootstrap(client, A)
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": "big.pdf",
            "declared_mime": "application/pdf",
            "declared_size": 10_000,
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "big-1",
        },
        headers=A,
    )
    assert s.status_code == 413 and s.json()["code"] == "oversized"


def test_duplicate_same_case_diagnosed_not_merged(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    first = _upload(client, ws, case, A, PDF, "application/pdf", "a.pdf", "dup1").json()
    second = _upload(client, ws, case, A, PDF, "application/pdf", "a-copy.pdf", "dup2").json()
    assert second["duplicate_within_case"] and second["status"] == "duplicate_accepted"
    assert second["source_id"] != first["source_id"]  # distinct source decision
    assert second["artifact_sha256"] == first["artifact_sha256"]  # shared bytes
    detail = client.get(
        f"/api/v1/sources/{second['source_id']}?workspace_id={ws}", headers=A
    ).json()
    assert detail["duplicate_of_artifact"] is True
    assert detail["acquisitions"][0]["kind"] == "duplicate_bytes"


def test_duplicate_across_cases_shares_bytes_without_leak(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case_a = _bootstrap(client, A)
    ws_b, case_b = _bootstrap(client, B)
    assert ws != ws_b
    # Same workspace, second case for Alice to prove cross-case (not cross-workspace).
    case_a2 = client.post(
        f"/api/v1/workspaces/{ws}/cases",
        json={"title": "second case", "access_basis": "public records"},
        headers=A,
    ).json()
    first = _upload(client, ws, case_a, A, PDF, "application/pdf", "a.pdf", "x1").json()
    second = _upload(client, ws, case_a2["id"], A, PDF, "application/pdf", "a.pdf", "x2").json()
    assert second["duplicate_within_case"] is False  # first in THIS case: no leak signal
    assert second["artifact_sha256"] == first["artifact_sha256"]
    _ = case_b


def test_repeat_finalize_is_idempotent(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": "idem.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(PDF),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "idem-1",
        },
        headers=A,
    ).json()
    sid = s["session_id"]
    client.put(
        f"/api/v1/upload-sessions/{sid}/bytes?workspace_id={ws}&case_id={case}",
        content=PDF,
        headers=A,
    )
    url = f"/api/v1/upload-sessions/{sid}/finalize?workspace_id={ws}&case_id={case}"
    r1 = client.post(url, json={}, headers=A).json()
    r2 = client.post(url, json={}, headers=A).json()
    assert r1["source_id"] == r2["source_id"]


def test_interrupted_upload_cannot_finalize(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": "half.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(PDF),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "half-1",
        },
        headers=A,
    ).json()
    fin = client.post(
        f"/api/v1/upload-sessions/{s['session_id']}/finalize?workspace_id={ws}&case_id={case}",
        json={},
        headers=A,
    )
    assert fin.status_code == 409 and fin.json()["code"] == "upload_incomplete"


def test_successor_link_recorded(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, PDF, "application/pdf", "v1.pdf", "sl1").json()
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": "v2.pdf",
            "declared_mime": "image/png",
            "declared_size": len(PNG),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "sl2",
        },
        headers=A,
    ).json()
    client.put(
        f"/api/v1/upload-sessions/{s['session_id']}/bytes?workspace_id={ws}&case_id={case}",
        content=PNG,
        headers=A,
    )
    fin = client.post(
        f"/api/v1/upload-sessions/{s['session_id']}/finalize?workspace_id={ws}&case_id={case}",
        json={"supersedes_version_id": v1["version_id"]},
        headers=A,
    )
    assert fin.status_code == 200, fin.text
    detail = client.get(
        f"/api/v1/sources/{fin.json()['source_id']}?workspace_id={ws}", headers=A
    ).json()
    assert detail["successor_links"] == [
        {
            "earlier": v1["version_id"],
            "later": fin.json()["version_id"],
            "kind": "possible_successor",
        }
    ]


def test_job_retry_cancel_and_sweep(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_corpus import ProcessingJob

    ws, case = _bootstrap(client, A)
    body = _upload(client, ws, case, A, PDF, "application/pdf", "j.pdf", "job").json()
    jid = body["job_id"]
    # Cancel queued job; second cancel fails; retry of canceled fails.
    assert (
        client.post(
            f"/api/v1/jobs/{jid}/cancel?workspace_id={ws}&case_id={case}", headers=A
        ).json()["state"]
        == "canceled"
    )
    assert (
        client.post(
            f"/api/v1/jobs/{jid}/cancel?workspace_id={ws}&case_id={case}", headers=A
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/jobs/{jid}/retry?workspace_id={ws}&case_id={case}", headers=A
        ).status_code
        == 422
    )
    # Simulate worker failure (transient) then retry; non-retryable error blocked.
    with TestingSession() as db:
        job = db.query(ProcessingJob).filter_by(id=jid).one()
        job.state = "failed"
        job.error_code = "transient"
        job.attempts = 1
        db.commit()
    assert (
        client.post(f"/api/v1/jobs/{jid}/retry?workspace_id={ws}&case_id={case}", headers=A).json()[
            "state"
        ]
        == "queued"
    )
    with TestingSession() as db:
        job = db.query(ProcessingJob).filter_by(id=jid).one()
        job.state = "failed"
        job.error_code = "pdf_unsafe"
        db.commit()
    assert (
        client.post(
            f"/api/v1/jobs/{jid}/retry?workspace_id={ws}&case_id={case}", headers=A
        ).status_code
        == 422
    )
    # Stale lease recovery requeues running jobs.
    from datetime import datetime, timedelta

    with TestingSession() as db:
        job = db.query(ProcessingJob).filter_by(id=jid).one()
        job.state = "running"
        job.lease_owner = "dead-worker"
        from civictrace.domain.identity import utcnow

        job.lease_expires_at = utcnow() - timedelta(minutes=5)
        db.commit()
    import json

    from civictrace.infrastructure.models_identity import User

    with TestingSession() as db:
        operator_id = db.query(User).filter_by(subject=A["x-test-subject"]).one().id
    monkeypatch.setenv("CIVICTRACE_OPERATIONS_USERS", json.dumps([operator_id]))
    sweep = client.post(f"/api/v1/ops/jobs/sweep?workspace_id={ws}", headers=A).json()
    assert sweep["requeued"] == 1
    assert (
        client.get(f"/api/v1/jobs/{jid}?workspace_id={ws}", headers=A).json()["state"] == "queued"
    )
    _ = datetime


def test_outbox_dispatch_recovers_after_outage(client, store_dir, monkeypatch):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _upload(client, ws, case, A, PDF, "application/pdf", "o.pdf", "out").json()
    import json

    from civictrace.infrastructure.models_identity import User

    with TestingSession() as db:
        operator_id = db.query(User).filter_by(subject=A["x-test-subject"]).one().id
    monkeypatch.setenv("CIVICTRACE_OPERATIONS_USERS", json.dumps([operator_id]))
    from dramatiq.brokers.stub import StubBroker

    from civictrace.infrastructure.delivery_broker import BrokerPublisher

    class Stream:
        available = False

        def xadd(self, *args, **kwargs):
            if not self.available:
                raise ConnectionError("synthetic broker outage")
            return b"1000-1"

    broker, stream = StubBroker(), Stream()
    publisher = BrokerPublisher(broker, stream)
    monkeypatch.setattr("apps.api.routers_corpus.queue_publisher", lambda: publisher)
    failed = client.post(f"/api/v1/ops/outbox/dispatch?workspace_id={ws}", headers=A)
    assert failed.status_code == 503 and failed.json()["code"] == "broker_unavailable"
    stream.available = True
    sent = 0
    for _ in range(100):
        response = client.post(f"/api/v1/ops/outbox/dispatch?workspace_id={ws}", headers=A)
        assert response.status_code == 200, response.text
        result = response.json()
        assert 0 <= result["dispatched"] <= result["batch_limit"] == 20
        sent += result["dispatched"]
        if result["dispatched"] == 0:
            break
    else:
        raise AssertionError("Bounded outbox drain did not complete")
    assert sent >= 3
    assert broker.queues["default"].qsize() >= 1  # Real Dramatiq producer, stub network only.
    # Unknown acknowledgement/commit windows may redeliver; workers must be idempotent.


def test_cross_case_download_denied(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    body = _upload(client, ws, case, A, PDF, "application/pdf", "s.pdf", "sec").json()
    # Bob: no membership anywhere near this case -> 404, no existence leak.
    assert (
        client.get(
            f"/api/v1/sources/versions/{body['version_id']}/original?workspace_id={ws}",
            headers=B,
        ).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/sources/{body['source_id']}?workspace_id={ws}", headers=B).status_code
        == 404
    )
    assert client.get(f"/api/v1/cases/{case}/sources?workspace_id={ws}", headers=B).status_code in (
        200,
        404,
    )
    if client.get(f"/api/v1/cases/{case}/sources?workspace_id={ws}", headers=B).status_code == 200:
        assert (
            client.get(f"/api/v1/cases/{case}/sources?workspace_id={ws}", headers=B).json()["items"]
            == []
        )


def test_object_store_failure_is_explicit(client, store_dir):  # type: ignore[no-untyped-def]
    from civictrace.application.authz import ActorContext
    from civictrace.application.ingest import IngestError, store_session_bytes
    from civictrace.infrastructure.models_corpus import UploadSession as US
    from civictrace.infrastructure.models_identity import User
    from civictrace.infrastructure.storage import StoreError

    class BrokenStore:
        def put_if_absent(self, key, content):  # type: ignore[no-untyped-def]
            raise StoreError("disk gone")

    ws, case = _bootstrap(client, A)
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": "b.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(PDF),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "broken-1",
        },
        headers=A,
    ).json()
    with TestingSession() as db:
        user = db.query(User).filter_by(subject="alice-p2").one()
        ctx = ActorContext(user.id, ws, case)
        us = db.query(US).filter_by(id=s["session_id"]).one()
        with pytest.raises(IngestError) as e:
            store_session_bytes(db, ctx, us.id, b"x", BrokenStore())  # type: ignore[arg-type]
        assert e.value.code == "store_failure"
