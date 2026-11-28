"""Actual synthetic subprocess/application integration; no Windows OS claims."""

from __future__ import annotations

import hashlib

from tests.conftest import TestingSession
from tests.test_phase3_processing import DIGITAL_PDF, A, _bootstrap, _upload


def test_strict_http_run_refuses_unavailable_backend_without_import(client, store_dir, monkeypatch):
    from civictrace.infrastructure.models_processing import Page, ProcessingRun

    ws, case = _bootstrap(client, A)
    upload = _upload(client, ws, case, A, DIGITAL_PDF, "application/pdf", key="strict")
    monkeypatch.setenv("CIVICTRACE_PROCESSING_ISOLATION", "strict")
    monkeypatch.setattr("civictrace.infrastructure.processing_runner.shutil.which", lambda _: None)
    response = client.post(
        f"/api/v1/jobs/{upload['job_id']}/run?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert response.status_code == 503 and response.json()["code"] == "sandbox_unavailable"
    with TestingSession() as db:
        assert db.query(ProcessingRun).filter_by(job_id=upload["job_id"]).count() == 0
        assert db.query(Page).filter_by(source_version_id=upload["version_id"]).count() == 0


def test_forged_authority_output_is_rejected_atomically(client, store_dir, monkeypatch):
    from civictrace.application import processing
    from civictrace.infrastructure.models_processing import Page, Region

    real = processing.invoke

    def poisoned(request, **kwargs):
        response, facts = real(request, **kwargs)
        response.payload["spans"][0]["verified"] = True
        response.payload["spans"][0]["reviewer_id"] = request.binding.job_id
        return response, facts

    monkeypatch.setattr(processing, "invoke", poisoned)
    ws, case = _bootstrap(client, A)
    upload = _upload(client, ws, case, A, DIGITAL_PDF, "application/pdf", key="poison")
    response = client.post(
        f"/api/v1/jobs/{upload['job_id']}/run?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "failed"
    assert response.json()["error_code"] == "sandbox_output_invalid"
    with TestingSession() as db:
        assert db.query(Page).filter_by(source_version_id=upload["version_id"]).count() == 0
        assert db.query(Region).filter_by(source_version_id=upload["version_id"]).count() == 0
    original = client.get(
        f"/api/v1/sources/versions/{upload['version_id']}/original?workspace_id={ws}",
        headers=A,
    )
    assert hashlib.sha256(original.content).hexdigest() == upload["artifact_sha256"]


def test_cancellation_before_import_discards_completed_result(client, store_dir, monkeypatch):
    from civictrace.application import processing
    from civictrace.application.authz import ActorContext
    from civictrace.infrastructure.models_identity import User
    from civictrace.infrastructure.models_processing import Page

    real = processing.invoke

    def cancel_before_accept(request, **kwargs):
        response = real(request, **kwargs)
        with TestingSession() as db:
            actor = db.query(User).filter_by(subject="alice-p3").one()
            processing.cancel_run(
                db,
                ActorContext(actor.id, request.binding.workspace_id, request.binding.case_id),
                request.binding.run_id,
            )
        return response

    monkeypatch.setattr(processing, "invoke", cancel_before_accept)
    ws, case = _bootstrap(client, A)
    upload = _upload(client, ws, case, A, DIGITAL_PDF, "application/pdf", key="cancel")
    response = client.post(
        f"/api/v1/jobs/{upload['job_id']}/run?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "canceled"
    with TestingSession() as db:
        assert db.query(Page).filter_by(source_version_id=upload["version_id"]).count() == 0


def test_legacy_unbound_job_cannot_enter_parser(client, store_dir):
    from civictrace.infrastructure.models_corpus import ProcessingJob

    ws, case = _bootstrap(client, A)
    upload = _upload(client, ws, case, A, DIGITAL_PDF, "application/pdf", key="unbound")
    with TestingSession() as db:
        job = db.query(ProcessingJob).filter_by(id=upload["job_id"]).one()
        job.progress = {}
        db.commit()
    response = client.post(
        f"/api/v1/jobs/{upload['job_id']}/run?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert (
        response.status_code == 422 and response.json()["code"] == "processing_authority_required"
    )


def test_coarse_mime_mismatch_is_denied_before_archive_parser(client, store_dir, monkeypatch):
    import pytest

    from civictrace.application import ingest

    ws, case = _bootstrap(client, A)

    def forbidden(*args, **kwargs):
        pytest.fail("A declared PDF must not enter the ZIP parser")

    monkeypatch.setattr(ingest, "inspect_zip", forbidden)
    content = b"PK\x03\x04synthetic-mismatch"
    created = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        headers=A,
        json={
            "filename": "looks-like.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "synthetic fixture",
            "idempotency_key": "coarse-mime",
        },
    )
    sid = created.json()["session_id"]
    query = f"workspace_id={ws}&case_id={case}"
    assert (
        client.put(
            f"/api/v1/upload-sessions/{sid}/bytes?{query}", headers=A, content=content
        ).status_code
        == 200
    )
    result = client.post(f"/api/v1/upload-sessions/{sid}/finalize?{query}", headers=A, json={})
    assert result.status_code == 422 and result.json()["code"] == "mime_mismatch"
