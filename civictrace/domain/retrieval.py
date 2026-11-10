"""Phase 5 domain: deterministic router, lexical similarity, RRF fusion.

Baseline retrieval only — no embeddings. Every route records its basis;
scores from different routes are never normalized into truth/confidence.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

ROUTER_VERSION = "router-v1"
FUSION_VERSION = "rrf-v1-k60"
INDEX_VERSION = "index-v1-lexical"

ROUTES = ("exact", "metadata", "lexical", "table", "image", "semantic")

# Versioned fusion weights (tuned only from benchmark evidence).
FUSION_WEIGHTS: dict[str, float] = {
    "exact": 3.0,
    "table": 2.0,
    "lexical": 1.0,
    "metadata": 1.0,
    "semantic": 2.0,
}
RRF_K = 60

METADATA_ALLOWLIST = (
    "source_type",
    "detected_mime",
    "original_filename",
    "asserted_effective_date",
    "asserted_publisher_date",
    "page_index",
    "target_kind",
)

TARGET_KINDS = ("region", "table_cell", "image_region")

IDENTIFIER_RE = re.compile(r"[A-Za-z]{1,12}[-_ ]?\d[\d.,]*")
QUOTED_RE = re.compile(r'"([^"]{2,200})"')
NUMBER_UNIT_RE = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*(m|mm|cm|km|INR|Rs\.?|kg|tonnes?|%|days?|pcs)", re.IGNORECASE
)
TABLE_HINT_RE = re.compile(
    r"\b(table|cell|column|row|boq|invoice|amount|quantity)\b", re.IGNORECASE
)


def normalize_identifier(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def normalize_text(text: str) -> str:
    return " ".join(text.lower().split())


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def trigrams(text: str) -> set[str]:
    padded = f"  {normalize_text(text)} "
    return {padded[i : i + 3] for i in range(len(padded) - 2)} if len(padded) >= 3 else set()


def trigram_sim(left: str, right: str) -> float:
    a, b = trigrams(left), trigrams(right)
    if not a or not b:
        return 0.0
    return 2.0 * len(a & b) / (len(a) + len(b))


def parse_query(query_text: str, filters: dict[str, Any]) -> dict[str, Any]:
    """Deterministic router baseline. May select multiple routes."""
    routes: set[str] = set()
    quoted = QUOTED_RE.findall(query_text)
    identifiers = [m for m in IDENTIFIER_RE.findall(query_text) if re.search(r"\d", m)]
    numbers = NUMBER_UNIT_RE.findall(query_text)
    table_hint = bool(TABLE_HINT_RE.search(query_text))
    meta_filters = {k: v for k, v in filters.items() if k in METADATA_ALLOWLIST and v != ""}
    image_requested = (
        query_text.strip().lower().startswith("image:")
        or filters.get("target_kind") == "image_region"
    )
    if image_requested:
        routes.add("image")
    if quoted or identifiers:
        routes.add("exact")
    if meta_filters:
        routes.add("metadata")
    if numbers or table_hint or filters.get("target_kind") == "table_cell":
        routes.add("table")
    if not image_requested:
        tokens = [t for t in tokenize(query_text) if len(t) > 1]
        if tokens:
            routes.add("lexical")
    if not routes:
        routes.add("lexical")
    return {
        "routes": sorted(routes),
        "quoted": quoted,
        "identifiers": identifiers,
        "numbers": numbers,
        "meta_filters": meta_filters,
        "image_requested": image_requested,
    }


def query_hash(query_text: str, filters: dict[str, Any]) -> str:
    import json as _json

    canonical = _json.dumps({"q": query_text, "f": filters}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def auth_scope_hash(workspace_id: str, case_id: str, capability_fingerprint: str) -> str:
    return hashlib.sha256(f"{workspace_id}:{case_id}:{capability_fingerprint}".encode()).hexdigest()


def rrf_fuse(ranked: dict[str, list[str]]) -> list[tuple[str, float, dict[str, int]]]:
    """Weighted reciprocal rank fusion. Returns (candidate_id, score, {route: rank})."""
    scores: dict[str, float] = {}
    ranks: dict[str, dict[str, int]] = {}
    for route, ids in ranked.items():
        weight = FUSION_WEIGHTS.get(route, 1.0)
        for rank, cid in enumerate(ids):
            scores[cid] = scores.get(cid, 0.0) + weight / (RRF_K + rank + 1)
            ranks.setdefault(cid, {})[route] = rank + 1
    # Sort by score only: sorted() is stable, so ties keep deterministic
    # first-seen order (route, then arm rank) instead of random UUID order
    # (candidate ids are uuid4 on Python <3.14, which made fused ranking
    # nondeterministic per run).
    ordered = sorted(scores.items(), key=lambda kv: -kv[1])
    return [(cid, score, ranks[cid]) for cid, score in ordered]


def rerank_order(fused_ids: list[str], scores: dict[str, float]) -> list[str]:
    """Order scored candidates; equal scores preserve the stable fused order.

    New candidate UUIDs must never decide an equal-score quality comparison.
    Unscored candidates are left to the caller's existing fused tail.
    """
    positions = {cid: rank for rank, cid in enumerate(fused_ids)}
    if len(positions) != len(fused_ids) or any(
        cid not in positions or not math.isfinite(score) for cid, score in scores.items()
    ):
        raise ValueError("invalid rerank scores or candidate scope")
    return sorted(scores, key=lambda cid: (-scores[cid], positions[cid]))
