# ADR 012 — Baseline retrieval contracts

**Implementation decision:** baseline retrieval is four deterministic routes
(`exact`, `metadata`, `lexical`, `table`) behind `router-v1`, fused with
versioned weighted RRF (`rrf-v1-k60`; weights exact 3 / table 2 /
lexical+metadata 1). Authorization predicates (workspace + case) apply inside
each route query before scoring; the route cache key includes the principal
capability fingerprint, corpus snapshot, query hash and index version.
Per-route ranks/scores and match basis persist on every candidate; fused
results expose `route_ranks` so the UI can show alternatives honestly.

**Implementation decision:** the `image` route returns `image_unavailable`
until the Phase 9 benchmark gate passes. (EXECUTION.md Phase 5 text says
"until Phase 8"; visual retrieval is specified in Phase 9 task 7, so the
gate follows Phase 9. Superseded-source warnings reuse Phase 2
`possible_successor` links until Phase 7 source control lands.)

**Implementation decision:** replay re-executes routes restricted to the
recorded corpus snapshot and reports overlap — replay matches even after
later corpus growth, while `snapshot_unchanged` flags the drift. Gold
queries store match predicates (not generated IDs) so the committed
baseline report (`evals/reports/retrieval_baseline_v1.json`) stays stable
across runs.

Alternative: PostgreSQL FTS + pgvector HNSW now (rejected: keeps Phase 5
runnable on SQLite with identical contracts; FTS/vector adapters plug in
behind the same route interface in Phase 6).
