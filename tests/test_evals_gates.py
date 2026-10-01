"""Gate validation/verdict tests (pure synthetic dicts, no DB).

Also covers the F-06 promotion-baseline packaging: file-backed tests that read
only committed files plus tmp_path fixtures (never the DB or test split).
"""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

from evals.gates import evaluate_gates, evaluate_promotion, validate_gate_config

REPO = Path(__file__).resolve().parents[1]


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


# ---------------------------------------------------------------------------
# Promotion-baseline packaging (F-06): the committed F-01 fusion DEV report
# as the semantic promotion baseline. File-backed but hermetic: reads only
# committed files plus tmp_path fixtures; never the DB or the test split.
# ---------------------------------------------------------------------------

_GEN: Any | None = None


def _gen() -> Any:
    """Import scripts/gen_promotion_baseline.py by path (scripts/ is not a package)."""
    global _GEN
    if _GEN is None:
        path = REPO / "scripts" / "gen_promotion_baseline.py"
        spec = importlib.util.spec_from_file_location("gen_promotion_baseline", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _GEN = module
    return _GEN


def _real_gates() -> dict[str, Any]:
    return yaml.safe_load((REPO / "evals" / "gates.yaml").read_text(encoding="utf-8"))


def _committed_fusion_source() -> dict[str, Any]:
    paths = sorted((REPO / "evals" / "reports").glob("fusion_canonical@v1_dev_*.json"))
    assert len(paths) == 1
    return json.loads(paths[0].read_text(encoding="utf-8"))


def _committed_baseline_artifact() -> dict[str, Any]:
    return json.loads(
        (REPO / "evals" / "reports" / "semantic_promotion_baseline.json").read_text(
            encoding="utf-8"
        )
    )


def _stage_reports_copy(dest: Path) -> Path:
    """Copy the committed reports into dest (tmp) so builds stay hermetic."""
    dest.mkdir(parents=True, exist_ok=True)
    for src in sorted((REPO / "evals" / "reports").glob("*.json")):
        shutil.copy2(src, dest / src.name)
    return dest


def test_promotion_baseline_artifact_resolves_through_pointer() -> None:
    gen = _gen()
    gates = _real_gates()
    assert gates["baselines"]["semantic"] == "semantic_promotion_baseline"
    artifact = gen.resolve_promotion_baseline(REPO)
    assert artifact["artifact"] == "semantic_promotion_baseline"
    assert artifact["baseline_arm"] == "fusion"
    # Values must be derived from the committed fusion DEV source, not constants.
    fusion = json.loads((REPO / artifact["source_report"]).read_text(encoding="utf-8"))
    assert fusion["task"] == "fusion" and fusion["split"] == "dev"
    assert artifact["recall_at_5"] == fusion["metrics"]["recall_at_5"]
    assert artifact["git_sha"] == fusion["git_sha"]
    assert artifact["dataset"]["hash"] == fusion["dataset"]["hash"]
    assert artifact["source_report"].endswith(fusion["git_sha"][:8] + ".json")
    assert artifact["unsupported_claim_rate"] == 0.0
    assert str(artifact["unsupported_claim_rate_derivation"]).strip() != ""
    baseline = gen.promotion_arm(artifact)
    assert baseline == {
        "recall_at_5": fusion["metrics"]["recall_at_5"],
        "unsupported_claim_rate": 0.0,
    }


def test_promotion_baseline_artifact_matches_committed_source() -> None:
    gen = _gen()
    on_disk = gen.load_promotion_baseline(
        REPO / "evals" / "reports" / "semantic_promotion_baseline.json"
    )
    fresh = gen.build_promotion_baseline()
    assert gen._artifacts_equal(fresh, on_disk)


def test_promotion_baseline_rejects_surrogate_candidate() -> None:
    gen = _gen()
    baseline = gen.promotion_arm(gen.resolve_promotion_baseline(REPO))
    surrogate = {
        "recall_at_5": {"value": 0.97, "ci95": [0.965, 0.99], "n": 30},
        "no_auth_leak": True,
        "unsupported_claim_rate": 0.0,
        "is_real_model": False,
    }
    verdict = evaluate_promotion(_real_gates(), baseline, surrogate)
    assert verdict["promote"] is False
    assert any("is_real_model" in r for r in verdict["reasons"])


def test_promotion_baseline_rejects_qwen_dev_result() -> None:
    gen = _gen()
    baseline = gen.promotion_arm(gen.resolve_promotion_baseline(REPO))
    qwen_dev = {
        "recall_at_5": {"value": 0.6333, "ci95": [0.4667, 0.8], "n": 30},
        "no_auth_leak": True,
        "unsupported_claim_rate": 0.0,
        "is_real_model": True,
    }
    verdict = evaluate_promotion(_real_gates(), baseline, qwen_dev)
    assert verdict["promote"] is False
    assert any("gain" in r for r in verdict["reasons"])


def test_promotion_baseline_passes_strong_real_candidate() -> None:
    # Derive the hypothetical strong real candidate from the loaded baseline
    # rather than pinning literal values: its point estimate clears the required
    # gain (baseline + 0.059), and its CI lower bound is constructed just above
    # baseline + required gain so the lower-bound branch of evaluate_promotion
    # is genuinely exercised, not merely the point-gain branch.
    gen = _gen()
    gates = _real_gates()
    baseline = gen.promotion_arm(gen.resolve_promotion_baseline(REPO))
    base_value = float(baseline["recall_at_5"]["value"])
    required_gain = float(gates["semantic_promotion_requires"]["recall_gain_vs_baseline"])
    candidate_value = base_value + 0.059
    ci_lower = base_value + required_gain + 0.001
    candidate = {
        "recall_at_5": {
            "value": candidate_value,
            "ci95": [ci_lower, min(candidate_value + 0.05, 1.0)],
            "n": 30,
        },
        "no_auth_leak": True,
        "unsupported_claim_rate": 0.0,
        "is_real_model": True,
    }
    assert evaluate_promotion(gates, baseline, candidate) == {
        "promote": True,
        "reasons": [],
    }
    # The lower-bound rule is load-bearing: same point estimate, but a CI that
    # does not clear baseline + required gain, must still be blocked.
    weak_ci = dict(candidate)
    weak_ci["recall_at_5"] = {
        "value": candidate_value,
        "ci95": [base_value, min(candidate_value + 0.05, 1.0)],
        "n": 30,
    }
    verdict = evaluate_promotion(gates, baseline, weak_ci)
    assert verdict["promote"] is False
    assert any("lower bound" in r for r in verdict["reasons"])


def _stage_source(tmp_path: Path, data: dict[str, Any], filename: str) -> tuple[Path, Path]:
    reports = tmp_path / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / filename).write_text(json.dumps(data), encoding="utf-8")
    dataset_hash = _committed_fusion_source()["dataset"]["hash"]
    dataset_yaml = tmp_path / "dataset.yaml"
    dataset_yaml.write_text(f'dataset_hash: "{dataset_hash}"\n', encoding="utf-8")
    return reports, dataset_yaml


