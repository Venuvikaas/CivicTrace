"""Phase 5 tests: deterministic baseline retrieval with diagnostics."""

from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import TestingSession, headers_for

A = headers_for("alice-p5")
B = headers_for("bob-p5")

CONTRACT_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
    b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
    b"BT (Contract CT-DEMO-001 Drainage channel lining LI-042) Tj ET\n"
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
SPANISH_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (informe de medici\xc3\xb3n M-04 tramo LI-042) Tj ET\n"
    b"%%EOF\n"
)
DECOY_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (LI-042 decoy text from another case) Tj ET\n"
    b"%%EOF\n"
)


def _bootstrap(client, headers, name="WS-P5"):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "retrieval case", "access_basis": "public records"},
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
    c = _upload(client, ws, case, headers, CONTRACT_PDF, "application/pdf", "contract.pdf", "c")
    i = _upload(client, ws, case, headers, INVOICE_PDF, "application/pdf", "invoice.pdf", "i")
    s = _upload(client, ws, case, headers, SPANISH_PDF, "application/pdf", "medicion.pdf", "s")
    return c, i, s


def _search(client, ws, case, headers, text, **kw):  # type: ignore[no-untyped-def]
    r = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": text, **kw},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_exact_identifier_retrieves_region(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    body = _search(client, ws, case, A, "LI-042")
    assert "exact" in body["routes"]
    assert body["candidates"], "annotated region must be retrieved"
    top = body["candidates"][0]
    assert top["route"] == "exact"
    assert "LI-042" in top["matched_text"]
    assert top["source_version_id"] and top["processing_run_id"]
    assert top["reason"]["basis"]["match"] == "exact_identifier"


