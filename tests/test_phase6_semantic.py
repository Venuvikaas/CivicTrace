"""Phase 6 tests: semantic retrieval, reranking, model governance."""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import TestingSession, headers_for

A = headers_for("alice-p6")
B = headers_for("bob-p6")

CONTRACT_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
    b"BT (Contract CT-DEMO-001 Drainage channel lining LI-042) Tj ET\n"
    b"TABLE: LI-042 | 1200 m | INR 2500\n"
    b"%%EOF\n"
)
AMEND_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Amendment A2 revised permitted quantity LI-042 1200 m) Tj ET\n"
    b"TABLE: LI-042 | 1200 m | INR 2500\n"
    b"%%EOF\n"
)
INVOICE_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (Invoice INV-007 milestone M-04 line LI-042) Tj ET\n"
    b"TABLE: LI-042 | 1260 m | INR 3150000\n"
    b"%%EOF\n"
)
DECOY_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (LI-042 decoy amended allowed drainage amount other case) Tj ET\n"
    b"%%EOF\n"
)


def _bootstrap(client, headers, name="WS-P6"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "semantic case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _upload(client, ws, case, headers, content, mime, name, key):  # type: ignore[no-untyped-def]
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": name,
            "declared_mime": mime,
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": f"{key}-{name}",
        },
        headers=headers,
    ).json()
    client.put(
        f"/api/v1/upload-sessions/{s['session_id']}/bytes?workspace_id={ws}&case_id={case}",
        content=content,
        headers=headers,
    )
    fin = client.post(
        f"/api/v1/upload-sessions/{s['session_id']}/finalize?workspace_id={ws}&case_id={case}",
        json={},
        headers=headers,
    ).json()
    client.post(
        f"/api/v1/jobs/{fin['job_id']}/run?workspace_id={ws}&case_id={case}", headers=headers
    )
    return fin


def _corpus(client, ws, case, headers):  # type: ignore[no-untyped-def]
    _upload(client, ws, case, headers, CONTRACT_PDF, "application/pdf", "contract.pdf", "c")
    _upload(client, ws, case, headers, AMEND_PDF, "application/pdf", "amendment.pdf", "a")


