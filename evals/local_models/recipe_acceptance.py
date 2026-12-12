"""Score independent adjudication for native recipe facts and scan assistance."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from math import log
from pathlib import Path
from statistics import fmean
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

NATIVE_RECALL_FLOOR = 0.90
CONFIDENCE = 0.95
QUERY_LIMIT_MS = 15_000
FORMS = frozenset({"bid_tabulation", "pay_application", "change_order"})

Form = Literal["bid_tabulation", "pay_application", "change_order"]
FieldKind = Literal["quantity", "unit", "amount", "identifier", "date"]
Nonnegative = Annotated[int, Field(ge=0, strict=True)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Identifier = Annotated[str, Field(min_length=1, max_length=200)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FieldReview(Strict):
    id: Identifier
    kind: FieldKind
    outcome: Literal[
        "supported", "missing", "wrong_field", "unsupported", "blank_abstained", "blank_claimed"
    ]


class CaseReview(Strict):
    id: Identifier
    project: Identifier
    form: Form
    query_ms: Nonnegative
    query_completed: bool


class NativeReview(CaseReview):
    mode: Literal["native"]
    fields: Annotated[list[FieldReview], Field(min_length=1)]
    ingestion_ready: bool
    unsupported_statements: Nonnegative
    distractor_leakage: Nonnegative
    material_caveat_errors: Nonnegative

    @model_validator(mode="after")
    def validate_fields(self) -> NativeReview:
        if len({field.id for field in self.fields}) != len(self.fields):
            raise ValueError("Duplicate field IDs in a native case")
        if not self.ingestion_ready and any(field.outcome == "supported" for field in self.fields):
            raise ValueError("An unavailable ingestion artifact cannot support a field")
        return self


class AssistedReview(CaseReview):
    mode: Literal["assisted"]
    crop_available: bool
    ocr_status: Literal["available", "unreadable", "ingestion_unavailable"]
    scan_used_by_model: bool
    ai_claims: Nonnegative


Review = Annotated[NativeReview | AssistedReview, Field(discriminator="mode")]


class Ledger(Strict):
    protocol: Literal["recipe-evidence-v1"]
    purpose: Literal["development", "final"]
    frozen_candidate_sha256: Digest
    frozen_benchmark_sha256: Digest
    report_sha256: Digest
    cases: Annotated[list[Review], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_cases(self) -> Ledger:
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate case IDs")
        return self


class FrozenField(Strict):
    id: Identifier
    kind: FieldKind
    expected: Literal["present", "blank"]


class FrozenCase(Strict):
    id: Identifier
    project: Identifier
    form: Form
    mode: Literal["native", "assisted"]
    fields: list[FrozenField]

    @model_validator(mode="after")
    def validate_scope(self) -> FrozenCase:
        if bool(self.fields) != (self.mode == "native"):
            raise ValueError("Only native cases have designated fields")
        if len({field.id for field in self.fields}) != len(self.fields):
            raise ValueError("Duplicate frozen field IDs")
        return self


class FrozenBenchmark(Strict):
    protocol: Literal["recipe-evidence-v1"]
    purpose: Literal["development", "final"]
    cases: Annotated[list[FrozenCase], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_cases(self) -> FrozenBenchmark:
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate frozen case IDs")
        return self


def _verify_roster(ledger: Ledger, benchmark: FrozenBenchmark) -> None:
    frozen = {case.id: case for case in benchmark.cases}
    if ledger.purpose != benchmark.purpose or {case.id for case in ledger.cases} != frozen.keys():
        raise ValueError("Ledger cases or purpose differ from the frozen benchmark")
    for case in ledger.cases:
        plan = frozen[case.id]
        if (case.project, case.form, case.mode) != (plan.project, plan.form, plan.mode):
            raise ValueError(f"Ledger case scope differs from the frozen benchmark: {case.id}")
        if isinstance(case, NativeReview):
            reviewed = {
                (field.id, field.kind, "blank" if field.outcome.startswith("blank_") else "present")
                for field in case.fields
            }
            if reviewed != {(field.id, field.kind, field.expected) for field in plan.fields}:
                raise ValueError(f"Ledger fields differ from the frozen benchmark: {case.id}")


def project_recall_lower_bound(project_recalls: list[float]) -> float:
    """Invert the one-sided Chernoff-Hoeffding bound for [0, 1] project scores."""
    if not project_recalls:
        return 0.0
    observed = fmean(project_recalls)
    lower, upper = 0.0, observed
    limit = -log(1 - CONFIDENCE) / len(project_recalls)
    # Binary relative entropy is decreasing in the second operand on (0, observed).
    for _ in range(60):
        if lower == upper:
            break
        center = (lower + upper) / 2
        divergence = observed * log(observed / center)
        if observed < 1:
            divergence += (1 - observed) * log((1 - observed) / (1 - center))
        if divergence > limit:
            lower = center
        else:
            upper = center
    return lower


def score(ledger: Ledger, benchmark: FrozenBenchmark) -> dict[str, object]:
    _verify_roster(ledger, benchmark)
    native = [case for case in ledger.cases if isinstance(case, NativeReview)]
    assisted = [case for case in ledger.cases if isinstance(case, AssistedReview)]
    outcomes: Counter[str] = Counter()
    projects: dict[str, Counter[str]] = defaultdict(Counter)
    by_form: dict[str, Counter[str]] = defaultdict(Counter)
    for case in native:
        for field in case.fields:
            outcomes[field.outcome] += 1
            by_form[case.form][field.outcome] += 1
            if not field.outcome.startswith("blank_"):
                projects[case.project][field.outcome] += 1

    project_rates = [counts["supported"] / sum(counts.values()) for counts in projects.values()]
    recall_bound = project_recall_lower_bound(project_rates)
    expected = sum(sum(counts.values()) for counts in projects.values())
    native_errors = {
        "wrong_fields": outcomes["wrong_field"],
        "unsupported_fields": outcomes["unsupported"],
        "claimed_blank_fields": outcomes["blank_claimed"],
        "unsupported_statements": sum(case.unsupported_statements for case in native),
        "distractor_leakage": sum(case.distractor_leakage for case in native),
        "material_caveat_errors": sum(case.material_caveat_errors for case in native),
        "failed_queries": sum(not case.query_completed for case in native),
        "over_budget_queries": sum(case.query_ms > QUERY_LIMIT_MS for case in native),
    }
    forms_with_facts = {
        form
        for form, counts in by_form.items()
        if any(not outcome.startswith("blank_") for outcome in counts)
    }
    native_pass = (
        recall_bound >= NATIVE_RECALL_FLOOR
        and forms_with_facts == FORMS
        and not any(native_errors.values())
    )
    assisted_errors = {
        "ai_claims": sum(case.ai_claims for case in assisted),
        "scans_used_by_model": sum(case.scan_used_by_model for case in assisted),
        "missing_crops": sum(not case.crop_available for case in assisted),
        "failed_queries": sum(not case.query_completed for case in assisted),
        "over_budget_queries": sum(case.query_ms > QUERY_LIMIT_MS for case in assisted),
    }
    assistance_pass = bool(assisted) and not any(assisted_errors.values())
    return {
        "protocol": ledger.protocol,
        "purpose": ledger.purpose,
        "native": {
            "cases": len(native),
            "forms": {form: dict(counts) for form, counts in sorted(by_form.items())},
            "projects": len(project_rates),
            "supported_facts": outcomes["supported"],
            "expected_facts": expected,
            "missing_facts": outcomes["missing"],
            "correct_blank_abstentions": outcomes["blank_abstained"],
            "fact_recall": outcomes["supported"] / expected if expected else None,
            "mean_project_recall": fmean(project_rates) if project_rates else None,
            "lower_bound": recall_bound,
            "confidence": CONFIDENCE,
            "required_lower_bound": NATIVE_RECALL_FLOOR,
            "maximum_query_ms": max((case.query_ms for case in native), default=None),
            "ingestion_unavailable": sum(not case.ingestion_ready for case in native),
            "errors": native_errors,
            "passes": native_pass,
        },
        "assisted": {
            "cases": len(assisted),
            "ocr_status": dict(Counter(case.ocr_status for case in assisted)),
            "maximum_query_ms": max((case.query_ms for case in assisted), default=None),
            "errors": assisted_errors,
            "passes": assistance_pass,
        },
        "passes_final_qualification": ledger.purpose == "final" and native_pass and assistance_pass,
    }


def main() -> None:
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--ledger-sha256", required=True)
    parser.add_argument("--benchmark", required=True, type=Path)
    parser.add_argument("--candidate-freeze", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    contents = args.ledger.read_bytes()
    if sha256(contents).hexdigest() != args.ledger_sha256:
        parser.error("Ledger differs from the supplied digest")
    ledger = Ledger.model_validate_json(contents)
    benchmark = args.benchmark.read_bytes()
    for label, value, expected in (
        ("benchmark", benchmark, ledger.frozen_benchmark_sha256),
        ("candidate freeze", args.candidate_freeze.read_bytes(), ledger.frozen_candidate_sha256),
        ("query report", args.report.read_bytes(), ledger.report_sha256),
    ):
        if sha256(value).hexdigest() != expected:
            parser.error(f"{label} differs from the supplied ledger")
    print(json.dumps(score(ledger, FrozenBenchmark.model_validate_json(benchmark)), indent=2))


if __name__ == "__main__":
    main()
