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


def test_rerank_metrics_follow_the_actual_api_order(evaluation, monkeypatch):
    from civictrace.application import semantic

    runner, real, factory, bundle, _, handles, workspace, case = evaluation
    runner._prepare_semantic_providers(
        factory,
        workspace,
        case,
        {
            "embedding": None,
            "reranker": {"provider": "fake", "name": "reverse-order-regression", "revision": "v1"},
        },
    )
    resolve = semantic.resolve_reranker
    authorize = semantic.authorized_rerank_candidates
    ranks = {}

    def capture_authorized(session, ctx, ids):
        candidates = authorize(session, ctx, ids)
        ranks.update({candidate.id: candidate.fused_rank for candidate in candidates})
        return candidates

    class ReverseScores:
        def __init__(self, provider):
            self.identity = provider.identity
            self.availability = provider.availability

        def score(self, query, documents):
            return [float(ranks[cid]) for cid, _ in documents]

    monkeypatch.setattr(semantic, "authorized_rerank_candidates", capture_authorized)
    monkeypatch.setattr(semantic, "resolve_reranker", lambda row: ReverseScores(resolve(row)))
    observed = []

    class Capture:
        def post(self, path, **kwargs):
            response = real.post(path, **kwargs)
            observed.append(response.json())
            return response

    gold = copy.deepcopy(bundle)
    gold.queries[:] = [next(q for q in gold.queries if q["id"] == "q-exact-li042")]
    rows, diagnostics = runner._run_retrieval_queries(
        Capture(), gold, handles, workspace, case, "dev", "rerank"
    )
    body = observed[0]
    fused = sorted(body["candidates"], key=lambda item: item["fused_rank"])
    by_id = {item["id"]: item for item in fused}
    order = body["rerank"]["order"]
    assert len(order) > 1 and order[0] != fused[0]["id"]
    ordered = [by_id[cid] for cid in order] + [item for item in fused if item["id"] not in order]
    expected = [
        handles[(item["source_version_id"], item["target_type"], item["target_id"])]
        for item in ordered
    ]
    assert rows[0]["handles"] == expected
    assert diagnostics["rerank_applied_queries"] == 1


@pytest.mark.parametrize("order", [["foreign"], ["a", "a"], None])
def test_applied_rerank_cannot_score_a_foreign_duplicate_or_missing_order(order):
    runner = _runner_module_loaded()
    candidates = [
        {
            "id": "a",
            "source_version_id": "v",
            "target_type": "chunk",
            "target_id": "t",
            "fused_rank": 1,
        }
    ]
    with pytest.raises(ValueError, match="rerank"):
        runner._candidates_to_handles(
            candidates,
            {("v", "chunk", "t"): "authorized#chunk:0"},
            rerank={"status": "applied", "order": order},
        )


def test_unavailable_rerank_preserves_the_explicit_fused_fallback():
    runner = _runner_module_loaded()
    candidates = [
        {
            "id": "a",
            "source_version_id": "v",
            "target_type": "chunk",
            "target_id": "t",
            "fused_rank": 1,
        }
    ]
    assert runner._candidates_to_handles(
        candidates,
        {("v", "chunk", "t"): "authorized#chunk:0"},
        rerank={"status": "rerank_unavailable", "order": []},
    ) == ["authorized#chunk:0"]


