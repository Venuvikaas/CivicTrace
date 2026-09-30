"""Phase 6 provider tests: ports, adapters, authorization ordering, provenance.

Covers the F-06 capability: a real provider path behind explicit ports, an
authorization pre-filter that runs before any embedding lookup or reranking,
content-hash + revision keyed immutable embeddings, and fail-closed behavior
when no provider can serve. A deterministic surrogate is never presented as a
model: every provenance record carries `is_real_model`.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from civictrace.domain.modeling import NORMALIZATION_VERSION, content_hash, embedding_key
from civictrace.domain.semantic_ports import (
    EmbeddingProvider,
    ProviderUnavailable,
    Reranker,
)
from civictrace.infrastructure.semantic_adapters import (
    DeterministicEmbeddingProvider,
    DeterministicReranker,
    LocalCrossEncoderReranker,
    LocalSentenceTransformerEmbeddingProvider,
)
from civictrace.infrastructure.semantic_providers import (
    embedding_provider_capability,
    reranker_capability,
    resolve_embedding_provider,
    resolve_reranker,
)
from tests.conftest import TestingSession, headers_for

A = headers_for("alice-prov")
B = headers_for("bob-prov")

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _fresh_provider_caches() -> Iterator[None]:
    """Provider caches are process-global; reset around every test so adapter
    identity (including injected test loaders) can never leak across tests."""
    from civictrace.infrastructure.semantic_providers import reset_provider_caches

    reset_provider_caches()
    yield
    reset_provider_caches()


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
DECOY_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog>>endobj\n"
    b"BT (SECRET-DECOY-TEXT permitted drainage quantity other case) Tj ET\n"
    b"%%EOF\n"
)


def _bootstrap(client: Any, headers: Any, name: str = "WS-PROV") -> tuple[str, str]:
    ws = client.post("/api/v1/workspaces", json={"name": name}, headers=headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "provider case", "access_basis": "public records"},
        headers=headers,
    ).json()
    return ws["id"], case["id"]


def _upload(client: Any, ws: str, case: str, headers: Any, content: bytes, name: str) -> dict:
    s = client.post(
        f"/api/v1/cases/{case}/upload-sessions?workspace_id={ws}",
        json={
            "filename": name,
            "declared_mime": "application/pdf",
            "declared_size": len(content),
            "source_type": "uploaded",
            "access_basis": "public records",
            "idempotency_key": f"prov-{name}",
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


def _corpus(client: Any, ws: str, case: str, headers: Any) -> None:
    _upload(client, ws, case, headers, CONTRACT_PDF, "contract.pdf")
    _upload(client, ws, case, headers, AMEND_PDF, "amendment.pdf")


def _seed(client: Any, ws: str, headers: Any) -> None:
    assert client.post(f"/api/v1/models/seed?workspace_id={ws}", headers=headers).status_code == 200


def _build(client: Any, ws: str, case: str, headers: Any) -> dict:
    r = client.post(
        f"/api/v1/cases/{case}/embeddings/build?workspace_id={ws}", json={}, headers=headers
    )
    assert r.status_code == 200, r.text
    return r.json()


def _search(client: Any, ws: str, case: str, headers: Any, text: str, **kw: Any) -> dict:
    r = client.post(
        f"/api/v1/cases/{case}/retrieval-runs?workspace_id={ws}",
        json={"query_text": text, **kw},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _ctx(user_id: str, ws: str, case: str) -> Any:
    from civictrace.application.authz import ActorContext

    return ActorContext(user_id=user_id, workspace_id=ws, case_id=case)


def _eval_user_id(ws: str) -> str:

    with TestingSession() as db:
        from civictrace.infrastructure.models_identity import WorkspaceMembership

        row = (
            db.query(WorkspaceMembership)
            .filter_by(workspace_id=ws)
            .order_by(WorkspaceMembership.id)
            .first()
        )
        assert row is not None
        return str(row.user_id)


# --------------------------------------------------------------------------
# 1. provider interface contract
# --------------------------------------------------------------------------


def test_deterministic_providers_satisfy_ports() -> None:
    emb = DeterministicEmbeddingProvider(name="fake-embedding-v1", revision="rev-1", dimensions=64)
    rer = DeterministicReranker(name="fake-reranker-v1", revision="rev-1")
    assert isinstance(emb, EmbeddingProvider)
    assert isinstance(rer, Reranker)


def test_port_exposes_identity_and_availability() -> None:
    emb = DeterministicEmbeddingProvider(name="m", revision="r", dimensions=32)
    available, reason = emb.availability()
    assert available is True
    assert isinstance(reason, str) and reason
    identity = emb.identity
    assert identity.dimensions == 32
    assert identity.normalization == NORMALIZATION_VERSION
    assert identity.egress_class == "local"
    assert emb.embed_query("drainage") == emb.embed_documents(["drainage"])[0]


def test_unknown_provider_id_fails_closed() -> None:
    class Row:
        provider = "mystery-vendor"
        name = "m"
        revision = "r"
        dimensions = 8
        instruction = ""
        max_query_tokens = 512
        max_candidates_per_call = 50
        egress_class = "local"

    with pytest.raises(ProviderUnavailable):
        resolve_embedding_provider(Row())
    with pytest.raises(ProviderUnavailable):
        resolve_reranker(Row())


# --------------------------------------------------------------------------
# 2. deterministic fake embedding provider
# --------------------------------------------------------------------------


def test_adapter_cache_separates_instructions() -> None:
    class Row:
        def __init__(self, instruction: str) -> None:
            self.provider = "fake"
            self.name = "shared-name"
            self.revision = "rev-1"
            self.dimensions = 64
            self.instruction = instruction
            self.max_query_tokens = 512

    first = resolve_embedding_provider(Row("retrieve evidence A"))
    second = resolve_embedding_provider(Row("retrieve evidence B"))
    assert first is not second
    assert first.identity.instruction == "retrieve evidence A"
    assert second.identity.instruction == "retrieve evidence B"
    assert first.identity.provenance()["instruction"] == "retrieve evidence A"
    assert second.identity.provenance()["instruction"] == "retrieve evidence B"


def test_deterministic_embedding_is_stable_and_normalized() -> None:
    emb = DeterministicEmbeddingProvider(name="m", revision="r", dimensions=256)
    first = emb.embed_documents(["amended drainage quantity", "amended drainage quantity"])
    second = emb.embed_documents(["amended drainage quantity"])
    assert first[0] == first[1] == second[0]
    assert len(first[0]) == 256
    norm = sum(v * v for v in first[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-3


# --------------------------------------------------------------------------
# 3. real/local adapter availability behavior
# --------------------------------------------------------------------------


def test_local_embedding_adapter_unavailable_without_runtime() -> None:
    def _boom() -> Any:
        raise RuntimeError("sentence-transformers not installed")

    provider = LocalSentenceTransformerEmbeddingProvider(
        name="qwen3-embedding-0.6b",
        revision="deadbeef",
        dimensions=1024,
        loader=_boom,
    )
    available, reason = provider.availability()
    assert available is False
    assert "sentence-transformers not installed" in reason
    with pytest.raises(ProviderUnavailable):
        provider.embed_query("drainage")


def test_local_embedding_adapter_serves_when_runtime_present() -> None:
    class _Model:
        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[float(len(t)), 1.0, 0.0] for t in texts]

    provider = LocalSentenceTransformerEmbeddingProvider(
        name="local-embed",
        revision="cafe1234",
        dimensions=3,
        loader=lambda: _Model(),
    )
    available, reason = provider.availability()
    assert available is True, reason
    assert provider.identity.is_real_model is True
    vector = provider.embed_documents(["abcd"])[0]
    assert len(vector) == 3
    assert abs(sum(v * v for v in vector) ** 0.5 - 1.0) < 1e-3


def test_real_adapter_applies_instruction_to_queries_only() -> None:
    seen: list[list[str]] = []

    class _Model:
        def encode(self, texts: list[str]) -> list[list[float]]:
            seen.append(list(texts))
            return [[1.0, 0.0] for _ in texts]

    provider = LocalSentenceTransformerEmbeddingProvider(
        name="local-embed",
        revision="cafe1234",
        dimensions=2,
        instruction="RETRIEVE EVIDENCE",
        loader=lambda: _Model(),
    )
    provider.embed_documents(["bare document text"])
    provider.embed_query("drainage channel")
    # Availability probes also encode; filter them out by content.
    doc_batches = [batch for batch in seen if batch == ["bare document text"]]
    query_batches = [
        batch
        for batch in seen
        if batch != ["bare document text"] and not any("dimension probe" in t for t in batch)
    ]
    assert len(doc_batches) == 1
    assert len(query_batches) == 1
    assert "RETRIEVE EVIDENCE" in query_batches[0][0]
    assert "drainage channel" in query_batches[0][0]
    assert provider.identity.provenance()["instruction_applied_to"] == "query"
    surrogate = DeterministicEmbeddingProvider(name="m", revision="r", dimensions=8)
    assert surrogate.identity.provenance()["instruction_applied_to"] == "none"


def test_local_embedding_adapter_rejects_dimension_mismatch() -> None:
    class _Model:
        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    provider = LocalSentenceTransformerEmbeddingProvider(
        name="local-embed-mismatch",
        revision="cafe1234",
        dimensions=1024,
        loader=lambda: _Model(),
    )
    available, reason = provider.availability()
    assert available is False
    assert "1024" in reason and "2" in reason


def test_local_reranker_unavailable_without_runtime() -> None:
    def _boom() -> Any:
        raise RuntimeError("no cross-encoder weights")

    rer = LocalCrossEncoderReranker(name="qwen3-reranker-0.6b", revision="deadbeef", loader=_boom)
    available, reason = rer.availability()
    assert available is False
    assert "no cross-encoder weights" in reason
    with pytest.raises(ProviderUnavailable):
        rer.score("query", [("c1", "text")])


def test_local_reranker_scores_when_available() -> None:
    class _Model:
        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [float(len(doc)) for _q, doc in pairs]

    rer = LocalCrossEncoderReranker(
        name="local-rerank", revision="cafe1234", loader=lambda: _Model()
    )
    available, reason = rer.availability()
    assert available is True, reason
    assert rer.identity.is_real_model is True
    assert rer.score("q", [("c1", "ab"), ("c2", "abcd")]) == [2.0, 4.0]


# --------------------------------------------------------------------------
# 4. model / revision provenance + pinned revisions
# --------------------------------------------------------------------------


def test_real_provider_requires_pinned_revision() -> None:
    provider = LocalSentenceTransformerEmbeddingProvider(
        name="unpinned-model", revision="unpinned", dimensions=4, loader=lambda: RuntimeError("x")
    )
    available, reason = provider.availability()
    assert available is False
    assert "pinned revision" in reason


def test_provenance_reports_model_and_revision_and_realness() -> None:
    surrogate = DeterministicEmbeddingProvider(name="m", revision="r", dimensions=8)
    real = LocalSentenceTransformerEmbeddingProvider(
        name="real-m", revision="rev-9", dimensions=8, loader=lambda: RuntimeError("x")
    )
    for provider in (surrogate, real):
        prov = provider.identity.provenance()
        assert prov["model"] == provider.identity.name
        assert prov["model_revision"] == provider.identity.revision
        assert prov["is_real_model"] is provider.identity.is_real_model
    assert surrogate.identity.provenance()["is_real_model"] is False


def test_capability_surface_never_guesses() -> None:
    class Row:
        provider = "local-sentence-transformers"
        name = "qwen3-embedding-0.6b"
        revision = "unpinned"
        dimensions = 1024
        instruction = ""
        max_query_tokens = 512
        egress_class = "local"

    class Unknown:
        provider = "nope"
        name = "x"
        revision = "y"
        dimensions = 4
        instruction = ""
        max_query_tokens = 512
        egress_class = "local"

    cap = embedding_provider_capability(Row())
    assert cap["available"] is False
    assert cap["is_real_model"] is True
    assert "pinned revision" in str(cap["reason"])
    cap2 = embedding_provider_capability(Unknown())
    assert cap2["available"] is False
    assert "no embedding adapter" in str(cap2["reason"])

    class SurrogateRow:
        provider = "fake"
        name = "fake-embedding-v1"
        revision = "fake-emb-rev-001"
        dimensions = 8
        instruction = "retrieve evidence passages supporting the claim"
        max_query_tokens = 512
        egress_class = "local"

    # A deterministic surrogate never claims an instruction was applied.
    surrogate = embedding_provider_capability(SurrogateRow())
    assert surrogate["available"] is True
    assert surrogate["instruction_applied_to"] == "none"
    assert surrogate["normalization"] == NORMALIZATION_VERSION

    class RerRow:
        provider = "local-sentence-transformers"
        name = "qwen3-reranker-0.6b"
        revision = "unpinned"
        max_query_tokens = 512
        max_candidates_per_call = 50
        egress_class = "local"

    rcap = reranker_capability(RerRow())
    assert rcap["available"] is False
    assert rcap["is_real_model"] is True
    assert "pinned revision" in str(rcap["reason"])


# --------------------------------------------------------------------------
# 5. content-hash keyed embedding identity
# --------------------------------------------------------------------------


def test_embedding_key_binds_content_model_revision_instruction_normalization() -> None:
    base = embedding_key("hash-a", "rev-1", "instr", "norm-v1")
    assert base != embedding_key("hash-b", "rev-1", "instr", "norm-v1")
    assert base != embedding_key("hash-a", "rev-2", "instr", "norm-v1")
    assert base != embedding_key("hash-a", "rev-1", "other", "norm-v1")
    assert base != embedding_key("hash-a", "rev-1", "instr", "norm-v2")
    assert base == embedding_key("hash-a", "rev-1", "instr", "norm-v1")
    assert content_hash("same text") == content_hash("same text")


def test_embedding_rows_are_keyed_by_content_hash_and_revision(client: Any, store_dir: Any) -> None:
    from civictrace.infrastructure.models_processing import Region
    from civictrace.infrastructure.models_semantic import Embedding, EmbeddingModel

    ws, case = _bootstrap(client, A, "WS-KEY")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    with TestingSession() as db:
        model = db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        rows = db.query(Embedding).filter_by(case_id=case, status="ready").all()
        assert rows
        assert model.revision == "fake-emb-rev-001"
        for row in rows:
            region = db.query(Region).filter_by(id=row.target_id).one()
            digest = content_hash(region.normalized_text or "")
            assert row.content_hash == digest
            assert row.embedding_key == embedding_key(
                digest, model.revision, model.instruction, NORMALIZATION_VERSION
            )
            assert row.normalization == NORMALIZATION_VERSION


# --------------------------------------------------------------------------
# 6. immutability across revisions
# --------------------------------------------------------------------------


def test_revision_mismatch_is_explicit_and_fail_closed(client: Any, store_dir: Any) -> None:
    from civictrace.infrastructure.models_semantic import EmbeddingModel

    ws, case = _bootstrap(client, A, "WS-REVMISMATCH")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    body = _search(client, ws, case, A, "drainage channel lining", routes_requested=["semantic"])
    assert body["candidates"], "sanity: semantic serves before the revision bump"
    with TestingSession() as db:
        db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").update(
            {"revision": "rev-BUMPED"}
        )
        db.commit()
    body = _search(client, ws, case, A, "drainage channel lining", routes_requested=["semantic"])
    assert not body["candidates"], "old-space vectors must never score under a new revision"
    codes = {e["code"] for e in body["errors"]}
    assert "revision_mismatch" in codes


def test_new_revision_creates_new_embeddings_and_keeps_old(client: Any, store_dir: Any) -> None:
    from civictrace.infrastructure.models_semantic import Embedding, EmbeddingModel

    ws, case = _bootstrap(client, A, "WS-REV")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    with TestingSession() as db:
        before = db.query(Embedding).filter_by(case_id=case, status="ready").count()
        assert before > 0
        model = db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        original_revision = model.revision
        model.revision = "fake-emb-rev-002"
        db.commit()
        new_model_id = model.id
    _build(client, ws, case, A)
    with TestingSession() as db:
        rows = (
            db.query(Embedding).filter_by(case_id=case, model_id=new_model_id, status="ready").all()
        )
        assert rows, "new revision must produce embeddings"
        keys = {row.embedding_key for row in rows}
        assert len(keys) == len(rows)
        revisions = {db.get(EmbeddingModel, new_model_id).revision}
        assert revisions == {"fake-emb-rev-002"}
        total = db.query(Embedding).filter_by(case_id=case, status="ready").count()
        assert total > before, "prior revision's embeddings are retained, not overwritten"
        assert original_revision != "fake-emb-rev-002"


# --------------------------------------------------------------------------
# 7/8. authorization ordering + unauthorized negative cases
# --------------------------------------------------------------------------


def test_authorization_prefilter_runs_before_embedding_lookup(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from civictrace.application.semantic import authorized_embedding_rows
    from civictrace.infrastructure.models_processing import Region
    from civictrace.infrastructure.models_semantic import Embedding, EmbeddingModel

    ws, case_a = _bootstrap(client, A, "WS-AUTHZ")
    _corpus(client, ws, case_a, A)
    _seed(client, ws, A)
    _build(client, ws, case_a, A)
    case_b = client.post(
        f"/api/v1/workspaces/{ws}/cases",
        json={"title": "decoy", "access_basis": "public records"},
        headers=A,
    ).json()["id"]
    _upload(client, ws, case_b, A, DECOY_PDF, "decoy.pdf")
    _build(client, ws, case_b, A)

    user_id = _eval_user_id(ws)
    ctx = _ctx(user_id, ws, case_a)
    with TestingSession() as db:
        model = db.query(EmbeddingModel).filter_by(workspace_id=ws, status="active").first()
        assert model is not None
        foreign_regions = {r.id for r in db.query(Region).filter_by(case_id=case_b).all()}
        assert foreign_regions
        foreign_embeddings = {
            e.target_id for e in db.query(Embedding).filter_by(case_id=case_b, status="ready").all()
        }
        assert foreign_embeddings
        rows = authorized_embedding_rows(db, ctx, model.id)
        authorized_ids = {region.id for _emb, region in rows}
        assert authorized_ids
        assert not (authorized_ids & foreign_regions)
        # Provider never receives an unauthorized vector for scoring.
        assert not (authorized_ids & foreign_embeddings)


def test_unauthorized_candidate_never_reaches_reranker(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import civictrace.application.semantic as semantic_app
    from civictrace.infrastructure.models_retrieval import RetrievalCandidate
    from civictrace.infrastructure.models_semantic import RerankerModel

    ws, case_a = _bootstrap(client, A, "WS-RERANK-AUTHZ")
    _corpus(client, ws, case_a, A)
    _seed(client, ws, A)
    _build(client, ws, case_a, A)
    _search(client, ws, case_a, A, "drainage channel lining", routes_requested=["lexical"])

    # Plant a foreign-case candidate row: it must be filtered before scoring.
    with TestingSession() as db:
        rer = db.query(RerankerModel).filter_by(workspace_id=ws, name="fake-reranker-v1").one()
        run = db.query(RetrievalCandidate).filter_by(case_id=case_a).first()
        assert run is not None
        foreign = RetrievalCandidate(
            id="00000000-0000-7000-8000-0000000000ff",
            workspace_id=ws,
            case_id="00000000-0000-7000-8000-0000000000ee",
            run_id=run.run_id,
            route="lexical",
            source_id="00000000-0000-7000-8000-0000000000aa",
            source_version_id="00000000-0000-7000-8000-0000000000bb",
            target_type="region",
            target_id="00000000-0000-7000-8000-0000000000cc",
            processing_run_id="00000000-0000-7000-8000-0000000000dd",
            route_rank=1,
            route_score=1.0,
            fused_rank=1,
            fused_score=1.0,
            reason={},
            matched_text="SECRET-DECOY-TEXT must never be scored",
            superseded_warning=False,
            selected=True,
        )
        db.add(foreign)
        db.commit()
        foreign_id = foreign.id

    seen: list[str] = []
    base = resolve_reranker(
        type(
            "Row",
            (),
            {
                "provider": rer.provider,
                "name": rer.name,
                "revision": rer.revision,
                "max_query_tokens": rer.max_query_tokens,
                "max_candidates_per_call": rer.max_candidates_per_call,
            },
        )()
    )

    class Recording:
        identity = base.identity
        availability = base.availability

        def score(self, query: str, documents: list[tuple[str, str]]) -> list[float]:
            seen.extend(text for _cid, text in documents)
            return base.score(query, documents)

    monkeypatch.setattr(semantic_app, "resolve_reranker", lambda _row: Recording())
    body = _search(
        client, ws, case_a, A, "drainage channel lining", routes_requested=["lexical"], rerank=True
    )
    assert not any("SECRET-DECOY-TEXT" in text for text in seen)
    assert foreign_id not in {c["id"] for c in body["candidates"]}
    assert body["rerank"]["status"] == "applied"


# --------------------------------------------------------------------------
# 9/10. semantic retrieval with configured provider and fail-closed
# --------------------------------------------------------------------------


def test_semantic_route_returns_candidates_with_provenance(client: Any, store_dir: Any) -> None:
    ws, case = _bootstrap(client, A, "WS-SEM-PROV")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    body = _search(
        client, ws, case, A, "amended permitted drainage quantity", routes_requested=["semantic"]
    )
    assert body["candidates"], "configured provider must return semantic candidates"
    basis = body["candidates"][0]["reason"]["basis"]
    assert basis["match"] == "semantic"
    assert basis["model"] == "fake-embedding-v1"
    assert basis["model_revision"] == "fake-emb-rev-001"
    assert basis["is_real_model"] is False
    assert basis["embedding_key"]
    assert basis["content_hash"]
    assert basis["normalization"] == NORMALIZATION_VERSION


def test_semantic_fails_closed_when_provider_cannot_serve(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws, case = _bootstrap(client, A, "WS-SEM-DOWN")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)

    from civictrace.infrastructure.semantic_adapters import (
        LocalSentenceTransformerEmbeddingProvider,
    )

    def _boom() -> Any:
        raise RuntimeError("weights missing")

    def fake_resolve(row: Any) -> Any:
        return LocalSentenceTransformerEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            dimensions=int(row.dimensions),
            loader=_boom,
        )

    import civictrace.application.semantic as semantic_app

    monkeypatch.setattr(semantic_app, "resolve_embedding_provider", fake_resolve)
    body = _search(client, ws, case, A, "drainage", routes_requested=["semantic"])
    assert not body["candidates"], "an unavailable provider must not emit surrogate candidates"
    codes = {e["code"] for e in body["errors"]}
    assert "model_unavailable" in codes


def test_unavailable_model_cannot_be_activated(client: Any, store_dir: Any) -> None:
    ws, _case = _bootstrap(client, A, "WS-ACTIVATE")
    _seed(client, ws, A)
    models = client.get(f"/api/v1/models?workspace_id={ws}", headers=A).json()
    emb = {m["name"]: m for m in models["embedding_models"]}
    blocked = client.post(
        f"/api/v1/models/embedding/{emb['qwen3-embedding-0.6b']['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "model_unavailable"


# --------------------------------------------------------------------------
# 11/12/13. reranker invocation, fallback, provenance
# --------------------------------------------------------------------------


def test_rerank_invokes_provider_and_records_provenance(client: Any, store_dir: Any) -> None:
    ws, case = _bootstrap(client, A, "WS-RERANK-OK")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    body = _search(
        client, ws, case, A, "drainage channel lining", routes_requested=["lexical"], rerank=True
    )
    rerank = body["rerank"]
    assert rerank["status"] == "applied"
    assert rerank["model_revision"] == "fake-rerank-rev-001"
    assert rerank["scores"]
    assert rerank["truncation"]["provider"] == "fake"
    assert rerank["truncation"]["is_real_model"] is False
    assert rerank["truncation"]["unauthorized_excluded"] >= 0


def test_semantic_mid_call_failure_degrades_safely(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import civictrace.application.semantic as semantic_app
    from civictrace.domain.semantic_ports import ProviderUnavailable

    ws, case = _bootstrap(client, A, "WS-SEM-MIDFAIL")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)

    real_resolve = semantic_app.resolve_embedding_provider

    def exploding_resolve(row: Any) -> Any:
        provider = real_resolve(row)

        class Exploding:
            identity = provider.identity
            availability = provider.availability
            embed_documents = provider.embed_documents

            def embed_query(self, text: str) -> list[float]:
                raise ProviderUnavailable("model_error", "weights evicted mid-call")

        return Exploding()

    # Patch where search_semantic looks the provider up.
    monkeypatch.setattr(semantic_app, "resolve_embedding_provider", exploding_resolve)
    body = _search(client, ws, case, A, "drainage", routes_requested=["semantic"])
    assert not body["candidates"], "a mid-call failure must not emit surrogate hits"
    assert "model_unavailable" in {e["code"] for e in body["errors"]}


def test_rerank_mid_call_failure_keeps_fused_results(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import civictrace.application.semantic as semantic_app
    from civictrace.domain.semantic_ports import ProviderUnavailable

    ws, case = _bootstrap(client, A, "WS-RERANK-MIDFAIL")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    body = _search(
        client, ws, case, A, "drainage channel lining", routes_requested=["lexical"], rerank=True
    )
    assert body["rerank"]["status"] == "applied"
    real_resolve = semantic_app.resolve_reranker

    def exploding_resolve(row: Any) -> Any:
        base = real_resolve(row)

        class Exploding:
            identity = base.identity
            availability = base.availability

            def score(self, query: str, documents: list[tuple[str, str]]) -> list[float]:
                raise ProviderUnavailable("model_error", "OOM during scoring")

        return Exploding()

    monkeypatch.setattr(semantic_app, "resolve_reranker", exploding_resolve)
    body = _search(
        client, ws, case, A, "drainage channel lining", routes_requested=["lexical"], rerank=True
    )
    assert body["candidates"], "a rerank failure must not destroy the fused run"
    assert body["rerank"]["status"] == "rerank_unavailable"
    assert "rerank_unavailable" in {e["code"] for e in body["errors"]}


def test_rerank_unavailable_records_explicit_fallback(client: Any, store_dir: Any) -> None:
    from civictrace.infrastructure.models_semantic import RerankerModel

    ws, case = _bootstrap(client, A, "WS-RERANK-DOWN")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    with TestingSession() as db:
        db.query(RerankerModel).filter_by(workspace_id=ws).update({"status": "disabled"})
        db.commit()
    body = _search(
        client, ws, case, A, "drainage channel lining", routes_requested=["lexical"], rerank=True
    )
    assert body["candidates"], "fused results survive reranker outage"
    assert body["rerank"]["status"] == "rerank_unavailable"
    codes = {e["code"] for e in body["errors"]}
    assert "rerank_unavailable" in codes


# --------------------------------------------------------------------------
# 14. promotion governance unchanged
# --------------------------------------------------------------------------


def _promotion_arm(value: float, low: float, **overrides: Any) -> dict[str, Any]:
    arm: dict[str, Any] = {
        "recall_at_5": {"value": value, "ci95": [low, value + 0.05], "n": 100},
        "no_auth_leak": True,
        "unsupported_claim_rate": 0.0,
        "is_real_model": True,
    }
    arm.update(overrides)
    return arm


def test_semantic_promotion_governance_still_enforced() -> None:
    from evals.gates import evaluate_promotion, load_gates

    gates = load_gates(REPO / "evals" / "gates.yaml")
    baseline = {
        "recall_at_5": {"value": 0.50, "ci95": [0.45, 0.55], "n": 100},
        "unsupported_claim_rate": 0.0,
    }
    assert evaluate_promotion(gates, baseline, _promotion_arm(0.52, 0.44))["promote"] is False
    leaking = _promotion_arm(0.70, 0.65, no_auth_leak=False)
    verdict = evaluate_promotion(gates, baseline, leaking)
    assert verdict["promote"] is False
    assert any("authorization leak" in r for r in verdict["reasons"])
    assert evaluate_promotion(gates, baseline, _promotion_arm(0.70, 0.65))["promote"] is True
    surrogate = _promotion_arm(0.70, 0.65, is_real_model=False)
    verdict = evaluate_promotion(gates, baseline, surrogate)
    assert verdict["promote"] is False
    assert any("is_real_model" in r for r in verdict["reasons"])
    missing_ci = _promotion_arm(0.70, 0.65)
    del missing_ci["recall_at_5"]["ci95"]
    verdict = evaluate_promotion(gates, baseline, missing_ci)
    assert verdict["promote"] is False
    assert any("ci95" in r for r in verdict["reasons"])
    nan_arm = _promotion_arm(float("nan"), float("nan"))
    verdict = evaluate_promotion(gates, baseline, nan_arm)
    assert verdict["promote"] is False
    verdict = evaluate_promotion(gates, {}, _promotion_arm(0.95, 0.90))
    assert verdict["promote"] is False
    assert any("baseline" in r for r in verdict["reasons"])
    verdict = evaluate_promotion(gates, baseline, {"no_auth_leak": True, "is_real_model": True})
    assert verdict["promote"] is False


# --------------------------------------------------------------------------
# 15. F-01 harness task behavior preserved
# --------------------------------------------------------------------------


_runner_module: Any | None = None


def _runner() -> Any:
    global _runner_module
    if _runner_module is None:
        spec = importlib.util.spec_from_file_location(
            "civictrace_eval_runner_prov", REPO / "evals" / "runner.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        import logging

        logging.disable(logging.NOTSET)
        _runner_module = module
    return _runner_module


def test_task_arm_semantic_is_its_own_arm() -> None:
    runner = _runner()
    routes, rerank, eligible = runner._task_arm("semantic", ["lexical", "exact"])
    assert eligible is True
    assert routes == ["semantic"]
    assert rerank is False
    # Other single-route arms keep their own eligibility rule.
    assert runner._task_arm("table", ["lexical"])[2] is False
    assert runner._task_arm("table", ["lexical", "table"])[2] is True


def test_provider_config_absent_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _runner()
    for key in (
        "CIVICTRACE_EMBEDDING_PROVIDER",
        "CIVICTRACE_RERANKER_PROVIDER",
        "CIVICTRACE_EMBEDDING_MODEL",
        "CIVICTRACE_RERANKER_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)
    config = runner._provider_config()
    assert config["embedding"] is None
    assert config["reranker"] is None


def test_provider_config_requires_pinned_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _runner()
    monkeypatch.setenv("CIVICTRACE_EMBEDDING_PROVIDER", "fake")
    monkeypatch.setenv("CIVICTRACE_EMBEDDING_MODEL", "eval-embedding-v1")
    monkeypatch.delenv("CIVICTRACE_EMBEDDING_REVISION", raising=False)
    config = runner._provider_config()
    assert config["embedding"]["revision"] == "unpinned"


def test_real_capability_carries_instruction_provenance(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real capability object the eval harness records must carry the full
    identity provenance for a real model resolved through the real resolver:
    `instruction`, `instruction_applied_to`, `normalization` and
    `build_status`. A hand-built dict would prove nothing."""
    import civictrace.infrastructure.semantic_providers as providers_mod
    from civictrace.application.semantic import model_capability
    from civictrace.infrastructure.models_semantic import EmbeddingModel
    from civictrace.infrastructure.semantic_adapters import (
        LocalSentenceTransformerEmbeddingProvider,
    )

    runner = _runner()
    ws, _case = _bootstrap(client, A, "WS-PROV-CAP")

    class _Model:
        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    def fake_resolve(row: Any) -> Any:
        return LocalSentenceTransformerEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            dimensions=2,
            instruction=str(row.instruction),
            loader=lambda: _Model(),
        )

    # The real capability/resolver path the harness uses, with only the model
    # runtime injected (no sentence-transformers in CI).
    monkeypatch.setattr(providers_mod, "resolve_embedding_provider", fake_resolve)
    reg = client.post(
        f"/api/v1/models/embedding?workspace_id={ws}",
        json={
            "name": "real-embed",
            "revision": "rev-real-1",
            "dimensions": 2,
            "provider": "local-sentence-transformers",
            "egress_class": "local",
        },
        headers=A,
    )
    assert reg.status_code == 201, reg.text
    act = client.post(
        f"/api/v1/models/embedding/{reg.json()['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    assert act.status_code == 200, act.text

    with TestingSession() as db:
        row = db.query(EmbeddingModel).filter_by(workspace_id=ws, name="real-embed").one()
        capability = model_capability(db, row.id)
        instruction = str(row.instruction)

    assert capability["available"] is True
    assert capability["is_real_model"] is True
    assert capability["instruction"] == instruction
    assert capability["instruction_applied_to"] == "query"
    assert capability["normalization"] == NORMALIZATION_VERSION

    prov = runner._arm_model_provenance({**capability, "build_status": "succeeded"})
    for key in ("build_status", "instruction", "instruction_applied_to", "normalization"):
        assert key in prov, key
    assert prov["instruction_applied_to"] == "query"
    assert prov["build_status"] == "succeeded"

    # An arm without a provider records no model provenance at all.
    assert runner._arm_model_provenance(None) == {}


# --------------------------------------------------------------------------
# 16. real model is never shadowed by the seeded fake
# --------------------------------------------------------------------------


def test_real_model_activation_demotes_seeded_fake(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import civictrace.infrastructure.semantic_providers as providers_mod
    from civictrace.application.semantic import active_embedding_model
    from civictrace.infrastructure.models_semantic import EmbeddingModel
    from civictrace.infrastructure.semantic_adapters import (
        LocalSentenceTransformerEmbeddingProvider,
    )

    ws, _case = _bootstrap(client, A, "WS-SHADOW")
    _seed(client, ws, A)

    class _Model:
        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    def fake_resolve(row: Any) -> Any:
        return LocalSentenceTransformerEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            dimensions=2,
            loader=lambda: _Model(),
        )

    # Patch the defining module: capability, activation, build and search all
    # resolve through civictrace.infrastructure.semantic_providers.
    monkeypatch.setattr(providers_mod, "resolve_embedding_provider", fake_resolve)
    reg = client.post(
        f"/api/v1/models/embedding?workspace_id={ws}",
        json={
            "name": "real-embed",
            "revision": "rev-real-1",
            "dimensions": 2,
            "provider": "local-sentence-transformers",
            "egress_class": "local",
        },
        headers=A,
    )
    assert reg.status_code == 201, reg.text
    act = client.post(
        f"/api/v1/models/embedding/{reg.json()['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    assert act.status_code == 200, act.text
    with TestingSession() as db:
        actives = db.query(EmbeddingModel).filter_by(workspace_id=ws, status="active").all()
        assert [m.name for m in actives] == ["real-embed"]
        assert active_embedding_model(db, ws).name == "real-embed"
        fake_row = (
            db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        )
        assert fake_row.status == "disabled"


def test_committed_baseline_untouched_by_f06() -> None:
    """Committed canonical@v1 DEV baseline is self-consistent.

    The approved F-06 artifact regeneration (ce5c5a2) intentionally
    re-pointed the baseline to the F-06 implementation commit, superseding
    the F-01 (77fe20bd) SHA; pinning that historical SHA is stale. Validate
    the current committed set instead: one shared git_sha with 40-hex shape
    and filename short-SHA agreement with content.
    """
    reports = sorted((REPO / "evals" / "reports").glob("*_canonical@v1_dev_*.json"))
    assert reports, "committed baseline must still exist"
    shas: set[str] = set()
    for path in reports:
        data = json.loads(path.read_text(encoding="utf-8"))
        sha = data["git_sha"]
        assert isinstance(sha, str) and len(sha) == 40, path.name
        int(sha, 16)  # must be hex; raises ValueError otherwise
        assert sha == sha.lower(), path.name
        marker = "_canonical@v1_dev_"
        assert marker in path.stem, path.name
        short = path.stem.rpartition(marker)[2]
        assert len(short) == 8 and sha.startswith(short), path.name
        shas.add(sha)
    assert len(shas) == 1, f"committed reports disagree on git_sha: {sorted(shas)}"


# --------------------------------------------------------------------------
# 17. residual F-06 defects: non-ProviderUnavailable failures, build gating,
#     identity consistency, seed single-active
# --------------------------------------------------------------------------


def test_semantic_mid_call_non_provider_exception_is_not_500(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An alternate runtime that raises outside the ProviderUnavailable
    contract must degrade to model_unavailable, never to HTTP 500."""
    import civictrace.application.semantic as semantic_app

    ws, case = _bootstrap(client, A, "WS-SEM-NONPU")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)

    real_resolve = semantic_app.resolve_embedding_provider

    def exploding_resolve(row: Any) -> Any:
        provider = real_resolve(row)

        class Exploding:
            identity = provider.identity
            availability = provider.availability
            embed_documents = provider.embed_documents

            def embed_query(self, text: str) -> list[float]:
                raise RuntimeError("CUDA OOM mid-call")

        return Exploding()

    monkeypatch.setattr(semantic_app, "resolve_embedding_provider", exploding_resolve)
    # _search asserts HTTP 201: any 500 fails this test outright.
    body = _search(client, ws, case, A, "drainage", routes_requested=["semantic"])
    assert not body["candidates"], "a mid-call failure must not emit surrogate hits"
    assert "model_unavailable" in {e["code"] for e in body["errors"]}


def test_rerank_mid_call_non_provider_exception_keeps_fused(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import civictrace.application.semantic as semantic_app

    ws, case = _bootstrap(client, A, "WS-RERANK-NONPU")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    baseline = _search(client, ws, case, A, "drainage channel lining", routes_requested=["lexical"])
    assert baseline["candidates"]
    real_resolve = semantic_app.resolve_reranker

    def exploding_resolve(row: Any) -> Any:
        base = real_resolve(row)

        class Exploding:
            identity = base.identity
            availability = base.availability

            def score(self, query: str, documents: list[tuple[str, str]]) -> list[float]:
                raise OSError("weights evicted mid-call")

        return Exploding()

    monkeypatch.setattr(semantic_app, "resolve_reranker", exploding_resolve)
    body = _search(
        client, ws, case, A, "drainage channel lining", routes_requested=["lexical"], rerank=True
    )
    assert body["candidates"], "a rerank failure must not destroy the fused run"
    assert body["rerank"]["status"] == "rerank_unavailable"
    assert "rerank_unavailable" in {e["code"] for e in body["errors"]}


def test_availability_failure_fails_closed_at_every_boundary(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A provider whose availability() raises outside the ProviderUnavailable
    contract is unavailable at every capability, activation and build
    boundary: explicit model_unavailable, never an unhandled error."""
    import civictrace.infrastructure.semantic_providers as providers_mod
    from civictrace.application.semantic import model_capability
    from civictrace.infrastructure.models_semantic import EmbeddingModel, RerankerModel

    ws, case = _bootstrap(client, A, "WS-AVAIL-FAIL")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)

    real_embedding_resolve = providers_mod.resolve_embedding_provider
    real_reranker_resolve = providers_mod.resolve_reranker

    class ExplodingAvailability:
        def __init__(self, base: Any) -> None:
            self.identity = base.identity

        def availability(self) -> tuple[bool, str]:
            raise OSError("runtime probe crashed")

    def exploding_embedding_resolve(row: Any) -> Any:
        return ExplodingAvailability(real_embedding_resolve(row))

    def exploding_reranker_resolve(row: Any) -> Any:
        return ExplodingAvailability(real_reranker_resolve(row))

    monkeypatch.setattr(providers_mod, "resolve_embedding_provider", exploding_embedding_resolve)
    monkeypatch.setattr(providers_mod, "resolve_reranker", exploding_reranker_resolve)

    with TestingSession() as db:
        emb_row = (
            db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        )
        rer_row = db.query(RerankerModel).filter_by(workspace_id=ws, name="fake-reranker-v1").one()
        emb_id = emb_row.id
        capability = model_capability(db, emb_id)

    assert capability["available"] is False
    assert "availability check failed" in str(capability["reason"])
    # Identity provenance survives an availability failure.
    for key in ("instruction", "instruction_applied_to", "normalization"):
        assert key in capability, key

    rcap = reranker_capability(rer_row)
    assert rcap["available"] is False
    assert "availability check failed" in str(rcap["reason"])

    act = client.post(
        f"/api/v1/models/embedding/{emb_id}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    assert act.status_code == 422, act.text
    assert act.json()["code"] == "model_unavailable"
    assert "availability check failed" in str(act.json()["detail"])

    build = client.post(
        f"/api/v1/cases/{case}/embeddings/build?workspace_id={ws}", json={}, headers=A
    )
    assert build.status_code == 422, build.text
    assert build.json()["code"] == "model_unavailable"


def test_semantic_skip_extras_build_failure() -> None:
    """The semantic arm skips (never zero-scores) when its embedding build
    did not succeed; the unconfigured case keeps the exact F-01 marker."""
    runner = _runner()
    assert runner._semantic_skip_extras(None) == {"skipped": "no model"}
    down = {"available": False, "reason": "weights missing"}
    assert runner._semantic_skip_extras(down) == {
        "skipped": "no model",
        "detail": "weights missing",
    }
    assert runner._semantic_skip_extras({"available": True, "build_status": "succeeded"}) is None
    failed = {"available": True, "build_status": "failed", "error_code": "dimension_mismatch"}
    skip = runner._semantic_skip_extras(failed)
    assert skip is not None
    assert skip["skipped"] == "no model"
    assert "failed" in skip["detail"]


def test_arm_error_extras_records_route_errors() -> None:
    runner = _runner()
    errs = [{"route": "semantic", "code": "model_unavailable", "detail": "down"}]
    rows = [{"route_errors": list(errs)}, {"route_errors": list(errs)}]
    extras = runner._arm_error_extras(rows, {"route_errors": list(errs)})
    assert extras["route_errors"] == errs
    assert extras["arm_unavailable"] is True
    mixed = runner._arm_error_extras([{"route_errors": list(errs)}, {"route_errors": []}], {})
    assert "arm_unavailable" not in mixed
    clean = runner._arm_error_extras([{"route_errors": []}], {"route_errors": []})
    assert clean == {}
    prov = runner._arm_model_provenance(
        {
            "provider": "fake",
            "model": "m",
            "model_revision": "r",
            "dimensions": 8,
            "instruction": "i",
            "instruction_applied_to": "none",
            "normalization": "norm-v1",
            "is_real_model": False,
            "egress_class": "local",
            "available": True,
            "build_status": "succeeded",
        }
    )
    for key in ("build_status", "instruction", "instruction_applied_to", "normalization"):
        assert key in prov, key


def test_informational_route_errors_never_mark_arm_unavailable() -> None:
    """An arm that served is never unavailable: informational diagnostics
    (`stale_excluded`, `identity_mismatch_excluded`, `rerank_unavailable`,
    `image_unavailable`) are recorded but must not mark the arm unavailable."""
    runner = _runner()
    informational = [
        {"route": "semantic", "code": "stale_excluded", "detail": "1 stale embedding excluded"},
        {
            "route": "semantic",
            "code": "identity_mismatch_excluded",
            "detail": "2 embeddings from another model identity excluded",
        },
        {"route": "rerank", "code": "rerank_unavailable", "detail": "no active reranker"},
        {"route": "image", "code": "image_unavailable", "detail": "visual route disabled"},
    ]
    served = [{"route_errors": list(informational), "handles": ["h1"]} for _ in range(3)]
    extras = runner._arm_error_extras(served, {"route_errors": informational})
    assert extras["route_errors"] == informational
    assert "arm_unavailable" not in extras

    # Informational diagnostics with nothing served are still not an outage.
    idle = [{"route_errors": list(informational), "handles": []} for _ in range(2)]
    assert "arm_unavailable" not in runner._arm_error_extras(idle, {})

    # A row that served is never a failure, even alongside a hard error.
    hard = {"route": "semantic", "code": "model_unavailable", "detail": "weights missing"}
    mixed = runner._arm_error_extras(
        [{"route_errors": [dict(hard)], "handles": ["h1"]}],
        {"route_errors": []},
    )
    assert "arm_unavailable" not in mixed

    # Every query actually failed -> the arm is genuinely unavailable.
    failed = [{"route_errors": [dict(hard)], "handles": []} for _ in range(2)]
    assert runner._arm_error_extras(failed, {})["arm_unavailable"] is True


def test_instruction_mutation_blocks_search_until_rebuild(client: Any, store_dir: Any) -> None:
    from civictrace.infrastructure.models_semantic import EmbeddingModel

    ws, case = _bootstrap(client, A, "WS-INSTR")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    body = _search(client, ws, case, A, "drainage channel lining", routes_requested=["semantic"])
    assert body["candidates"], "sanity: semantic serves before the instruction change"
    with TestingSession() as db:
        db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").update(
            {"instruction": "custom instruction v2"}
        )
        db.commit()
    body = _search(client, ws, case, A, "drainage channel lining", routes_requested=["semantic"])
    assert not body["candidates"], "stale-space vectors must never score under a new instruction"
    assert "revision_mismatch" in {e["code"] for e in body["errors"]}
    _build(client, ws, case, A)
    body = _search(client, ws, case, A, "drainage channel lining", routes_requested=["semantic"])
    assert body["candidates"], "a rebuild under the new instruction must serve again"
    assert body["candidates"][0]["reason"]["basis"]["instruction"] == "custom instruction v2"


def test_old_revision_rows_never_score_after_rebuild(client: Any, store_dir: Any) -> None:
    from civictrace.infrastructure.models_semantic import Embedding, EmbeddingModel

    ws, case = _bootstrap(client, A, "WS-OLDREV")
    _corpus(client, ws, case, A)
    _seed(client, ws, A)
    _build(client, ws, case, A)
    with TestingSession() as db:
        model = db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        model_id = model.id
        model.revision = "fake-emb-rev-002"
        db.commit()
    _build(client, ws, case, A)
    with TestingSession() as db:
        retained = (
            db.query(Embedding).filter_by(case_id=case, model_id=model_id, status="ready").count()
        )
        assert retained > 0, "both embedding generations must be retained"
    body = _search(client, ws, case, A, "drainage channel lining", routes_requested=["semantic"])
    assert body["candidates"], "current-revision vectors must still serve"
    assert {c["reason"]["basis"]["model_revision"] for c in body["candidates"]} == {
        "fake-emb-rev-002"
    }, "old-revision vectors must never contribute, even partially"
    assert "identity_mismatch_excluded" in {e["code"] for e in body["errors"]}


def test_seed_after_real_activation_keeps_single_active(
    client: Any, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import civictrace.infrastructure.semantic_providers as providers_mod
    from civictrace.application.semantic import active_embedding_model
    from civictrace.infrastructure.models_semantic import EmbeddingModel
    from civictrace.infrastructure.semantic_adapters import (
        LocalSentenceTransformerEmbeddingProvider,
    )

    ws, _case = _bootstrap(client, A, "WS-SEED-AFTER")

    class _Model:
        def encode(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    def fake_resolve(row: Any) -> Any:
        return LocalSentenceTransformerEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            dimensions=2,
            loader=lambda: _Model(),
        )

    monkeypatch.setattr(providers_mod, "resolve_embedding_provider", fake_resolve)
    reg = client.post(
        f"/api/v1/models/embedding?workspace_id={ws}",
        json={
            "name": "real-embed",
            "revision": "rev-real-1",
            "dimensions": 2,
            "provider": "local-sentence-transformers",
            "egress_class": "local",
        },
        headers=A,
    )
    assert reg.status_code == 201, reg.text
    act = client.post(
        f"/api/v1/models/embedding/{reg.json()['id']}/status?workspace_id={ws}",
        json={"status": "active"},
        headers=A,
    )
    assert act.status_code == 200, act.text
    # Seeding AFTER a real activation must not create a second active row.
    _seed(client, ws, A)
    with TestingSession() as db:
        actives = db.query(EmbeddingModel).filter_by(workspace_id=ws, status="active").all()
        assert [m.name for m in actives] == ["real-embed"]
        assert active_embedding_model(db, ws).name == "real-embed"
        fake_row = (
            db.query(EmbeddingModel).filter_by(workspace_id=ws, name="fake-embedding-v1").one()
        )
        assert fake_row.status == "disabled"
