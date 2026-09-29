"""Provider resolution: persisted model row -> domain port instance.

A model row's `provider` id selects the adapter. Resolution never guesses:
an unknown provider id, an unpinned real model, or a missing local runtime all
resolve to an explicitly unavailable provider that fails closed on use.

`embedding_provider_capability` / `reranker_capability` are the observable
capability surface used by the evaluation harness: they report what a
configuration can actually do, never what it wishes it could do.
"""

from __future__ import annotations

from typing import Any

from civictrace.domain.modeling import NORMALIZATION_VERSION
from civictrace.domain.semantic_ports import (
    UNPINNED,
    EmbeddingIdentity,
    EmbeddingProvider,
    ProviderUnavailable,
    Reranker,
    RerankerIdentity,
)
from civictrace.infrastructure.semantic_adapters import (
    DEFAULT_INSTRUCTION,
    FAKE_PROVIDER,
    LOCAL_PROVIDER,
    DeterministicEmbeddingProvider,
    DeterministicReranker,
    LocalCrossEncoderReranker,
    LocalSentenceTransformerEmbeddingProvider,
    SkewedEmbeddingProvider,
)

_provider_cache: dict[tuple[str, str, str, int, str, int], EmbeddingProvider] = {}
_reranker_cache: dict[tuple[str, str, str, int, int], Reranker] = {}

_LOCAL_PROVIDERS = (LOCAL_PROVIDER, "local-qwen", "local-tei")


def embedding_identity(row: Any) -> EmbeddingIdentity:
    """The canonical embedding-space identity for a persisted model row.

    Single source of truth for embedding_key computation, EmbeddingIndex
    params, and read-time identity enforcement: build and search must use
    exactly the same (revision, instruction, normalization). A missing or
    empty instruction resolves to DEFAULT_INSTRUCTION on BOTH sides — never
    asymmetrically.
    """
    provider = str(row.provider)
    instruction = str(getattr(row, "instruction", "") or DEFAULT_INSTRUCTION)
    return EmbeddingIdentity(
        provider=provider,
        name=str(row.name),
        revision=str(row.revision),
        dimensions=int(row.dimensions),
        instruction=instruction,
        normalization=NORMALIZATION_VERSION,
        is_real_model=provider_is_real(provider),
        egress_class=str(getattr(row, "egress_class", "local") or "local"),
        max_query_tokens=int(getattr(row, "max_query_tokens", 512) or 512),
        instruction_applied_to="query"
        if (provider in _LOCAL_PROVIDERS and instruction)
        else "none",
    )


def _cache_key(row: Any) -> tuple[str, str, str, int, str, int]:
    """Identity-complete cache key.

    Every field that changes provider behaviour belongs here, so a mutated
    budget (for example `max_query_tokens`) or a different instruction cannot
    be served from a stale memoized adapter with another row's provenance.
    """
    return (
        str(row.provider),
        str(row.name),
        str(row.revision),
        int(row.dimensions),
        str(row.instruction or ""),
        int(getattr(row, "max_query_tokens", 512) or 512),
    )


def _reranker_cache_key(row: Any) -> tuple[str, str, str, int, int]:
    return (
        str(row.provider),
        str(row.name),
        str(row.revision),
        int(getattr(row, "max_query_tokens", 512) or 512),
        int(getattr(row, "max_candidates_per_call", 50) or 50),
    )


def resolve_embedding_provider(row: Any) -> EmbeddingProvider:
    """Return the adapter for a persisted embedding model row.

    Unknown providers resolve to a deterministic surrogate registered under the
    row's own id but marked unavailable, so activation and builds fail closed
    instead of silently scoring with the wrong model.
    """
    key = _cache_key(row)
    cached = _provider_cache.get(key)
    if cached is not None:
        return cached
    provider = str(row.provider)
    instruction = str(row.instruction or DEFAULT_INSTRUCTION)
    max_query_tokens = int(getattr(row, "max_query_tokens", 512) or 512)
    if provider == "fake-skewed":
        adapter: EmbeddingProvider = SkewedEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            declared_dimensions=int(row.dimensions),
            emit_dimensions=256,
            instruction=instruction,
            max_query_tokens=max_query_tokens,
        )
    elif provider in (FAKE_PROVIDER, "fake-hash", "deterministic-hash"):
        adapter = DeterministicEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            dimensions=int(row.dimensions),
            instruction=instruction,
            max_query_tokens=max_query_tokens,
        )
    elif provider in (LOCAL_PROVIDER, "local-qwen", "local-tei"):
        adapter = LocalSentenceTransformerEmbeddingProvider(
            name=str(row.name),
            revision=str(row.revision),
            dimensions=int(row.dimensions),
            instruction=instruction,
            max_query_tokens=max_query_tokens,
        )
    else:
        raise ProviderUnavailable(
            "no_provider_adapter",
            f"no embedding adapter registered for provider {provider!r}",
        )
    _provider_cache[key] = adapter
    return adapter


