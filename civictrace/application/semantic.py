"""Phase 6 commands: model registry, embedding builds, semantic search,
reranking, comparison evaluation.

Chunks are normalized regions (structural boundaries) with region IDs and
page context retained — no citation target is created that cannot map back
to an exact region. Upgrades create new embeddings and index rows; nothing
is overwritten in place. A failed build never touches the prior active index.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext, require_case_capability
from civictrace.application.cases import _audit
from civictrace.domain import new_id
from civictrace.domain.identity import DomainError, utcnow
from civictrace.domain.modeling import (
    FAKE_EMBEDDING_DIM,
    FAKE_EMBEDDING_MODEL,
    FAKE_EMBEDDING_REVISION,
    FAKE_INSTRUCTION,
    FAKE_RERANKER_MODEL,
    FAKE_RERANKER_REVISION,
    NORMALIZATION_VERSION,
    content_hash,
    cosine,
    embedding_key,
    fake_vector,
    truncate_tokens,
)
from civictrace.domain.retrieval import tokenize, trigram_sim
from civictrace.infrastructure.models_processing import Page, Region
from civictrace.infrastructure.models_retrieval import RetrievalCandidate
from civictrace.infrastructure.models_semantic import (
    Embedding,
    EmbeddingBuild,
    EmbeddingIndex,
    EmbeddingModel,
    ModelEvent,
    RerankerModel,
    RerankRecord,
    SemanticEval,
)


def _is_fake_provider(provider: str) -> bool:
    return provider == "fake" or provider.startswith("fake-")


class SemanticError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def _model_event(
    session: Session,
    ctx: ActorContext,
    kind: str,
    model_id: str,
    action: str,
    detail: dict[str, Any] | None = None,
) -> None:
    session.add(
        ModelEvent(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            model_kind=kind,
            model_id=model_id,
            action=action,
            actor=ctx.user_id,
            detail=dict(detail or {}),
            created_at=utcnow(),
        )
    )


def seed_models(session: Session, ctx: ActorContext) -> dict[str, Any]:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    created: list[str] = []
    emb = (
        session.query(EmbeddingModel)
        .filter_by(workspace_id=ctx.workspace_id, name=FAKE_EMBEDDING_MODEL)
        .one_or_none()
    )
    if emb is None:
        emb = EmbeddingModel(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            name=FAKE_EMBEDDING_MODEL,
            revision=FAKE_EMBEDDING_REVISION,
            dimensions=FAKE_EMBEDDING_DIM,
            instruction=FAKE_INSTRUCTION,
            modality="text",
            provider="fake",
            egress_class="local",
            status="active",
            created_at=utcnow(),
        )
        session.add(emb)
        created.append("embedding:fake")
    rer = (
        session.query(RerankerModel)
        .filter_by(workspace_id=ctx.workspace_id, name=FAKE_RERANKER_MODEL)
        .one_or_none()
    )
    if rer is None:
        rer = RerankerModel(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            name=FAKE_RERANKER_MODEL,
            revision=FAKE_RERANKER_REVISION,
            provider="fake",
            egress_class="local",
            status="active",
            created_at=utcnow(),
        )
        session.add(rer)
        created.append("reranker:fake")
    # Declared-but-unavailable adapters: pinned only when weights exist.
    for name, kind in (("qwen3-embedding-0.6b", "embedding"), ("qwen3-reranker-0.6b", "reranker")):
        if kind == "embedding":
            table: Any = EmbeddingModel
            extra: dict[str, Any] = {"dimensions": 1024, "instruction": FAKE_INSTRUCTION}
        else:
            table = RerankerModel
            extra = {}
        row = session.query(table).filter_by(workspace_id=ctx.workspace_id, name=name).one_or_none()
        if row is None:
            session.add(
                table(
                    id=new_id(),
                    workspace_id=ctx.workspace_id,
                    name=name,
                    revision="unpinned",
                    provider="local-qwen",
                    egress_class="local",
                    status="unavailable",
                    created_at=utcnow(),
                    **extra,
                )
            )
            created.append(f"{kind}:{name}")
    hosted = (
        session.query(EmbeddingModel)
        .filter_by(workspace_id=ctx.workspace_id, name="hosted-llm-adapter")
        .one_or_none()
    )
    if hosted is None:
        session.add(
            EmbeddingModel(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                name="hosted-llm-adapter",
                revision="unpinned",
                dimensions=0,
                provider="hosted",
                egress_class="hosted",
                status="unavailable",
                created_at=utcnow(),
            )
        )
        created.append("embedding:hosted")
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "models.seed",
        "model_registry",
        ctx.workspace_id,
        after={"created": created},
    )
    session.commit()
    return {"created": created}


def active_embedding_model(session: Session, workspace_id: str) -> EmbeddingModel | None:
    return (
        session.query(EmbeddingModel)
        .filter_by(workspace_id=workspace_id, status="active")
        .order_by(EmbeddingModel.created_at)
        .first()
    )


def active_reranker_model(session: Session, workspace_id: str) -> RerankerModel | None:
    return (
        session.query(RerankerModel)
        .filter_by(workspace_id=workspace_id, status="active")
        .order_by(RerankerModel.created_at)
        .first()
    )


def register_embedding_model(
    session: Session,
    ctx: ActorContext,
    *,
    name: str,
    revision: str,
    dimensions: int,
    provider: str = "fake",
    egress_class: str = "local",
) -> EmbeddingModel:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    if provider == "hosted" or egress_class == "hosted":
        raise SemanticError(
            "egress_denied", "hosted egress is deny-by-default; no data leaves the environment"
        )
    if dimensions <= 0:
        raise SemanticError("invalid_model", "dimensions must be positive")
    model = EmbeddingModel(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        name=name[:128],
        revision=revision[:128] or "unpinned",
        dimensions=dimensions,
        instruction=FAKE_INSTRUCTION,
        provider=provider,
        egress_class=egress_class,
        status="disabled",
        created_at=utcnow(),
    )
    session.add(model)
    session.flush()
    _model_event(
        session, ctx, "embedding", model.id, "register", {"name": name, "revision": model.revision}
    )
    session.commit()
    return model


def set_model_status(
    session: Session,
    ctx: ActorContext,
    kind: str,
    model_id: str,
    status: str,
) -> None:
    from civictrace.application.authz import require_workspace_capability

    require_workspace_capability(session, ctx, "membership_manage")
    if status not in ("active", "disabled", "unavailable"):
        raise SemanticError("invalid_model", f"unknown status {status}")
    table: Any = EmbeddingModel if kind == "embedding" else RerankerModel
    if kind not in ("embedding", "reranker"):
        raise SemanticError("invalid_model", f"unknown kind {kind}")
    model = session.query(table).filter_by(id=model_id, workspace_id=ctx.workspace_id).one_or_none()
    if model is None:
        raise DomainError("model not found")
    if status == "active" and not _is_fake_provider(model.provider):
        raise SemanticError(
            "model_unavailable", f"{model.name} has no pinned weights in this environment"
        )
    model.status = status
    session.flush()
    _model_event(session, ctx, kind, model.id, f"status->{status}")
    session.commit()


def _region_context(session: Session, ctx: ActorContext, region: Region) -> dict[str, Any]:
    page = session.query(Page).filter_by(id=region.page_id).one_or_none()
    neighbors = (
        session.query(Region).filter_by(page_id=region.page_id).order_by(Region.reading_order).all()
    )
    order = [r.id for r in neighbors]
    context_text = ""
    if region.id in order:
        idx = order.index(region.id)
        context_text = " ".join(r.normalized_text for r in neighbors[max(0, idx - 1) : idx + 2])
    return {
        "page_index": page.page_index if page else 0,
        "reading_order": region.reading_order,
        "context_text": context_text[:2000],
    }


def build_embeddings(
    session: Session,
    ctx: ActorContext,
    model_id: str | None = None,
) -> EmbeddingBuild:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    model = (
        session.query(EmbeddingModel)
        .filter_by(id=model_id, workspace_id=ctx.workspace_id)
        .one_or_none()
        if model_id
        else active_embedding_model(session, ctx.workspace_id)
    )
    if model is None:
        raise SemanticError("model_unavailable", "no embedding model registered")
    if model.status != "active":
        raise SemanticError("model_disabled", f"model {model.name} is {model.status}")
    if model.egress_class == "hosted" or model.provider == "hosted":
        raise SemanticError("egress_denied", "hosted egress is deny-by-default")
    if not _is_fake_provider(model.provider):
        raise SemanticError(
            "model_unavailable", f"{model.name} has no local weights in this environment"
        )
    build = EmbeddingBuild(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        model_id=model.id,
        status="running",
        created_by=ctx.user_id,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    session.add(build)
    session.flush()
    targets = (
        session.query(Region)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .order_by(Region.reading_order)
        .all()
    )
    build.targets_total = len(targets)
    if len(targets) > model.max_targets_per_build:
        return _fail_build(
            session,
            ctx,
            build,
            "budget_exceeded",
            f"{len(targets)} targets exceed budget {model.max_targets_per_build}",
        )
    embedded = quarantined = reused = 0
    for region in targets:
        text = region.normalized_text or ""
        if not text.strip():
            continue
        digest = content_hash(text)
        key = embedding_key(digest, model.revision, model.instruction, NORMALIZATION_VERSION)
        existing = (
            session.query(Embedding)
            .filter_by(
                case_id=ctx.case_id,
                target_type="region",
                target_id=region.id,
                embedding_key=key,
                status="ready",
            )
            .one_or_none()
        )
        if existing is not None:
            reused += 1
            continue
        try:
            # `fake-skewed` simulates a misconfigured adapter that emits a
            # fixed 256-d vector regardless of declared dimensions, so the
            # quarantine path is exercisable without real weights.
            emit_dim = FAKE_EMBEDDING_DIM if model.provider == "fake-skewed" else model.dimensions
            vector = fake_vector(text, emit_dim)
        except (ValueError, IndexError) as e:
            raise SemanticError("model_error", str(e)) from e
        if len(vector) != model.dimensions:
            session.add(
                Embedding(
                    id=new_id(),
                    workspace_id=ctx.workspace_id,
                    case_id=ctx.case_id or "",
                    target_type="region",
                    target_id=region.id,
                    content_hash=digest,
                    embedding_key=key,
                    model_id=model.id,
                    instruction=model.instruction,
                    normalization=NORMALIZATION_VERSION,
                    dimensions=len(vector),
                    vector=[],
                    context={},
                    status="quarantined",
                    created_at=utcnow(),
                )
            )
            quarantined += 1
            continue
        session.add(
            Embedding(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                target_type="region",
                target_id=region.id,
                content_hash=digest,
                embedding_key=key,
                model_id=model.id,
                instruction=model.instruction,
                normalization=NORMALIZATION_VERSION,
                dimensions=model.dimensions,
                vector=list(vector),
                context=_region_context(session, ctx, region),
                status="ready",
                created_at=utcnow(),
            )
        )
        embedded += 1
    build.targets_embedded = embedded + reused
    build.targets_quarantined = quarantined
    if quarantined and not embedded and not reused:
        return _fail_build(
            session,
            ctx,
            build,
            "dimension_mismatch",
            "all vectors quarantined: dimension/schema mismatch",
        )
    # Success supersedes the prior active index; failure leaves it alone.
    for old in (
        session.query(EmbeddingIndex)
        .filter_by(case_id=ctx.case_id, model_id=model.id, status="active")
        .all()
    ):
        old.status = "superseded"
    from civictrace.application.retrieval import corpus_snapshot

    snapshot = corpus_snapshot(session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id))
    session.add(
        EmbeddingIndex(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            model_id=model.id,
            strategy="exact_scan",
            params={
                "provider": "fake",
                "dimensions": model.dimensions,
                "instruction": model.instruction,
                "normalization": NORMALIZATION_VERSION,
            },
            corpus_snapshot={"snapshot_id": snapshot["snapshot_id"]},
            status="active",
            created_at=utcnow(),
        )
    )
    build.status = "succeeded"
    build.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "embeddings.build",
        "embedding_build",
        build.id,
        after={"embedded": build.targets_embedded, "quarantined": quarantined, "reused": reused},
        case_id=ctx.case_id,
    )
    session.commit()
    return build


def _fail_build(
    session: Session,
    ctx: ActorContext,
    build: EmbeddingBuild,
    code: str,
    detail: str,
) -> EmbeddingBuild:
    build.status = "failed"
    build.error_code = code
    build.updated_at = utcnow()
    session.flush()
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "embeddings.build_failed",
        "embedding_build",
        build.id,
        after={"code": code, "detail": detail[:500]},
        case_id=ctx.case_id,
    )
    session.commit()
    return build


def retry_build(session: Session, ctx: ActorContext, build_id: str) -> EmbeddingBuild:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    build = session.query(EmbeddingBuild).filter_by(id=build_id, case_id=ctx.case_id).one_or_none()
    if build is None:
        raise DomainError("build not found")
    if build.status != "failed":
        raise SemanticError("unsupported_type", f"only failed builds retry (state={build.status})")
    return build_embeddings(session, ctx, build.model_id)


def search_semantic(
    session: Session,
    ctx: ActorContext,
    query_text: str,
    *,
    top_n: int = 10,
    version_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Exact-scan semantic path over authorized embeddings.

    Returns (hits, diagnostics). Empty index or disabled model yields a
    diagnostic, never an exception — the caller degrades to baseline routes.
    """
    model = active_embedding_model(session, ctx.workspace_id)
    if model is None or model.status != "active":
        return [], {
            "code": "model_outage",
            "detail": "no active embedding model; degraded to exact/lexical/table",
        }
    tokens, truncated = truncate_tokens(tokenize(query_text), model.max_query_tokens)
    query_vector = fake_vector(" ".join(tokens), model.dimensions)
    index = (
        session.query(EmbeddingIndex)
        .filter_by(case_id=ctx.case_id, model_id=model.id, status="active")
        .one_or_none()
    )
    rows = (
        session.query(Embedding)
        .filter_by(
            workspace_id=ctx.workspace_id, case_id=ctx.case_id, model_id=model.id, status="ready"
        )
        .all()
    )
    scored: list[tuple[float, Embedding]] = []
    stale = 0
    for emb in rows:
        region = session.query(Region).filter_by(id=emb.target_id).one_or_none()
        if region is None or region.case_id != ctx.case_id:
            continue  # authorization pre-filter: never score foreign content
        if version_ids is not None and region.source_version_id not in version_ids:
            continue
        if emb.content_hash != content_hash(region.normalized_text or ""):
            stale += 1
            continue
        try:
            distance = round(1.0 - cosine(query_vector, list(emb.vector)), 6)
        except ValueError:
            continue
        scored.append((distance, emb))
    scored.sort(key=lambda pair: pair[0])
    hits: list[dict[str, Any]] = []
    for distance, emb in scored[:top_n]:
        region = session.query(Region).filter_by(id=emb.target_id).one()
        hits.append(
            {
                "source_version_id": region.source_version_id,
                "target_type": "region",
                "target_id": region.id,
                "processing_run_id": region.run_id,
                "score": round(1.0 - distance, 4),
                "reason": {
                    "match": "semantic",
                    "distance": distance,
                    "model": model.name,
                    "model_revision": model.revision,
                    "instruction": model.instruction,
                    "index_strategy": index.strategy if index else "exact_scan",
                    "index_params": index.params if index else {},
                    "truncated_query": truncated,
                },
                "matched_text": region.normalized_text,
            }
        )
    diagnostics: dict[str, Any] = {"truncated_query": truncated, "stale_excluded": stale}
    if not rows:
        diagnostics["code"] = "semantic_no_index"
        diagnostics["detail"] = "no embeddings built; run the embeddings build"
    return hits, diagnostics


