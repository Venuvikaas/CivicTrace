"""Concrete embedding/reranking adapters behind the domain ports.

Two families, never conflated:

* deterministic surrogates (`provider="fake"`) — reproducible, offline, used by
  tests and CI. They declare `is_real_model=False` everywhere they surface.
* real local models (`provider="local-sentence-transformers"`) — in-process
  model runtime, no network on the local path. They fail closed with an
  explicit reason when the runtime or pinned weights are absent.

Hosted egress is deliberately absent: this module performs no network calls.
The application layer already rejects `egress_class="hosted"` at registration,
build and activation time.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from civictrace.domain.modeling import (
    NORMALIZATION_VERSION,
    cosine,
    fake_vector,
    truncate_tokens,
)
from civictrace.domain.retrieval import tokenize, trigram_sim
from civictrace.domain.semantic_ports import (
    UNPINNED,
    EmbeddingIdentity,
    ProviderUnavailable,
    RerankerIdentity,
)

FAKE_PROVIDER = "fake"
LOCAL_PROVIDER = "local-sentence-transformers"

DEFAULT_INSTRUCTION = "retrieve evidence passages supporting the claim"


def _normalize(vector: list[float]) -> list[float]:
    norm = sum(v * v for v in vector) ** 0.5
    if norm == 0.0:
        raise ProviderUnavailable("empty_embedding", "provider returned an all-zero vector")
    return [round(v / norm, 6) for v in vector]


class DeterministicEmbeddingProvider:
    """Hashed token vectors with declared synonym expansion. Not a model."""

    def __init__(
        self,
        *,
        name: str,
        revision: str,
        dimensions: int,
        instruction: str = DEFAULT_INSTRUCTION,
        max_query_tokens: int = 512,
    ) -> None:
        self._identity = EmbeddingIdentity(
            provider=FAKE_PROVIDER,
            name=name,
            revision=revision,
            dimensions=dimensions,
            instruction=instruction,
            normalization=NORMALIZATION_VERSION,
            is_real_model=False,
            egress_class="local",
            max_query_tokens=max_query_tokens,
        )

    @property
    def identity(self) -> EmbeddingIdentity:
        return self._identity

    def availability(self) -> tuple[bool, str]:
        return True, "deterministic surrogate"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [fake_vector(text, self._identity.dimensions) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return fake_vector(text, self._identity.dimensions)


class SkewedEmbeddingProvider(DeterministicEmbeddingProvider):
    """Emits a fixed width regardless of declared dimensions.

    Only used to exercise the dimension-mismatch quarantine path without real
    weights; still a deterministic surrogate, never a model.
    """

    def __init__(
        self,
        *,
        name: str,
        revision: str,
        declared_dimensions: int,
        emit_dimensions: int,
        instruction: str = DEFAULT_INSTRUCTION,
        max_query_tokens: int = 512,
    ) -> None:  # noqa: E501
        super().__init__(
            name=name,
            revision=revision,
            dimensions=emit_dimensions,
            instruction=instruction,
            max_query_tokens=max_query_tokens,
        )
        self._declared_dimensions = declared_dimensions

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [fake_vector(text, self._identity.dimensions) for text in texts]


class DeterministicReranker:
    """Token-overlap + trigram scoring. Not a model; stable and offline."""

    def __init__(
        self,
        *,
        name: str,
        revision: str,
        max_query_tokens: int = 512,
        max_candidates_per_call: int = 50,
    ) -> None:
        self._identity = RerankerIdentity(
            provider=FAKE_PROVIDER,
            name=name,
            revision=revision,
            is_real_model=False,
            egress_class="local",
            max_query_tokens=max_query_tokens,
            max_candidates_per_call=max_candidates_per_call,
        )

    @property
    def identity(self) -> RerankerIdentity:
        return self._identity

    def availability(self) -> tuple[bool, str]:
        return True, "deterministic surrogate"

    def score(self, query: str, documents: list[tuple[str, str]]) -> list[float]:
        tokens, _ = truncate_tokens(tokenize(query), self._identity.max_query_tokens)
        query_tokens = set(tokens)
        scores: list[float] = []
        for _candidate_id, text in documents:
            hay = set(tokenize(text or ""))
            overlap = len(query_tokens & hay) / len(query_tokens) if query_tokens else 0.0
            similarity = trigram_sim(query, text or "")
            numeric_bonus = 0.1 if any(ch.isdigit() for ch in (text or "")) else 0.0
            scores.append(round(0.6 * overlap + 0.3 * similarity + numeric_bonus, 4))
        return scores


class _LocalModelRuntime:
    """Lazily loads a sentence-transformers model, offline, exactly once.

    Load failures are cached as the unavailability reason so repeated calls
    never re-attempt a missing runtime and never silently fall back.
    """

    _lock = threading.Lock()
    _cache: dict[str, Any] = {}
    _failures: dict[str, str] = {}

    @classmethod
    def load(cls, cache_key: str, loader: Callable[[], Any]) -> tuple[Any | None, str]:
        with cls._lock:
            if cache_key in cls._failures:
                return None, cls._failures[cache_key]
            if cache_key in cls._cache:
                return cls._cache[cache_key], ""
            try:
                model = loader()
            except Exception as exc:  # noqa: BLE001 - any runtime failure is unavailability
                reason = f"{type(exc).__name__}: {exc}"[:300]
                cls._failures[cache_key] = reason
                return None, reason
            cls._cache[cache_key] = model
            return model, ""


class LocalSentenceTransformerEmbeddingProvider:
    """Real local embedding model (in-process). No network on the local path.

    The recorded instruction is applied to the query path, following the
    asymmetric-encoder convention (documents are encoded bare; queries carry
    the retrieval instruction). Provenance records that it was applied.
    """

    QUERY_TEMPLATE = "Instruct: {instruction}\nQuery: {query}"

    def __init__(
        self,
        *,
        name: str,
        revision: str,
        dimensions: int,
        instruction: str = DEFAULT_INSTRUCTION,
        max_query_tokens: int = 512,
        loader: Callable[[], Any] | None = None,
        encode: Callable[[Any, list[str]], list[list[float]]] | None = None,
    ) -> None:
        self._identity = EmbeddingIdentity(
            provider=LOCAL_PROVIDER,
            name=name,
            revision=revision,
            dimensions=dimensions,
            instruction=instruction,
            normalization=NORMALIZATION_VERSION,
            is_real_model=True,
            egress_class="local",
            max_query_tokens=max_query_tokens,
            instruction_applied_to="query" if instruction else "none",
        )
        self._loader = loader if loader is not None else _default_encoder_loader(name, revision)
        self._encode = encode

    @property
    def identity(self) -> EmbeddingIdentity:
        return self._identity

    def _model(self) -> tuple[Any | None, str]:
        try:
            self._identity.validate_real()
        except ProviderUnavailable as exc:
            return None, exc.detail
        return _LocalModelRuntime.load(
            f"embed:{self._identity.name}:{self._identity.revision}", self._loader
        )

    def availability(self) -> tuple[bool, str]:
        # Total: ANY failure to observe the runtime is unavailability, never
        # an exception. A provider that is merely observed must not be able
        # to fail the caller with a non-ProviderUnavailable error.
        try:
            model, reason = self._model()
        except Exception as exc:  # noqa: BLE001 - any observation failure is unavailability
            return False, f"{self._identity.name} unavailable ({type(exc).__name__}: {exc})"[:300]
        if model is None:
            return False, f"{self._identity.name} unavailable ({reason})"
        try:
            observed = _observed_dimensions(model, self._encode)
        except Exception:  # noqa: BLE001 - probe failure is not availability
            observed = None
        if observed is not None and observed != self._identity.dimensions:
            return False, (
                f"{self._identity.name} emits {observed}d but registry declares "
                f"{self._identity.dimensions}d"
            )
        return True, "local model loaded"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        tokens, _ = truncate_tokens(tokenize(text), self._identity.max_query_tokens)
        query = " ".join(tokens)
        if self._identity.instruction:
            query = self.QUERY_TEMPLATE.format(instruction=self._identity.instruction, query=query)
        return self._embed([query])[0]

    def _embed(self, texts: list[str]) -> list[list[float]]:
        try:
            available, reason = self.availability()
        except Exception as exc:  # noqa: BLE001 - observation failure is unavailability
            raise ProviderUnavailable(
                "model_unavailable",
                f"{self._identity.name} availability check failed ({type(exc).__name__}: {exc})"[
                    :300
                ],
            ) from exc
        if not available:
            raise ProviderUnavailable("model_unavailable", reason)
        try:
            model, _ = self._model()
        except Exception as exc:  # noqa: BLE001 - observation failure is unavailability
            raise ProviderUnavailable(
                "model_unavailable",
                f"{self._identity.name} unavailable ({type(exc).__name__}: {exc})"[:300],
            ) from exc
        if model is None:  # availability() already checked; defensive
            raise ProviderUnavailable("model_unavailable", "local model vanished")
        try:
            if self._encode is not None:
                raw = self._encode(model, texts)
            else:
                raw = model.encode(texts)
        except ProviderUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - any runtime failure is unavailability
            raise ProviderUnavailable(
                "model_unavailable",
                f"{self._identity.name} encode failed ({type(exc).__name__}: {exc})"[:300],
            ) from exc
        vectors = [_normalize([float(v) for v in row]) for row in raw]
        for vector in vectors:
            if len(vector) != self._identity.dimensions:
                raise ProviderUnavailable(
                    "dimension_mismatch",
                    f"expected {self._identity.dimensions}d, got {len(vector)}d",
                )
        return vectors


class LocalCrossEncoderReranker:
    """Real local cross-encoder reranker (in-process). No network."""

    def __init__(
        self,
        *,
        name: str,
        revision: str,
        max_query_tokens: int = 512,
        max_candidates_per_call: int = 50,
        loader: Callable[[], Any] | None = None,
        predict: Callable[[Any, list[tuple[str, str]]], list[float]] | None = None,
    ) -> None:
        self._identity = RerankerIdentity(
            provider=LOCAL_PROVIDER,
            name=name,
            revision=revision,
            is_real_model=True,
            egress_class="local",
            max_query_tokens=max_query_tokens,
            max_candidates_per_call=max_candidates_per_call,
        )
        self._loader = (
            loader if loader is not None else _default_cross_encoder_loader(name, revision)
        )
        self._predict = predict

    @property
    def identity(self) -> RerankerIdentity:
        return self._identity

    def availability(self) -> tuple[bool, str]:
        # Total: ANY failure to observe the runtime is unavailability, never
        # an exception.
        try:
            self._identity.validate_real()
        except ProviderUnavailable as exc:
            return False, exc.detail
        except Exception as exc:  # noqa: BLE001 - any observation failure is unavailability
            return False, f"{self._identity.name} unavailable ({type(exc).__name__}: {exc})"[:300]
        try:
            model, reason = _LocalModelRuntime.load(
                f"rerank:{self._identity.name}:{self._identity.revision}", self._loader
            )
        except Exception as exc:  # noqa: BLE001 - any observation failure is unavailability
            return False, f"{self._identity.name} unavailable ({type(exc).__name__}: {exc})"[:300]
        if model is None:
            return False, f"{self._identity.name} unavailable ({reason})"
        return True, "local model loaded"

    def score(self, query: str, documents: list[tuple[str, str]]) -> list[float]:
        try:
            available, reason = self.availability()
        except Exception as exc:  # noqa: BLE001 - observation failure is unavailability
            raise ProviderUnavailable(
                "model_unavailable",
                f"{self._identity.name} availability check failed ({type(exc).__name__}: {exc})"[
                    :300
                ],
            ) from exc
        if not available:
            raise ProviderUnavailable("model_unavailable", reason)
        try:
            model, _ = _LocalModelRuntime.load(
                f"rerank:{self._identity.name}:{self._identity.revision}", self._loader
            )
        except Exception as exc:  # noqa: BLE001 - observation failure is unavailability
            raise ProviderUnavailable(
                "model_unavailable",
                f"{self._identity.name} unavailable ({type(exc).__name__}: {exc})"[:300],
            ) from exc
        if model is None:  # availability() already checked; defensive
            raise ProviderUnavailable("model_unavailable", "local model vanished")
        tokens, _ = truncate_tokens(tokenize(query), self._identity.max_query_tokens)
        budgeted = documents[: self._identity.max_candidates_per_call]
        try:
            if self._predict is not None:
                raw = self._predict(
                    model, [(" ".join(tokens), text or "") for _cid, text in budgeted]
                )
            else:
                raw = model.predict([(" ".join(tokens), text or "") for _cid, text in budgeted])
        except ProviderUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - any runtime failure is unavailability
            raise ProviderUnavailable(
                "model_unavailable",
                f"{self._identity.name} scoring failed ({type(exc).__name__}: {exc})"[:300],
            ) from exc
        return [round(float(v), 6) for v in raw]


def _default_encoder_loader(name: str, revision: str) -> Callable[[], Any]:
    def _load() -> Any:
        from sentence_transformers import (  # type: ignore[import-not-found]
            SentenceTransformer,
        )

        return SentenceTransformer(name, revision=revision, local_files_only=True)

    return _load


def _default_cross_encoder_loader(name: str, revision: str) -> Callable[[], Any]:
    def _load() -> Any:
        from sentence_transformers import CrossEncoder

        return CrossEncoder(name, revision=revision, local_files_only=True)

    return _load


def _observed_dimensions(model: Any, encode: Callable[[Any, list[str]], Any] | None) -> int | None:
    try:
        probe = "dimension probe"
        if encode is not None:
            row = encode(model, [probe])[0]
        else:
            row = model.encode([probe])[0]
        return len(row)
    except Exception:  # noqa: BLE001 - probe failure is not availability
        return None


def cosine_similarity(left: list[float], right: list[float]) -> float:
    return cosine(left, right)


__all__ = [
    "DEFAULT_INSTRUCTION",
    "FAKE_PROVIDER",
    "LOCAL_PROVIDER",
    "DeterministicEmbeddingProvider",
    "DeterministicReranker",
    "LocalCrossEncoderReranker",
    "LocalSentenceTransformerEmbeddingProvider",
    "SkewedEmbeddingProvider",
    "UNPINNED",
    "cosine_similarity",
]