def resolve_reranker(row: Any) -> Reranker:
    key = _reranker_cache_key(row)
    cached = _reranker_cache.get(key)
    if cached is not None:
        return cached
    provider = str(row.provider)
    max_query_tokens = int(getattr(row, "max_query_tokens", 512) or 512)
    max_candidates = int(getattr(row, "max_candidates_per_call", 50) or 50)
    if provider in (FAKE_PROVIDER, "fake-hash", "deterministic-hash"):
        adapter: Reranker = DeterministicReranker(
            name=str(row.name),
            revision=str(row.revision),
            max_query_tokens=max_query_tokens,
            max_candidates_per_call=max_candidates,
        )
    elif provider in (LOCAL_PROVIDER, "local-qwen", "local-tei"):
        adapter = LocalCrossEncoderReranker(
            name=str(row.name),
            revision=str(row.revision),
            max_query_tokens=max_query_tokens,
            max_candidates_per_call=max_candidates,
        )
    else:
        raise ProviderUnavailable(
            "no_provider_adapter",
            f"no reranker adapter registered for provider {provider!r}",
        )
    _reranker_cache[key] = adapter
    return adapter


def provider_is_real(provider_id: str) -> bool:
    """Whether a provider id denotes a real model rather than a surrogate.

    Conservative by construction: an unrecognized id is treated as a real model
    so an unavailable capability is never mislabeled as a surrogate, and a
    surrogate is never overstated as model output.
    """
    return provider_id not in (
        FAKE_PROVIDER,
        "fake-hash",
        "fake-skewed",
        "deterministic-hash",
    )


def _observe_availability(provider: Any, label: str) -> tuple[bool, str]:
    """Observe a provider's availability without ever raising.

    An availability check that fails outside its `ProviderUnavailable`
    contract (alternate runtime, evicted weights, unexpected library error) is
    unavailability with an explicit reason. An observation must never become
    an unhandled exception at a capability, activation or build boundary.
    """
    try:
        available, reason = provider.availability()
    except ProviderUnavailable as exc:
        return False, exc.detail
    except Exception as exc:  # noqa: BLE001 - any observation failure is unavailability
        return False, f"{label} availability check failed ({type(exc).__name__}: {exc})"[:300]
    return bool(available), str(reason)


def embedding_provider_capability(row: Any) -> dict[str, Any]:
    """Observable capability for one embedding model row. Never guesses.

    Identity provenance (instruction, `instruction_applied_to`,
    normalization, dimensions, realness) is reported from the persisted row
    even when no adapter can serve it, so a report never loses the identity
    the model was configured with. `available`/`reason` always carry the
    availability verdict — including when the availability check itself
    failed outside the provider contract.
    """
    identity = embedding_identity(row)
    try:
        provider = resolve_embedding_provider(row)
    except ProviderUnavailable as exc:
        return {**identity.provenance(), "available": False, "reason": exc.detail}
    available, reason = _observe_availability(provider, identity.name)
    serving: EmbeddingIdentity = provider.identity
    return {**serving.provenance(), "available": available, "reason": reason}


def reranker_capability(row: Any) -> dict[str, Any]:
    """Observable capability for one reranker model row. Never guesses."""
    try:
        reranker = resolve_reranker(row)
    except ProviderUnavailable as exc:
        return {
            "provider": str(getattr(row, "provider", "")),
            "model": str(getattr(row, "name", "")),
            "model_revision": str(getattr(row, "revision", UNPINNED)),
            "available": False,
            "is_real_model": provider_is_real(str(getattr(row, "provider", ""))),
            "reason": exc.detail,
        }
    available, reason = _observe_availability(reranker, str(getattr(row, "name", "")))
    identity: RerankerIdentity = reranker.identity
    return {
        "provider": identity.provider,
        "model": identity.name,
        "model_revision": identity.revision,
        "is_real_model": identity.is_real_model,
        "egress_class": identity.egress_class,
        "available": available,
        "reason": reason,
    }


def reset_provider_caches() -> None:
    """Test hook: drop memoized adapters and loaded local models."""
    from civictrace.infrastructure.semantic_adapters import _LocalModelRuntime

    _provider_cache.clear()
    _reranker_cache.clear()
    _LocalModelRuntime._cache.clear()
    _LocalModelRuntime._failures.clear()


__all__ = [
    "embedding_identity",
    "embedding_provider_capability",
    "provider_is_real",
    "reranker_capability",
    "reset_provider_caches",
    "resolve_embedding_provider",
    "resolve_reranker",
]