def rerank_candidates(
    session: Session,
    ctx: ActorContext,
    run_id: str,
    *,
    query_text: str,
    candidate_ids: list[str],
) -> RerankRecord | None:
    """Rerank already-authorized fused candidates. Returns None when the
    reranker is unavailable — the caller keeps fused results with an
    explicit `rerank_unavailable` diagnostic."""
    from civictrace.infrastructure.models_retrieval import RetrievalRun

    run = session.query(RetrievalRun).filter_by(id=run_id, case_id=ctx.case_id).one_or_none()
    if run is None:
        raise DomainError("retrieval run not found")
    model = active_reranker_model(session, ctx.workspace_id)
    if model is None or model.status != "active":
        session.add(
            RerankRecord(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                run_id=run.id,
                model_id=(model.id if model else ""),
                model_revision=model.revision if model else "none",
                input_candidate_ids=list(candidate_ids),
                scores={},
                truncation={"unavailable": True},
                status="rerank_unavailable",
                created_at=utcnow(),
            )
        )
        session.commit()
        return None
    tokens, truncated = truncate_tokens(tokenize(query_text), model.max_query_tokens)
    budgeted = candidate_ids[: model.max_candidates_per_call]
    budget_truncated = len(candidate_ids) > len(budgeted)
    candidates = (
        session.query(RetrievalCandidate)
        .filter(
            RetrievalCandidate.id.in_(budgeted),
            RetrievalCandidate.case_id == ctx.case_id,
        )
        .all()
    )  # authorization: only in-case candidates reranked
    scores: dict[str, float] = {}
    for candidate in candidates:
        hay = set(tokenize(candidate.matched_text or ""))
        overlap = len(set(tokens) & hay) / len(set(tokens)) if tokens else 0.0
        sim = trigram_sim(query_text, candidate.matched_text or "")
        bonus = 0.1 if any(ch.isdigit() for ch in (candidate.matched_text or "")) else 0.0
        scores[candidate.id] = round(0.6 * overlap + 0.3 * sim + bonus, 4)
    record = RerankRecord(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        run_id=run.id,
        model_id=model.id,
        model_revision=model.revision,
        input_candidate_ids=list(candidate_ids),
        scores=dict(scores),
        truncation={
            "query_truncated": truncated,
            "candidates_truncated": budget_truncated,
            "max_candidates": model.max_candidates_per_call,
        },
        status="applied",
        created_at=utcnow(),
    )
    session.add(record)
    session.commit()
    return record


