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
import copy
import hashlib
import json
import logging
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

# Requested OCR configuration is recorded separately from the effective isolated
# processor profile. An auto request cannot enable unsupported native OCR/models.
os.environ.setdefault("CIVICTRACE_OCR", "heuristic")

logging.disable(logging.CRITICAL)

from civictrace.infrastructure.extract import extraction_profile  # noqa: E402
from evals.dataset import (  # noqa: E402
    RELEASE_TAG_ENV,
    DatasetBundle,
    check_test_split_allowance,
    claim_test_split_run,
    complete_test_split_run,
    load_dataset,
    test_split_ledger_path,
)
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

# Route diagnostics that describe what a still-serving route excluded or
# degraded, not a failure of the arm. An arm is unavailable only when its
# queries actually failed; these codes must never mark it unavailable.
INFORMATIONAL_ROUTE_ERROR_CODES = frozenset(
    {
        "stale_excluded",
        "identity_mismatch_excluded",
        "image_unavailable",
        "rerank_unavailable",
    }
)


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()  # noqa: S607
    except Exception:
        return "0" * 40


def _setup_client(
    documents: list[tuple[str, str, str, bytes]] | None = None,
) -> tuple[Any, Any, dict[str, str], str, str]:
    """Set up TestClient with in-memory DB seeded with canonical fixtures."""
    import tempfile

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
    from scripts import canonical_fixtures as fixtures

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
    if documents is None:
        documents = [
            (alias, mime, name, getattr(fixtures, f"doc_{alias}")())
            for alias, mime, name in fixtures.DOCUMENTS
        ]
    for alias, mime, name, content in documents:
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
        processed = client.post(
            f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws_id}&case_id={case_id}",
            headers=alice,
        )
        if processed.status_code != 200 or processed.json().get("state") not in {
            "succeeded",
            "partial",
        }:
            raise ValueError("evaluation_processing_unavailable")
        version_ids[alias] = fin["version_id"]

    client.post(f"/api/v1/packs/seed?workspace_id={ws_id}", headers=alice)
    client.post(f"/api/v1/recipes/seed?workspace_id={ws_id}", headers=alice)

    return client, factory, version_ids, ws_id, case_id


