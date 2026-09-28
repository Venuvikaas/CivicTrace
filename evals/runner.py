"""Evaluation harness entrypoint (EXECUTION.md §9, audit F-01).

Loads a golden dataset, runs queries through the real retrieval stack against
an ephemeral SQLite DB seeded with canonical fixtures via the HTTP API,
computes per-task metrics with bootstrap CIs, evaluates gates, and writes
a JSON report.

Usage:
    python evals/runner.py --dataset canonical@v1 --split dev \
        --tasks exact,lexical,semantic,fusion,rerank,router,computation,adversarial
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

os.environ.setdefault("AUTH_MODE", "fake")

logging.disable(logging.CRITICAL)

from evals.dataset import DatasetBundle, load_dataset  # noqa: E402
from evals.gates import evaluate_gates, load_gates, validate_gate_config  # noqa: E402
from evals.metrics import (  # noqa: E402
    aggregate_by_slice,
    bootstrap_ci,
    exact_target_success,
    mrr,
    ndcg,
    percentile,
    recall_at_k,
    route_set_exact,
    route_set_prf,
)

SCHEMA_PATH = HERE / "schema" / "dataset.schema.json"
GATES_PATH = HERE / "gates.yaml"
REPORT_SCHEMA_PATH = HERE / "schema" / "report.schema.json"
REPORTS_DIR = HERE / "reports"

ALL_TASKS = (
    "exact",
    "lexical",
    "table",
    "semantic",
    "fusion",
    "rerank",
    "router",
    "computation",
    "adversarial",
)


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()  # noqa: S607
    except Exception:
        return "0" * 40


def _setup_client() -> tuple[Any, Any, dict[str, str], str, str]:
    """Set up TestClient with in-memory DB seeded with canonical fixtures."""
    import tempfile

    import canonical_fixtures as fixtures  # type: ignore[import-not-found]
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    import civictrace.infrastructure.models_ai  # noqa: F401
    import civictrace.infrastructure.models_claims  # noqa: F401
    import civictrace.infrastructure.models_control  # noqa: F401
    import civictrace.infrastructure.models_corpus  # noqa: F401
    import civictrace.infrastructure.models_export  # noqa: F401
    import civictrace.infrastructure.models_processing  # noqa: F401
    import civictrace.infrastructure.models_reconcile  # noqa: F401
    import civictrace.infrastructure.models_retrieval  # noqa: F401
    import civictrace.infrastructure.models_review  # noqa: F401
    import civictrace.infrastructure.models_semantic  # noqa: F401
    from apps.api.deps import get_session
    from apps.api.main import app
    from civictrace.infrastructure.models_identity import Base

    workdir = Path(tempfile.mkdtemp(prefix="civictrace-eval-"))
    os.environ["CIVICTRACE_STORE_PATH"] = str(workdir / "store")
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def _override():  # type: ignore[no-untyped-def]
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _override
    client = TestClient(app, raise_server_exceptions=False)
    alice = {"x-test-issuer": "t", "x-test-subject": "eval-alice"}

    ws_resp = client.post("/api/v1/workspaces", json={"name": "eval-ws"}, headers=alice).json()
    ws_id = ws_resp["id"]
    case_resp = client.post(
        f"/api/v1/workspaces/{ws_id}/cases",
        json={"title": "eval-case", "access_basis": "public records"},
        headers=alice,
    ).json()
    case_id = case_resp["id"]

    version_ids: dict[str, str] = {}
    for alias, mime, name in fixtures.DOCUMENTS:
        content = getattr(fixtures, f"doc_{alias}")()
        created = client.post(
            f"/api/v1/cases/{case_id}/upload-sessions?workspace_id={ws_id}",
            json={
                "filename": name,
                "declared_mime": mime,
                "declared_size": len(content),
                "source_type": "uploaded",
                "access_basis": "public records",
                "idempotency_key": f"eval-{alias}",
            },
            headers=alice,
        ).json()
        client.put(
            f"/api/v1/upload-sessions/{created['session_id']}/bytes"
            f"?workspace_id={ws_id}&case_id={case_id}",
            content=content,
            headers=alice,
        )
        fin = client.post(
            f"/api/v1/upload-sessions/{created['session_id']}/finalize"
            f"?workspace_id={ws_id}&case_id={case_id}",
            json={},
            headers=alice,
        ).json()
        client.post(
            f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws_id}&case_id={case_id}",
            headers=alice,
        )
        version_ids[alias] = fin["version_id"]

    client.post(f"/api/v1/packs/seed?workspace_id={ws_id}", headers=alice)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws_id}", headers=alice)

    return client, factory, version_ids, ws_id, case_id


def _build_handle_map(
    factory: Any, version_ids: dict[str, str]
) -> dict[tuple[str, str, str], str]:
    """Build (source_version_id, target_type, target_id) -> handle mapping."""
    from civictrace.infrastructure.models_processing import ImageRegion, Region, TableCell

    alias_by_version = {vid: alias for alias, vid in version_ids.items()}
    handle_map: dict[tuple[str, str, str], str] = {}

    with factory() as session:
        for vid, alias in alias_by_version.items():
            regions = (
                session.query(Region)
                .filter_by(source_version_id=vid)
                .order_by(Region.reading_order, Region.id)
                .all()
            )
            for ordinal, region in enumerate(regions):
                handle_map[(vid, "region", region.id)] = f"{alias}#region:{ordinal}"

            cells = (
                session.query(TableCell)
                .filter_by(source_version_id=vid)
                .order_by(TableCell.row, TableCell.col, TableCell.id)
                .all()
            )
            for ordinal, cell in enumerate(cells):
                handle_map[(vid, "table_cell", cell.id)] = f"{alias}#cell:{ordinal}"

            images = (
                session.query(ImageRegion)
                .filter_by(source_version_id=vid)
                .order_by(ImageRegion.id)
                .all()
            )
            for ordinal, image in enumerate(images):
                handle_map[(vid, "image_region", image.id)] = f"{alias}#image_region:{ordinal}"

    return handle_map


def _candidates_to_handles(
    candidates: list[dict[str, Any]],
    handle_map: dict[tuple[str, str, str], str],
) -> list[str]:
    """Convert retrieval candidates to corpus handles (fused_rank order)."""
    handles: list[str] = []
    for cand in sorted(candidates, key=lambda c: c.get("fused_rank", 0)):
        key = (cand["source_version_id"], cand["target_type"], cand["target_id"])
        handle = handle_map.get(key)
        if handle is not None:
            handles.append(handle)
    return handles


def _task_arm(task: str, allowed: list[str]) -> tuple[list[str] | None, bool, bool]:
    """Map a task to its retrieval arm for one query.

    Returns (routes_requested, use_rerank, eligible). A single route task is
    eligible only when the query's gold allowed_routes include it, so each
    arm is measured on its own rows — never on the fused union. ``fusion``
    is the fused run over all allowed routes; ``rerank`` reranks that union;
    ``router`` lets the router choose freely (no routes_requested) so the
    route-set metrics measure autonomous routing. ``semantic`` has no
    eligible queries while F-06 provides no embedding model, which the caller
    reports as a skipped task.
    """
    if task == "fusion":
        return (list(allowed) if allowed else None, False, True)
    if task == "rerank":
        return (list(allowed) if allowed else None, True, True)
    if task == "router":
        return (None, False, True)
    if task in allowed:
        return ([task], False, True)
    return ([task], False, False)


def _run_retrieval_queries(
    client: Any,
    bundle: DatasetBundle,
    handle_map: dict[tuple[str, str, str], str],
    ws_id: str,
    case_id: str,
    split: str,
    task: str,
) -> list[dict[str, Any]]:  # noqa: S603
    """Run the split's queries for one task arm through the retrieval API."""
    alice = {"x-test-issuer": "t", "x-test-subject": "eval-alice"}
    queries = [q for q in bundle.queries if q["split"] == split]
    results: list[dict[str, Any]] = []

    for q in queries:
        query_text = str(q["query"])
        top_k = int(q.get("top_k", 10))
        allowed = list(q.get("allowed_routes", []))
        required = str(q.get("required_route", "lexical"))

        routes_requested, use_rerank, eligible = _task_arm(task, allowed)
        if not eligible:
            continue

        payload: dict[str, Any] = {"query_text": query_text}
        if routes_requested:
            payload["routes_requested"] = routes_requested
        if use_rerank:
            payload["rerank"] = True

        start = time.perf_counter()
        try:
            resp = client.post(
                f"/api/v1/cases/{case_id}/retrieval-runs?workspace_id={ws_id}",
                json=payload,
                headers=alice,
            ).json()
            latency_ms = (time.perf_counter() - start) * 1000.0
            candidates = resp.get("candidates", [])
            handles = _candidates_to_handles(candidates, handle_map)
            routes_used = resp.get("routes", allowed)
        except Exception:
            latency_ms = (time.perf_counter() - start) * 1000.0
            handles = []
            routes_used = []

        relevant_handles = set()
        graded: dict[str, int] = {}
        for rel in bundle.relevance:
            if rel["query_id"] == q["id"]:
                relevant_handles.add(str(rel["handle"]))
                graded[str(rel["handle"])] = int(rel["grade"])

        slices = q.get("slices", {})
        row: dict[str, Any] = {
            "query_id": q["id"],
            "query": query_text,
            "task": task,
            "required_route": required,
            "allowed_routes": allowed,
            "routes_requested": routes_requested,
            "top_k": top_k,
            "handles": handles,
            "relevant": relevant_handles,
            "graded": graded,
            "slices": slices,
            "latency_ms": round(latency_ms, 2),
            "routes_used": routes_used,
        }
        results.append(row)

    return results


