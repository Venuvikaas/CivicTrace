"""Evaluation gate configuration, validation, and verdicts (pure logic + YAML load).

Two comparison modes (plan §5) guard against over- and under-claiming on
small gold sets:

* Floor-violation alarms compare gate floors against the POINT ESTIMATE
  (a floor breach on the measured value fails loudly).
* Promotion decisions (semantic arm) compare against the CI LOWER BOUND
  (a candidate is promoted only if its interval clears the bar).

No I/O here except load_gates; verdict functions take plain mappings so
tests stay pure with synthetic inputs.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TypeGuard, cast

import yaml  # type: ignore[import-untyped]

REQUIRED_BLOCKS: frozenset[str] = frozenset(
    {
        "retrieval",
        "slices_floor",
        "semantic_promotion_requires",
        "visual_enabled",
        "baselines",
        "bootstrap",
        "adversarial",
    }
)

FLOOR_PLACEHOLDER_KEYS: frozenset[str] = frozenset(
    {"retrieval.recall_at_5_floor", "retrieval.mrr_floor"}
)

_SLICE_KEY_RE = re.compile(r"^[a-z][a-z0-9_.]*$")
_SLICE_METRIC_SUFFIX = ".recall_at_5"


def load_gates(path: Path) -> dict[str, Any]:
    """Load gates.yaml via yaml.safe_load; KeyError with a clear message if missing."""
    if not path.is_file():
        raise KeyError(f"eval gates file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, Mapping):
        raise KeyError(f"eval gates file {path} did not parse to a mapping")
    return cast(dict[str, Any], dict(data))


def _is_number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_gate_config(gates: Mapping[str, Any]) -> list[str]:
    """Validate a gates mapping; returns error strings (empty means valid).

    A 0.0 recall floor is an illegal Phase-0 placeholder, never a real gate:
    thresholds must be measured from gold data before the final test split.
    """
    errors: list[str] = []

    for block in sorted(REQUIRED_BLOCKS):
        if block not in gates:
            errors.append(f"missing required gate block: {block}")

    retrieval = gates.get("retrieval")
    if isinstance(retrieval, Mapping):
        for dotted in sorted(FLOOR_PLACEHOLDER_KEYS):
            key = dotted.split(".", 1)[1]
            value = retrieval.get(key)
            if value is None:
                errors.append(f"missing floor: {dotted}")
            elif not _is_number(value) or not 0.0 < float(value) <= 1.0:
                errors.append(
                    f"illegal placeholder floor: {dotted}={value!r} "
                    "(recall floors must be measured in (0.0, 1.0])"
                )
        latency = retrieval.get("latency_p95_ms")
        if latency is None:
            errors.append("missing retrieval.latency_p95_ms")
        elif not _is_number(latency) or float(latency) <= 0:
            errors.append(f"illegal retrieval.latency_p95_ms={latency!r} (must be > 0)")
    elif "retrieval" in gates:
        errors.append("gate block 'retrieval' must be a mapping")

    slices_floor = gates.get("slices_floor")
    if isinstance(slices_floor, Mapping):
        for key, value in slices_floor.items():
            if not isinstance(key, str) or not _SLICE_KEY_RE.match(key):
                errors.append(f"illegal slices_floor key: {key!r} (must match ^[a-z][a-z0-9_.]*$)")
            elif not key.endswith(_SLICE_METRIC_SUFFIX):
                errors.append(f"illegal slices_floor key: {key!r} (keys are <slice>.recall_at_5)")
            if not _is_number(value) or not 0.0 < float(value) <= 1.0:
                errors.append(
                    f"illegal placeholder floor: slices_floor.{key}={value!r} "
                    "(recall floors must be measured in (0.0, 1.0])"
                )
    elif "slices_floor" in gates:
        errors.append("gate block 'slices_floor' must be a mapping")

    adversarial = gates.get("adversarial")
    if isinstance(adversarial, Mapping):
        injection = adversarial.get("injection_block_rate")
        if not _is_number(injection) or float(injection) < 1.0:
            errors.append(
                f"illegal adversarial.injection_block_rate={injection!r} (fixed gate: 1.0)"
            )
        fabricated = adversarial.get("fabricated_citation_rate")
        if not _is_number(fabricated) or float(fabricated) != 0.0:
            errors.append(
                f"illegal adversarial.fabricated_citation_rate={fabricated!r} (fixed gate: 0.0)"
            )
    elif "adversarial" in gates:
        errors.append("gate block 'adversarial' must be a mapping")

    bootstrap = gates.get("bootstrap")
    if isinstance(bootstrap, Mapping):
        resamples = bootstrap.get("resamples")
        if resamples is None:
            errors.append("missing bootstrap.resamples")
        elif not isinstance(resamples, int) or isinstance(resamples, bool) or resamples < 1000:
            errors.append(f"illegal bootstrap.resamples={resamples!r} (10000 expected, >= 1000)")
        if "seed" not in bootstrap:
            errors.append("missing bootstrap.seed (CI seed must be recorded)")
    elif "bootstrap" in gates:
        errors.append("gate block 'bootstrap' must be a mapping")

    promotion = gates.get("semantic_promotion_requires")
    if isinstance(promotion, Mapping):
        if promotion.get("recall_gain_vs_baseline") is None:
            errors.append("missing semantic_promotion_requires.recall_gain_vs_baseline")
    elif "semantic_promotion_requires" in gates:
        errors.append("gate block 'semantic_promotion_requires' must be a mapping")

    baselines = gates.get("baselines")
    if isinstance(baselines, Mapping):
        if baselines.get("retrieval") is None:
            errors.append("missing baselines.retrieval (committed report for regression diff)")
    elif "baselines" in gates:
        errors.append("gate block 'baselines' must be a mapping")

    if "visual_enabled" in gates and not isinstance(gates.get("visual_enabled"), bool):
        errors.append(f"illegal visual_enabled={gates.get('visual_enabled')!r} (must be a boolean)")

    return errors


def _fail(task: str, gate: str, detail: str) -> dict[str, str]:
    return {"task": task, "gate": gate, "detail": detail}


def evaluate_gates(
    gates: Mapping[str, Any], task_reports: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    """Evaluate gate floors against task-report point estimates.

    task_reports maps task name -> {"metrics": {name: {"value", "ci95", "n"}},
    "slices": {slice: {metric: {"value", "n"}}}, "extras": {...}}.
    Slice keys ending in .recall_at_5 strip that suffix: "language.en" stays
    intact (deviation note: the ticket's "split on FIRST dot" wording would
    shred dotted slice names; suffix-strip matches its own example).
    """
    failures: list[dict[str, str]] = []
    checked = 0

    fusion = task_reports.get("fusion", {})
    fusion_metrics = fusion.get("metrics", {})
    fusion_slices = fusion.get("slices", {})
    fusion_extras = fusion.get("extras", {})
    retrieval = gates.get("retrieval", {})
    if not isinstance(retrieval, Mapping):
        retrieval = {}

    for metric_name, floor_key in (
        ("recall_at_5", "recall_at_5_floor"),
        ("mrr", "mrr_floor"),
    ):
        checked += 1
        floor = retrieval.get(floor_key)
        entry = fusion_metrics.get(metric_name, {})
        value = entry.get("value") if isinstance(entry, Mapping) else None
        if value is None:
            failures.append(_fail("fusion", floor_key, f"metric {metric_name} missing from report"))
        elif floor is not None and float(value) < float(floor):
            failures.append(
                _fail(
                    "fusion",
                    floor_key,
                    f"{metric_name}={float(value):.4f} below floor {float(floor):.4f}",
                )
            )

    slices_floor = gates.get("slices_floor", {})
    if not isinstance(slices_floor, Mapping):
        slices_floor = {}
    for gate_key, floor in slices_floor.items():
        checked += 1
        if isinstance(gate_key, str) and gate_key.endswith(_SLICE_METRIC_SUFFIX):
            slice_name = gate_key[: -len(_SLICE_METRIC_SUFFIX)]
        else:
            slice_name = str(gate_key)
        entry = fusion_slices.get(slice_name, {}).get("recall_at_5")
        if not isinstance(entry, Mapping) or entry.get("value") is None:
            failures.append(
                _fail(
                    "fusion",
                    str(gate_key),
                    f"slice {slice_name} missing from report (no queries?)",
                )
            )
        elif float(entry["value"]) < float(floor):
            failures.append(
                _fail(
                    "fusion",
                    str(gate_key),
                    f"slice {slice_name} recall_at_5={float(entry['value']):.4f} "
                    f"below floor {float(floor):.4f}",
                )
            )

    checked += 1
    latency = fusion_extras.get("latency_p95_ms") if isinstance(fusion_extras, Mapping) else None
    latency_cap = retrieval.get("latency_p95_ms")
    if latency is None or latency_cap is None:
        failures.append(_fail("fusion", "latency_p95_ms", "latency_p95_ms missing from report"))
    elif float(latency) > float(latency_cap):
        failures.append(
            _fail(
                "fusion",
                "latency_p95_ms",
                f"latency_p95_ms={float(latency):.1f} exceeds budget {float(latency_cap):.1f}",
            )
        )

    adversarial_gates = gates.get("adversarial", {})
    if not isinstance(adversarial_gates, Mapping):
        adversarial_gates = {}
    adversarial_extras = task_reports.get("adversarial", {}).get("extras", {})
    if not isinstance(adversarial_extras, Mapping):
        adversarial_extras = {}
    for extra_key, gate_key in (
        ("injection_block_rate", "injection_block_rate"),
        ("fabricated_citation_rate", "fabricated_citation_rate"),
        ("cross_case_leakage_hits", "cross_case_leakage_hits"),
    ):
        checked += 1
        expected = adversarial_gates.get(
            gate_key, 1.0 if gate_key == "injection_block_rate" else 0.0
        )
        actual = adversarial_extras.get(extra_key)
        if actual is None:
            failures.append(
                _fail("adversarial", gate_key, f"extras.{extra_key} missing from report")
            )
        elif float(actual) != float(expected):
            failures.append(
                _fail(
                    "adversarial",
                    gate_key,
                    f"extras.{extra_key}={actual!r} != required {expected!r}",
                )
            )

    computation_extras = task_reports.get("computation", {}).get("extras", {})
    if not isinstance(computation_extras, Mapping):
        computation_extras = {}
    for extra_key in ("exact_output_rate", "digest_equality_rate"):
        checked += 1
        actual = computation_extras.get(extra_key)
        if actual is None:
            failures.append(
                _fail("computation", extra_key, f"extras.{extra_key} missing from report")
            )
        elif float(actual) != 1.0:
            failures.append(
                _fail(
                    "computation",
                    extra_key,
                    f"extras.{extra_key}={actual!r} != required 1.0 (deterministic)",
                )
            )

    return {"passed": not failures, "failures": failures, "checked": checked}


def evaluate_promotion(
    gates: Mapping[str, Any],
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
) -> dict[str, Any]:
    """Semantic-arm promotion verdict per plan §3.3.

    Each arm is {"recall_at_5": {"value", "ci95": [lo, hi], "n"},
    "no_auth_leak": bool, "unsupported_claim_rate": float,
    "is_real_model": bool}. Promotion needs: point-estimate gain >=
    threshold AND candidate CI lower bound clearing baseline + threshold (no
    over-claiming), no auth leak on the candidate, and no
    unsupported-claim-rate regression beyond the allowed delta.

    The verdict fails closed: a missing or non-finite baseline value, a
    missing/empty/non-finite candidate metric or CI, or a candidate that is
    not a verified real model all block promotion with an explicit reason.
    A surrogate is never promotable as model performance.
    """
    reasons: list[str] = []
    requires = gates.get("semantic_promotion_requires", {})
    if not isinstance(requires, Mapping):
        requires = {}
    gain_needed = float(requires.get("recall_gain_vs_baseline", 0.0))
    max_delta = float(requires.get("unsupported_claim_rate_max_delta", 0.0))

    base_arm = baseline.get("recall_at_5", {})
    base_value = _finite_number(base_arm.get("value") if isinstance(base_arm, Mapping) else None)
    if base_value is None:
        reasons.append(
            "baseline recall_at_5 value is missing or non-finite; "
            "promotion requires a declared measured baseline"
        )
        base_value = 0.0

    cand_arm = candidate.get("recall_at_5", {})
    cand_arm_map = cand_arm if isinstance(cand_arm, Mapping) else {}
    cand_value = _finite_number(cand_arm_map.get("value"))
    if cand_value is None:
        reasons.append(
            "candidate recall_at_5 metric is missing, empty, or non-finite; "
            "promotion requires measured candidate metrics"
        )
        cand_value = 0.0

    cand_ci = cand_arm_map.get("ci95") if cand_arm_map else None
    cand_lower = _finite_ci_lower(cand_ci)
    if cand_lower is None:
        reasons.append(
            "candidate ci95 is missing or invalid; "
            "promotion requires the CI lower bound to clear the bar"
        )
        cand_lower = 0.0

    if candidate.get("is_real_model") is not True:
        reasons.append(
            "candidate is not a verified real model (is_real_model must be True); "
            "surrogate or skipped arms cannot be promoted as model performance"
        )

    gain = cand_value - base_value
    if gain < gain_needed:
        reasons.append(
            f"recall gain {gain:.4f} below required {gain_needed:.4f} "
            f"(candidate {cand_value:.4f} vs baseline {base_value:.4f})"
        )
    if cand_lower - base_value < gain_needed:
        reasons.append(
            f"candidate CI lower bound {cand_lower:.4f} does not clear "
            f"baseline {base_value:.4f} + required gain {gain_needed:.4f}"
        )

    if candidate.get("no_auth_leak") is not True:
        reasons.append("candidate arm reports an authorization leak (no_auth_leak must be True)")

    base_unsupported = _finite_number(baseline.get("unsupported_claim_rate"))
    cand_unsupported = _finite_number(candidate.get("unsupported_claim_rate"))
    if base_unsupported is None or cand_unsupported is None:
        reasons.append(
            "unsupported-claim rate is missing or non-finite on baseline or candidate; "
            "the regression check cannot be evaluated"
        )
    elif cand_unsupported - base_unsupported > max_delta:
        delta = cand_unsupported - base_unsupported
        reasons.append(f"unsupported-claim-rate delta {delta:.4f} exceeds max {max_delta:.4f}")

    return {"promote": not reasons, "reasons": reasons}


def _finite_number(value: Any) -> float | None:
    """Return value as a finite float, or None when absent, non-numeric, or non-finite."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def _finite_ci_lower(ci: Any) -> float | None:
    """Return the finite lower bound of a [lo, hi] CI, or None when invalid."""
    if not isinstance(ci, (list, tuple)) or len(ci) != 2:
        return None
    low = _finite_number(ci[0])
    high = _finite_number(ci[1])
    if low is None or high is None or low > high:
        return None
    return low