def test_promotion_baseline_build_fails_closed(tmp_path: Path) -> None:
    gen = _gen()
    real_hash = _committed_fusion_source()["dataset"]["hash"]
    empty = tmp_path / "empty"
    empty.mkdir()
    staged_yaml = tmp_path / "dataset.yaml"
    staged_yaml.write_text(f'dataset_hash: "{real_hash}"\n', encoding="utf-8")
    with pytest.raises(gen.PromotionBaselineError, match="no source"):
        gen.build_promotion_baseline(empty, staged_yaml)

    base = _committed_fusion_source()
    short = base["git_sha"][:8]
    valid_name = f"fusion_canonical@v1_dev_{short}.json"

    tampered = json.loads(json.dumps(base))
    tampered["dataset"]["hash"] = "0" * 64
    reports, dataset_yaml = _stage_source(tmp_path / "t1", tampered, valid_name)
    with pytest.raises(gen.PromotionBaselineError, match="dataset hash"):
        gen.build_promotion_baseline(reports, dataset_yaml)

    bad_sha = json.loads(json.dumps(base))
    bad_sha["git_sha"] = "not-a-sha"
    reports, dataset_yaml = _stage_source(
        tmp_path / "t2", bad_sha, "fusion_canonical@v1_dev_deadbeef.json"
    )
    with pytest.raises(gen.PromotionBaselineError, match="40 hex"):
        gen.build_promotion_baseline(reports, dataset_yaml)

    reports, dataset_yaml = _stage_source(
        tmp_path / "t3", base, "fusion_canonical@v1_dev_deadbeef.json"
    )
    with pytest.raises(gen.PromotionBaselineError, match="filename SHA"):
        gen.build_promotion_baseline(reports, dataset_yaml)

    wrong_split = json.loads(json.dumps(base))
    wrong_split["split"] = "test"
    reports, dataset_yaml = _stage_source(tmp_path / "t4", wrong_split, valid_name)
    with pytest.raises(gen.PromotionBaselineError, match="split"):
        gen.build_promotion_baseline(reports, dataset_yaml)

    no_metric = json.loads(json.dumps(base))
    del no_metric["metrics"]["recall_at_5"]
    reports, dataset_yaml = _stage_source(tmp_path / "t5", no_metric, valid_name)
    with pytest.raises(gen.PromotionBaselineError, match="recall_at_5"):
        gen.build_promotion_baseline(reports, dataset_yaml)

    inverted = json.loads(json.dumps(base))
    inverted["metrics"]["recall_at_5"]["ci95"] = [0.99, 0.5]
    reports, dataset_yaml = _stage_source(tmp_path / "t6", inverted, valid_name)
    with pytest.raises(gen.PromotionBaselineError, match="inverted"):
        gen.build_promotion_baseline(reports, dataset_yaml)


