"""Real strict-container poisoned stdout and atomic HTTP rejection; synthetic data only."""

from __future__ import annotations

import hashlib
import json
import os
import re

import pymupdf
import pytest

from civictrace.infrastructure.models_processing import (
    DerivedRepresentation,
    Diagnostic,
    ExtractedTable,
    ImageRegion,
    Page,
    Region,
    TableCell,
)
from tests.conftest import TestingSession
from tests.test_linux_processing_isolation import actual_linux_runtime  # noqa:F401
from tests.test_phase3_processing import A, _bootstrap, _upload

pytestmark = pytest.mark.integration


@pytest.mark.parametrize(
    "attack,error_code",
    [
        ("malformed", "sandbox_output_invalid"),
        ("foreign_binding", "sandbox_result_mismatch"),
        ("authority", "sandbox_output_invalid"),
    ],
)
def test_real_poisoned_child_output_is_rejected_atomically(
    client, store_dir, monkeypatch, attack, error_code
):
    images = json.loads(os.environ.get("CIVICTRACE_LINUX_OUTPUT_ADVERSARY_IMAGES", "{}"))
    image = images.get(attack, "")
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", image), "Build the documented test-only images"
    monkeypatch.setenv("CIVICTRACE_PROCESSING_ISOLATION", "strict")
    monkeypatch.delenv("CIVICTRACE_UNSAFE_PROCESSING_ACK", raising=False)
    monkeypatch.delenv("CIVICTRACE_PROCESSING_FIXTURE_SHA256", raising=False)
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "Synthetic atomic-rejection evidence")
        content = document.tobytes()
    ws, case = _bootstrap(client, A)
    upload = _upload(client, ws, case, A, content, "application/pdf", key=attack)
    # A real pinned adversarial appliance emits the poison; invoke is not mocked.
    monkeypatch.setenv("CIVICTRACE_PROCESSING_IMAGE", image)
    response = client.post(
        f"/api/v1/jobs/{upload['job_id']}/run?workspace_id={ws}&case_id={case}", headers=A
    )
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "failed"
    assert response.json()["error_code"] == error_code
    with TestingSession() as db:
        for model in (
            DerivedRepresentation,
            Page,
            Region,
            ExtractedTable,
            TableCell,
            ImageRegion,
            Diagnostic,
        ):
            assert db.query(model).filter_by(source_version_id=upload["version_id"]).count() == 0
    original = client.get(
        f"/api/v1/sources/versions/{upload['version_id']}/original?workspace_id={ws}", headers=A
    )
    assert original.status_code == 200
    assert hashlib.sha256(original.content).hexdigest() == upload["artifact_sha256"]
