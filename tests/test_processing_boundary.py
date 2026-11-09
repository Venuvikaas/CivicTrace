"""Application validation/fail-closed evidence, not Linux containment evidence."""

from __future__ import annotations

import copy
import hashlib
from uuid import uuid4

import pytest

from civictrace.infrastructure.processing_contract import (
    MAX_RESULT,
    BoundaryError,
    Observations,
    Response,
    decode,
    encode,
    validate_response,
)
from civictrace.infrastructure.processing_runner import UNSAFE_ACK, invoke, make_request, profile


def observation() -> dict:
    return {
        "pages": [{"index": 0, "width_pt": 612.0, "height_pt": 792.0}],
        "spans": [
            {
                "page_index": 0,
                "raw": "synthetic",
                "normalized": "synthetic",
                "bbox": [1.0, 1.0, 10.0, 10.0],
                "reading_order": 0,
                "confidence": 0.95,
            }
        ],
        "tables": [],
        "images": [],
        "diagnostics": [],
        "unavailable": [],
        "processors": {"parser": "test"},
    }


def test_strict_default_refuses_unavailable_backend_before_spawn(monkeypatch):
    monkeypatch.delenv("CIVICTRACE_PROCESSING_ISOLATION", raising=False)
    monkeypatch.setattr("civictrace.infrastructure.processing_runner.shutil.which", lambda _: None)

    def forbidden(*args, **kwargs):
        pytest.fail("A parser process must not be launched")

    monkeypatch.setattr("civictrace.infrastructure.processing_runner.subprocess.Popen", forbidden)
    with pytest.raises(BoundaryError, match="sandbox_unavailable"):
        invoke(make_request("extract", b"%PDF-1.4\n%%EOF", "application/pdf"))


@pytest.mark.parametrize(
    "environment,ack,pinned",
    [
        ("production", UNSAFE_ACK, True),
        ("development", "", True),
        ("test", UNSAFE_ACK, False),
    ],
)
def test_unsafe_profile_requires_nonproduction_ack_and_exact_pin(
    monkeypatch,
    environment,
    ack,
    pinned,
):
    request = make_request("extract", b"synthetic", "application/pdf")
    monkeypatch.setenv("CIVICTRACE_PROCESSING_ISOLATION", "unsafe-synthetic")
    monkeypatch.setenv("CIVICTRACE_ENV", environment)
    monkeypatch.setenv("CIVICTRACE_UNSAFE_PROCESSING_ACK", ack)
    monkeypatch.setenv(
        "CIVICTRACE_PROCESSING_FIXTURE_SHA256",
        encode([hashlib.sha256(b"synthetic").hexdigest()] if pinned else []).decode(),
    )
    with pytest.raises(BoundaryError, match="unsafe_processing_denied"):
        profile(request)


def test_legacy_stage_never_executes_parser_callback():
    from civictrace.infrastructure.sandbox import SandboxViolation, execute_stage

    with pytest.raises(SandboxViolation, match="in_process_parser_forbidden"):
        execute_stage("parser", lambda: pytest.fail("Callback executed in trusted process"))


@pytest.mark.parametrize("field", ["job_id", "run_id", "workspace_id", "case_id", "nonce"])
def test_foreign_result_identity_is_rejected(field):
    request = make_request("extract", b"synthetic", "application/pdf")
    response = Response(
        operation="extract", binding=request.binding, status="ok", payload=observation()
    ).model_dump(mode="json")
    response["binding"][field] = str(uuid4())
    with pytest.raises(BoundaryError):
        validate_response(encode(response), request)


@pytest.mark.parametrize("mutation", ["verified", "foreign_page", "nan", "bad_box", "large_text"])
def test_untrusted_observations_cannot_smuggle_authority_or_invalid_geometry(mutation):
    request = make_request("extract", b"synthetic", "application/pdf")
    payload = copy.deepcopy(observation())
    span = payload["spans"][0]
    if mutation == "verified":
        span["verified"] = True
        span["reviewer_id"] = str(uuid4())
    elif mutation == "foreign_page":
        span["page_index"] = 3
    elif mutation == "nan":
        span["confidence"] = -1.0
    elif mutation == "bad_box":
        span["bbox"] = [10.0, 2.0, 1.0, 3.0]
    else:
        span["normalized"] = "x" * 4097
    with pytest.raises(BoundaryError, match="sandbox_output_invalid"):
        validate_response(
            encode(
                Response(operation="extract", binding=request.binding, status="ok", payload=payload)
            ),
            request,
        )