def test_equal_rerank_scores_preserve_fused_order_across_fresh_runs(evaluation, monkeypatch):
    from civictrace.application import semantic

    runner, real, factory, _, _, _, workspace, case = evaluation
    runner._prepare_semantic_providers(
        factory,
        workspace,
        case,
        {
            "embedding": None,
            "reranker": {"provider": "fake", "name": "equal-score-regression", "revision": "v1"},
        },
    )
    resolve = semantic.resolve_reranker

    class EqualScores:
        def __init__(self, provider):
            self.identity = provider.identity
            self.availability = provider.availability

        def score(self, query, documents):
            return [1.0] * len(documents)

    monkeypatch.setattr(semantic, "resolve_reranker", lambda row: EqualScores(resolve(row)))
    for _ in range(2):
        response = real.post(
            f"/api/v1/cases/{case}/retrieval-runs?workspace_id={workspace}",
            headers={"x-test-issuer": "t", "x-test-subject": "eval-alice"},
            json={"query_text": "LI-042", "routes_requested": ["exact", "lexical"], "rerank": True},
        )
        assert response.status_code == 201
        body = response.json()
        scored = set(body["rerank"]["scores"])
        fused = [
            c["id"]
            for c in sorted(body["candidates"], key=lambda c: c["fused_rank"])
            if c["id"] in scored
        ]
        assert len(fused) > 1 and body["rerank"]["order"] == fused


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_model_scores_preserve_explicit_fused_fallback(evaluation, monkeypatch, score):
    from civictrace.application import semantic

    runner, real, factory, _, _, _, workspace, case = evaluation
    runner._prepare_semantic_providers(
        factory,
        workspace,
        case,
        {
            "embedding": None,
            "reranker": {
                "provider": "fake",
                "name": "nonfinite-score-regression",
                "revision": "v1",
            },
        },
    )
    resolve = semantic.resolve_reranker

    class InvalidScores:
        def __init__(self, provider):
            self.identity = provider.identity
            self.availability = provider.availability

        def score(self, query, documents):
            return [score] * len(documents)

    monkeypatch.setattr(semantic, "resolve_reranker", lambda row: InvalidScores(resolve(row)))
    response = real.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={workspace}",
        headers={"x-test-issuer": "t", "x-test-subject": "eval-alice"},
        json={"query_text": "LI-042", "routes_requested": ["exact", "lexical"], "rerank": True},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["candidates"] and body["rerank"]["status"] == "rerank_unavailable"
    assert body["rerank"]["scores"] == {}


def test_legacy_semantic_evaluation_measures_reranked_top_k(evaluation, monkeypatch):
    from civictrace.application import retrieval, semantic
    from civictrace.application.authz import ActorContext
    from civictrace.domain.retrieval import normalize_identifier
    from civictrace.infrastructure.models_identity import User
    from civictrace.infrastructure.models_retrieval import RetrievalCandidate

    runner, _, factory, _, _, _, workspace, case = evaluation
    runner._prepare_semantic_providers(
        factory,
        workspace,
        case,
        {
            "embedding": None,
            "reranker": {"provider": "fake", "name": "legacy-order-regression", "revision": "v1"},
        },
    )
    resolve = semantic.resolve_reranker
    retrieve = retrieval.run_retrieval
    gold = [{"query_text": "LI-042", "top_k": 1, "predicates": []}]
    positive = []

    def capture_fused_control(session, ctx, **kwargs):
        run = retrieve(session, ctx, **kwargs)
        if len(kwargs.get("routes_requested", [])) == 4 and not kwargs.get("rerank"):
            first = (
                session.query(RetrievalCandidate)
                .filter_by(run_id=run.id)
                .filter(RetrievalCandidate.fused_rank > 0)
                .order_by(RetrievalCandidate.fused_rank)
                .first()
            )
            assert first is not None and first.matched_text
            positive[:] = [normalize_identifier(first.matched_text)]
            gold[0]["predicates"][:] = [{"identifier": first.matched_text}]
        return run

    class PreferOtherDocument:
        def __init__(self, provider):
            self.identity = provider.identity
            self.availability = provider.availability

        def score(self, query, documents):
            scores = [
                0.0 if positive[0] in normalize_identifier(text) else 1.0 for _, text in documents
            ]
            assert 0.0 in scores and 1.0 in scores
            return scores

    monkeypatch.setattr(retrieval, "run_retrieval", capture_fused_control)
    monkeypatch.setattr(semantic, "resolve_reranker", lambda row: PreferOtherDocument(resolve(row)))
    monkeypatch.setattr(semantic, "PARAPHRASE_GOLD", gold)
    with factory() as session:
        user = session.query(User).filter_by(subject="eval-alice").one()
        result = semantic.eval_semantic(session, ActorContext(user.id, workspace, case))
    arms = result["report"]["arms"]["LI-042"]
    assert arms["fusion"] == 1.0  # actual positive control, never a fixed source-order guess
    assert arms["fusion_rerank"] == 0.0  # forced model moves that text below rank one