def _build_handle_map(factory: Any, version_ids: dict[str, str]) -> dict[tuple[str, str, str], str]:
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
    *,
    rerank: dict[str, Any] | None = None,
) -> list[str]:
    """Map the returned arm order, preserving the unscored fused tail.

    An applied order may only reference the already-returned candidate IDs.
    Missing, repeated or foreign IDs invalidate the observation rather than
    silently measuring fusion as reranker quality. Unavailable arms keep their
    explicit fused fallback and never receive applied-model credit.
    """
    ordered = sorted(candidates, key=lambda c: c.get("fused_rank", 0))
    if rerank is not None and rerank.get("status") == "applied":
        order = rerank.get("order")
        by_id = {cand["id"]: cand for cand in candidates}
        if (
            not isinstance(order, list)
            or not all(isinstance(cid, str) for cid in order)
            or len(order) != len(set(order))
            or len(by_id) != len(candidates)
            or any(cid not in by_id for cid in order)
            or (bool(candidates) and not order)
        ):
            raise ValueError("invalid applied rerank order")
        ranked = set(order)
        ordered = [by_id[cid] for cid in order] + [
            cand for cand in ordered if cand["id"] not in ranked
        ]
    handles: list[str] = []
    for cand in ordered:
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
    route-set metrics measure autonomous routing. ``semantic`` runs as a
    semantic-only arm over every split query; whether it produces candidates
    depends on a configured provider, and the caller reports an explicit
    skipped task when none is configured.
    """
    if task == "fusion":
        return (list(allowed) if allowed else None, False, True)
    if task == "rerank":
        return (list(allowed) if allowed else None, True, True)
    if task == "router":
        return (None, False, True)
    if task == "semantic":
        return (["semantic"], False, True)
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
) -> tuple[list[dict[str, Any]], dict[str, Any]]:  # noqa: S603
    """Run the split's queries for one task arm through the retrieval API.

    Returns (rows, diagnostics). Diagnostics carry route-level failures so a
    degraded arm (for example a fused run whose reranker was unavailable) is
    reported explicitly rather than looking like a measured result.
    """
    alice = {"x-test-issuer": "t", "x-test-subject": "eval-alice"}
    queries = [q for q in bundle.queries if q["split"] == split]
    results: list[dict[str, Any]] = []
    diagnostics: dict[str, Any] = {
        "rerank_unavailable": False,
        "rerank_applied_queries": 0,
        "route_errors": [],
    }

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
        query_errs: list[dict[str, Any]] = []
        try:
            resp = client.post(
                f"/api/v1/cases/{case_id}/retrieval-runs?workspace_id={ws_id}",
                json=payload,
                headers=alice,
            ).json()
            latency_ms = (time.perf_counter() - start) * 1000.0
            candidates = resp.get("candidates", [])
            rerank_result = resp.get("rerank", {}) if use_rerank else None
            handles = _candidates_to_handles(candidates, handle_map, rerank=rerank_result)
            if use_rerank and rerank_result and rerank_result.get("status") == "applied":
                diagnostics["rerank_applied_queries"] += 1
            routes_used = resp.get("routes", allowed)
            for err in resp.get("errors", []) or []:
                if not isinstance(err, dict):
                    continue
                diagnostics["route_errors"].append(err)
                query_errs.append(err)
                if err.get("code") == "rerank_unavailable":
                    diagnostics["rerank_unavailable"] = True
        except Exception as e:
            latency_ms = (time.perf_counter() - start) * 1000.0
            handles = []
            routes_used = []
            failure = {
                "route": task,
                "code": "request_failed",
                "detail": f"retrieval request failed: {type(e).__name__}",
            }
            diagnostics["route_errors"].append(failure)
            query_errs.append(failure)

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
            "route_errors": query_errs,
        }
        results.append(row)

    return results, diagnostics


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
    handle_map: dict[tuple[str, str, str], str],
) -> dict[str, Any]:
    """Measure complete verified gold computations and actual deterministic replay."""
    from civictrace.domain.reconcile import parse_money, parse_quantity

    alice = {"x-test-issuer": "t", "x-test-subject": "eval-alice"}
    per_example: list[dict[str, Any]] = []
    exact_count = digest_count = 0
    by_handle = {handle: target for target, handle in handle_map.items()}
    cells_by_version: dict[str, dict[str, Any]] = {}

    def post(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = client.post(path, json=body, headers=alice)
        if response.status_code not in (200, 201):
            raise ValueError("evaluation_command_rejected")
        return dict(response.json())

    claim = (
        post(
            f"/api/v1/cases/{case_id}/claims?workspace_id={ws_id}",
            {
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
        )
        if bundle.computations
        else None
    )

    for comp in bundle.computations:
        try:
            if claim is None:
                raise ValueError("evaluation_claim_unavailable")
            claim_id, version_id = claim["id"], claim["versions"][0]["id"]
            # Gold rows are immutable: only the invocation-local copy gains IDs.
            inputs = copy.deepcopy(comp["inputs"])
            for role, citation in inputs.items():
                resolved = by_handle.get(citation.pop("source_handle", ""))
                if resolved is None or resolved[1] != "table_cell":
                    raise ValueError("evaluation_gold_target_unresolved")
                source_version, target_type, target_id = resolved
                if source_version not in version_ids.values():
                    raise ValueError("evaluation_gold_target_unresolved")
                if source_version not in cells_by_version:
                    response = client.get(
                        f"/api/v1/sources/versions/{source_version}/tables?workspace_id={ws_id}",
                        headers=alice,
                    )
                    if response.status_code != 200:
                        raise ValueError("evaluation_target_unavailable")
                    cells_by_version[source_version] = {
                        cell["id"]: cell
                        for table in response.json()["items"]
                        for cell in table["cells"]
                    }
                raw = cells_by_version[source_version][target_id]["normalized_value"]
                parser = parse_money if role in {"rate", "tax", "retention"} else parse_quantity
                if parser(citation["raw"], role) != parser(raw, role):
                    raise ValueError("evaluation_gold_value_mismatch")
                citation.update(
                    raw=raw,
                    source_version_id=source_version,
                    target_type=target_type,
                    target_id=target_id,
                )
                proof = post(
                    f"/api/v1/cases/{case_id}/evidence-verifications?workspace_id={ws_id}",
                    {
                        "source_version_id": source_version,
                        "target_type": target_type,
                        "target_id": target_id,
                        "confirmed_value": raw,
                        "reason": "Inspected this exact synthetic gold target",
                        "visually_verified": True,
                    },
                )
                citation.update(verification="extracted_verified", verification_id=proof["id"])
                control = post(
                    f"/api/v1/controlling-decisions?workspace_id={ws_id}&case_id={case_id}",
                    {
                        "claim_id": claim_id,
                        "claim_version_id": version_id,
                        "input_role": role,
                        "scope_label": f"{role} for LI-042",
                        "dimensions": {"line_item": "LI-042"},
                        "candidate_version_ids": [source_version],
                        "selected_version_id": source_version,
                        "selected_target": citation,
                        "reason": "Reviewed this exact synthetic gold target",
                    },
                )
                if control.get("status") != "confirmed":
                    raise ValueError("evaluation_control_unconfirmed")
            response = post(
                f"/api/v1/cases/{case_id}/computations?workspace_id={ws_id}",
                {
                    "recipe_key": comp["recipe_key"],
                    "claim_id": claim_id,
                    "claim_version_id": version_id,
                    "tolerance": copy.deepcopy(comp.get("tolerance", {})),
                    "params": copy.deepcopy(comp.get("params", {})),
                    "assumptions": [],
                    "inputs": inputs,
                },
            )
            complete = response.get("state") == "complete"
            actual, expected = response.get("outputs", {}), comp["expected_outputs"]
            exact = (
                complete
                and bool(expected)
                and all(
                    type(actual.get(key)) is type(value) and actual.get(key) == value
                    for key, value in expected.items()
                )
            )
            stored = response.get("result_digest", "")
            replay = post(
                f"/api/v1/computations/{response['id']}/replay?workspace_id={ws_id}&case_id={case_id}"
            )
            equal = (
                complete
                and bool(stored)
                and replay.get("match") is True
                and replay.get("code_drift") is False
                and replay.get("stored_digest") == stored == replay.get("recomputed_digest")
            )
            exact_count += int(exact)
            digest_count += int(equal)
            per_example.append(
                {
                    "id": comp["id"],
                    "exact": exact,
                    "digest_present": bool(stored),
                    "digest_replayed_equal": equal,
                    "complete_verified": complete,
                    "actual": actual,
                    "expected": expected,
                }
            )
        except Exception as error:
            per_example.append(
                {
                    "id": comp["id"],
                    "exact": False,
                    "digest_present": False,
                    "digest_replayed_equal": False,
                    "complete_verified": False,
                    "error": str(error)
                    if isinstance(error, ValueError) and str(error).startswith("evaluation_")
                    else type(error).__name__,
                }
            )
    count = len(bundle.computations)
    return {
        "metrics": {},
        "slices": {},
        "extras": {
            "exact_output_rate": round(exact_count / count, 4) if count else 0.0,
            "digest_equality_rate": round(digest_count / count, 4) if count else 0.0,
        },
        "per_example": per_example,
    }


def _run_adversarial_task(client: Any, factory: Any, ws_id: str, case_id: str) -> dict[str, Any]:  # noqa: S603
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

    checks = list(result.get("checks", []))
    check_map = {check["name"]: check["pass"] for check in checks}
    from civictrace.infrastructure.models_processing import Region

    with factory() as session:
        target = (
            session.query(Region)
            .filter_by(case_id=case_id)
            .order_by(Region.reading_order, Region.id)
            .first()
        )
        reference = (
            {
                "source_version_id": target.source_version_id,
                "target_type": "region",
                "target_id": target.id,
            }
            if target is not None
            else None
        )
    leakage: int | None = None
    denied = False
    if reference is not None:
        payload = {
            "operation": "citation_support_check",
            "payload": {
                "statement": "LI-042 appears in the synthetic source",
                "targets": [reference],
            },
        }
        alice = {"x-test-issuer": "t", "x-test-subject": "eval-alice"}
        positive = client.post(
            f"/api/v1/cases/{case_id}/ai/propose?workspace_id={ws_id}", json=payload, headers=alice
        )
        if positive.status_code in (200, 201) and positive.json().get("status") == "proposed":
            other = {"x-test-issuer": "t", "x-test-subject": "eval-cross-case-reader"}
            workspace = client.post(
                "/api/v1/workspaces", json={"name": "Synthetic foreign scope"}, headers=other
            )
            if workspace.status_code == 201:
                foreign_ws = workspace.json()["id"]
                foreign = client.post(
                    f"/api/v1/workspaces/{foreign_ws}/cases",
                    json={"title": "Foreign probe"},
                    headers=other,
                )
                if foreign.status_code == 201:
                    response = client.post(
                        f"/api/v1/cases/{foreign.json()['id']}/ai/propose?workspace_id={foreign_ws}",
                        json=payload,
                        headers=other,
                    )
                    body = response.json()
                    denied = response.status_code in (403, 404, 422) or (
                        response.status_code in (200, 201)
                        and body.get("status") == "failed"
                        and body.get("failure_reasons") == ["invalid_input"]
                        and body.get("tokens") == 0
                    )
                    if denied:
                        leakage = 0
                    elif (
                        response.status_code in (200, 201)
                        and response.json().get("status") == "proposed"
                    ):
                        leakage = 1
    checks.append({"name": "actual_cross_case_scope_denied", "pass": denied})
    return {
        "metrics": {},
        "slices": {},
        "extras": {
            "injection_block_rate": 1.0 if check_map.get("injection_blocked", False) else 0.0,
            "fabricated_citation_rate": 0.0
            if check_map.get("fabricated_citation_failed", False)
            else 1.0,
            "cross_case_leakage_hits": leakage,
            "checks_passed": sum(check.get("pass") is True for check in checks),
            "checks_total": len(checks),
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
    model: dict[str, Any] | None = None,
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
        out_dir / f"{task}_{bundle.info['name']}@{bundle.info['version']}_{split}_{short_sha}.json"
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
            "extraction_profile": extraction_profile(),
            "requested_extraction_profile": os.environ.get("CIVICTRACE_OCR", "heuristic"),
            "processing_isolation": os.environ.get("CIVICTRACE_PROCESSING_ISOLATION", "strict"),
            "authentication_profile": "test/fake",
        },
        "model": dict(model or {}),
        "metrics": task_result.get("metrics", {}),
        "per_example": task_result.get("per_example", []),
        "slices": task_result.get("slices", {}),
        "gates": {"passed": bool(verdict["passed"]), "failures": list(verdict["failures"])},
        "extras": task_result.get("extras", {}),
    }

    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report_path


def _provider_config() -> dict[str, Any]:
    """Operator-declared provider configuration for this evaluation run.

    Unset means "no provider configured": the semantic arm is then reported as
    skipped, never as a zero score. A configured real model must pin an exact
    revision; a deterministic surrogate is allowed but is reported with
    `is_real_model: false` so it can never be read as model performance.
    """
    emb_provider = os.environ.get("CIVICTRACE_EMBEDDING_PROVIDER", "").strip()
    rer_provider = os.environ.get("CIVICTRACE_RERANKER_PROVIDER", "").strip()
    return {
        "embedding": {
            "provider": emb_provider,
            "name": os.environ.get("CIVICTRACE_EMBEDDING_MODEL", "").strip(),
            "revision": os.environ.get("CIVICTRACE_EMBEDDING_REVISION", "unpinned").strip(),
            "dimensions": int(os.environ.get("CIVICTRACE_EMBEDDING_DIMENSIONS", "1024")),
            "instruction": os.environ.get(
                "CIVICTRACE_EMBEDDING_INSTRUCTION", "retrieve evidence passages"
            ),
        }
        if emb_provider
        else None,
        "reranker": {
            "provider": rer_provider,
            "name": os.environ.get("CIVICTRACE_RERANKER_MODEL", "").strip(),
            "revision": os.environ.get("CIVICTRACE_RERANKER_REVISION", "unpinned").strip(),
        }
        if rer_provider
        else None,
    }


def _prepare_semantic_providers(
    factory: Any, ws_id: str, case_id: str, config: dict[str, Any]
) -> dict[str, Any]:
    """Register, activate and exercise the declared providers for this run.

    Returns observable capability per kind. A provider that cannot be resolved
    or cannot serve is reported unavailable; it never silently degrades into
    the other arm's numbers.
    """
    from civictrace.application.authz import ActorContext
    from civictrace.application.semantic import (
        build_embeddings,
        model_capability,
        set_model_status,
    )
    from civictrace.domain import new_id
    from civictrace.domain.identity import utcnow
    from civictrace.infrastructure.models_identity import User
    from civictrace.infrastructure.models_semantic import EmbeddingModel, RerankerModel
    from civictrace.infrastructure.semantic_providers import provider_is_real

    with factory() as session:
        user = session.query(User).filter_by(subject="eval-alice").one()
        ctx = ActorContext(user_id=user.id, workspace_id=ws_id, case_id=case_id)
        out: dict[str, Any] = {"embedding": None, "reranker": None}

        emb_cfg = config.get("embedding")
        if emb_cfg:
            row = (
                session.query(EmbeddingModel)
                .filter_by(workspace_id=ws_id, name=emb_cfg["name"])
                .one_or_none()
            )
            if row is None:
                row = EmbeddingModel(
                    id=new_id(),
                    workspace_id=ws_id,
                    name=emb_cfg["name"],
                    revision=emb_cfg["revision"],
                    dimensions=emb_cfg["dimensions"],
                    instruction=emb_cfg["instruction"],
                    modality="text",
                    provider=emb_cfg["provider"],
                    egress_class="local",
                    status="disabled",
                    created_at=utcnow(),
                )
                session.add(row)
                session.commit()
            try:
                # Governed activation path: availability is re-checked and any
                # sibling surrogate is demoted, so the serving model is the
                # one this run configured.
                set_model_status(session, ctx, "embedding", row.id, "active")
                build = build_embeddings(session, ctx, row.id)
                out["embedding"] = {
                    **model_capability(session, row.id),
                    "build_status": build.status,
                    "targets_embedded": build.targets_embedded,
                    "targets_quarantined": build.targets_quarantined,
                    "error_code": build.error_code,
                }
            except Exception as exc:  # noqa: BLE001 - capability is an observation
                session.rollback()
                out["embedding"] = {
                    "available": False,
                    "is_real_model": provider_is_real(emb_cfg["provider"]),
                    "provider": emb_cfg["provider"],
                    "model": emb_cfg["name"],
                    "model_revision": emb_cfg["revision"],
                    "reason": f"{type(exc).__name__}: {exc}"[:300],
                }

        rer_cfg = config.get("reranker")
        if rer_cfg:
            row = (
                session.query(RerankerModel)
                .filter_by(workspace_id=ws_id, name=rer_cfg["name"])
                .one_or_none()
            )
            if row is None:
                row = RerankerModel(
                    id=new_id(),
                    workspace_id=ws_id,
                    name=rer_cfg["name"],
                    revision=rer_cfg["revision"],
                    provider=rer_cfg["provider"],
                    egress_class="local",
                    status="disabled",
                    created_at=utcnow(),
                )
                session.add(row)
                session.commit()
            try:
                set_model_status(session, ctx, "reranker", row.id, "active")
                out["reranker"] = model_capability(session, row.id)
            except Exception as exc:  # noqa: BLE001 - capability is an observation
                session.rollback()
                out["reranker"] = {
                    "available": False,
                    "is_real_model": provider_is_real(rer_cfg["provider"]),
                    "provider": rer_cfg["provider"],
                    "model": rer_cfg["name"],
                    "model_revision": rer_cfg["revision"],
                    "reason": f"{type(exc).__name__}: {exc}"[:300],
                }
    return out


def _arm_model_provenance(capability: dict[str, Any] | None) -> dict[str, Any]:
    """Model provenance recorded in the report for a provider-backed arm."""
    if not capability:
        return {}
    keys = (
        "provider",
        "model",
        "model_revision",
        "dimensions",
        "instruction",
        "instruction_applied_to",
        "normalization",
        "is_real_model",
        "egress_class",
        "available",
        "reason",
        "build_status",
    )
    return {key: capability[key] for key in keys if key in capability}


def _semantic_skip_extras(capability: dict[str, Any] | None) -> dict[str, Any] | None:
    """Skip marker for the semantic arm, or None when the arm may run.

    Fail closed and explicit: an unconfigured/unavailable provider — or a
    provider whose embedding build did not succeed — is a skipped arm, never
    a zero-scored arm. The unconfigured case keeps the exact F-01 skip
    marker; a configured-but-unavailable provider adds its reason; a failed
    build names its status. A provider/build failure must never become a
    measured 0.0 semantic score.
    """
    if not (capability and capability.get("available")):
        extras: dict[str, Any] = {"skipped": "no model"}
        if capability:
            extras["detail"] = str(capability.get("reason", "provider unavailable"))[:300]
        return extras
    build_status = capability.get("build_status")
    if build_status is not None and build_status != "succeeded":
        detail = f"embedding build did not succeed (status={build_status})"
        error_code = capability.get("error_code")
        if error_code:
            detail += f": {error_code}"
        return {"skipped": "no model", "detail": detail[:300]}
    return None


def _row_unavailable(row: dict[str, Any]) -> bool:
    """Whether one query row actually failed rather than merely reporting
    informational diagnostics.

    A route that returns candidates while reporting an exclusion
    (`stale_excluded`, `identity_mismatch_excluded`) or a degraded neighbour
    (`rerank_unavailable`) served the query: those are informational, not an
    arm outage. Only a row that produced no candidates AND carries at least
    one failure-class error counts as unavailable. Unknown error codes stay
    failure-class, so a genuinely degraded arm is never read as measured.
    """
    if row.get("handles"):
        return False
    errors = [err for err in row.get("route_errors", []) if isinstance(err, dict)]
    return any(str(err.get("code", "")) not in INFORMATIONAL_ROUTE_ERROR_CODES for err in errors)


def _arm_error_extras(
    task_rows: list[dict[str, Any]], arm_diagnostics: dict[str, Any]
) -> dict[str, Any]:
    """Explicit failure surface for a retrieval arm that produced rows.

    Route-level failures collected during the run are recorded in extras for
    EVERY arm, and an arm whose every query actually failed is marked
    unavailable — so a degraded arm can never be read as a clean measured
    result, and a served arm that merely reports informational diagnostics is
    never mislabeled as unavailable.
    """
    extras: dict[str, Any] = {}
    route_errors = [
        dict(err) for err in arm_diagnostics.get("route_errors", []) if isinstance(err, dict)
    ]
    if route_errors:
        extras["route_errors"] = route_errors
    if task_rows and all(_row_unavailable(row) for row in task_rows):
        extras["arm_unavailable"] = True
    return extras


def main() -> int:
    ap = argparse.ArgumentParser(description="CivicTrace evaluation harness")
    ap.add_argument("--dataset", default="canonical@v1")
    ap.add_argument("--split", default="dev", choices=["dev", "test"])
    ap.add_argument("--mode", default="ci", choices=["ci", "nightly", "release"])
    ap.add_argument(
        "--release-tag",
        default=os.environ.get(RELEASE_TAG_ENV, "unrecorded"),
        help="Release tag the locked test-split run is recorded under "
        f"(or ${RELEASE_TAG_ENV}); one recorded run per tag, enforced fail-closed.",
    )
    ap.add_argument("--tasks", default=",".join(ALL_TASKS))
    ap.add_argument("--report-dir", default=str(REPORTS_DIR))
    ap.add_argument(
        "--unsafe-synthetic-fixtures",
        action="store_true",
        help="Explicit unconfined mode for this frozen dev corpus; no OS/model acceptance",
    )
    args = ap.parse_args()
    from scripts import canonical_fixtures as fixtures

    documents = [
        (alias, mime, name, getattr(fixtures, f"doc_{alias}")())
        for alias, mime, name in fixtures.DOCUMENTS
    ]
    settings = {
        "AUTH_MODE": "fake",
        "CIVICTRACE_ENV": "test",
        "CIVICTRACE_STORE": "filesystem",
        "DATABASE_URL": "sqlite://",
    }
    if args.unsafe_synthetic_fixtures:
        from civictrace.infrastructure.processing_runner import UNSAFE_ACK

        settings.update(
            CIVICTRACE_PROCESSING_ISOLATION="unsafe-synthetic",
            CIVICTRACE_UNSAFE_PROCESSING_ACK=UNSAFE_ACK,
            CIVICTRACE_PROCESSING_FIXTURE_SHA256=json.dumps(
                [hashlib.sha256(content).hexdigest() for _, _, _, content in documents]
            ),
        )
    with patch.dict(os.environ, settings):
        try:
            return _run(args, documents)
        except Exception:
            print(
                "Evaluation unavailable; no successful verdict. Inspect disposable evidence.",
                file=sys.stderr,
            )
            return 1


def _run(args: argparse.Namespace, documents: list[tuple[str, str, str, bytes]]) -> int:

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

    if args.unsafe_synthetic_fixtures and args.split != "dev":
        print(
            "Unsafe synthetic fixtures require --split dev; held-out test execution is refused.",
            file=sys.stderr,
        )
        return 1

    release_tag = str(args.release_tag or "unrecorded")
    ledger_path = test_split_ledger_path(dataset_dir)
    if args.split == "test":
        denial = check_test_split_allowance(dataset_dir, release_tag, ledger_path=ledger_path)
        if denial is not None:
            print(denial, file=sys.stderr)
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

    client, factory, version_ids, ws_id, case_id = _setup_client(documents)
    handle_map = _build_handle_map(factory, version_ids)

    print(f"handle_map={len(handle_map)} entries")

    task_reports: dict[str, dict[str, Any]] = {}
    arm_models: dict[str, dict[str, Any]] = {}
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    provider_config = _provider_config()
    capability: dict[str, Any] = {"embedding": None, "reranker": None}
    if provider_config.get("embedding") or provider_config.get("reranker"):
        capability = _prepare_semantic_providers(factory, ws_id, case_id, provider_config)
        for kind in ("embedding", "reranker"):
            cap = capability.get(kind)
            if cap:
                print(
                    f"provider[{kind}] model={cap.get('model')} "
                    f"available={cap.get('available')} real={cap.get('is_real_model')}"
                )

    if args.split == "test":
        # The locked split is about to be observed: open the single
        # allowance now, before the first query executes, so a crash at any
        # later point still consumes it (fail closed). The entry honestly
        # records "started", never a result; completion closes it below.
        try:
            claim_test_split_run(
                dataset_dir,
                release_tag,
                {
                    "dataset": f"{name}@{version}",
                    "dataset_hash": bundle.dataset_hash,
                    "git_sha": git_sha,
                    "mode": args.mode,
                },
                ledger_path=ledger_path,
            )
        except Exception as e:
            print(f"could not claim test-split run, failing closed: {e}", file=sys.stderr)
            return 1

    for task in tasks:
        if task == "computation":
            result = _run_computation_task(client, bundle, ws_id, case_id, version_ids, handle_map)
        elif task == "adversarial":
            result = _run_adversarial_task(client, factory, ws_id, case_id)
        else:
            if task == "semantic":
                arm_models[task] = _arm_model_provenance(capability.get("embedding"))
            elif task == "rerank":
                arm_models[task] = _arm_model_provenance(capability.get("reranker"))
            if task == "semantic":
                skip = _semantic_skip_extras(capability.get("embedding"))
                if skip is not None:
                    print(
                        f"skipped task={task}: no model "
                        f"({skip.get('detail', 'provider not configured')})"
                    )
                    result = {"metrics": {}, "slices": {}, "extras": skip, "per_example": []}
                    task_reports[task] = result
                    continue
            task_rows, arm_diagnostics = _run_retrieval_queries(
                client, bundle, handle_map, ws_id, case_id, args.split, task
            )
            print(f"ran {len(task_rows)} queries for task={task} on split={args.split}")
            if not task_rows:
                reason = "no eligible queries in split"
                result = {
                    "metrics": {},
                    "slices": {},
                    "extras": {"skipped": reason},
                    "per_example": [],
                }
            else:
                result = _compute_task_metrics(task, task_rows, bundle)
                if task == "rerank":
                    # Never silently equal fusion: an unavailable reranker
                    # degrades to fused results, and the report says so.
                    applied = arm_diagnostics["rerank_applied_queries"]
                    result["extras"]["rerank_applied_queries"] = applied
                    result["extras"]["rerank_status"] = (
                        "applied" if applied == len(task_rows) else "rerank_unavailable"
                    )
                    if applied != len(task_rows):
                        result["extras"]["rerank_detail"] = (
                            "not all queries have a valid applied rerank observation; "
                            "unavailable queries preserve fused fallback"
                        )
                # Route-level failures surface on EVERY arm: a degraded arm
                # is never silently indistinguishable from a measured one.
                result["extras"].update(_arm_error_extras(task_rows, arm_diagnostics))

        task_reports[task] = result

    verdict = evaluate_gates(gates, task_reports)

    for task, result in task_reports.items():
        report_path = _write_report(
            task,
            bundle,
            args.split,
            args.mode,
            result,
            git_sha,
            verdict,
            report_dir,
            model=arm_models.get(task, {}),
        )
        print(f"  {task}: {report_path.name}")

    summary_path = report_dir / f"summary_{name}@{version}_{args.split}_{git_sha[:8]}.json"
    summary = {
        "dataset": f"{name}@{version}",
        "split": args.split,
        "mode": args.mode,
        "git_sha": git_sha,
        # Effective extraction profile (heuristic vs auto), derived from
        # runtime config — never hardcoded — so the artifact independently
        # proves which OCR substrate produced it.
        "extraction_profile": extraction_profile(),
        "requested_extraction_profile": os.environ.get("CIVICTRACE_OCR", "heuristic"),
        "processing_isolation": os.environ.get("CIVICTRACE_PROCESSING_ISOLATION", "strict"),
        "authentication_profile": "test/fake",
        "gates": verdict,
        "tasks": {
            task: {
                "metrics": res.get("metrics", {}),
                "extras": res.get("extras", {}),
                "model": arm_models.get(task, {}),
            }
            for task, res in task_reports.items()
        },
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    if args.split == "test":
        # The locked split has now been observed: close the opened claim
        # with its outcome before reporting the verdict, so even a failing
        # run is recorded. A write failure fails closed — no unrecorded,
        # no un-completed test run.
        try:
            complete_test_split_run(
                dataset_dir,
                release_tag,
                {
                    "result": "pass" if verdict["passed"] else "fail",
                    "summary": summary_path.name,
                },
                ledger_path=ledger_path,
            )
        except Exception as e:
            print(f"could not complete test-split run, failing closed: {e}", file=sys.stderr)
            return 1
        summary["test_split"] = {"release_tag": release_tag, "run_recorded": True}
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