def _seed_models(client, ws, headers):  # type: ignore[no-untyped-def]
    r = client.post(f"/api/v1/models/seed?workspace_id={ws}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _build(client, ws, case, headers, model_id=None):  # type: ignore[no-untyped-def]
    body = {} if model_id is None else {"model_id": model_id}
    r = client.post(
        f"/api/v1/cases/{case}/embeddings/build?workspace_id={ws}", json=body, headers=headers
    )
    assert r.status_code == 200, r.text
    return r.json()


def _search(client, ws, case, headers, text, **kw):  # type: ignore[no-untyped-def]
    r = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": text, **kw},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _model_ids(client, ws, headers):  # type: ignore[no-untyped-def]
    models = client.get(f"/api/v1/models?workspace_id={ws}", headers=headers).json()
    emb = {m["name"]: m for m in models["embedding_models"]}
    rer = {m["name"]: m for m in models["reranker_models"]}
    return emb, rer


def test_seed_registers_fake_and_unavailable_adapters(client):  # type: ignore[no-untyped-def]
    ws, _ = _bootstrap(client, A)
    first = _seed_models(client, ws, A)
    second = _seed_models(client, ws, A)
    assert second["created"] == []  # idempotent
    assert "embedding:fake" in first["created"]
    emb, rer = _model_ids(client, ws, A)
    assert emb["fake-embedding-v1"]["status"] == "active"
    assert emb["fake-embedding-v1"]["revision"] == "fake-emb-rev-001"
    assert emb["fake-embedding-v1"]["dimensions"] == 256
    assert emb["qwen3-embedding-0.6b"]["status"] == "unavailable"
    assert emb["hosted-llm-adapter"]["status"] == "unavailable"
    assert rer["fake-reranker-v1"]["status"] == "active"


def test_build_idempotent_no_duplicates(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    first = _build(client, ws, case, A)
    assert first["status"] == "succeeded" and first["embedded"] > 0
    assert first["quarantined"] == 0
    second = _build(client, ws, case, A)
    assert second["status"] == "succeeded"
    from civictrace.infrastructure.models_semantic import Embedding

    with TestingSession() as db:
        rows = db.query(Embedding).filter_by(case_id=case, status="ready").all()
        keys = [e.embedding_key for e in rows]
        assert len(keys) == len(set(keys))  # content-hash idempotent
        assert all(len(e.vector) == 256 for e in rows)
        assert all(e.context.get("page_index") is not None for e in rows)


def test_semantic_paraphrase_beats_lexical(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    query = "amended allowed drainage amount"
    semantic = _search(client, ws, case, A, query, routes_requested=["semantic"])
    assert semantic["routes"] == ["semantic"]
    assert semantic["candidates"], "paraphrase must retrieve the amendment region"
    assert any("Amendment A2" in c["matched_text"] for c in semantic["candidates"][:5])
    lexical = _search(client, ws, case, A, query, routes_requested=["lexical"])
    amendment_ids = {
        c["target_id"] for c in semantic["candidates"][:5] if "Amendment A2" in c["matched_text"]
    }
    assert amendment_ids - {c["target_id"] for c in lexical["candidates"][:5]}, (
        "semantic must add recall lexical misses"
    )


def test_semantic_params_persist_on_candidates(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    body = _search(
        client,
        ws,
        case,
        A,
        "revised permitted drainage quantity",
        routes_requested=["semantic"],
    )
    basis = body["candidates"][0]["reason"]["basis"]
    assert basis["model"] == "fake-embedding-v1"
    assert basis["model_revision"] == "fake-emb-rev-001"
    assert basis["instruction"] and basis["index_strategy"] == "exact_scan"
    assert "distance" in basis and "truncated_query" in basis


def test_fusion_combines_semantic_with_baseline(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    body = _search(
        client,
        ws,
        case,
        A,
        "LI-042",
        routes_requested=["exact", "lexical", "table", "semantic"],
    )
    assert "semantic" in body["routes"]
    assert body["candidates"]


def test_rerank_applied_with_provenance(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    body = _search(client, ws, case, A, "LI-042 drainage", rerank=True)
    rerank = body["rerank"]
    assert rerank["status"] == "applied"
    assert rerank["model_revision"] == "fake-rerank-rev-001"
    assert rerank["order"] and rerank["scores"]
    assert set(rerank["truncation"]) >= {"query_truncated", "candidates_truncated"}


def test_rerank_unavailable_degrades(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    emb, rer = _model_ids(client, ws, A)
    client.post(
        f"/api/v1/models/reranker/{rer['fake-reranker-v1']['id']}/status?workspace_id={ws}",
        json={"status": "disabled"},
        headers=A,
    )
    body = _search(client, ws, case, A, "LI-042", rerank=True)
    assert body["rerank"]["status"] == "rerank_unavailable"
    assert any(e["code"] == "rerank_unavailable" for e in body["errors"])
    assert body["candidates"], "fused results returned despite rerank outage"


def test_model_outage_degrades_to_baseline(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    emb, _ = _model_ids(client, ws, A)
    client.post(
        f"/api/v1/models/embedding/{emb['fake-embedding-v1']['id']}/status?workspace_id={ws}",
        json={"status": "disabled"},
        headers=A,
    )
    body = _search(
        client,
        ws,
        case,
        A,
        "LI-042",
        routes_requested=["exact", "lexical", "semantic"],
    )
    assert any(e["code"] == "model_outage" for e in body["errors"])
    assert body["candidates"], "baseline routes survive model outage"
    assert all(c["route"] != "semantic" for c in body["candidates"])


def test_dimension_mismatch_quarantined_prior_index_active(
    client,
    store_dir,
):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    good = _build(client, ws, case, A)
    assert good["status"] == "succeeded"
    created = client.post(
        f"/api/v1/models/embedding?workspace_id={ws}",
        json={
            "name": "narrow-fake",
            "revision": "rev-64",
            "dimensions": 64,
            "provider": "fake-skewed",
        },
        headers=A,
    ).json()
    client.post(
        f"/api/v1/models/embedding/{created['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    bad = _build(client, ws, case, A, model_id=created["id"])
    assert bad["status"] == "failed" and bad["error_code"] == "dimension_mismatch"
    builds = client.get(
        f"/api/v1/cases/{case}/embeddings/builds?workspace_id={ws}", headers=A
    ).json()
    active_indexes = [i for i in builds["indexes"] if i["status"] == "active"]
    assert len(active_indexes) == 1, "prior index remains active after failed build"
    # Retry of a failed build re-attempts (and fails the same way, honestly).
    retried = client.post(
        f"/api/v1/embeddings/builds/{bad['id']}/retry?workspace_id={ws}&case_id={case}",
        headers=A,
    ).json()
    assert retried["status"] == "failed"


def test_build_retry_rejects_nonfailed(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    good = _build(client, ws, case, A)
    builds = client.get(
        f"/api/v1/cases/{case}/embeddings/builds?workspace_id={ws}", headers=A
    ).json()["items"]
    succeeded_id = next(b["id"] for b in builds if b["status"] == "succeeded")
    assert good["status"] == "succeeded"
    denied = client.post(
        f"/api/v1/embeddings/builds/{succeeded_id}/retry?workspace_id={ws}&case_id={case}",
        headers=A,
    )
    assert denied.status_code == 422


def test_unauthorized_content_never_embedded(client, store_dir):  # type: ignore[no-untyped-def]
    ws_a, case_a = _bootstrap(client, A, "WS-P6A")
    _corpus(client, ws_a, case_a, A)
    _seed_models(client, ws_a, A)
    _build(client, ws_a, case_a, A)
    case_a2 = client.post(
        f"/api/v1/workspaces/{ws_a}/cases",
        json={"title": "second", "access_basis": "public records"},
        headers=A,
    ).json()
    _upload(client, ws_a, case_a2["id"], A, DECOY_PDF, "application/pdf", "decoy.pdf", "dec")
    from civictrace.infrastructure.models_processing import Region as R
    from civictrace.infrastructure.models_semantic import Embedding as E

    with TestingSession() as db:
        other_regions = {r.id for r in db.query(R).filter_by(case_id=case_a2["id"]).all()}
        embedded_targets = {e.target_id for e in db.query(E).filter_by(case_id=case_a).all()}
    assert other_regions, "decoy case must have regions"
    assert not (other_regions & embedded_targets)
    body = _search(
        client, ws_a, case_a, A, "amended allowed drainage amount", routes_requested=["semantic"]
    )
    assert not (other_regions & {c["target_id"] for c in body["candidates"]})


def test_stale_embeddings_excluded(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    from civictrace.infrastructure.models_processing import Region as R

    with TestingSession() as db:
        region = db.query(R).filter_by(case_id=case).first()
        region.normalized_text = "completely replaced text XYZ"
        db.commit()
    body = _search(
        client, ws, case, A, "revised permitted drainage quantity", routes_requested=["semantic"]
    )
    assert any(e["code"] == "stale_excluded" for e in body["errors"])


def test_governance_upgrade_and_rollback(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    emb, _ = _model_ids(client, ws, A)
    v1 = emb["fake-embedding-v1"]["id"]
    _build(client, ws, case, A)
    v2 = client.post(
        f"/api/v1/models/embedding?workspace_id={ws}",
        json={
            "name": "fake-embedding-v2",
            "revision": "fake-emb-rev-002",
            "dimensions": 256,
            "provider": "fake",
        },
        headers=A,
    ).json()
    # Upgrade: disable v1, activate v2, build. Old embeddings are retained.
    client.post(
        f"/api/v1/models/embedding/{v1}/status?workspace_id={ws}",
        json={"status": "disabled"},
        headers=A,
    )
    client.post(
        f"/api/v1/models/embedding/{v2['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    upgraded = _build(client, ws, case, A, model_id=v2["id"])
    assert upgraded["status"] == "succeeded"
    from civictrace.infrastructure.models_semantic import Embedding as E

    with TestingSession() as db:
        assert db.query(E).filter_by(case_id=case, model_id=v1).count() > 0
        assert db.query(E).filter_by(case_id=case, model_id=v2["id"]).count() > 0
    # Rollback: reactivate v1; its index still serves.
    client.post(
        f"/api/v1/models/embedding/{v2['id']}/status?workspace_id={ws}",
        json={"status": "disabled"},
        headers=A,
    )
    client.post(
        f"/api/v1/models/embedding/{v1}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    body = _search(
        client, ws, case, A, "revised permitted drainage quantity", routes_requested=["semantic"]
    )
    assert body["candidates"]
    assert body["candidates"][0]["reason"]["basis"]["model_revision"] == "fake-emb-rev-001"
    events = client.get(f"/api/v1/models/events?workspace_id={ws}", headers=A).json()["items"]
    actions = [e["action"] for e in events]
    assert "register" in actions and "status->active" in actions


def test_budget_enforced_prior_index_survives(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    assert _build(client, ws, case, A)["status"] == "succeeded"
    from civictrace.infrastructure.models_semantic import EmbeddingModel as M

    with TestingSession() as db:
        model = db.query(M).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        model.max_targets_per_build = 1
        db.commit()
    starved = _build(client, ws, case, A)
    assert starved["status"] == "failed" and starved["error_code"] == "budget_exceeded"
    builds = client.get(
        f"/api/v1/cases/{case}/embeddings/builds?workspace_id={ws}", headers=A
    ).json()
    assert any(i["status"] == "active" for i in builds["indexes"])


def test_hosted_egress_denied_and_qwen_unavailable(client, store_dir):  # type: ignore[no-untyped-def]
    ws, _ = _bootstrap(client, A)
    _seed_models(client, ws, A)
    denied = client.post(
        f"/api/v1/models/embedding?workspace_id={ws}",
        json={
            "name": "evil-hosted",
            "revision": "x",
            "dimensions": 128,
            "provider": "hosted",
            "egress_class": "hosted",
        },
        headers=A,
    )
    assert denied.status_code == 403 and denied.json()["code"] == "egress_denied"
    emb, _ = _model_ids(client, ws, A)
    blocked = client.post(
        f"/api/v1/models/embedding/{emb['qwen3-embedding-0.6b']['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    assert blocked.status_code == 422 and blocked.json()["code"] == "model_unavailable"


def test_truncation_facts_recorded(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    _seed_models(client, ws, A)
    _build(client, ws, case, A)
    from civictrace.infrastructure.models_semantic import EmbeddingModel as M
    from civictrace.infrastructure.models_semantic import RerankerModel as R_

    with TestingSession() as db:
        emb = db.query(M).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        emb.max_query_tokens = 2
        rer = db.query(R_).filter_by(workspace_id=ws, name="fake-reranker-v1").one()
        rer.max_query_tokens = 2
        db.commit()
    long_query = "revised permitted drainage quantity amendment invoice measurement"
    body = _search(client, ws, case, A, long_query, routes_requested=["semantic"], rerank=True)
    assert body["candidates"]
    assert body["candidates"][0]["reason"]["basis"]["truncated_query"] is True
    assert body["rerank"]["truncation"]["query_truncated"] is True


def test_semantic_eval_comparison_and_gates(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    # Full canonical coverage: the shared gold queries need the invoice too.
    _upload(client, ws, case, A, INVOICE_PDF, "application/pdf", "invoice.pdf", "inv")
    _seed_models(client, ws, A)
    report = client.post(f"/api/v1/cases/{case}/semantic-eval?workspace_id={ws}", headers=A).json()
    assert report["gates"]["paraphrase_recall_gate"] is True
    assert report["gates"]["baseline_no_regression"] is True
    assert report["gates"]["recommended_default_semantic"] is False
    assert set(report["report"]["arms"]["amended allowed drainage amount"]) == {
        "lexical",
        "semantic",
        "fusion",
        "fusion_rerank",
    }
    listed = client.get(f"/api/v1/cases/{case}/semantic-evals?workspace_id={ws}", headers=A).json()[
        "items"
    ]
    assert len(listed) == 1 and listed[0]["gates"]["paraphrase_recall_gate"] is True


def test_committed_semantic_report_validates():  # type: ignore[no-untyped-def]
    report = json.loads(
        (
            Path(__file__).resolve().parents[1] / "evals" / "reports" / "semantic_baseline_v1.json"
        ).read_text(encoding="utf-8")
    )
    assert report["gates"]["paraphrase_recall_gate"] is True
    assert report["gates"]["baseline_no_regression"] is True
    assert report["gates"]["recommended_default_semantic"] is False
    assert set(report["report"]["arms"]) >= {
        "amended allowed drainage amount",
        "revised permitted drainage quantity",
    }
    for recalls in report["report"]["arms"].values():
        assert set(recalls) == {"lexical", "semantic", "fusion", "fusion_rerank"}
        assert recalls["semantic"] >= recalls["lexical"]
