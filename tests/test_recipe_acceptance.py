from __future__ import annotations

import pytest
from pydantic import ValidationError

from evals.local_models.recipe_acceptance import (
    FrozenBenchmark,
    Ledger,
    project_recall_lower_bound,
    score,
)


def _ledger(*, error: str = "", purpose: str = "final") -> Ledger:
    forms = ("bid_tabulation", "pay_application", "change_order")
    native = [
        {
            "id": f"case-{index}",
            "project": f"project-{index}",
            "mode": "native",
            "form": forms[index % len(forms)],
            "query_ms": 15000,
            "query_completed": True,
            "ingestion_ready": True,
            "unsupported_statements": 0,
            "distractor_leakage": 0,
            "material_caveat_errors": int(index == 0 and error == "caveat"),
            "fields": [
                {"id": "a", "kind": "amount", "outcome": "supported"},
                {
                    "id": "b",
                    "kind": "identifier",
                    "outcome": ("wrong_field" if error == "wrong" else "missing")
                    if index == 0
                    else "supported",
                },
                {"id": "c", "kind": "date", "outcome": "blank_abstained"},
            ],
        }
        for index in range(50)
    ]
    scans = [
        {
            "id": "scan-1",
            "project": "scan-only",
            "mode": "assisted",
            "form": "bid_tabulation",
            "query_ms": 120,
            "query_completed": True,
            "crop_available": True,
            "ocr_status": "unreadable",
            "scan_used_by_model": error == "scan",
            "ai_claims": int(error == "scan"),
        }
    ]
    return Ledger.model_validate(
        {
            "protocol": "recipe-evidence-v1",
            "purpose": purpose,
            "frozen_candidate_sha256": "a" * 64,
            "frozen_benchmark_sha256": "b" * 64,
            "report_sha256": "c" * 64,
            "cases": [*native, *scans],
        }
    )


def _benchmark(purpose: str = "final") -> FrozenBenchmark:
    forms = ("bid_tabulation", "pay_application", "change_order")
    return FrozenBenchmark.model_validate(
        {
            "protocol": "recipe-evidence-v1",
            "purpose": purpose,
            "cases": [
                {
                    "id": f"case-{index}",
                    "project": f"project-{index}",
                    "mode": "native",
                    "form": forms[index % len(forms)],
                    "fields": [
                        {"id": "a", "kind": "amount", "expected": "present"},
                        {"id": "b", "kind": "identifier", "expected": "present"},
                        {"id": "c", "kind": "date", "expected": "blank"},
                    ],
                }
                for index in range(50)
            ]
            + [
                {
                    "id": "scan-1",
                    "project": "scan-only",
                    "mode": "assisted",
                    "form": "bid_tabulation",
                    "fields": [],
                }
            ],
        }
    )


def test_bound_uses_independent_projects_and_allows_partial_credit() -> None:
    assert project_recall_lower_bound([0.0]) == 0
    assert project_recall_lower_bound([1.0] * 28) < 0.90
    assert project_recall_lower_bound([1.0] * 29) == pytest.approx(0.05 ** (1 / 29))
    assert 0.90 < project_recall_lower_bound([0.5, *([1.0] * 49)]) < 0.99


def test_missing_fields_reduce_recall_but_scan_and_blank_do_not() -> None:
    result = score(_ledger(), _benchmark())
    assert result["native"]["expected_facts"] == 100
    assert result["native"]["supported_facts"] == 99
    assert result["native"]["missing_facts"] == 1
    assert result["native"]["correct_blank_abstentions"] == 50
    assert result["assisted"]["ocr_status"] == {"unreadable": 1}
    assert result["passes_final_qualification"] is True
    assert (
        score(_ledger(purpose="development"), _benchmark("development"))[
            "passes_final_qualification"
        ]
        is False
    )


@pytest.mark.parametrize("error", ["wrong", "caveat", "scan"])
def test_any_harmful_output_blocks_qualification(error: str) -> None:
    result = score(_ledger(error=error), _benchmark())
    assert result["passes_final_qualification"] is False
    if error == "scan":
        assert result["native"]["passes"] is True
        assert result["assisted"]["passes"] is False
    else:
        assert result["native"]["passes"] is False


def test_a_scan_ledger_cannot_smuggle_in_recipe_fields() -> None:
    payload = _ledger().model_dump()
    payload["cases"][-1]["fields"] = [{"id": "x", "kind": "quantity", "outcome": "supported"}]
    with pytest.raises(ValidationError, match="Extra inputs"):
        Ledger.model_validate(payload)


@pytest.mark.parametrize("omission", ["case", "field", "modality", "blank"])
def test_frozen_roster_rejects_missing_or_reclassified_results(omission: str) -> None:
    payload = _ledger().model_dump()
    if omission == "case":
        payload["cases"].pop(0)
    elif omission == "field":
        payload["cases"][0]["fields"].pop(1)
    elif omission == "modality":
        payload["cases"][0]["form"] = "change_order"
    else:
        payload["cases"][0]["fields"][2]["outcome"] = "missing"
    with pytest.raises(ValueError, match="differ"):
        score(Ledger.model_validate(payload), _benchmark())
