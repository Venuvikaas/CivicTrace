# ADR 013 — Semantic retrieval and reranking governance

**Implementation decision:** the semantic path uses deterministic fake
providers (`fake-embedding-v1` 256-d hashed token vectors with declared
synonym expansion; `fake-reranker-v1` overlap/trigram scoring) behind
`EmbeddingProvider`/`Reranker` ports, evaluated with exact-scan kNN as the
baseline. Real adapters (local Qwen, hosted) register as `unavailable` until
weights/egress approval exist; hosted egress is deny-by-default and fails
closed at registration, build and activation time.

**Implementation decision:** chunks are normalized regions with region IDs
plus page/reading-order/neighbor context — no new citation targets. The
semantic route is opt-in only (never auto-routed) and never cached, so model
activation changes take effect immediately. Rerank applies to already-fused,
already-authorized candidates; outage records `rerank_unavailable` / `model_outage`
and returns fused results. Upgrades create new embeddings and supersede the
index only on success; failed builds (dimension mismatch, budget, outage)
leave the prior active index untouched. Stale embeddings (content-hash drift)
are excluded with an explicit diagnostic.

**Implementation decision:** `recommended_default_semantic` stays false: the
comparison report (`evals/reports/semantic_baseline_v1.json`) shows
paraphrase gains without baseline regression, but promotion to default
requires the predefined gate review, not an automatic flip.

Alternative: pgvector HNSW now (rejected: exact scan is the measured
baseline on SQLite; HNSW plugs in as an index strategy with an
ANN-vs-exact recall probe when Postgres/pgvector is the backing store).
