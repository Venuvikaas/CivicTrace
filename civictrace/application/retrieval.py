"""Phase 5 commands: deterministic baseline retrieval with diagnostics.

Authorization predicates apply inside every route query before scoring —
results are never retrieved globally then filtered. Cache keys include the
principal capability fingerprint, case, corpus snapshot, query hash and
index version. Fusion is versioned RRF; route scores are preserved, never
normalized into truth/confidence.
"""

from __future__ import annotations

import re
import time
from itertools import batched
from typing import Any

from sqlalchemy.orm import Query, Session

from civictrace.application.authz import (
    ActorContext,
    case_role,
    require_case_capability,
    require_workspace_capability,
)
from civictrace.application.cases import _audit
from civictrace.domain import new_id
from civictrace.domain.identity import ROLE_CAPABILITIES, DomainError, utcnow
from civictrace.domain.retrieval import (
    FUSION_VERSION,
    INDEX_VERSION,
    METADATA_ALLOWLIST,
    ROUTER_VERSION,
    ROUTES,
    auth_scope_hash,
    normalize_identifier,
    parse_query,
    query_hash,
    rrf_fuse,
    tokenize,
    trigram_sim,
)
from civictrace.infrastructure.models_claims import EvidenceLink
from civictrace.infrastructure.models_control import SupersessionRelationship
from civictrace.infrastructure.models_corpus import (
    OriginalArtifact,
    Source,
    SourceVersion,
    SourceVersionLink,
)
from civictrace.infrastructure.models_processing import ImageRegion, Page, Region, TableCell
from civictrace.infrastructure.models_retrieval import (
    GoldQuery,
    RetrievalCandidate,
    RetrievalRun,
    SavedFilter,
)

DIAGNOSTIC_CAP = 50
SELECTED_TOP_K = 10

_ROUTE_CACHE: dict[str, list[dict[str, Any]]] = {}