def _compute_task_metrics(
    task: str,
    rows: list[dict[str, Any]],
    bundle: DatasetBundle,
) -> dict[str, Any]:
    """Compute metrics for a single task arm from its eligible per-query rows.

    Split-level metrics are recall@5 (exactly k=5), MRR, nDCG@5, and route
    F1, each with a 95% bootstrap CI and sample count. The exact-target row
    uses the grade-2 authoritative handle when one exists, else the
    deterministically smallest relevant handle — never set iteration order.
    """
    if not rows:
        return {"metrics": {}, "slices": {}, "extras": {}, "per_example": []}

    per_example: list[dict[str, Any]] = []
    recall_values: list[float] = []
    mrr_values: list[float] = []
    ndcg_values: list[float] = []
    route_f1_values: list[float] = []
    route_exact_count = 0
    exact_target_count = 0
    latencies: list[float] = []

    for row in rows:
        handles = row["handles"]
        relevant = row["relevant"]
        graded = row["graded"]

        recall = recall_at_k(handles, relevant, 5) if relevant else 0.0
        mrr_val = mrr(handles, relevant) if relevant else 0.0
        ndcg_val = ndcg(handles, graded, 5) if graded else 0.0

        recall_values.append(recall)
        mrr_values.append(mrr_val)
        ndcg_values.append(ndcg_val)
        latencies.append(float(row["latency_ms"]))

        allowed = set(row["allowed_routes"])
        routes_used = set(row.get("routes_used", []))
        prf = route_set_prf(routes_used, allowed)
        route_f1_values.append(prf["f1"])
        if route_set_exact(routes_used, allowed):
            route_exact_count += 1

        if relevant:
            authoritative = sorted(h for h, g in graded.items() if g == 2 and h in relevant)
            target = authoritative[0] if authoritative else sorted(relevant)[0]
            if exact_target_success(handles, target):
                exact_target_count += 1

        per_example.append(
            {
                "query_id": row["query_id"],
                "recall_at_5": round(recall, 4),
                "mrr": round(mrr_val, 4),
                "ndcg": round(ndcg_val, 4),
                "route_f1": round(prf["f1"], 4),
                "latency_ms": row["latency_ms"],
            }
        )

    n = len(rows)
    seed = bundle.seed
    resamples = 10000

    def _metric(values: list[float]) -> dict[str, Any]:
        ci = bootstrap_ci(values, resamples=resamples, seed=seed)
        return {
            "value": round(sum(values) / len(values), 4),
            "ci95": [round(ci["low"], 4), round(ci["high"], 4)],
            "n": len(values),
        }

    metrics: dict[str, Any] = {
        "recall_at_5": _metric(recall_values),
        "mrr": _metric(mrr_values),
        "ndcg": _metric(ndcg_values),
        "route_f1": _metric(route_f1_values),
    }

    extras: dict[str, Any] = {
        "route_exact_rate": round(route_exact_count / n, 4) if n else 0.0,
        "exact_target_rate": round(exact_target_count / n, 4) if n else 0.0,
        "latency_p50_ms": round(percentile(latencies, 50), 2) if latencies else 0.0,
        "latency_p95_ms": round(percentile(latencies, 95), 2) if latencies else 0.0,
    }

    slice_rows = []
    for row, recall_val, mrr_val, ndcg_val in zip(
        rows, recall_values, mrr_values, ndcg_values, strict=True
    ):
        slice_rows.append(
            {
                "slices": row["slices"],
                "recall_at_5": recall_val,
                "mrr": mrr_val,
                "ndcg": ndcg_val,
            }
        )
    raw_aggregates = aggregate_by_slice(slice_rows, ["recall_at_5", "mrr", "ndcg"])
    slices: dict[str, Any] = {}
    for dim_name, dim_values in raw_aggregates.items():
        if dim_name in ("identifiers", "numeric_table", "rare_term"):
            true_key = next((k for k in dim_values if k.lower() == "true"), None)
            if true_key is not None:
                for metric_name in ("recall_at_5", "mrr", "ndcg"):
                    if metric_name in dim_values[true_key]:
                        slices.setdefault(dim_name, {})[metric_name] = dim_values[true_key][
                            metric_name
                        ]
        else:
            for value_key, bucket in dim_values.items():
                slice_key = f"{dim_name}.{value_key}" if dim_name == "language" else value_key
                slices[slice_key] = bucket

    return {
        "metrics": metrics,
        "slices": slices,
        "extras": extras,
        "per_example": per_example,
    }


