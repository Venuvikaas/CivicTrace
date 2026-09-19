"""Phase 6 domain: embedding/reranker ports, deterministic fake vectors.

The fake providers are fully deterministic (no randomness, no network) so CI
evaluates the whole semantic path. Real adapters (local Qwen via TEI/vLLM,
optional hosted) implement the same ports; every operation records
model/revision/instruction/index parameters regardless of provider.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any

from civictrace.domain.retrieval import tokenize

FAKE_EMBEDDING_MODEL = "fake-embedding-v1"
FAKE_EMBEDDING_REVISION = "fake-emb-rev-001"
FAKE_EMBEDDING_DIM = 256
FAKE_INSTRUCTION = "retrieve evidence passages supporting the claim"
NORMALIZATION_VERSION = "norm-v1"

FAKE_RERANKER_MODEL = "fake-reranker-v1"
FAKE_RERANKER_REVISION = "fake-rerank-rev-001"

# Deterministic synonym expansion for the fake semantic path. Real models
# learn paraphrase; the fake declares its limits in provenance.
SYNONYMS: dict[str, list[str]] = {
    "amended": ["amendment", "revised", "revision"],
    "revised": ["amended", "amendment", "revision"],
    "amendment": ["amended", "revised"],
    "allowed": ["permitted", "approved"],
    "permitted": ["allowed", "approved"],
    "approved": ["permitted", "allowed"],
    "amount": ["quantity", "quantities", "sum"],
    "quantity": ["amount", "quantities"],
    "quantities": ["quantity", "amount"],
    "timing": ["date", "schedule", "deadline"],
    "date": ["timing", "schedule"],
    "photo": ["image", "picture", "photograph"],
    "image": ["photo", "picture"],
}


def expand_tokens(tokens: list[str]) -> dict[str, float]:
    weights: dict[str, float] = {}
    for token in tokens:
        weights[token] = weights.get(token, 0.0) + 1.0
        for syn in SYNONYMS.get(token, []):
            weights[syn] = weights.get(syn, 0.0) + 0.5
    return weights


def fake_vector(text: str, dimensions: int = FAKE_EMBEDDING_DIM) -> list[float]:
    """Deterministic hashed token vector, L2-normalized."""
    buckets = [0.0] * dimensions
    for token, weight in expand_tokens(tokenize(text)).items():
        digest = hashlib.sha256(token.encode()).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        buckets[index] += weight
    norm = math.sqrt(sum(v * v for v in buckets)) or 1.0
    return [round(v / norm, 6) for v in buckets]


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        raise ValueError("dimension mismatch")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    return round(max(-1.0, min(1.0, dot)), 6)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def embedding_key(
    content_hash: str, model_revision: str, instruction: str, normalization: str
) -> str:
    return hashlib.sha256(
        f"{content_hash}:{model_revision}:{instruction}:{normalization}".encode()
    ).hexdigest()


def truncate_tokens(tokens: list[str], max_tokens: int) -> tuple[list[str], bool]:
    if len(tokens) <= max_tokens:
        return tokens, False
    return tokens[:max_tokens], True


def provider_health(provider: str, status: str) -> dict[str, Any]:
    return {
        "provider": provider,
        "status": status,
        "healthy": status == "active",
        "checked_at": "request-time",
    }
