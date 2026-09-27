"""Phase 5+ evaluation metrics (pure deterministic computations).

These are pure functions: no I/O, no database, no imports from civictrace.
Bootstrap confidence intervals use the percentile method over resampled means,
with the seed derived from the dataset content hash so CIs are reproducible
for a pinned dataset version. Sample counts (n) must always be published
alongside point estimates (EXECUTION.md §9.1) — never collapse uncertainty
into a single confidence score.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import Any


def recall_at_k(ranked: Sequence[str], relevant: AbstractSet[str], k: int) -> float:
    """Fraction of `relevant` handles present in the first k of `ranked`."""
    if not relevant:
        raise ValueError("recall undefined without relevant targets")
    if k < 1:
        raise ValueError("k must be >= 1")
    retrieved = set(ranked[:k])
    return len(retrieved & set(relevant)) / len(relevant)


def mrr(ranked: Sequence[str], relevant: AbstractSet[str]) -> float:
    """Mean-reciprocal-rank for one query: 1/rank of first relevant hit."""
    if not relevant:
        raise ValueError("mrr undefined without relevant targets")
    targets = set(relevant)
    for rank, handle in enumerate(ranked, start=1):
        if handle in targets:
            return 1.0 / rank
    return 0.0


def ndcg(ranked: Sequence[str], graded: Mapping[str, int], k: int | None = None) -> float:
    """Graded nDCG with exponential gain (2**grade - 1) and log2(rank+1) discount.

    Grades are 0..2. The ideal (IDCG) ranks all judged grades descending,
    truncated to k. Returns 0.0 when every judged grade is 0.
    """
    depth = len(ranked) if k is None else k
    if depth < 1:
        raise ValueError("k must be >= 1")
    for handle in ranked[:depth]:
        grade = graded.get(handle, 0)
        if grade not in (0, 1, 2):
            raise ValueError(f"graded label for {handle!r} must be 0..2, got {grade!r}")
    gains = [float(2 ** graded.get(handle, 0) - 1) for handle in ranked[:depth]]
    dcg = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(gains, start=1))
    ideal = sorted((float(2**grade - 1) for grade in graded.values()), reverse=True)[:depth]
    idcg = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(ideal, start=1))
    if idcg == 0.0:
        return 0.0
    return dcg / idcg


def route_set_prf(predicted: AbstractSet[str], expected: AbstractSet[str]) -> dict[str, float]:
    """Precision/recall/F1 of the predicted route set against the expected set."""
    predicted_set = set(predicted)
    expected_set = set(expected)
    if not predicted_set and not expected_set:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0}
    hits = len(predicted_set & expected_set)
    precision = hits / len(predicted_set) if predicted_set else 0.0
    recall = hits / len(expected_set) if expected_set else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def route_set_exact(predicted: AbstractSet[str], expected: AbstractSet[str]) -> bool:
    """True when the predicted route set exactly equals the expected set."""
    return set(predicted) == set(expected)


def exact_target_success(ranked: Sequence[str], target: str) -> bool:
    """True when the exact target handle is retrieved at rank 1."""
    return len(ranked) > 0 and ranked[0] == target


def percentile(values: Sequence[float], p: float) -> float:
    """pth percentile with linear interpolation between closest ranks.

    For sorted values x_1..x_n the (0-based) rank is p/100 * (n-1); values
    between neighbors are linearly interpolated (numpy 'linear' method).
    """
    if not values:
        raise ValueError("percentile requires at least one value")
    if not 0 < p <= 100:
        raise ValueError(f"p must be in (0, 100], got {p!r}")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = p / 100 * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[low])
    frac = rank - low
    return float(ordered[low] + frac * (ordered[high] - ordered[low]))


def bootstrap_ci(
    values: Sequence[float],
    *,
    resamples: int = 10000,
    seed: int = 0,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Percentile bootstrap CI for the mean of `values`.

    Resamples with replacement using random.Random(seed) — never the global
    random module — so intervals are reproducible. The interval is
    [alpha/2, 1 - alpha/2] percentiles of the resampled means.
    """
    if not values:
        raise ValueError("bootstrap_ci requires at least one value")
    if resamples < 1:
        raise ValueError("resamples must be >= 1")
    if not 0 < alpha < 1:
        raise ValueError(f"alpha must be in (0, 1), got {alpha!r}")
    data = list(values)
    count = len(data)
    rng = random.Random(seed)  # noqa: S311 -- resampling only, not security use
    means = [sum(rng.choices(data, k=count)) / count for _ in range(resamples)]
    return {
        "low": percentile(means, alpha / 2 * 100),
        "high": percentile(means, (1 - alpha / 2) * 100),
        "mean": sum(data) / count,
        "n": count,
        "resamples": resamples,
        "seed": seed,
        "method": "percentile",
    }


def ci_seed(dataset_hash: str) -> int:
    """Derive a bootstrap seed from the dataset content hash.

    Seed = int(sha256(dataset_hash)[:8], 16), so CIs are reproducible for a
    pinned dataset version and change whenever the dataset content changes.
    """
    return int(hashlib.sha256(dataset_hash.encode("utf-8")).hexdigest()[:8], 16)


def aggregate_by_slice(
    rows: Sequence[Mapping[str, Any]], metric_keys: Sequence[str]
) -> dict[str, dict[str, dict[str, Any]]]:
    """Aggregate per-row metric values by slice tag.

    Each row carries a "slices" mapping (slice name -> value or None) plus
    numeric values under `metric_keys`. Rows whose slice value is None or
    missing are excluded from that slice dimension. Non-string slice values
    (e.g. booleans) are keyed by their str() form. Means rounded to 4 decimals.
    """
    buckets: dict[str, dict[str, dict[str, list[float]]]] = {}
    for row in rows:
        slices = row.get("slices")
        if not isinstance(slices, Mapping):
            continue
        for name, value in slices.items():
            if value is None:
                continue
            key = value if isinstance(value, str) else str(value)
            for metric_key in metric_keys:
                cell = row.get(metric_key)
                if isinstance(cell, bool) or not isinstance(cell, (int, float)):
                    continue
                buckets.setdefault(name, {}).setdefault(key, {}).setdefault(metric_key, []).append(
                    float(cell)
                )
    return {
        name: {
            value: {
                metric_key: {"value": round(sum(cells) / len(cells), 4), "n": len(cells)}
                for metric_key, cells in metrics.items()
            }
            for value, metrics in values.items()
        }
        for name, values in buckets.items()
    }


def ann_overlap(ann_ranked: Sequence[str], exact_ranked: Sequence[str], k: int) -> float:
    """Overlap of ANN top-k against exact-kNN top-k, as a fraction of exact."""
    if k < 1:
        raise ValueError("k must be >= 1")
    exact_set = set(exact_ranked[:k])
    if not exact_set:
        return 1.0
    return len(set(ann_ranked[:k]) & exact_set) / len(exact_set)