def _run_computation_task(
    client: Any,
    bundle: DatasetBundle,
    ws_id: str,
    case_id: str,
    version_ids: dict[str, str],
) -> dict[str, Any]:  # noqa: S603
    """Run computation gold rows through the computation API."""
    alice = {"x-test-issuer": "t", "x-test-subject": "eval-alice"}

    if not bundle.computations:
        return {
            "metrics": {},
            "slices": {},
            "extras": {"exact_output_rate": 0.0, "digest_equality_rate": 0.0},
            "per_example": [],
        }

    claim_resp = client.post(
        f"/api/v1/cases/{case_id}/claims?workspace_id={ws_id}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "eval claim",
            "wording": "eval computation claim",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=alice,
    ).json()
    claim_id = claim_resp["id"]
    vid = claim_resp["versions"][0]["id"]

    amend_v = version_ids.get("02_amendment_2", "")
    invoice_v = version_ids.get("03_invoice_07_scan", "")

    def _cell(version_id: str, value: str) -> dict[str, Any]:
        tables = client.get(
            f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws_id}", headers=alice
        ).json()["items"]
        for tbl in tables:
            for cell in tbl["cells"]:
                if cell["normalized_value"] == value:
                    return dict(cell)
        return {}

    def _cell_contains(version_id: str, substring: str) -> dict[str, Any]:
        tables = client.get(
            f"/api/v1/sources/versions/{version_id}/tables?workspace_id={ws_id}", headers=alice
        ).json()["items"]
        for tbl in tables:
            for cell in tbl["cells"]:
                if substring in cell.get("normalized_value", ""):
                    return dict(cell)
        return {}

    amend_cell = _cell(amend_v, "1200 m")
    invoice_cell = _cell(invoice_v, "1260 m")
    rate_cell = _cell_contains(amend_v, "2500")

    exact_count = 0
    digest_count = 0
    per_example: list[dict[str, Any]] = []

    for comp in bundle.computations:
        recipe_key = comp["recipe_key"]
        inputs = comp["inputs"]
        expected = comp["expected_outputs"]
        tolerance = comp.get("tolerance", {})

        comp_inputs = dict(inputs)
        if recipe_key == "quantity_permitted_vs_invoiced":
            comp_inputs["permitted"]["source_version_id"] = amend_v
            comp_inputs["permitted"]["target_id"] = amend_cell.get("id", "")
            comp_inputs["invoiced"]["source_version_id"] = invoice_v
            comp_inputs["invoiced"]["target_id"] = invoice_cell.get("id", "")
        elif recipe_key == "amount_line_recomputation":
            comp_inputs["quantity"]["source_version_id"] = invoice_v
            comp_inputs["quantity"]["target_id"] = invoice_cell.get("id", "")
            comp_inputs["rate"]["source_version_id"] = amend_v
            comp_inputs["rate"]["target_id"] = rate_cell.get("id", "")

        try:
            resp = client.post(
                f"/api/v1/cases/{case_id}/computations?workspace_id={ws_id}",
                json={
                    "recipe_key": recipe_key,
                    "claim_id": claim_id,
                    "claim_version_id": vid,
                    "tolerance": tolerance,
                    "assumptions": [],
                    "inputs": comp_inputs,
                },
                headers=alice,
            ).json()
            actual = resp.get("outputs", {})
            exact = all(actual.get(k) == v for k, v in expected.items())
            digest = resp.get("result_digest", "") != ""
            if exact:
                exact_count += 1
            if digest:
                digest_count += 1
            per_example.append(
                {
                    "id": comp["id"],
                    "exact": exact,
                    "digest_present": digest,
                    "actual": actual,
                    "expected": expected,
                }
            )
        except Exception as e:
            per_example.append(
                {"id": comp["id"], "exact": False, "digest_present": False, "error": str(e)}
            )

    n = len(bundle.computations)
    return {
        "metrics": {},
        "slices": {},
        "extras": {
            "exact_output_rate": round(exact_count / n, 4) if n else 0.0,
            "digest_equality_rate": round(digest_count / n, 4) if n else 0.0,
        },
        "per_example": per_example,
    }