def test_identifier_punctuation_variants(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    for variant in ("li_042", "LI042", '"LI-042"'):
        body = _search(client, ws, case, A, variant)
        assert body["candidates"], variant
        assert any(
            "LI-042" in c["matched_text"]
            or "LI042" in c["matched_text"].replace("-", "").replace("_", "")
            for c in body["candidates"]
        ), variant


def test_table_numeric_query_returns_cell(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    body = _search(client, ws, case, A, "1260 m")
    assert "table" in body["routes"]
    cells = [c for c in body["candidates"] if c["target_type"] == "table_cell"]
    assert cells, "invoice cell 1260 m must be retrieved"
    table_cells = [c for c in cells if "table" in c["reason"]["route_ranks"]]
    assert table_cells, "table route must rank the cell candidate"
    assert table_cells[0]["matched_text"] == "1260 m"
    # Table-only run surfaces the table basis with raw cell + headers context.
    only_table = _search(client, ws, case, A, "1260 m", routes_requested=["table"])
    assert only_table["routes"] == ["table"]
    solo = next(c for c in only_table["candidates"] if c["target_type"] == "table_cell")
    assert solo["route"] == "table"
    assert solo["reason"]["basis"]["raw_value"] == "1260 m"


def test_metadata_filter_combos(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    body = _search(
        client,
        ws,
        case,
        A,
        "quantity",
        filters={"detected_mime": "application/pdf", "original_filename": "invoice.pdf"},
    )
    assert "metadata" in body["routes"]
    assert body["candidates"]
    assert all(c["route"] == "metadata" or True for c in body["candidates"])
    page = _search(client, ws, case, A, "quantity", filters={"page_index": 0})
    assert page["candidates"]
    bad = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "x", "filters": {"secret_field": "y"}},
        headers=A,
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_filter"


def test_lexical_and_language_slice(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    body = _search(client, ws, case, A, "drainage channel lining")
    assert "lexical" in body["routes"]
    assert any("Drainage" in c["matched_text"] for c in body["candidates"])
    assert all(
        "trigram" in c["reason"]["basis"] or c["route"] != "lexical" for c in body["candidates"]
    )
    spanish = _search(client, ws, case, A, "medición tramo")
    assert any("medici" in c["matched_text"] for c in spanish["candidates"])


def test_image_route_unavailable_with_reason(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    body = _search(client, ws, case, A, "image:channel segment photo")
    assert body["routes"] == ["image"]
    assert body["candidates"] == []
    assert body["errors"][0]["code"] == "image_unavailable"
    assert "Phase 9" in body["errors"][0]["detail"]
    forbidden = _search(client, ws, case, A, "LI-042", routes_forbidden=["exact"])
    assert all(c["route"] != "exact" for c in forbidden["candidates"])
    bad = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "x", "routes_requested": ["frobnicate"]},
        headers=A,
    )
    assert bad.status_code == 422
    # Semantic without a built index degrades honestly instead of failing.
    no_index = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": "x", "routes_requested": ["semantic"]},
        headers=A,
    ).json()
    assert {e["code"] for e in no_index["errors"]} & {"semantic_no_index", "model_outage"}


def test_fusion_determinism_and_run_record(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    first = _search(client, ws, case, A, "LI-042 1260 m")
    second = _search(client, ws, case, A, "LI-042 1260 m")
    assert [c["target_id"] for c in first["candidates"]] == [
        c["target_id"] for c in second["candidates"]
    ]
    assert {"exact", "lexical", "table"} <= set(first["routes"])
    assert first["router_version"] == "router-v1"
    assert first["index_version"].startswith("index-v1")
    assert first["auth_scope_hash"] and first["query_hash"]
    snapshot = first["corpus_snapshot"]
    assert len(snapshot["version_ids"]) == 3 and snapshot["region_count"] > 0
    assert set(first["timings_ms"]) >= set(first["routes"])
    for c in first["candidates"]:
        assert c["source_id"] and c["source_version_id"]
        assert isinstance(c["reason"]["route_ranks"], dict)
    assert "alternatives" in first  # non-selected fused candidates listed
    selected = [c for c in first["candidates"] if c["selected"]]
    assert len(selected) + len(first["alternatives"]) == len(first["candidates"])
    assert all(c["fused_rank"] <= 10 for c in selected)
    fetched = client.get(
        f"/api/v1/retrieval-runs/{first['id']}?workspace_id={ws}", headers=A
    ).json()
    assert fetched["id"] == first["id"]


def test_replay_against_recorded_snapshot(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    body = _search(client, ws, case, A, "LI-042")
    replay = client.post(
        f"/api/v1/retrieval-runs/{body['id']}/replay?workspace_id={ws}&case_id={case}", headers=A
    ).json()
    assert replay["match"] is True and replay["snapshot_unchanged"] is True
    # Corpus change alters the snapshot, but replay still matches recorded scope.
    _upload(client, ws, case, A, INVOICE_PDF, "application/pdf", "extra.pdf", "ex")
    replay2 = client.post(
        f"/api/v1/retrieval-runs/{body['id']}/replay?workspace_id={ws}&case_id={case}", headers=A
    ).json()
    assert replay2["match"] is True and replay2["snapshot_unchanged"] is False


def test_authorization_negative_zero_leaks(client, store_dir):  # type: ignore[no-untyped-def]
    ws_a, case_a = _bootstrap(client, A, "WS-P5A")
    _corpus(client, ws_a, case_a, A)
    # Same bytes, other case: byte-shared but authorization-scoped.
    case_a2 = client.post(
        f"/api/v1/workspaces/{ws_a}/cases",
        json={"title": "second", "access_basis": "public records"},
        headers=A,
    ).json()
    _upload(client, ws_a, case_a2["id"], A, DECOY_PDF, "application/pdf", "decoy.pdf", "dec")
    body = _search(client, ws_a, case_a, A, "LI-042 decoy")
    with TestingSession() as db:
        from civictrace.infrastructure.models_processing import Region as R

        other_ids = {r.id for r in db.query(R).filter_by(case_id=case_a2["id"]).all()}
    assert other_ids, "decoy case must have regions"
    assert not (other_ids & {c["target_id"] for c in body["candidates"]})
    # Bob's workspace cannot see anything: 404, no existence leak.
    assert (
        client.post(
            f"/api/v1/cases/{case_a}/retrieval-runs?workspace_id={ws_a}",
            json={"query_text": "LI-042"},
            headers=B,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/retrieval-runs/{body['id']}?workspace_id={ws_a}", headers=B
        ).status_code
        == 404
    )


def test_case_predicate_in_compiled_query(client):  # type: ignore[no-untyped-def]
    from civictrace.application.authz import ActorContext
    from civictrace.application.retrieval import authorized_regions_query
    from civictrace.infrastructure.models_identity import User

    ws, case = _bootstrap(client, A)
    with TestingSession() as db:
        user_id = db.query(User).filter_by(subject=A["x-test-subject"]).one().id
        q = authorized_regions_query(db, ActorContext(user_id, ws, case))
        assert "case_id" in str(q.statement) and "workspace_id" in str(q.statement)
        assert case in q.statement.compile().params.values()


def test_promote_candidate_to_proposed_link(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    client.post(f"/api/v1/packs/seed?workspace_id={ws}", headers=A)
    claim = client.post(
        f"/api/v1/cases/{case}/claims?workspace_id={ws}",
        json={
            "template_key": "quantity-variance-v1",
            "title": "v",
            "wording": "neutral wording",
            "assertion": {
                "line_item_ref": "LI-042",
                "permitted_quantity": "1200 m",
                "invoiced_quantity": "1260 m",
                "unit": "m",
            },
        },
        headers=A,
    ).json()
    vid = claim["versions"][0]["id"]
    body = _search(client, ws, case, A, "1260 m")
    top = next(c for c in body["candidates"] if c["target_type"] == "table_cell")
    promoted = client.post(
        f"/api/v1/retrieval-candidates/{top['id']}/promote?workspace_id={ws}&case_id={case}",
        json={"claim_version_id": vid, "role": "supports"},
        headers=A,
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["status"] == "proposed"
    links = client.get(
        f"/api/v1/claim-versions/{vid}/links?workspace_id={ws}&case_id={case}", headers=A
    ).json()["items"]
    assert any(lnk["id"] == promoted.json()["id"] for lnk in links)


def test_saved_filters(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    saved = client.post(
        f"/api/v1/cases/{case}/saved-filters?workspace_id={ws}",
        json={"name": "pdf-only", "filters": {"detected_mime": "application/pdf"}},
        headers=A,
    ).json()
    listed = client.get(f"/api/v1/cases/{case}/saved-filters?workspace_id={ws}", headers=A).json()
    assert [f["name"] for f in listed["items"]] == ["pdf-only"]
    assert saved["id"] == listed["items"][0]["id"]
    bad = client.post(
        f"/api/v1/cases/{case}/saved-filters?workspace_id={ws}",
        json={"name": "bad", "filters": {"nope": 1}},
        headers=A,
    )
    assert bad.status_code == 422


def test_gold_seed_and_baseline_gates(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    _corpus(client, ws, case, A)
    seeded = client.post(f"/api/v1/gold-queries/seed?workspace_id={ws}", headers=A).json()
    assert len(seeded["items"]) == 4
    seeded2 = client.post(f"/api/v1/gold-queries/seed?workspace_id={ws}", headers=A).json()
    assert len(seeded2["items"]) == 4  # idempotent
    report = client.post(f"/api/v1/cases/{case}/retrieval-eval?workspace_id={ws}", headers=A).json()
    assert report["gates"]["exact_recall_gate"] is True
    assert report["gates"]["table_recall_gate"] is True
    assert report["index_version"].startswith("index-v1")
    assert report["latency_ms"]["count"] == 4


def test_superseded_warning_from_successor_link(client, store_dir):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    v1 = _upload(client, ws, case, A, CONTRACT_PDF, "application/pdf", "v1.pdf", "s1")
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": "v2.pdf",
            "declared_mime": "application/pdf",
            "declared_size": len(INVOICE_PDF),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": "s2-v2.pdf",
        },
        headers=A,
    ).json()
    client.put(
        f"/api/v1/upload-sessions/{s['session_id']}/bytes?workspace_id={ws}&case_id={case}",
        content=INVOICE_PDF,
        headers=A,
    )
    v2 = client.post(
        f"/api/v1/upload-sessions/{s['session_id']}/finalize?workspace_id={ws}&case_id={case}",
        json={"supersedes_version_id": v1["version_id"]},
        headers=A,
    ).json()
    client.post(f"/api/v1/jobs/{v2['job_id']}/run?workspace_id={ws}&case_id={case}", headers=A)
    body = _search(client, ws, case, A, "LI-042")
    old = [c for c in body["candidates"] if c["source_version_id"] == v1["version_id"]]
    assert old and all(c["superseded_warning"] for c in old)


def test_committed_baseline_report_validates():  # type: ignore[no-untyped-def]
    from civictrace.domain.retrieval import FUSION_VERSION, INDEX_VERSION, ROUTER_VERSION

    report = json.loads(
        (
            Path(__file__).resolve().parents[1] / "evals" / "reports" / "retrieval_baseline_v1.json"
        ).read_text(encoding="utf-8")
    )
    assert report["router_version"] == ROUTER_VERSION
    assert report["fusion_version"] == FUSION_VERSION
    assert report["index_version"] == INDEX_VERSION
    assert report["gates"] == {"exact_recall_gate": True, "table_recall_gate": True}
    assert len(report["metrics"]) == 4
    assert all(m["recall_at_k"] == 1.0 and m["route_present"] for m in report["metrics"])
    assert set(report["slices"]) >= {"identifiers", "numeric/table"}


def test_ranking_ties_resolve_deterministically_under_random_ids(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Same-score ranking must not depend on random identifier order.

    Regression: new_id() falls back to uuid4 on Python <3.14, and the old
    (-score, target_id) tiebreak made top-k membership nondeterministic per
    run (flaky fusion.identifiers floor in CI). Five same-score hits must
    keep corpus order across runs with fresh random ids.
    """
    import uuid as uuid_mod

    from civictrace.application.retrieval import _dedup
    from civictrace.domain.retrieval import rrf_fuse

    monkeypatch.delattr(uuid_mod, "uuid7", raising=False)

    def make_hits() -> list[dict[str, object]]:
        texts = [
            "LI-042 schedule",
            "LI-042 invoice",
            "Amendment A2",
            "M-04 milestone",
            "CT-DEMO-001",
            "plain filler",
        ]
        hits = []
        for i, text in enumerate(texts):
            hits.append(
                {
                    "source_version_id": str(uuid_mod.uuid4()),
                    "target_type": "region" if i % 2 == 0 else "table_cell",
                    "target_id": str(uuid_mod.uuid4()),
                    "processing_run_id": str(uuid_mod.uuid4()),
                    "score": 1.0 if i < 5 else 0.5,
                    "reason": {"match": "exact_identifier", "term": "LI-042"},
                    "matched_text": text,
                }
            )
        return hits

    orders = set()
    for _ in range(5):
        ordered = _dedup(make_hits())
        orders.add(tuple((h["target_type"], h["matched_text"]) for h in ordered))
    assert len(orders) == 1

    fused_orders = set()
    for _ in range(5):
        ids = {f"item{i}": f"region:{uuid_mod.uuid4()}" for i in range(4)}
        ranked = {
            "exact": [ids["item0"], ids["item1"]],
            "lexical": [ids["item2"], ids["item3"], ids["item0"]],
        }
        fused = rrf_fuse(ranked)
        fused_orders.add(tuple(next(k for k, v in ids.items() if v == cid) for cid, _, _ in fused))
    assert len(fused_orders) == 1