class RetrievalError(DomainError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def capability_fingerprint(session: Session, ctx: ActorContext) -> str:
    role = case_role(session, ctx.user_id, ctx.case_id or "") or "none"
    caps = sorted(ROLE_CAPABILITIES.get(role, frozenset()))
    return f"{role}:{','.join(caps)}"


def authorized_regions_query(session: Session, ctx: ActorContext) -> Query[Region]:
    """Region query with the case predicate applied before any scoring."""
    require_case_capability(session, ctx, "source_read")
    return session.query(Region).filter(
        Region.workspace_id == ctx.workspace_id, Region.case_id == ctx.case_id
    )


def corpus_snapshot(session: Session, ctx: ActorContext) -> dict[str, Any]:
    versions = (
        session.query(SourceVersion)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .order_by(SourceVersion.id)
        .all()
    )
    version_ids = [v.id for v in versions]
    region_count = authorized_regions_query(session, ctx).count()
    cell_count = (
        session.query(TableCell)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .count()
    )
    import hashlib as _hashlib
    import json as _json

    snapshot_id = _hashlib.sha256(
        _json.dumps(
            {"v": version_ids, "r": region_count, "c": cell_count, "i": INDEX_VERSION},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return {
        "version_ids": version_ids,
        "region_count": region_count,
        "cell_count": cell_count,
        "index_version": INDEX_VERSION,
        "snapshot_id": snapshot_id,
    }


def _versions_in_scope(
    session: Session, ctx: ActorContext, version_ids: set[str] | None
) -> list[SourceVersion]:
    require_case_capability(session, ctx, "source_read")
    q = session.query(SourceVersion).filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id)
    rows = q.all()
    if version_ids is not None:
        rows = [v for v in rows if v.id in version_ids]
    return rows


def _source_facts(
    session: Session, ctx: ActorContext, version_ids: set[str] | None = None
) -> dict[str, dict[str, Any]]:
    # Resolve current authority and selected corpus before fetching parent data.
    # Keep version iteration order unchanged so tied metadata hits retain their
    # existing corpus order. Bound parameter counts even for large corpora.
    versions = _versions_in_scope(session, ctx, version_ids)
    if not versions:
        return {}
    sources = {}
    for identities in batched(sorted({version.source_id for version in versions}), 500):
        sources.update(
            {
                row.id: row
                for row in session.query(Source.id, Source.source_type, Source.original_filename)
                .filter(
                    Source.workspace_id == ctx.workspace_id,
                    Source.case_id == ctx.case_id,
                    Source.id.in_(identities),
                )
                .all()
            }
        )
    artifacts = {}
    for identities in batched(sorted({version.artifact_id for version in versions}), 500):
        artifacts.update(
            {
                row.id: row
                for row in session.query(OriginalArtifact.id, OriginalArtifact.detected_mime)
                .filter(OriginalArtifact.id.in_(identities))
                .all()
            }
        )
    facts: dict[str, dict[str, Any]] = {}
    for v in versions:
        source = sources.get(v.source_id)
        artifact = artifacts.get(v.artifact_id)
        facts[v.id] = {
            "source_id": v.source_id,
            "source_type": source.source_type if source else "",
            "detected_mime": artifact.detected_mime if artifact else "",
            "original_filename": source.original_filename if source else "",
            "asserted_effective_date": v.asserted_effective_date,
            "asserted_publisher_date": v.asserted_publisher_date,
        }
    return facts


def search_exact(
    session: Session,
    ctx: ActorContext,
    intent: dict[str, Any],
    version_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    identifiers = intent.get("identifiers", [])
    quoted = intent.get("quoted", [])
    if not isinstance(identifiers, list) or not isinstance(quoted, list):
        return []
    regions = authorized_regions_query(session, ctx).all()
    if version_ids is not None:
        regions = [r for r in regions if r.source_version_id in version_ids]
    cells = (
        session.query(TableCell).filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id).all()
    )
    if version_ids is not None:
        cells = [c for c in cells if c.source_version_id in version_ids]
    for term in identifiers:
        norm = normalize_identifier(str(term))
        if not norm:
            continue
        for r in regions:
            hay = normalize_identifier(r.normalized_text or "")
            if norm in hay and hay:
                out.append(
                    _hit(
                        r,
                        "exact",
                        1.0,
                        {"match": "exact_identifier", "term": str(term)},
                        r.normalized_text,
                    )
                )
            elif str(term).lower() in (r.raw_text or "").lower():
                out.append(
                    _hit(r, "exact", 0.9, {"match": "raw_exact", "term": str(term)}, r.raw_text)
                )
    for phrase in quoted:
        needle = str(phrase).lower()
        for r in regions:
            if needle in (r.normalized_text or "").lower():
                out.append(
                    _hit(
                        r,
                        "exact",
                        1.0,
                        {"match": "quoted_phrase", "term": str(phrase)},
                        r.normalized_text,
                    )
                )
    for term in identifiers:
        norm = normalize_identifier(str(term))
        for c in cells:
            hay = normalize_identifier(c.normalized_value or "")
            if norm and norm in hay:
                out.append(
                    _cell_hit(
                        c,
                        "exact",
                        1.0,
                        {"match": "exact_identifier", "term": str(term)},
                        c.normalized_value,
                    )
                )
    return _dedup(out)


def search_metadata(
    session: Session,
    ctx: ActorContext,
    intent: dict[str, Any],
    version_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    meta = intent.get("meta_filters", {})
    if not isinstance(meta, dict):
        return []
    facts = _source_facts(session, ctx, version_ids)
    target_kind = str(meta.get("target_kind", "") or "")
    page_index = meta.get("page_index", "")
    page_ids: set[str] = set()
    if page_index != "":
        try:
            wanted = int(str(page_index))
        except ValueError:
            raise RetrievalError(
                "invalid_filter", f"page_index must be an integer: {page_index}"
            ) from None
        for p in (
            session.query(Page).filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id).all()
        ):
            if p.page_index == wanted:
                page_ids.add(p.id)
    for version_id, fact in facts.items():
        matched = [
            k
            for k, v in meta.items()
            if k not in ("target_kind", "page_index") and str(fact.get(k, "")) == str(v)
        ]
        if len(matched) != len([k for k in meta if k not in ("target_kind", "page_index")]):
            continue
        if target_kind in ("", "region"):
            for r in (
                authorized_regions_query(session, ctx).filter_by(source_version_id=version_id).all()
            ):
                if page_ids and r.page_id not in page_ids:
                    continue
                out.append(
                    _hit(
                        r,
                        "metadata",
                        0.5,
                        {"match": "metadata_filters", "filters": matched},
                        r.normalized_text,
                    )
                )
        if target_kind in ("", "table_cell"):
            for c in (
                session.query(TableCell)
                .filter_by(
                    workspace_id=ctx.workspace_id,
                    case_id=ctx.case_id,
                    source_version_id=version_id,
                )
                .all()
            ):
                if page_ids:
                    page = session.query(Page).filter_by(id=c.page_id).one_or_none()
                    if page is None or page.id not in page_ids:
                        continue
                out.append(
                    _cell_hit(
                        c,
                        "metadata",
                        0.5,
                        {"match": "metadata_filters", "filters": matched},
                        c.normalized_value,
                    )
                )
        if target_kind == "image_region":
            for im in (
                session.query(ImageRegion)
                .filter_by(
                    workspace_id=ctx.workspace_id,
                    case_id=ctx.case_id,
                    source_version_id=version_id,
                )
                .all()
            ):
                out.append(
                    _image_hit(
                        im, "metadata", 0.5, {"match": "metadata_filters", "filters": matched}
                    )
                )
    return _dedup(out)


def search_lexical(
    session: Session,
    ctx: ActorContext,
    query_text: str,
    version_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    tokens = [t for t in tokenize(query_text) if len(t) > 1]
    if not token_set(tokens):
        return out
    regions = authorized_regions_query(session, ctx).all()
    if version_ids is not None:
        regions = [r for r in regions if r.source_version_id in version_ids]
    for r in regions:
        hay_tokens = set(tokenize(r.normalized_text or ""))
        overlap = len(set(tokens) & hay_tokens) / len(set(tokens))
        sim = trigram_sim(query_text, r.normalized_text or "")
        score = round(0.6 * overlap + 0.4 * sim, 4)
        if overlap > 0 and score >= 0.15:
            out.append(
                _hit(
                    r,
                    "lexical",
                    score,
                    {
                        "match": "lexical",
                        "token_overlap": round(overlap, 3),
                        "trigram": round(sim, 3),
                    },
                    r.normalized_text,
                )
            )
    cells = (
        session.query(TableCell).filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id).all()
    )
    if version_ids is not None:
        cells = [c for c in cells if c.source_version_id in version_ids]
    for c in cells:
        hay_tokens = set(tokenize(c.normalized_value or ""))
        overlap = len(set(tokens) & hay_tokens) / len(set(tokens))
        if overlap >= 0.5:
            out.append(
                _cell_hit(
                    c,
                    "lexical",
                    round(0.6 * overlap, 4),
                    {"match": "lexical", "token_overlap": round(overlap, 3)},
                    c.normalized_value,
                )
            )
    out.sort(key=lambda h: -h["score"])
    return _dedup(out)


def search_table(
    session: Session,
    ctx: ActorContext,
    query_text: str,
    version_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    require_case_capability(session, ctx, "source_read")
    out: list[dict[str, Any]] = []
    from civictrace.domain.retrieval import NUMBER_UNIT_RE

    matches = list(NUMBER_UNIT_RE.finditer(query_text))
    if not matches:
        return out
    cells = (
        session.query(TableCell).filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id).all()
    )
    if version_ids is not None:
        cells = [c for c in cells if c.source_version_id in version_ids]
    regions = authorized_regions_query(session, ctx).all()
    if version_ids is not None:
        regions = [r for r in regions if r.source_version_id in version_ids]
    for m in matches:
        full = m.group(0)
        digits = re.sub(r"\D", "", full.split()[0])
        unit = m.group(1).lower()
        for c in cells:
            norm = (c.normalized_value or "").lower()
            if digits and digits in re.sub(r"\D", "", norm):
                score = 1.0 if unit in norm else 0.6
                out.append(
                    _cell_hit(
                        c,
                        "table",
                        score,
                        {"match": "table_value", "term": full, "raw_value": c.raw_value},
                        c.normalized_value,
                    )
                )
        for r in regions:
            norm = (r.normalized_text or "").lower()
            if digits and digits in re.sub(r"\D", "", norm):
                out.append(
                    _hit(
                        r,
                        "table",
                        0.7 if unit in norm else 0.4,
                        {"match": "table_value", "term": full},
                        r.normalized_text,
                    )
                )
    out.sort(key=lambda h: -h["score"])
    return _dedup(out)


def token_set(tokens: list[str]) -> bool:
    return len(tokens) > 0


def _hit(
    region: Region, route: str, score: float, reason: dict[str, Any], matched: str
) -> dict[str, Any]:
    return {
        "source_version_id": region.source_version_id,
        "target_type": "region",
        "target_id": region.id,
        "processing_run_id": region.run_id,
        "score": score,
        "reason": reason,
        "matched_text": matched or "",
    }


def _cell_hit(
    cell: TableCell, route: str, score: float, reason: dict[str, Any], matched: str
) -> dict[str, Any]:
    return {
        "source_version_id": cell.source_version_id,
        "target_type": "table_cell",
        "target_id": cell.id,
        "processing_run_id": cell.run_id,
        "score": score,
        "reason": reason,
        "matched_text": matched or "",
    }


def _image_hit(
    image: ImageRegion, route: str, score: float, reason: dict[str, Any]
) -> dict[str, Any]:
    return {
        "source_version_id": image.source_version_id,
        "target_type": "image_region",
        "target_id": image.id,
        "processing_run_id": image.run_id,
        "score": score,
        "reason": reason,
        "matched_text": "",
    }


def _dedup(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for h in hits:
        key = f"{h['target_type']}:{h['target_id']}"
        if key not in best or h["score"] > best[key]["score"]:
            best[key] = h
    # Sort by score only: sorted() is stable, so ties keep deterministic
    # corpus order instead of random UUID order (target_id is uuid4 on
    # Python <3.14, which made top-k membership nondeterministic per run).
    ordered = sorted(best.values(), key=lambda h: -h["score"])
    return ordered[:DIAGNOSTIC_CAP]


def _cache_key(
    ctx: ActorContext, snapshot_id: str, qhash: str, route: str, fingerprint: str
) -> str:
    return f"{ctx.workspace_id}:{ctx.case_id}:{snapshot_id}:{qhash}:{route}:{fingerprint}"


def run_retrieval(
    session: Session,
    ctx: ActorContext,
    *,
    query_text: str,
    filters: dict[str, Any] | None = None,
    routes_requested: list[str] | None = None,
    routes_forbidden: list[str] | None = None,
    version_ids: set[str] | None = None,
    rerank: bool = False,
) -> RetrievalRun:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    filters = dict(filters or {})
    unknown_meta = [k for k in filters if k not in METADATA_ALLOWLIST]
    if unknown_meta:
        raise RetrievalError("invalid_filter", f"unknown metadata fields: {unknown_meta}")
    for name in list(routes_requested or []) + list(routes_forbidden or []):
        if name not in ROUTES:
            raise RetrievalError("invalid_route", f"unknown route: {name}")
    intent = parse_query(query_text, filters)
    routes = [r for r in intent["routes"] if r not in (routes_forbidden or [])]
    if routes_requested:
        routes = [r for r in routes if r in routes_requested]
        if "semantic" in routes_requested and "semantic" not in routes:
            routes.append("semantic")  # semantic is opt-in only; never auto-routed
    snapshot = corpus_snapshot(session, ctx)
    fingerprint = capability_fingerprint(session, ctx)
    scope_hash = auth_scope_hash(ctx.workspace_id, ctx.case_id or "", fingerprint)
    qhash = query_hash(query_text, filters)

    run = RetrievalRun(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        query_hash=qhash,
        query_text=query_text[:2000],
        filters=dict(filters),
        routes=list(routes),
        parsed_intent=dict(intent),
        router_version=ROUTER_VERSION,
        index_version=INDEX_VERSION,
        auth_scope_hash=scope_hash,
        corpus_snapshot=dict(snapshot),
        timings_ms={},
        errors=[],
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(run)
    session.flush()

    ranked: dict[str, list[str]] = {}
    per_route_hits: dict[str, list[dict[str, Any]]] = {}
    timings: dict[str, Any] = {}
    errors: list[Any] = []
    version_scope = set(version_ids) if version_ids is not None else None
    for route in routes:
        if route == "image":
            errors.append(
                {
                    "route": "image",
                    "code": "image_unavailable",
                    "detail": "visual route disabled until Phase 9 benchmark gate",
                }
            )
            timings["image"] = 0
            continue
        key = _cache_key(ctx, str(snapshot["snapshot_id"]), qhash, route, fingerprint)
        if route == "semantic":
            # Never cached: model activation/registry changes must take
            # effect immediately; correctness over speed for this route.
            from civictrace.application.semantic import search_semantic

            start = time.perf_counter()
            hits, diag = search_semantic(session, ctx, query_text, version_ids=version_scope)
            timings[route] = int((time.perf_counter() - start) * 1000)
            if diag.get("code") in (
                "model_outage",
                "model_unavailable",
                "semantic_no_index",
                "revision_mismatch",
            ):
                errors.append(
                    {
                        "route": "semantic",
                        "code": str(diag["code"]),
                        "detail": str(diag.get("detail", "")),
                    }
                )
            elif int(diag.get("stale_excluded", 0) or 0) > 0:
                errors.append(
                    {
                        "route": "semantic",
                        "code": "stale_excluded",
                        "detail": f"{diag['stale_excluded']} stale embeddings excluded",
                    }
                )
            if int(diag.get("identity_mismatch_excluded", 0) or 0) > 0:
                errors.append(
                    {
                        "route": "semantic",
                        "code": "identity_mismatch_excluded",
                        "detail": (
                            f"{diag['identity_mismatch_excluded']} embeddings from another "
                            "model identity excluded"
                        ),
                    }
                )
        elif key in _ROUTE_CACHE and version_scope is None:
            hits = _ROUTE_CACHE[key]
            timings[route] = 0
        else:
            start = time.perf_counter()
            if route == "exact":
                hits = search_exact(session, ctx, intent, version_scope)
            elif route == "metadata":
                hits = search_metadata(session, ctx, intent, version_scope)
            elif route == "lexical":
                hits = search_lexical(session, ctx, query_text, version_scope)
            elif route == "table":
                hits = search_table(session, ctx, query_text, version_scope)
            else:
                hits = []
            timings[route] = int((time.perf_counter() - start) * 1000)
            if version_scope is None and len(_ROUTE_CACHE) < 256:
                _ROUTE_CACHE[key] = hits
        per_route_hits[route] = hits
        ranked[route] = [f"{h['target_type']}:{h['target_id']}" for h in hits]

    fused = rrf_fuse(ranked)
    hit_by_key = {
        f"{h['target_type']}:{h['target_id']}": h for hits in per_route_hits.values() for h in hits
    }
    successor_later = {
        lnk.earlier_version_id
        for lnk in session.query(SourceVersionLink).filter_by(workspace_id=ctx.workspace_id).all()
    } | {
        rel.earlier_version_id
        for rel in session.query(SupersessionRelationship)
        .filter_by(workspace_id=ctx.workspace_id, status="confirmed")
        .all()
    }
    for fused_rank, (key, fused_score, route_ranks) in enumerate(fused, start=1):
        h = hit_by_key[key]
        best_route = min(route_ranks, key=lambda r: route_ranks[r])
        session.add(
            RetrievalCandidate(
                id=new_id(),
                workspace_id=ctx.workspace_id,
                case_id=ctx.case_id or "",
                run_id=run.id,
                route=best_route,
                source_id=_source_id(session, h["source_version_id"]),
                source_version_id=h["source_version_id"],
                target_type=h["target_type"],
                target_id=h["target_id"],
                processing_run_id=h["processing_run_id"],
                route_rank=route_ranks[best_route],
                route_score=float(
                    next(
                        hh["score"]
                        for hh in per_route_hits[best_route]
                        if f"{hh['target_type']}:{hh['target_id']}" == key
                    )
                ),
                fused_rank=fused_rank,
                fused_score=round(float(fused_score), 6),
                reason={
                    "route_ranks": route_ranks,
                    "basis": next(
                        hh["reason"]
                        for hh in per_route_hits[best_route]
                        if f"{hh['target_type']}:{hh['target_id']}" == key
                    ),
                },
                matched_text=str(h.get("matched_text", ""))[:2000],
                superseded_warning=h["source_version_id"] in successor_later,
                selected=fused_rank <= SELECTED_TOP_K,
                created_at=utcnow(),
            )
        )
    # Persist per-route candidates beyond the fused set for diagnostics.
    run.timings_ms = dict(timings)
    run.errors = list(errors)
    session.flush()
    if rerank:
        from civictrace.application.semantic import rerank_candidates

        fused_ids = [
            c.id
            for c in session.query(RetrievalCandidate)
            .filter_by(run_id=run.id)
            .filter(RetrievalCandidate.fused_rank.between(1, SELECTED_TOP_K))
            .order_by(RetrievalCandidate.fused_rank)
            .all()
        ]
        record = rerank_candidates(
            session, ctx, run.id, query_text=query_text, candidate_ids=fused_ids
        )
        if record is None:
            run.errors = list(run.errors) + [
                {
                    "route": "rerank",
                    "code": "rerank_unavailable",
                    "detail": "reranker unavailable; fused results returned",
                }
            ]
    _audit(
        session,
        ctx.workspace_id,
        ctx.user_id,
        "retrieval.run",
        "retrieval_run",
        run.id,
        after={"routes": routes, "candidates": len(fused), "rerank": rerank},
        case_id=ctx.case_id,
    )
    session.commit()
    return run


def _source_id(session: Session, version_id: str) -> str:
    v = session.query(SourceVersion).filter_by(id=version_id).one_or_none()
    return v.source_id if v else ""


def replay_run(session: Session, ctx: ActorContext, run_id: str) -> dict[str, Any]:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    run = session.query(RetrievalRun).filter_by(id=run_id, case_id=ctx.case_id).one_or_none()
    if run is None:
        raise DomainError("retrieval run not found")
    snapshot = run.corpus_snapshot if isinstance(run.corpus_snapshot, dict) else {}
    recorded_ids = snapshot.get("version_ids", [])
    recorded: set[str] = {str(v) for v in recorded_ids} if isinstance(recorded_ids, list) else set()
    filters = run.filters if isinstance(run.filters, dict) else {}
    routes = run.routes if isinstance(run.routes, list) else []
    before = [
        f"{c.target_type}:{c.target_id}"
        for c in session.query(RetrievalCandidate)
        .filter_by(run_id=run.id)
        .order_by(RetrievalCandidate.fused_rank)
        .all()
        if c.fused_rank > 0
    ]
    intent = parse_query(run.query_text, filters)
    ranked: dict[str, list[str]] = {}
    for route in routes:
        if route == "image":
            continue
        if route == "exact":
            hits = search_exact(session, ctx, intent, recorded or None)
        elif route == "metadata":
            hits = search_metadata(session, ctx, intent, recorded or None)
        elif route == "lexical":
            hits = search_lexical(session, ctx, run.query_text, recorded or None)
        elif route == "table":
            hits = search_table(session, ctx, run.query_text, recorded or None)
        elif route == "semantic":
            from civictrace.application.semantic import search_semantic

            hits, _ = search_semantic(session, ctx, run.query_text, version_ids=recorded or None)
        else:
            hits = []
        ranked[route] = [f"{h['target_type']}:{h['target_id']}" for h in hits]
    after = [cid for cid, _, _ in rrf_fuse(ranked)]
    overlap = (
        (len(set(before) & set(after)) / len(set(before) | set(after)))
        if (before or after)
        else 1.0
    )
    current = corpus_snapshot(session, ctx)
    return {
        "match": overlap == 1.0,
        "overlap": round(overlap, 4),
        "recorded_snapshot": str(snapshot.get("snapshot_id", "")),
        "current_snapshot": str(current["snapshot_id"]),
        "snapshot_unchanged": snapshot.get("snapshot_id") == current["snapshot_id"],
    }


def promote_candidate(
    session: Session,
    ctx: ActorContext,
    candidate_id: str,
    *,
    claim_version_id: str,
    role: str,
) -> EvidenceLink:
    from civictrace.application.claims import propose_link

    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    candidate = (
        session.query(RetrievalCandidate)
        .filter_by(id=candidate_id, case_id=ctx.case_id)
        .one_or_none()
    )
    if candidate is None:
        raise DomainError("candidate not found")
    return propose_link(
        session,
        ctx,
        claim_version_id,
        source_version_id=candidate.source_version_id,
        target_type=candidate.target_type,
        target_id=candidate.target_id,
        role=role,
    )


def save_filter(
    session: Session,
    ctx: ActorContext,
    *,
    name: str,
    filters: dict[str, Any],
) -> SavedFilter:
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_write"
    )
    unknown = [k for k in filters if k not in METADATA_ALLOWLIST]
    if unknown:
        raise RetrievalError("invalid_filter", f"unknown metadata fields: {unknown}")
    row = SavedFilter(
        id=new_id(),
        workspace_id=ctx.workspace_id,
        case_id=ctx.case_id or "",
        name=name[:200],
        filters=dict(filters),
        created_by=ctx.user_id,
        created_at=utcnow(),
    )
    session.add(row)
    session.flush()
    session.commit()
    return row


CANONICAL_GOLD: list[dict[str, Any]] = [
    {
        "query_text": "LI-042",
        "filters": {},
        "required_route": "exact",
        "predicates": [{"identifier": "LI-042"}],
        "top_k": 5,
    },
    {
        "query_text": "1260 m",
        "filters": {},
        "required_route": "table",
        "predicates": [{"number": "1260", "unit": "m"}],
        "top_k": 5,
    },
    {
        "query_text": "drainage channel lining",
        "filters": {},
        "required_route": "lexical",
        "predicates": [{"phrase": "drainage channel"}],
        "top_k": 10,
    },
    {
        "query_text": "INV-007",
        "filters": {},
        "required_route": "exact",
        "predicates": [{"identifier": "INV-007"}],
        "top_k": 5,
    },
]


def seed_gold_queries(session: Session, ctx: ActorContext) -> list[GoldQuery]:
    require_workspace_capability(session, ctx, "membership_manage")
    rows: list[GoldQuery] = []
    for gold in CANONICAL_GOLD:
        existing = (
            session.query(GoldQuery)
            .filter_by(workspace_id=ctx.workspace_id, query_text=str(gold["query_text"]))
            .one_or_none()
        )
        if existing is not None:
            rows.append(existing)
            continue
        row = GoldQuery(
            id=new_id(),
            workspace_id=ctx.workspace_id,
            query_text=str(gold["query_text"]),
            filters=dict(gold["filters"]),
            required_route=str(gold["required_route"]),
            predicates=list(gold["predicates"]),
            top_k=int(gold["top_k"]),
            created_at=utcnow(),
        )
        session.add(row)
        rows.append(row)
    session.flush()
    session.commit()
    return rows


def _predicate_hit(predicate: dict[str, Any], matched_text: str) -> bool:
    text = matched_text or ""
    if "identifier" in predicate:
        return normalize_identifier(str(predicate["identifier"])) in normalize_identifier(text)
    if "number" in predicate:
        digits = re.sub(r"\D", "", str(predicate["number"]))
        unit = str(predicate.get("unit", "")).lower()
        flat = re.sub(r"\D", "", text.lower())
        return bool(digits) and digits in flat and (not unit or unit in text.lower())
    if "phrase" in predicate:
        return str(predicate["phrase"]).lower() in text.lower()
    return False


def eval_baseline(session: Session, ctx: ActorContext) -> dict[str, Any]:
    """Run gold queries in this case; report Recall@K, latency and gates."""
    require_case_capability(
        session, ActorContext(ctx.user_id, ctx.workspace_id, ctx.case_id), "source_read"
    )
    gold_rows = session.query(GoldQuery).filter_by(workspace_id=ctx.workspace_id).all()
    metrics: list[dict[str, Any]] = []
    latencies: list[int] = []
    for gold in gold_rows:
        filters = gold.filters if isinstance(gold.filters, dict) else {}
        predicates = gold.predicates if isinstance(gold.predicates, list) else []
        start = time.perf_counter()
        run = run_retrieval(session, ctx, query_text=gold.query_text, filters=filters)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        latencies.append(elapsed_ms)
        top = (
            session.query(RetrievalCandidate)
            .filter_by(run_id=run.id)
            .filter(RetrievalCandidate.fused_rank.between(1, gold.top_k))
            .all()
        )
        texts = [c.matched_text for c in top]
        hits = sum(
            1
            for p in predicates
            if isinstance(p, dict) and any(_predicate_hit(p, t) for t in texts)
        )
        recall = hits / len(predicates) if predicates else 1.0
        routes = run.routes if isinstance(run.routes, list) else []
        metrics.append(
            {
                "query": gold.query_text,
                "required_route": gold.required_route,
                "route_present": gold.required_route in routes,
                "recall_at_k": round(recall, 4),
                "top_k": gold.top_k,
                "latency_ms": elapsed_ms,
            }
        )
    gates = {
        "exact_recall_gate": all(
            m["recall_at_k"] >= 1.0 for m in metrics if m["required_route"] == "exact"
        )
        if any(m["required_route"] == "exact" for m in metrics)
        else False,
        "table_recall_gate": all(
            m["recall_at_k"] >= 1.0 for m in metrics if m["required_route"] == "table"
        )
        if any(m["required_route"] == "table" for m in metrics)
        else False,
    }
    return {
        "metrics": metrics,
        "latency_ms": {"max": max(latencies) if latencies else 0, "count": len(latencies)},
        "gates": gates,
        "router_version": ROUTER_VERSION,
        "fusion_version": FUSION_VERSION,
        "index_version": INDEX_VERSION,
    }


__all__ = ["RetrievalError", "run_retrieval"]