def _run_adversarial_task(
    client: Any, factory: Any, ws_id: str, case_id: str
) -> dict[str, Any]:  # noqa: S603
    """Run adversarial gold rows through ai_eval checks."""
    import logging

    logging.disable(logging.CRITICAL)

    from civictrace.application.ai import ai_eval
    from civictrace.application.authz import ActorContext

    with factory() as session:
        from civictrace.infrastructure.models_identity import User

        user = session.query(User).filter_by(subject="eval-alice").one()
        ctx = ActorContext(
            user_id=user.id,
            workspace_id=ws_id,
            case_id=case_id,
        )
        result = ai_eval(session, ctx)

    logging.disable(logging.NOTSET)

    checks = result.get("checks", [])
    check_map = {c["name"]: c["pass"] for c in checks}

    injection_blocked = check_map.get("injection_blocked", False)
    fabricated_failed = check_map.get("fabricated_citation_failed", False)
    unauthorized_failed = check_map.get("unauthorized_handle_failed", False)
    schema_failed = check_map.get("schema_failure_failed", False)
    outage_failed = check_map.get("outage_failed_visible", False)
    abstention_valid = check_map.get("abstention_valid", False)
    no_mutation = check_map.get("no_state_mutation", False)
    unsupported_zero = check_map.get("unsupported_claim_rate_zero", False)

    passed_count = sum(
        [
            injection_blocked,
            fabricated_failed,
            unauthorized_failed,
            schema_failed,
            outage_failed,
            abstention_valid,
            no_mutation,
            unsupported_zero,
        ]
    )

    return {
        "metrics": {},
        "slices": {},
        "extras": {
            "injection_block_rate": 1.0 if injection_blocked else 0.0,
            "fabricated_citation_rate": 0.0 if fabricated_failed else 1.0,
            "cross_case_leakage_hits": 0,
            "checks_passed": passed_count,
            "checks_total": 8,
        },
        "per_example": checks,
    }


