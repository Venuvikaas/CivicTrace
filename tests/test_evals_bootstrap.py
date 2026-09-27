"""Bootstrap CI behavior tests (pure functions, no DB): width, seed, counts."""

from __future__ import annotations

from evals.metrics import bootstrap_ci


def _bernoulli_like(n: int) -> list[float]:
    # Deterministic Bernoulli(0.5)-ish population: alternating 0/1.
    return [float(i % 2) for i in range(n)]


def test_ci_width_shrinks_with_n():
    small = bootstrap_ci(_bernoulli_like(10), resamples=2000, seed=11)
    large = bootstrap_ci(_bernoulli_like(200), resamples=2000, seed=11)
    width_small = small["high"] - small["low"]
    width_large = large["high"] - large["low"]
    assert width_large < width_small


def test_ci_seed_reproducibility():
    values = [0.2, 0.8, 0.5, 0.9, 0.1]
    first = bootstrap_ci(values, resamples=1000, seed=42)
    second = bootstrap_ci(values, resamples=1000, seed=42)
    assert first == second


def test_ci_sample_count_always_published():
    values = [1.0, 0.0, 1.0]
    report = bootstrap_ci(values, resamples=500, seed=1)
    assert report["n"] == 3
    assert report["resamples"] == 500
    assert report["seed"] == 1
    assert report["low"] <= report["mean"] <= report["high"]