@pytest.mark.parametrize("payload", [b'{"a":1,"a":2}', b'{"a":NaN}', b"[]", b"{" * 33])
def test_malformed_duplicate_or_deep_json_fails(payload):
    with pytest.raises(BoundaryError):
        decode(payload)


def test_oversized_protocol_rejected_before_json_decode():
    with pytest.raises(BoundaryError, match="sandbox_output_limit"):
        decode(b"x" * (MAX_RESULT + 1))


def test_valid_observations_are_only_unverified_extracted_data():
    value = Observations.model_validate_json(encode(observation()))
    assert value.spans[0].normalized == "synthetic"
    assert "verified" not in type(value.spans[0]).model_fields


def test_real_native_synthetic_subprocess_is_explicitly_unconfined(monkeypatch):
    from tests.test_phase3_processing import DIGITAL_PDF

    request = make_request("extract", DIGITAL_PDF, "application/pdf")
    monkeypatch.setenv("CIVICTRACE_ENV", "test")
    monkeypatch.setenv("CIVICTRACE_PROCESSING_ISOLATION", "unsafe-synthetic")
    monkeypatch.setenv("CIVICTRACE_UNSAFE_PROCESSING_ACK", UNSAFE_ACK)
    monkeypatch.setenv(
        "CIVICTRACE_PROCESSING_FIXTURE_SHA256", encode([request.binding.input_sha256]).decode()
    )
    response, facts = invoke(request)
    assert response.status == "ok"
    assert response.payload["spans"]
    assert facts.backend == "unsafe-synthetic"
    assert facts.image == "UNCONFINED-SYNTHETIC-ONLY"


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_actual_portable_pipe_limits_are_not_claimed_os_containment(tmp_path, stream):
    import sys

    from civictrace.infrastructure.processing_runner import _bounded_process, _environment

    maximum = MAX_RESULT if stream == "stdout" else 64 * 1024
    code = f"import sys; sys.{stream}.buffer.write(b'x'*{maximum + 65536}); sys.{stream}.flush()"
    with pytest.raises(BoundaryError, match="sandbox_output_limit"):
        _bounded_process(
            [sys.executable, "-I", "-c", code],
            b"",
            _environment(),
            str(tmp_path),
            lambda: None,
            None,
            5,
        )


def test_actual_portable_timeout_and_secret_free_environment(tmp_path, monkeypatch):
    import sys

    from civictrace.infrastructure.processing_runner import _bounded_process, _environment

    monkeypatch.setenv("DATABASE_URL", "CANARY-NOT-A-DATABASE")
    monkeypatch.setenv("EXPORT_SIGNING_KEY", "CANARY-NOT-A-KEY")
    output = _bounded_process(
        [sys.executable, "-I", "-c", "import json,os; print(json.dumps(dict(os.environ)))"],
        b"",
        _environment(),
        str(tmp_path),
        lambda: None,
        None,
        5,
    )
    assert b"CANARY" not in output and b"DATABASE_URL" not in output
    with pytest.raises(BoundaryError, match="sandbox_timeout"):
        _bounded_process(
            [sys.executable, "-I", "-c", "import time; time.sleep(5)"],
            b"",
            _environment(),
            str(tmp_path),
            lambda: None,
            None,
            0.2,
        )


def test_private_native_engine_refuses_in_process_bytes():
    from civictrace.infrastructure import document_engine

    with pytest.raises(RuntimeError, match="in_process_parser_forbidden"):
        document_engine.count_pdf_pages(b"%PDF-1.4\n%%EOF")


@pytest.mark.parametrize(
    "payload",
    [
        {"safe": True, "code": "archive_unsafe", "is_xlsx": True, "entries": 1},
        {"safe": "true", "code": "", "is_xlsx": True, "entries": 1},
        {"safe": False, "code": "", "is_xlsx": False, "entries": 1},
        {"safe": True, "code": "", "is_xlsx": True, "entries": 1001},
        {"safe": True, "code": "", "is_xlsx": True, "entries": 1, "output_path": "../private"},
    ],
)
def test_archive_results_are_closed_and_consistent(payload):
    request = make_request("archive", b"PK", "application/zip")
    response = Response(operation="archive", binding=request.binding, status="ok", payload=payload)
    with pytest.raises(BoundaryError, match="sandbox_output_invalid"):
        validate_response(encode(response), request)