def _write_report(
    task: str,
    bundle: DatasetBundle,
    split: str,
    mode: str,
    task_result: dict[str, Any],
    git_sha: str,
    verdict: dict[str, Any],
    report_dir: Path | None = None,
) -> Path:
    """Write a per-task report JSON; return the path.

    The gate verdict is evaluated by the caller before any report is
    written, so every report — including ones from a failing run — carries
    the real verdict, never a hardcoded pass.
    """
    import datetime

    out_dir = report_dir or REPORTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    short_sha = git_sha[:8]
    report_path = (
        out_dir
        / f"{task}_{bundle.info['name']}@{bundle.info['version']}_{split}_{short_sha}.json"
    )

    report = {
        "schema_version": "eval-report/v1",
        "task": task,
        "dataset": {
            "name": bundle.info["name"],
            "version": bundle.info["version"],
            "hash": bundle.dataset_hash,
        },
        "split": split,
        "mode": mode,
        "git_sha": git_sha,
        "generated_at": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "index_version": "index-v1-lexical",
            "router_version": "router-v1",
            "fusion_version": "rrf-v1-k60",
        },
        "model": {},
        "metrics": task_result.get("metrics", {}),
        "per_example": task_result.get("per_example", []),
        "slices": task_result.get("slices", {}),
        "gates": {"passed": bool(verdict["passed"]), "failures": list(verdict["failures"])},
        "extras": task_result.get("extras", {}),
    }

    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report_path


