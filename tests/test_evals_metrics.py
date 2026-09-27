"""Pure-function tests for evals/metrics.py (hand-computed toy cases, no DB)."""

from __future__ import annotations

import hashlib
import math

import pytest

from evals.metrics import (
    aggregate_by_slice,
    ann_overlap,
    bootstrap_ci,
    ci_seed,
    exact_target_success,
    mrr,
    ndcg,
    percentile,
    recall_at_k,
    route_set_exact,
    route_set_prf,
)


def test_recall_at_k_duplicates_do_not_double_count():
    # ranked[:2] = ["a", "a"]; set -> {"a"}; 1 of {a, b} hit -> 0.5
    assert recall_at_k(["a", "a", "b"], {"a", "b"}, 2) == pytest.approx(0.5)
    assert recall_at_k(["a", "a", "b"], {"a", "b"}, 3) == pytest.approx(1.0)


def test_recall_at_k_top1_hit_and_miss():
    assert recall_at_k(["a", "b"], {"a"}, 1) == pytest.approx(1.0)
    assert recall_at_k(["x", "a"], {"a"}, 1) == pytest.approx(0.0)


def test_recall_at_k_empty_relevant_raises():
    with pytest.raises(ValueError, match="without relevant targets"):
        recall_at_k(["a"], set(), 1)


def test_mrr_first_relevant_at_rank3():
    assert mrr(["x", "y", "a"], {"a"}) == pytest.approx(1 / 3)
    assert mrr(["a", "b"], {"a"}) == pytest.approx(1.0)


def test_mrr_no_hit_is_zero_and_empty_raises():
    assert mrr(["x", "y"], {"a"}) == 0.0
    with pytest.raises(ValueError, match="without relevant targets"):
        mrr(["a"], set())


def test_ndcg_ideal_ordering_scores_one():
    # grades a=2,b=1,c=0 -> gains 3,1,0
    # DCG = 3/log2(2) + 1/log2(3) + 0/log2(4) = 3 + 1/log2(3)
    # IDCG ranks judged grades desc -> identical -> ndcg = 1.0
    ranked = ["a", "b", "c"]
    graded = {"a": 2, "b": 1, "c": 0}
    assert ndcg(ranked, graded) == pytest.approx(1.0)


def test_ndcg_worst_ordering_hand_computed():
    # ranked ["c","b","a"] -> gains [0,1,3]
    # DCG = 0/log2(2) + 1/log2(3) + 3/log2(4) = 1/log2(3) + 1.5
    # IDCG = 3/log2(2) + 1/log2(3) + 0 = 3 + 1/log2(3)
    expected = (1.5 + 1 / math.log2(3)) / (3 + 1 / math.log2(3))
    assert ndcg(["c", "b", "a"], {"a": 2, "b": 1, "c": 0}) == pytest.approx(expected)


def test_ndcg_all_zero_grades_is_zero_and_k_truncates():
    assert ndcg(["a", "b"], {"a": 0, "b": 0}) == 0.0
    # k=1 keeps only "c" (gain 0) -> DCG 0, IDCG uses top-1 ideal gain 3 -> 0.0
    assert ndcg(["c", "b", "a"], {"a": 2, "b": 1, "c": 0}, k=1) == pytest.approx(0.0)
    with pytest.raises(ValueError, match="0..2"):
        ndcg(["a"], {"a": 5})


def test_route_set_prf_exact_partial_empty():
    assert route_set_prf({"lexical"}, {"lexical"}) == {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert route_set_prf({"a", "b"}, {"b", "c"}) == {
        "precision": 0.5,
        "recall": 0.5,
        "f1": 0.5,
    }
    assert route_set_prf(set(), set()) == {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    assert route_set_prf(set(), {"a"}) == {"precision": 0.0, "recall": 0.0, "f1": 0.0}
    assert route_set_exact({"a"}, {"a", "b"}) is False
    assert route_set_exact({"a", "b"}, {"b", "a"}) is True


def test_exact_target_success():
    assert exact_target_success(["t", "x"], "t") is True
    assert exact_target_success(["x", "t"], "t") is False
    assert exact_target_success([], "t") is False


def test_percentile_linear_interpolation():
    # sorted [1,2,3,4]; rank(p50) = 0.5*3 = 1.5 -> 2 + 0.5*(3-2) = 2.5
    assert percentile([1, 2, 3, 4], 50) == pytest.approx(2.5)
    # rank(p95) = 0.95*3 = 2.85 -> 3 + 0.85*(4-3) = 3.85
    assert percentile([1, 2, 3, 4], 95) == pytest.approx(3.85)
    assert percentile([7.0], 50) == pytest.approx(7.0)
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1, 2], 0)
    with pytest.raises(ValueError):
        percentile([1, 2], 101)


def test_bootstrap_ci_same_seed_identical_n1_degenerate():
    values = [0.0, 1.0, 1.0, 0.0, 1.0, 0.0, 1.0, 1.0]
    first = bootstrap_ci(values, resamples=500, seed=7)
    second = bootstrap_ci(values, resamples=500, seed=7)
    assert first == second
    assert first["method"] == "percentile"
    assert first["n"] == len(values)
    assert first["low"] <= first["mean"] <= first["high"]
    other = bootstrap_ci(values, resamples=500, seed=8)
    assert other != first
    solo = bootstrap_ci([0.42], resamples=100, seed=3)
    assert solo["low"] == solo["high"] == solo["mean"] == pytest.approx(0.42)
    assert solo["n"] == 1


def test_ci_seed_derived_from_dataset_hash():
    digest = "ab" * 32
    assert ci_seed(digest) == int(hashlib.sha256(digest.encode("utf-8")).hexdigest()[:8], 16)
    assert ci_seed(digest) == ci_seed(digest)
    assert ci_seed("cd" * 32) != ci_seed(digest)


def test_aggregate_by_slice_two_slices_and_none_exclusion():
    rows = [
        {"slices": {"language": "en", "scan": "clean"}, "recall_at_5": 1.0},
        {"slices": {"language": "en", "scan": None}, "recall_at_5": 0.5},
        {"slices": {"language": "hi", "scan": "noisy"}, "recall_at_5": 0.0},
    ]
    out = aggregate_by_slice(rows, ["recall_at_5"])
    # language.en mean = (1.0 + 0.5) / 2 = 0.75, n = 2
    assert out["language"]["en"]["recall_at_5"] == {"value": 0.75, "n": 2}
    assert out["language"]["hi"]["recall_at_5"] == {"value": 0.0, "n": 1}
    # None scan excluded: only clean + noisy appear
    assert set(out["scan"]) == {"clean", "noisy"}
    assert out["scan"]["clean"]["recall_at_5"] == {"value": 1.0, "n": 1}


def test_ann_overlap_identical_disjoint_empty():
    assert ann_overlap(["a", "b"], ["a", "b"], 2) == pytest.approx(1.0)
    assert ann_overlap(["x", "y"], ["a", "b"], 2) == pytest.approx(0.0)
    assert ann_overlap(["a"], ["a", "b", "c"], 3) == pytest.approx(1 / 3)
    assert ann_overlap([], [], 2) == 1.0
