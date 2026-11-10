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
    content_hash,
    cosine,
    embedding_key,
)
from civictrace.domain.retrieval import rerank_order, tokenize
from civictrace.domain.semantic_ports import ProviderUnavailable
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
from civictrace.infrastructure.semantic_providers import (
    embedding_identity,
    embedding_provider_capability,
    reranker_capability,
    resolve_embedding_provider,
    resolve_reranker,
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
        # Never create a second active row: seeding after a real model was
        # activated inserts the surrogate as disabled, so the single-active
        # invariant holds no matter which operation runs first.
        other_active = (
            session.query(EmbeddingModel)
            .filter_by(workspace_id=ctx.workspace_id, status="active")
            .count()
            > 0
        )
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
            status="disabled" if other_active else "active",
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
        # Same single-active guard as the embedding surrogate above.
        rer_active = (
            session.query(RerankerModel)
            .filter_by(workspace_id=ctx.workspace_id, status="active")
            .count()
            > 0
        )
        rer = RerankerModel(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            name=FAKE_RERANKER_MODEL,
            revision=FAKE_RERANKER_REVISION,
            provider="fake",
            egress_class="local",
            status="disabled" if rer_active else "active",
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
    """The single active embedding model, if any.

    Activation demotes siblings (see `set_model_status`), so at most one
    active row exists; the query orders defensively by creation time. Callers
    must surface the serving model's identity — never assume which model
    serves.
    """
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
    if status == "active":
        _require_servable_model(kind, model)
        # Single-active per kind: activating one model demotes its siblings,
        # so a seeded surrogate can never silently shadow a real model.
        for sibling in (
            session.query(table).filter_by(workspace_id=ctx.workspace_id, status="active").all()
        ):
            if sibling.id != model.id:
                sibling.status = "disabled"
                _model_event(
                    session, ctx, kind, sibling.id, "status->disabled", {"superseded_by": model.id}
                )
    model.status = status
    session.flush()
    _model_event(session, ctx, kind, model.id, f"status->{status}")
    session.commit()


def _require_servable_model(kind: str, model: Any) -> dict[str, Any]:
    """Activation/build gate: the provider must resolve AND serve.

    A declared-but-unloaded model, an unpinned real model, an unknown provider
    id, or hosted egress all fail closed here. Deterministic surrogates serve
    only when explicitly registered, and report `is_real_model=False`.
    """
    if str(getattr(model, "egress_class", "")) == "hosted" or str(model.provider) == "hosted":
        raise SemanticError("egress_denied", "hosted egress is deny-by-default")
    capability = (
        embedding_provider_capability(model) if kind == "embedding" else reranker_capability(model)
    )
    if not capability.get("available"):
        raise SemanticError(
            "model_unavailable", str(capability.get("reason", "provider unavailable"))
        )
    return capability


def model_capability(session: Session, model_id: str) -> dict[str, Any]:
    """Observable capability for one registered model (never guesses)."""
    for kind, table in (("embedding", EmbeddingModel), ("reranker", RerankerModel)):
        row = session.query(table).filter_by(id=model_id).one_or_none()
        if row is not None:
            capability = (
                embedding_provider_capability(row)
                if kind == "embedding"
                else reranker_capability(row)
            )
            return {"kind": kind, "status": str(getattr(row, "status", "")), **capability}
    raise DomainError("model not found")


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
    capability = _require_servable_model("embedding", model)
    provider = resolve_embedding_provider(model)
    # Canonical identity shared with the read path: written embedding keys
    # and index params must describe exactly the identity search enforces.
    identity = embedding_identity(model)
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
        # Canonical identity: the one shared helper both build and search use,
        # so written keys and read-time expectations can never disagree.
        key = embedding_key(digest, identity.revision, identity.instruction, identity.normalization)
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
            # The adapter emits vectors for the pinned model; a misconfigured
            # adapter that ignores its declared width still quarantines below.
            vector = provider.embed_documents([text])[0]
        except ProviderUnavailable as e:
            return _fail_build(session, ctx, build, e.code, e.detail)
        except (ValueError, IndexError) as e:
            raise SemanticError("model_error", str(e)) from e
        except Exception as e:  # noqa: BLE001 - no provider failure may become a 500
            # A provider that fails outside its contract (alternate runtime,
            # evicted weights) fails the build explicitly; the prior active
            # index is left untouched.
            return _fail_build(
                session,
                ctx,
                build,
                "model_unavailable",
                f"provider embed failed: {type(e).__name__}: {e}"[:300],
            )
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
                    instruction=identity.instruction,
                    normalization=identity.normalization,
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
                instruction=identity.instruction,
                normalization=identity.normalization,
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
                "provider": identity.provider,
                "model": identity.name,
                "model_revision": identity.revision,
                "dimensions": identity.dimensions,
                "instruction": identity.instruction,
                "instruction_applied_to": identity.instruction_applied_to,
                "normalization": identity.normalization,
                "is_real_model": identity.is_real_model,
                "egress_class": identity.egress_class,
                "runtime": "local" if identity.egress_class == "local" else "hosted",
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
        after={
            "embedded": build.targets_embedded,
            "quarantined": quarantined,
            "reused": reused,
            "provider": provider.identity.provider,
            "model_revision": provider.identity.revision,
            "is_real_model": provider.identity.is_real_model,
            "capability_available": bool(capability.get("available")),
        },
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


def authorized_embedding_rows(
    session: Session,
    ctx: ActorContext,
    model_id: str,
    *,
    version_ids: set[str] | None = None,
) -> list[tuple[Embedding, Region]]:
    """Authorization pre-filter: the eligible candidate set.

    Runs BEFORE any embedding lookup, similarity scoring, reranking or cache
    consideration. The workspace/case predicate and the region join are applied
    inside the database query, so unauthorized content is never loaded, never
    scored, and never reaches a provider. `version_ids` narrows the corpus
    scope when the caller recorded one.
    """
    require_case_capability(session, ctx, "source_read")
    query = (
        session.query(Embedding, Region)
        .join(Region, Region.id == Embedding.target_id)
        .filter(
            Embedding.workspace_id == ctx.workspace_id,
            Embedding.case_id == ctx.case_id,
            Embedding.model_id == model_id,
            Embedding.status == "ready",
            Embedding.target_type == "region",
            Region.workspace_id == ctx.workspace_id,
            Region.case_id == ctx.case_id,
        )
    )
    if version_ids is not None:
        query = query.filter(Region.source_version_id.in_(version_ids))
    return [(emb, region) for emb, region in query.all()]


def _embedding_identity_context(identity: Any) -> dict[str, str]:
    """The embedding-space identity a search must match to score.

    Takes the canonical `embedding_identity(model)` — the exact object the
    build used — so read-time enforcement can never disagree with what was
    written.
    """
    return {
        "model_revision": identity.revision,
        "instruction": identity.instruction,
        "normalization": identity.normalization,
    }


def _index_identity(index: Any) -> dict[str, str]:
    params = index.params if isinstance(index.params, dict) else {}
    return {
        "model_revision": str(params.get("model_revision", "")),
        "instruction": str(params.get("instruction", "")),
        "normalization": str(params.get("normalization", "")),
    }


def search_semantic(
    session: Session,
    ctx: ActorContext,
    query_text: str,
    *,
    top_n: int = 10,
    version_ids: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Exact-scan semantic path over authorized embeddings.

    Ordering is fixed: authorization pre-filter -> eligible set -> embedding
    lookup / similarity -> (reranking happens later, also authorized-only).

    Returns (hits, diagnostics). An unavailable provider, empty index or
    disabled model yields an explicit diagnostic, never surrogate output and
    never an exception — the caller degrades to baseline routes.
    """
    require_case_capability(session, ctx, "source_read")
    model = active_embedding_model(session, ctx.workspace_id)
    if model is None or model.status != "active":
        return [], {
            "code": "model_outage",
            "detail": "no active embedding model; degraded to exact/lexical/table",
        }
    try:
        provider = resolve_embedding_provider(model)
    except ProviderUnavailable as e:
        return [], {"code": "model_unavailable", "detail": e.detail}
    try:
        available, reason = provider.availability()
    except ProviderUnavailable as e:
        return [], {"code": "model_unavailable", "detail": e.detail}
    except Exception as e:  # noqa: BLE001 - any observation failure degrades, never 500s
        return [], {
            "code": "model_unavailable",
            "detail": f"provider availability check failed: {type(e).__name__}: {e}"[:300],
        }
    if not available:
        return [], {"code": "model_unavailable", "detail": reason}

    # 1. authorization pre-filter (SQL predicate) -> 2. eligible set
    rows = authorized_embedding_rows(session, ctx, model.id, version_ids=version_ids)
    index = (
        session.query(EmbeddingIndex)
        .filter_by(case_id=ctx.case_id, model_id=model.id, status="active")
        .one_or_none()
    )
    if index is None:
        return [], {
            "code": "semantic_no_index",
            "detail": "no authorized embeddings; run the embeddings build",
        }
    # Revision enforcement: the active index must describe the currently
    # active model identity. A mismatch means the stored space and the
    # serving model disagree — score nothing and say so explicitly.
    identity = embedding_identity(model)
    expected_identity = _embedding_identity_context(identity)
    if _index_identity(index) != expected_identity:
        return [], {
            "code": "revision_mismatch",
            "detail": (
                f"active index records {_index_identity(index)} but the active model "
                f"requires {expected_identity}; rebuild before semantic search"
            ),
            "authorized_candidates": len(rows),
        }
    # 3. embedding lookup / similarity, authorized set only
    try:
        query_vector = provider.embed_query(query_text)
    except ProviderUnavailable as e:
        # A provider that fails mid-call degrades like an unavailable one:
        # no surrogate output, no exception, no fabricated hits.
        return [], {"code": "model_unavailable", "detail": e.detail}
    except Exception as e:  # noqa: BLE001 - no provider failure may become a 500
        # Non-ProviderUnavailable failures (alternate runtimes, evicted
        # weights, OOM) degrade identically: explicit diagnostic, no hits.
        return [], {
            "code": "model_unavailable",
            "detail": f"provider query failed: {type(e).__name__}: {e}"[:300],
        }
    truncated = len(tokenize(query_text)) > provider.identity.max_query_tokens
    scored: list[tuple[float, Embedding, Region]] = []
    stale = 0
    identity_mismatch = 0
    for emb, region in rows:
        if emb.content_hash != content_hash(region.normalized_text or ""):
            stale += 1
            continue
        # Read-time identity enforcement: a row whose stored key does not
        # match the serving model's (revision, instruction, normalization)
        # belongs to another embedding space and must never be scored.
        # `identity` is the canonical embedding_identity(model) shared with
        # the build, so expectations match written keys by construction.
        expected_key = embedding_key(
            emb.content_hash,
            identity.revision,
            identity.instruction,
            identity.normalization,
        )
        if emb.embedding_key != expected_key:
            identity_mismatch += 1
            continue
        try:
            distance = round(1.0 - cosine(query_vector, list(emb.vector)), 6)
        except ValueError:
            continue
        scored.append((distance, emb, region))
    scored.sort(key=lambda item: (item[0], item[1].target_id))
    hits: list[dict[str, Any]] = []
    for distance, emb, region in scored[:top_n]:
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
                    "model": provider.identity.name,
                    "model_revision": provider.identity.revision,
                    "provider": provider.identity.provider,
                    "is_real_model": provider.identity.is_real_model,
                    "instruction": provider.identity.instruction,
                    "normalization": provider.identity.normalization,
                    "embedding_key": emb.embedding_key,
                    "content_hash": emb.content_hash,
                    "index_strategy": index.strategy if index else "exact_scan",
                    "index_params": index.params if index else {},
                    "truncated_query": truncated,
                },
                "matched_text": region.normalized_text,
            }
        )
    diagnostics: dict[str, Any] = {
        "truncated_query": truncated,
        "stale_excluded": stale,
        "identity_mismatch_excluded": identity_mismatch,
        "authorized_candidates": len(rows),
        "provider": provider.identity.provider,
        "model": provider.identity.name,
        "model_revision": provider.identity.revision,
        "is_real_model": provider.identity.is_real_model,
    }
    if not rows:
        diagnostics["code"] = "semantic_no_index"
        diagnostics["detail"] = "no authorized embeddings; run the embeddings build"
    elif rows and not hits and identity_mismatch == len(rows):
        diagnostics["code"] = "revision_mismatch"
        diagnostics["detail"] = (
            "all authorized embeddings belong to another model revision, "
            "instruction, or normalization; rebuild before semantic search"
        )
    return hits, diagnostics


def _rerank_unavailable(
    session: Session,
    ctx: ActorContext,
    run_id: str,
    candidate_ids: list[str],
    *,
    model: Any | None,
    reason: str,
) -> None:
    """Persist an explicit unavailable record; the caller keeps fused results."""
    session.add(
        RerankRecord(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id or "",
            run_id=run_id,
            model_id=(model.id if model else ""),
            model_revision=model.revision if model else "none",
            input_candidate_ids=list(candidate_ids),
            scores={},
            truncation={"unavailable": True, "reason": reason[:300]},
            status="rerank_unavailable",
            created_at=utcnow(),
        )
    )
    session.commit()


def authorized_rerank_candidates(
    session: Session, ctx: ActorContext, candidate_ids: list[str]
) -> list[RetrievalCandidate]:
    """Authorization pre-filter for reranking: only in-case candidates."""
    require_case_capability(session, ctx, "source_read")
    return (
        session.query(RetrievalCandidate)
        .filter(
            RetrievalCandidate.id.in_(candidate_ids),
            RetrievalCandidate.workspace_id == ctx.workspace_id,
            RetrievalCandidate.case_id == ctx.case_id,
        )
        .all()
    )


def rerank_candidates(
    session: Session,
    ctx: ActorContext,
    run_id: str,
    *,
    query_text: str,
    candidate_ids: list[str],
) -> RerankRecord | None:
    """Rerank already-authorized fused candidates through the Reranker port.

    Ordering: authorization pre-filter -> budget -> provider scoring. Only
    authorized candidate text is ever handed to a provider. Returns None when
    the reranker is genuinely unavailable — the caller keeps fused results with
    an explicit `rerank_unavailable` diagnostic.
    """
    from civictrace.infrastructure.models_retrieval import RetrievalRun

    require_case_capability(session, ctx, "source_read")
    run = (
        session.query(RetrievalRun)
        .filter_by(id=run_id, case_id=ctx.case_id, workspace_id=ctx.workspace_id)
        .one_or_none()
    )
    if run is None:
        raise DomainError("retrieval run not found")
    model = active_reranker_model(session, ctx.workspace_id)
    if model is None or model.status != "active":
        _rerank_unavailable(
            session,
            ctx,
            run.id,
            candidate_ids,
            model=model,
            reason="no active reranker model",
        )
        return None
    try:
        reranker = resolve_reranker(model)
    except ProviderUnavailable as e:
        _rerank_unavailable(session, ctx, run.id, candidate_ids, model=model, reason=e.detail)
        return None
    try:
        available, reason = reranker.availability()
    except ProviderUnavailable as e:
        _rerank_unavailable(session, ctx, run.id, candidate_ids, model=model, reason=e.detail)
        return None
    except Exception as e:  # noqa: BLE001 - any observation failure degrades, never 500s
        _rerank_unavailable(
            session,
            ctx,
            run.id,
            candidate_ids,
            model=model,
            reason=f"provider availability check failed: {type(e).__name__}: {e}"[:300],
        )
        return None
    if not available:
        _rerank_unavailable(session, ctx, run.id, candidate_ids, model=model, reason=reason)
        return None

    # 1. authorization pre-filter, 2. budget truncation, 3. provider scoring
    budgeted = candidate_ids[: reranker.identity.max_candidates_per_call]
    candidates = authorized_rerank_candidates(session, ctx, budgeted)
    excluded = [cid for cid in budgeted if all(c.id != cid for c in candidates)]
    documents = [(c.id, c.matched_text or "") for c in candidates]
    try:
        raw_scores = reranker.score(query_text, documents)
    except ProviderUnavailable as e:
        # A reranker that fails mid-call degrades to fused results rather
        # than destroying the run: explicit record, no fabricated scores.
        _rerank_unavailable(session, ctx, run.id, candidate_ids, model=model, reason=e.detail)
        return None
    except Exception as e:  # noqa: BLE001 - no provider failure may become a 500
        _rerank_unavailable(
            session,
            ctx,
            run.id,
            candidate_ids,
            model=model,
            reason=f"provider scoring failed: {type(e).__name__}: {e}"[:300],
        )
        return None
    try:
        scores = {c.id: float(score) for c, score in zip(candidates, raw_scores, strict=True)}
        rerank_order([c.id for c in candidates], scores)  # rejects NaN/infinity before persistence
    except (ValueError, TypeError, ArithmeticError) as e:  # noqa: BLE001 - malformed provider output
        # A provider that returns the wrong number of scores (or
        # non-numeric scores) violates its contract: degrade explicitly
        # rather than misattributing fabricated scores.
        _rerank_unavailable(
            session,
            ctx,
            run.id,
            candidate_ids,
            model=model,
            reason=f"provider returned malformed scores: {type(e).__name__}: {e}"[:300],
        )
        return None
    record = RerankRecord(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        run_id=run.id,
        model_id=model.id,
        model_revision=reranker.identity.revision,
        input_candidate_ids=list(candidate_ids),
        scores=scores,
        truncation={
            "query_truncated": len(tokenize(query_text)) > reranker.identity.max_query_tokens,
            "candidates_truncated": len(candidate_ids) > len(budgeted),
            "max_candidates": reranker.identity.max_candidates_per_call,
            "unauthorized_excluded": len(excluded),
            "provider": reranker.identity.provider,
            "model": reranker.identity.name,
            "is_real_model": reranker.identity.is_real_model,
            "egress_class": reranker.identity.egress_class,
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
            fused = (
                session.query(RetrievalCandidate)
                .filter_by(run_id=run.id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
                .filter(RetrievalCandidate.fused_rank > 0)
                .order_by(RetrievalCandidate.fused_rank)
                .all()
            )
            if name == "fusion_rerank":
                record = (
                    session.query(RerankRecord)
                    .filter_by(
                        run_id=run.id,
                        workspace_id=ctx.workspace_id,
                        case_id=ctx.case_id,
                        status="applied",
                    )
                    .order_by(RerankRecord.created_at.desc())
                    .first()
                )
                if record is not None:
                    by_id = {candidate.id: candidate for candidate in fused}
                    order = rerank_order(
                        list(by_id),
                        {cid: float(str(score)) for cid, score in record.scores.items()},
                    )
                    scored = set(order)
                    fused = [by_id[cid] for cid in order] + [c for c in fused if c.id not in scored]
            texts = [c.matched_text for c in fused[:top_k]]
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