PARAPHRASE_GOLD: list[dict[str, Any]] = [
    {
        "query_text": "amended allowed drainage amount",
        "predicates": [{"identifier": "LI-042"}],
        "top_k": 5,
    },
    {
        "query_text": "revised permitted drainage quantity",
        "predicates": [{"identifier": "LI-042"}],
        "top_k": 5,
    },
]


def eval_semantic(session: Session, ctx: ActorContext) -> dict[str, Any]:
    """Compare lexical baseline, semantic only, fusion, fusion+rerank on
    identical splits. Persists a versioned regression report."""
    from civictrace.application.retrieval import eval_baseline, run_retrieval, seed_gold_queries
    from civictrace.domain.retrieval import normalize_identifier as _norm

    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    seed_gold_queries(session, ctx)
    model = active_embedding_model(session, ctx.workspace_id)
    if model is not None:
        rows = (
            session.query(Embedding)
            .filter_by(case_id=ctx.case_id, model_id=model.id, status="ready")
            .count()
        )
        if rows == 0:
            build_embeddings(
                session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), model.id
            )
    arms: dict[str, dict[str, Any]] = {}
    for gold in PARAPHRASE_GOLD:
        query = str(gold["query_text"])
        top_k = int(gold["top_k"])
        predicates = gold["predicates"] if isinstance(gold["predicates"], list) else []
        arm_names = ["lexical", "semantic", "fusion", "fusion_rerank"]
        arm_runs: dict[str, Any] = {}
        arm_runs["lexical"] = run_retrieval(
            session, ctx, query_text=query, routes_requested=["lexical"]
        )
        arm_runs["semantic"] = run_retrieval(
            session, ctx, query_text=query, routes_requested=["semantic"]
        )
        arm_runs["fusion"] = run_retrieval(
            session,
            ctx,
            query_text=query,
            routes_requested=["exact", "lexical", "table", "semantic"],
        )
        arm_runs["fusion_rerank"] = run_retrieval(
            session,
            ctx,
            query_text=query,
            routes_requested=["exact", "lexical", "table", "semantic"],
            rerank=True,
        )
        arm_recalls: dict[str, float] = {}
        for name in arm_names:
            run = arm_runs[name]
            if run is None:
                arm_recalls[name] = 0.0
                continue
            top = (
                session.query(RetrievalCandidate)
                .filter_by(run_id=run.id)
                .filter(RetrievalCandidate.fused_rank.between(1, top_k))
                .all()
            )
            texts = [c.matched_text for c in top]
            hits = sum(
                1
                for p in predicates
                if isinstance(p, dict)
                and any(_norm(str(p.get("identifier", ""))) in _norm(t) for t in texts)
            )
            arm_recalls[name] = round(hits / len(predicates), 4) if predicates else 1.0
        arms[query] = arm_recalls
    baseline = eval_baseline(session, ctx)
    paraphrase_gate = all(
        recalls.get("semantic", 0.0) >= recalls.get("lexical", 0.0) for recalls in arms.values()
    ) and any(recalls.get("semantic", 0.0) > 0 for recalls in arms.values())
    no_regression = bool(baseline["gates"].get("exact_recall_gate")) and bool(
        baseline["gates"].get("table_recall_gate")
    )
    gates = {
        "paraphrase_recall_gate": paraphrase_gate,
        "baseline_no_regression": no_regression,
        "recommended_default_semantic": False,
    }
    report = {
        "arms": arms,
        "baseline": baseline["metrics"],
        "model": model.name if model else None,
        "model_revision": model.revision if model else None,
    }
    session.add(
        SemanticEval(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            report=dict(report),
            gates=dict(gates),
            created_by=ctx.user_id,
            created_at=utcnow(),
        )
    )
    session.commit()
    return {"report": report, "gates": gates}


__all__ = ["SemanticError"]
