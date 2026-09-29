"""Provider ports for semantic retrieval and reranking (EXECUTION.md §4.2).

The application layer depends on these ports only; concrete model runtimes
live in `civictrace.infrastructure.semantic_adapters` and are resolved by the
model's persisted `provider` id. Ports are framework-independent: no model
library, HTTP client, or database type appears here.

Honesty rules encoded here:

* every provider declares `is_real_model`. A deterministic surrogate is never
  reported as a model, and promotion/benchmark records carry the flag so a
  surrogate can never be mistaken for measured model performance;
* every provider reports availability explicitly. An unavailable provider
  fails closed — it never silently returns surrogate output;
* a real model must pin an exact revision. `"unpinned"` is rejected for real
  providers because "current model" aliases are forbidden (EXECUTION.md §4).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

UNPINNED = "unpinned"


class ProviderUnavailable(RuntimeError):
    """Raised when a provider is asked to serve but cannot. Always fail closed."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail or code


@dataclass(frozen=True)
class EmbeddingIdentity:
    """Immutable identity of an embedding provider. Part of embedding provenance."""

    provider: str
    name: str
    revision: str
    dimensions: int
    instruction: str
    normalization: str
    is_real_model: bool
    egress_class: str
    max_query_tokens: int
    instruction_applied_to: str = "none"

    def provenance(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.name,
            "model_revision": self.revision,
            "dimensions": self.dimensions,
            "instruction": self.instruction,
            "instruction_applied_to": self.instruction_applied_to,
            "normalization": self.normalization,
            "is_real_model": self.is_real_model,
            "egress_class": self.egress_class,
        }

    def validate_real(self) -> None:
        if self.is_real_model and self.revision == UNPINNED:
            raise ProviderUnavailable(
                "unpinned_revision",
                f"real model {self.name} requires an exact pinned revision",
            )


@dataclass(frozen=True)
class RerankerIdentity:
    """Immutable identity of a reranker provider."""

    provider: str
    name: str
    revision: str
    is_real_model: bool
    egress_class: str
    max_query_tokens: int
    max_candidates_per_call: int

    def provenance(self) -> dict[str, object]:
        return {
            "provider": self.provider,
            "model": self.name,
            "model_revision": self.revision,
            "is_real_model": self.is_real_model,
            "egress_class": self.egress_class,
            "max_candidates_per_call": self.max_candidates_per_call,
        }

    def validate_real(self) -> None:
        if self.is_real_model and self.revision == UNPINNED:
            raise ProviderUnavailable(
                "unpinned_revision",
                f"real reranker {self.name} requires an exact pinned revision",
            )


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Embeds authorized region text and query text with one pinned model."""

    @property
    def identity(self) -> EmbeddingIdentity: ...

    def availability(self) -> tuple[bool, str]:
        """(available, reason). `reason` is explicit when unavailable."""
        ...

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """One L2-normalized vector per input text; raises when unavailable."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Query vector in the same space as `embed_documents`."""
        ...


@runtime_checkable
class Reranker(Protocol):
    """Scores already-authorized candidates for one pinned reranking model."""

    @property
    def identity(self) -> RerankerIdentity: ...

    def availability(self) -> tuple[bool, str]:
        """(available, reason). `reason` is explicit when unavailable."""
        ...

    def score(self, query: str, documents: list[tuple[str, str]]) -> list[float]:
        """One score per (candidate_id, text) pair, order preserved.

        Implementations receive only candidates the caller has already
        authorized; the port never sees the corpus.
        """
        ...


__all__ = [
    "UNPINNED",
    "EmbeddingIdentity",
    "EmbeddingProvider",
    "ProviderUnavailable",
    "Reranker",
    "RerankerIdentity",
]
