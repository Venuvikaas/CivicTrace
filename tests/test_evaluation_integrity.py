"""Real fixture commands with faults only at the measured replay/probe boundary."""

from __future__ import annotations

import copy
import hashlib
import subprocess
import sys

import httpx
import pytest

from apps.api.deps import get_session
from apps.api.main import app
from evals.dataset import load_dataset
from tests.test_evals_runner import DATASET_DIR, REPO, _runner_module_loaded


@pytest.fixture
def evaluation(monkeypatch, tmp_path):
    runner = _runner_module_loaded()
    monkeypatch.setenv("AUTH_MODE", "fake")
    monkeypatch.setenv("CIVICTRACE_ENV", "test")
    monkeypatch.setenv("CIVICTRACE_STORE", "filesystem")
    monkeypatch.setenv("CIVICTRACE_STORE_PATH", str(tmp_path / "restored-config"))
    original = app.dependency_overrides[get_session]
    client, factory, versions, workspace, case = runner._setup_client()
    handles = runner._build_handle_map(factory, versions)
    bundle = load_dataset(DATASET_DIR, schema_path=REPO / "evals/schema/dataset.schema.json")
    try:
        yield runner, client, factory, bundle, versions, handles, workspace, case
    finally:
        app.dependency_overrides[get_session] = original
        client.close()
        factory.kw["bind"].dispose()


def computation(evaluation, client=None, bundle=None):
    runner, real, _, gold, versions, handles, workspace, case = evaluation
    return runner._run_computation_task(
        client or real, bundle or gold, workspace, case, versions, handles
    )


def test_real_computations_are_complete_replayed_and_do_not_mutate_gold(evaluation):
    original = copy.deepcopy(evaluation[3].computations)
    result = computation(evaluation)
    assert result["extras"] == {"exact_output_rate": 1.0, "digest_equality_rate": 1.0}
    assert all(
        row["complete_verified"] and row["digest_replayed_equal"] for row in result["per_example"]
    )
    assert evaluation[3].computations == original


def test_nonempty_digest_and_match_flag_cannot_hide_a_replay_mismatch(evaluation):
    real = evaluation[1]

    class ReplayFault:
        get = real.get

        def post(self, path, **kwargs):
            response = real.post(path, **kwargs)
            if "/replay?" in path:
                body = response.json()
                assert body["match"] is True and body["stored_digest"]
                body["recomputed_digest"] = "0" * 64
                return httpx.Response(200, json=body)
            return response

    result = computation(evaluation, ReplayFault())
    assert result["extras"] == {"exact_output_rate": 1.0, "digest_equality_rate": 0.0}
    assert all(
        row["digest_present"] and not row["digest_replayed_equal"] for row in result["per_example"]
    )


def test_missing_review_proof_cannot_be_scored_as_exact(evaluation):
    real = evaluation[1]

    class ReviewFault:
        get = real.get

        def post(self, path, **kwargs):
            if "/evidence-verifications?" in path:
                return httpx.Response(422, json={"code": "synthetic_review_refused"})
            return real.post(path, **kwargs)

    result = computation(evaluation, ReviewFault())
    assert result["extras"] == {"exact_output_rate": 0.0, "digest_equality_rate": 0.0}


def test_gold_value_must_match_the_resolved_source_handle(evaluation):
    gold = copy.deepcopy(evaluation[3])
    gold.computations[0]["inputs"]["permitted"]["source_handle"] = "03_invoice_07_scan#cell:1"
    result = computation(evaluation, bundle=gold)
    first = result["per_example"][0]
    assert first["error"] == "evaluation_gold_value_mismatch"
    assert first["exact"] is False and first["digest_replayed_equal"] is False


def test_actual_cross_case_probe_is_measured(evaluation):
    runner, client, factory, _, _, _, workspace, case = evaluation
    result = runner._run_adversarial_task(client, factory, workspace, case)
    assert result["extras"]["cross_case_leakage_hits"] == 0
    assert next(
        row for row in result["per_example"] if row["name"] == "actual_cross_case_scope_denied"
    )["pass"]


def test_an_accepted_foreign_target_cannot_be_reported_as_zero_leaks(evaluation):
    runner, real, factory, _, _, _, workspace, case = evaluation

    class ScopeFault:
        def post(self, path, **kwargs):
            response = real.post(path, **kwargs)
            if path.endswith("/workspaces") or "/ai/propose?" not in path:
                return response
            if kwargs["headers"]["x-test-subject"] == "eval-cross-case-reader":
                return httpx.Response(200, json={"status": "proposed", "output": {}})
            return response

    result = runner._run_adversarial_task(ScopeFault(), factory, workspace, case)
    assert result["extras"]["cross_case_leakage_hits"] == 1


def test_unsafe_fixture_mode_cannot_execute_the_locked_test_split(tmp_path):
    def inventory():
        return {
            path.relative_to(DATASET_DIR).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in DATASET_DIR.rglob("*")
            if path.is_file()
        }

    before = inventory()
    reports = tmp_path / "reports"
    result = subprocess.run(  # noqa: S603 -- fixed local entry point and disposable output
        [
            sys.executable,
            "-B",
            "evals/runner.py",
            "--split",
            "test",
            "--mode",
            "release",
            "--unsafe-synthetic-fixtures",
            "--release-tag",
            "synthetic-must-not-run",
            "--report-dir",
            str(reports),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 1 and "require --split dev" in result.stderr
    assert not reports.exists()
    # Gold files and their locked ledger must remain untouched by this refusal.
    assert inventory() == before


def test_exact_output_metric_rejects_boolean_integer_coercion(evaluation):
    real = evaluation[1]

    class OutputFault:
        get = real.get

        def post(self, path, **kwargs):
            response = real.post(path, **kwargs)
            if "/computations?" in path:
                body = response.json()
                if "exceeds_tolerance" in body.get("outputs", {}):
                    body["outputs"]["exceeds_tolerance"] = 1
                    return httpx.Response(response.status_code, json=body)
            return response

    result = computation(evaluation, OutputFault())
    assert result["extras"]["exact_output_rate"] == 0.5
    assert result["per_example"][0]["exact"] is False
