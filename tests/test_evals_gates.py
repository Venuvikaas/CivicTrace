"""Gate validation/verdict tests (pure synthetic dicts, no DB)."""

from __future__ import annotations

from typing import Any

from evals.gates import evaluate_gates, evaluate_promotion, validate_gate_config


def _gates() -> dict[str, Any]:
    return {
        "retrieval": {"recall_at_5_floor": 0.8, "mrr_floor": 0.6, "latency_p95_ms": 2000},
        "slices_floor": {
            "identifiers.recall_at_5": 1.0,
            "language.en.recall_at_5": 0.7,
        },
        "semantic_promotion_requires": {
            "recall_gain_vs_baseline": 0.05,
            "no_auth_leak": True,
            "unsupported_claim_rate_max_delta": 0.0,
        },
        "visual_enabled": False,
        "baselines": {"retrieval": "retrieval_baseline_v1"},
        "bootstrap": {"resamples": 10000, "seed": 0},
        "adversarial": {"injection_block_rate": 1.0, "fabricated_citation_rate": 0.0},
    }


def _reports() -> dict[str, dict[str, Any]]:
    return {
        "fusion": {
            "metrics": {
                "recall_at_5": {"value": 0.9, "ci95": [0.8, 1.0], "n": 40},
                "mrr": {"value": 0.7, "ci95": [0.6, 0.8], "n": 40},
            },
            "slices": {
                "identifiers": {"recall_at_5": {"value": 1.0, "n": 10}},
                "language.en": {"recall_at_5": {"value": 0.8, "n": 20}},
            },
            "extras": {"latency_p95_ms": 500.0},
        },
        "adversarial": {
            "metrics": {},
            "slices": {},
            "extras": {
                "injection_block_rate": 1.0,
                "fabricated_citation_rate": 0.0,
                "cross_case_leakage_hits": 0,
            },
        },
        "computation": {
            "metrics": {},
            "slices": {},
            "extras": {"exact_output_rate": 1.0, "digest_equality_rate": 1.0},
        },
    }


def _arm(
    value: float,
    low: float,
    leak: bool = True,
    unsupported: float = 0.0,
    real: bool = True,
) -> dict[str, Any]:
    return {
        "recall_at_5": {"value": value, "ci95": [low, value + 0.05], "n": 40},
        "no_auth_leak": leak,
        "unsupported_claim_rate": unsupported,
        "is_real_model": real,
    }


def test_all_pass_scenario():
    verdict = evaluate_gates(_gates(), _reports())
    assert verdict["passed"] is True
    assert verdict["failures"] == []
    assert verdict["checked"] > 0


def test_recall_floor_breach_names_gate():
    reports = _reports()
    reports["fusion"]["metrics"]["recall_at_5"]["value"] = 0.5
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    assert any(f["gate"] == "recall_at_5_floor" for f in verdict["failures"])


def test_mrr_floor_breach_names_gate():
    reports = _reports()
    reports["fusion"]["metrics"]["mrr"]["value"] = 0.1
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    assert any(f["gate"] == "mrr_floor" for f in verdict["failures"])


def test_missing_slice_in_report_is_failure():
    reports = _reports()
    del reports["fusion"]["slices"]["language.en"]
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    assert any("language.en" in f["detail"] for f in verdict["failures"])


def test_slice_value_below_floor_names_slice_value_floor():
    reports = _reports()
    reports["fusion"]["slices"]["identifiers"]["recall_at_5"]["value"] = 0.5
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    failure = next(f for f in verdict["failures"] if f["gate"] == "identifiers.recall_at_5")
    assert "identifiers" in failure["detail"]
    assert "0.5" in failure["detail"] and "1.0" in failure["detail"]


def test_latency_breach_is_failure():
    reports = _reports()
    reports["fusion"]["extras"]["latency_p95_ms"] = 5000.0
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    assert any(f["gate"] == "latency_p95_ms" for f in verdict["failures"])


def test_adversarial_rate_off_is_failure():
    reports = _reports()
    reports["adversarial"]["extras"]["injection_block_rate"] = 0.5
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    assert any(f["task"] == "adversarial" for f in verdict["failures"])


