# ADR 002 — PostgreSQL 17 + pgvector 0.8.x

**Implementation decision:** single PostgreSQL for ACID state, RLS, FTS
(`tsvector`, trigram) and pgvector HNSW cosine vectors. Keeps
authorization predicates, corpus snapshot and provenance in the relational
store; no extra graph/vector DB in Phase 0.

Alternative: PostgreSQL 16 or Qdrant sidecar (deferred unless measured ANN/
filter recall demands it). Reversal: add dedicated vector store behind the
retrieval port; embeddings stay keyed by content-hash+model-revision.
