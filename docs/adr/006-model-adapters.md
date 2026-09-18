# ADR 006 — Model adapters with pinned revisions and fake default

**Implementation decision:** all models behind `EmbeddingProvider`/`Reranker`/
generative ports declaring modality, exact revision/digest, dimensions,
egress class, cost estimator, health. Local default: Qwen3-8B-Instruct
(vLLM), Qwen3-Embedding-0.6B, Qwen3-Reranker-0.6B; visual disabled until
Phase 8 benchmark gate. CI uses deterministic fake adapters; “current”
aliases forbidden.

Alternative: hosted-only models (rejected: private/air-gapped requirement).