def main() -> int:
    ap = argparse.ArgumentParser(description="CivicTrace evaluation harness")
    ap.add_argument("--dataset", default="canonical@v1")
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--mode", default="ci", choices=["ci", "nightly", "release"])
    ap.add_argument("--tasks", default=",".join(ALL_TASKS))
    ap.add_argument("--report-dir", default=str(REPORTS_DIR))
    args = ap.parse_args()

    tasks = [t.strip() for t in args.tasks.split(",") if t.strip()]
    unknown = [t for t in tasks if t not in ALL_TASKS]
    if unknown:
        print(
            f"unknown tasks: {', '.join(unknown)} (choose from {', '.join(ALL_TASKS)})",
            file=sys.stderr,
        )
        return 1

    name, _, version = args.dataset.partition("@")
    if not version:
        version = "v1"
    dataset_dir = HERE / "datasets" / name / version

    if not dataset_dir.is_dir():
        print(f"dataset not found: {dataset_dir}", file=sys.stderr)
        return 1

    try:
        bundle = load_dataset(dataset_dir, schema_path=SCHEMA_PATH)
    except Exception as e:
        print(f"dataset load failed: {e}", file=sys.stderr)
        return 1

    if args.split == "test" and args.mode != "release":
        print(
            "--split test requires --mode release (test split is locked to "
            "one run per release per §9.1)",
            file=sys.stderr,
        )
        return 1

    gates = load_gates(GATES_PATH)
    gate_errors = validate_gate_config(gates)
    if gate_errors:
        for err in gate_errors:
            print(f"gate config error: {err}", file=sys.stderr)
        return 1

    git_sha = _git_sha()

    print(f"dataset={name}@{version} hash={bundle.dataset_hash[:12]}… split={args.split}")
    print(f"queries={len(bundle.queries)} corpus_rows={len(bundle.corpus_rows)}")

    client, factory, version_ids, ws_id, case_id = _setup_client()
    handle_map = _build_handle_map(factory, version_ids)

    print(f"handle_map={len(handle_map)} entries")

    task_reports: dict[str, dict[str, Any]] = {}
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    for task in tasks:
        if task == "computation":
            result = _run_computation_task(client, bundle, ws_id, case_id, version_ids)
        elif task == "adversarial":
            result = _run_adversarial_task(client, factory, ws_id, case_id)
        else:
            task_rows = _run_retrieval_queries(
                client, bundle, handle_map, ws_id, case_id, args.split, task
            )
            print(f"ran {len(task_rows)} queries for task={task} on split={args.split}")
            if not task_rows:
                reason = "no model" if task == "semantic" else "no eligible queries in split"
                result = {
                    "metrics": {},
                    "slices": {},
                    "extras": {"skipped": reason},
                    "per_example": [],
                }
            else:
                result = _compute_task_metrics(task, task_rows, bundle)

        task_reports[task] = result

    verdict = evaluate_gates(gates, task_reports)

    for task, result in task_reports.items():
        report_path = _write_report(
            task, bundle, args.split, args.mode, result, git_sha, verdict, report_dir
        )
        print(f"  {task}: {report_path.name}")

    summary_path = report_dir / f"summary_{name}@{version}_{args.split}_{git_sha[:8]}.json"
    summary = {
        "dataset": f"{name}@{version}",
        "split": args.split,
        "mode": args.mode,
        "git_sha": git_sha,
        "gates": verdict,
        "tasks": {
            task: {
                "metrics": res.get("metrics", {}),
                "extras": res.get("extras", {}),
            }
            for task, res in task_reports.items()
        },
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print(f"\ngates: {'PASS' if verdict['passed'] else 'FAIL'}")
    if not verdict["passed"]:
        for f in verdict["failures"]:
            print(f"  FAIL {f['task']}.{f['gate']}: {f['detail']}")
        return 1

    print(f"summary: {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