# ---------------------------------------------------------------------------
# Promotion-baseline hardening (review follow-up): ambiguous sources,
# malformed inputs, loader validation, and the --check CLI. Tests only --
# production packaging behavior is unchanged.
# ---------------------------------------------------------------------------


def _dataset_yaml(tmp_path: Path) -> Path:
    base = _committed_fusion_source()
    path = tmp_path / "dataset.yaml"
    path.write_text(f'dataset_hash: "{base["dataset"]["hash"]}"\n', encoding="utf-8")
    return path


def _write_artifact(tmp_path: Path, name: str, artifact: dict[str, Any]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(artifact), encoding="utf-8")
    return path


def test_promotion_baseline_rejects_ambiguous_source(tmp_path: Path) -> None:
    gen = _gen()
    base = _committed_fusion_source()
    reports = tmp_path / "reports"
    reports.mkdir(parents=True)
    for short in ("aaaaaaaa", "bbbbbbbb"):
        (reports / f"fusion_canonical@v1_dev_{short}.json").write_text(
            json.dumps(base), encoding="utf-8"
        )
    with pytest.raises(gen.PromotionBaselineError, match="ambiguous") as excinfo:
        gen.build_promotion_baseline(reports, _dataset_yaml(tmp_path))
    assert "ambiguous source reports" in str(excinfo.value)


def test_promotion_baseline_rejects_malformed_source_json(tmp_path: Path) -> None:
    gen = _gen()
    short = _committed_fusion_source()["git_sha"][:8]
    reports = tmp_path / "reports"
    reports.mkdir(parents=True)
    (reports / f"fusion_canonical@v1_dev_{short}.json").write_text(
        "{not-json", encoding="utf-8"
    )
    with pytest.raises(gen.PromotionBaselineError, match="valid JSON"):
        gen.build_promotion_baseline(reports, _dataset_yaml(tmp_path))