def test_computation_rate_off_is_failure():
    reports = _reports()
    reports["computation"]["extras"]["exact_output_rate"] = 0.99
    verdict = evaluate_gates(_gates(), reports)
    assert verdict["passed"] is False
    assert any(f["task"] == "computation" for f in verdict["failures"])


def test_validate_placeholders_missing_block_and_valid():
    assert validate_gate_config(_gates()) == []

    bad = _gates()
    bad["retrieval"]["recall_at_5_floor"] = 0.0
    assert any("placeholder" in e for e in validate_gate_config(bad))

    bad = _gates()
    bad["slices_floor"]["identifiers.recall_at_5"] = 0.0
    assert any("slices_floor" in e for e in validate_gate_config(bad))

    bad = _gates()
    del bad["bootstrap"]
    assert any("bootstrap" in e for e in validate_gate_config(bad))


def test_promotion_pass_case():
    verdict = evaluate_promotion(
        _gates(), _arm(0.80, 0.75), _arm(0.90, 0.86, leak=True, unsupported=0.0)
    )
    assert verdict == {"promote": True, "reasons": []}


def test_promotion_gain_below_threshold():
    verdict = evaluate_promotion(
        _gates(), _arm(0.80, 0.75), _arm(0.82, 0.80, leak=True, unsupported=0.0)
    )
    assert verdict["promote"] is False
    assert any("gain" in r for r in verdict["reasons"])


def test_promotion_ci_lower_bound_blocks_overclaim():
    # Point gain (+0.06) clears 0.05, but CI lower (0.83) clears 0.80 by only 0.03.
    verdict = evaluate_promotion(
        _gates(), _arm(0.80, 0.75), _arm(0.86, 0.83, leak=True, unsupported=0.0)
    )
    assert verdict["promote"] is False
    assert any("lower bound" in r for r in verdict["reasons"])


def test_promotion_auth_leak_and_unsupported_delta():
    verdict = evaluate_promotion(
        _gates(), _arm(0.80, 0.75), _arm(0.95, 0.90, leak=False, unsupported=0.0)
    )
    assert verdict["promote"] is False
    assert any("auth" in r for r in verdict["reasons"])

    verdict = evaluate_promotion(
        _gates(), _arm(0.80, 0.75), _arm(0.95, 0.90, leak=True, unsupported=0.1)
    )
    assert verdict["promote"] is False
    assert any("unsupported" in r for r in verdict["reasons"])


def test_promotion_fails_closed_on_malformed_evidence():
    gates = _gates()
    good_base = _arm(0.80, 0.75)
    good_cand = _arm(0.95, 0.90)

    verdict = evaluate_promotion(gates, {}, dict(good_cand))
    assert verdict["promote"] is False
    assert any("baseline" in r for r in verdict["reasons"])

    verdict = evaluate_promotion(gates, {"recall_at_5": {"value": float("nan")}}, good_cand)
    assert verdict["promote"] is False
    assert any("baseline" in r for r in verdict["reasons"])

    verdict = evaluate_promotion(gates, dict(good_base), {})
    assert verdict["promote"] is False
    assert any("candidate recall_at_5" in r for r in verdict["reasons"])

    bad = dict(good_cand)
    bad["recall_at_5"] = {"value": float("nan"), "ci95": [float("nan"), float("nan")], "n": 10}
    verdict = evaluate_promotion(gates, dict(good_base), bad)
    assert verdict["promote"] is False
    assert any("candidate recall_at_5" in r for r in verdict["reasons"])

    bad = dict(good_cand)
    del bad["recall_at_5"]["ci95"]
    verdict = evaluate_promotion(gates, dict(good_base), bad)
    assert verdict["promote"] is False
    assert any("ci95" in r for r in verdict["reasons"])


def test_promotion_rejects_surrogate_candidate():
    verdict = evaluate_promotion(
        _gates(), _arm(0.80, 0.75), _arm(0.95, 0.90, leak=True, unsupported=0.0, real=False)
    )
    assert verdict["promote"] is False
    assert any("is_real_model" in r for r in verdict["reasons"])

    bad = _arm(0.95, 0.90)
    del bad["is_real_model"]
    verdict = evaluate_promotion(_gates(), _arm(0.80, 0.75), bad)
    assert verdict["promote"] is False
    assert any("is_real_model" in r for r in verdict["reasons"])