def test_promotion_baseline_rejects_missing_dataset_yaml(tmp_path: Path) -> None:
    gen = _gen()
    base = _committed_fusion_source()
    filename = f"fusion_canonical@v1_dev_{base['git_sha'][:8]}.json"
    reports, dataset_yaml = _stage_source(tmp_path, base, filename)
    with pytest.raises(gen.PromotionBaselineError, match="not found"):
        gen.build_promotion_baseline(reports, dataset_yaml.parent / "missing.yaml")


def test_promotion_baseline_rejects_non_mapping_dataset_yaml(tmp_path: Path) -> None:
    gen = _gen()
    base = _committed_fusion_source()
    filename = f"fusion_canonical@v1_dev_{base['git_sha'][:8]}.json"
    reports, dataset_yaml = _stage_source(tmp_path, base, filename)
    dataset_yaml.write_text("- not\n- a\n- mapping\n", encoding="utf-8")
    with pytest.raises(gen.PromotionBaselineError, match="mapping"):
        gen.build_promotion_baseline(reports, dataset_yaml)


def test_promotion_baseline_loader_rejects_nonzero_unsupported_rate(tmp_path: Path) -> None:
    gen = _gen()
    artifact = _committed_baseline_artifact()
    artifact["unsupported_claim_rate"] = 0.25
    path = _write_artifact(tmp_path, "nonzero.json", artifact)
    with pytest.raises(gen.PromotionBaselineError, match="unsupported_claim_rate must be 0.0"):
        gen.load_promotion_baseline(path)


def test_promotion_baseline_loader_rejects_missing_or_empty_derivation(tmp_path: Path) -> None:
    gen = _gen()
    missing = _committed_baseline_artifact()
    del missing["unsupported_claim_rate_derivation"]
    path = _write_artifact(tmp_path, "missing.json", missing)
    with pytest.raises(gen.PromotionBaselineError, match="derivation"):
        gen.load_promotion_baseline(path)

    empty = _committed_baseline_artifact()
    empty["unsupported_claim_rate_derivation"] = "   "
    path = _write_artifact(tmp_path, "empty.json", empty)
    with pytest.raises(gen.PromotionBaselineError, match="empty"):
        gen.load_promotion_baseline(path)


def test_promotion_baseline_loader_rejects_recall_value_outside_ci(tmp_path: Path) -> None:
    gen = _gen()
    artifact = _committed_baseline_artifact()
    artifact["recall_at_5"] = {"value": 0.5, "ci95": [0.9, 0.95], "n": 30}
    path = _write_artifact(tmp_path, "outside.json", artifact)
    with pytest.raises(gen.PromotionBaselineError, match="inconsistent"):
        gen.load_promotion_baseline(path)


def _stage_check_repo(
    tmp_path: Path, pointer: str = "semantic_promotion_baseline"
) -> tuple[Path, Path, Path]:
    """Stage a hermetic repo tree for --check: reports + gates + dataset.yaml."""
    repo = tmp_path / "repo"
    reports = _stage_reports_copy(repo / "evals" / "reports")
    (repo / "evals" / "gates.yaml").write_text(
        f"baselines:\n  semantic: {pointer}\n", encoding="utf-8"
    )
    dataset_src = REPO / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"
    dataset_dst = repo / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"
    dataset_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dataset_src, dataset_dst)
    return repo, reports, dataset_dst


def test_promotion_baseline_loader_rejects_bad_artifact_version(tmp_path: Path) -> None:
    gen = _gen()
    artifact = _committed_baseline_artifact()
    artifact["artifact_version"] = "v2"
    path = _write_artifact(tmp_path, "bad_version.json", artifact)
    with pytest.raises(gen.PromotionBaselineError, match="artifact_version"):
        gen.load_promotion_baseline(path)


def test_promotion_baseline_resolver_rejects_drifted_source_metrics(tmp_path: Path) -> None:
    gen = _gen()
    repo, _reports_dir, _dataset_yaml = _stage_check_repo(tmp_path)
    # Drift the source report metrics while keeping them build-valid: the
    # artifact still carries the old value, so the resolver must fail closed.
    artifact = json.loads(
        (repo / "evals" / "reports" / "semantic_promotion_baseline.json").read_text(
            encoding="utf-8"
        )
    )
    source_rel = artifact["source_report"]
    source_path = repo / source_rel
    source = json.loads(source_path.read_text(encoding="utf-8"))
    old_value = float(source["metrics"]["recall_at_5"]["value"])
    drifted = old_value + 0.01
    if drifted > 1.0 or drifted < float(source["metrics"]["recall_at_5"]["ci95"][0]):
        drifted = old_value - 0.01
    source["metrics"]["recall_at_5"]["value"] = drifted
    source_path.write_text(json.dumps(source), encoding="utf-8")
    with pytest.raises(gen.PromotionBaselineError, match="stale"):
        gen.resolve_promotion_baseline(repo)


def test_promotion_baseline_cli_check_fails_on_tampered_artifact(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gen = _gen()
    # Injected staging tree is the source of truth for both artifact
    # construction and pointer resolution; no module-global REPO patching.
    _repo, reports, dataset_yaml = _stage_check_repo(tmp_path)
    tampered_path = reports / "semantic_promotion_baseline.json"
    tampered = json.loads(tampered_path.read_text(encoding="utf-8"))
    old_value = float(tampered["recall_at_5"]["value"])
    tampered_value = old_value + 0.01
    if tampered_value > 1.0 or tampered_value < float(tampered["recall_at_5"]["ci95"][0]):
        tampered_value = old_value - 0.01
    tampered["recall_at_5"]["value"] = tampered_value
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    rc = gen.main(["--check", "--reports-dir", str(reports), "--dataset-yaml", str(dataset_yaml)])
    assert rc == 1
    assert "stale" in capsys.readouterr().out


def test_promotion_baseline_cli_check_fails_on_pointer_mismatch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gen = _gen()
    # Divergent pointer/path configuration uses only the injected staging
    # tree (no monkeypatch of module-global REPO) and must fail for the
    # pointer reason, not for a stale artifact.
    _repo, reports, dataset_yaml = _stage_check_repo(
        tmp_path, pointer="some_other_baseline"
    )
    rc = gen.main(["--check", "--reports-dir", str(reports), "--dataset-yaml", str(dataset_yaml)])
    assert rc == 1
    assert "does not point at" in capsys.readouterr().out


def test_promotion_baseline_cli_check_fails_when_artifact_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gen = _gen()
    reports = tmp_path / "repo" / "evals" / "reports"
    reports.mkdir(parents=True)
    dataset_yaml = REPO / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"
    rc = gen.main(["--check", "--reports-dir", str(reports), "--dataset-yaml", str(dataset_yaml)])
    assert rc == 1
    assert "artifact missing" in capsys.readouterr().out


def test_promotion_baseline_find_source_report_rejects_missing_dir(tmp_path: Path) -> None:
    gen = _gen()
    with pytest.raises(gen.PromotionBaselineError, match="reports directory not found"):
        gen.find_source_report(tmp_path / "does-not-exist")


def test_promotion_baseline_loader_rejects_missing_file(tmp_path: Path) -> None:
    gen = _gen()
    with pytest.raises(gen.PromotionBaselineError, match="not found"):
        gen.load_promotion_baseline(tmp_path / "missing.json")


# ---------------------------------------------------------------------------
# Resolver branch coverage (M1) + odd-shaped reports-dir (M2). Staged
# tmp_path repositories; each test reaches its intended branch rather than
# failing earlier for an unrelated reason.
# ---------------------------------------------------------------------------


def test_promotion_baseline_resolver_rejects_missing_baselines(tmp_path: Path) -> None:
    gen = _gen()
    repo, _reports, _dataset_yaml = _stage_check_repo(tmp_path)
    (repo / "evals" / "gates.yaml").write_text(
        "visual_enabled: false\n", encoding="utf-8"
    )
    with pytest.raises(
        gen.PromotionBaselineError, match="lacks a baselines mapping"
    ):
        gen.resolve_promotion_baseline(repo)


def test_promotion_baseline_resolver_rejects_missing_or_empty_pointer(
    tmp_path: Path,
) -> None:
    gen = _gen()
    repo, _reports, _dataset_yaml = _stage_check_repo(tmp_path)
    gates_path = repo / "evals" / "gates.yaml"
    gates_path.write_text("baselines:\n  retrieval: x\n", encoding="utf-8")
    with pytest.raises(
        gen.PromotionBaselineError, match="pointer is missing"
    ):
        gen.resolve_promotion_baseline(repo)
    gates_path.write_text("baselines:\n  semantic: ''\n", encoding="utf-8")
    with pytest.raises(
        gen.PromotionBaselineError, match="pointer is missing"
    ):
        gen.resolve_promotion_baseline(repo)
    gates_path.write_text("baselines:\n  semantic: '   '\n", encoding="utf-8")
    with pytest.raises(
        gen.PromotionBaselineError, match="pointer is missing"
    ):
        gen.resolve_promotion_baseline(repo)


def test_promotion_baseline_resolver_rejects_dataset_yaml_hash_drift(
    tmp_path: Path,
) -> None:
    gen = _gen()
    repo, _reports, _dataset_yaml = _stage_check_repo(tmp_path)
    dataset_path = repo / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"
    dataset_path.write_text(f'dataset_hash: "{"0" * 64}"\n', encoding="utf-8")
    with pytest.raises(
        gen.PromotionBaselineError, match="dataset.yaml"
    ) as excinfo:
        gen.resolve_promotion_baseline(repo)
    assert "stale" in str(excinfo.value)


def test_promotion_baseline_resolver_rejects_missing_source_report(
    tmp_path: Path,
) -> None:
    gen = _gen()
    repo, _reports, _dataset_yaml = _stage_check_repo(tmp_path)
    artifact = json.loads(
        (repo / "evals" / "reports" / "semantic_promotion_baseline.json").read_text(
            encoding="utf-8"
        )
    )
    (repo / artifact["source_report"]).unlink()
    with pytest.raises(
        gen.PromotionBaselineError, match="source_report"
    ) as excinfo:
        gen.resolve_promotion_baseline(repo)
    assert "stale" in str(excinfo.value)


def test_promotion_baseline_resolver_rejects_source_git_sha_mismatch(
    tmp_path: Path,
) -> None:
    gen = _gen()
    repo, _reports, _dataset_yaml = _stage_check_repo(tmp_path)
    artifact = json.loads(
        (repo / "evals" / "reports" / "semantic_promotion_baseline.json").read_text(
            encoding="utf-8"
        )
    )
    source_path = repo / artifact["source_report"]
    source = json.loads(source_path.read_text(encoding="utf-8"))
    old_sha = str(source["git_sha"])
    new_sha = old_sha[:8] + "0" * 32
    if new_sha == old_sha:
        new_sha = old_sha[:8] + "1" * 32
    assert new_sha != artifact["git_sha"]
    source["git_sha"] = new_sha
    source_path.write_text(json.dumps(source), encoding="utf-8")
    with pytest.raises(
        gen.PromotionBaselineError, match="git_sha"
    ) as excinfo:
        gen.resolve_promotion_baseline(repo)
    assert "stale" in str(excinfo.value)


def test_promotion_baseline_cli_check_rejects_odd_shaped_reports_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gen = _gen()
    # Odd-shaped explicit injection must fail closed on the shape itself,
    # never by consulting the module-global REPO (whose own --check passes).
    odd = tmp_path / "odd_reports"
    odd.mkdir(parents=True)
    dataset_yaml = REPO / "evals" / "datasets" / "canonical" / "v1" / "dataset.yaml"
    rc = gen.main(
        ["--check", "--reports-dir", str(odd), "--dataset-yaml", str(dataset_yaml)]
    )
    assert rc == 1
    out = capsys.readouterr().out
    assert "reports dir must be" in out
    assert "artifact missing" not in out
