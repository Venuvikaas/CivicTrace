# ADR 013 — Semantic retrieval and reranking governance

**Superseded in part (F-06 provider ports).** The original decision described
`EmbeddingProvider`/`Reranker` ports that did not exist in code: the
application layer called a deterministic vector function directly. The ports
are now real, and the decision below is updated to match.

**Implementation decision:** the semantic path depends only on the domain ports
in `civictrace/domain/semantic_ports.py` (`EmbeddingProvider`, `Reranker`,
with `EmbeddingIdentity`/`RerankerIdentity`). Concrete runtimes live in
`civictrace/infrastructure/semantic_adapters.py` and are selected by the model
row's persisted `provider` id through
`civictrace/infrastructure/semantic_providers.py`. The application layer never
imports a model library.

**Implementation decision:** two adapter families are kept strictly separate
and each declares `is_real_model`:

* deterministic surrogates (`provider="fake"`) — hashed token vectors with
  declared synonym expansion, and overlap/trigram reranking. Reproducible,
  offline, used by tests and CI. They are never reported as model performance.
* real local models (`provider="local-sentence-transformers"`) — in-process
  `sentence-transformers`, loaded with `local_files_only=True`, so the local
  path has no network dependency. A real model must pin an exact revision;
  `unpinned` is rejected because "current model" aliases are forbidden.

Availability is observed, never assumed. A missing runtime, an unpinned real
revision, a dimension mismatch between the loaded model and the registry, or an
unknown provider id all resolve to *unavailable* and fail closed — the system
degrades to exact/lexical/table with an explicit `model_unavailable`
diagnostic and never emits surrogate output for a model that cannot serve.
Hosted egress remains deny-by-default and is still rejected at registration,
build and activation; this module performs no network calls.

**Implementation decision (authorization ordering).** Every semantic operation
is ordered: authorization pre-filter -> eligible candidate set -> embedding
lookup / similarity -> reranking. The pre-filter is a database predicate
(workspace, case, joined region, active model, ready status, optional corpus
scope) in `authorized_embedding_rows`, and `authorized_rerank_candidates`
applies the same ordering for reranking. Unauthorized text is therefore never
loaded, never scored, and never handed to a provider. The semantic route is
opt-in only (never auto-routed) and never cached, so model activation changes
take effect immediately.

**Implementation decision (embedding identity).** Embeddings are keyed by
`content_hash + model_revision + instruction + normalization_version`. Records
are immutable: a model revision change produces a new embedding identity and
new rows; prior rows are retained, never overwritten. Index rows record the
resolved provider identity, including `is_real_model`.

**Implementation decision:** the evaluation harness measures the semantic arm
only when an operator configures a provider
(`CIVICTRACE_EMBEDDING_PROVIDER`/`_MODEL`/`_REVISION`/`_DIMENSIONS`,
`CIVICTRACE_RERANKER_*`). With no provider configured the arm is reported as
`skipped: no model` — never as a zero score — and a configured-but-unavailable
provider adds its reason. Every provider-backed report carries model
provenance including `is_real_model`. `rerank=True` genuinely invokes the
reranker when one is configured (`rerank_status: applied`); when none can
serve, the arm degrades to fused results and the report states
`rerank_status: rerank_unavailable`, so a degraded arm is never silently
indistinguishable from a measured one.

**Implementation decision:** `recommended_default_semantic` stays false. The
committed comparison report shows paraphrase gains without baseline
regression, but promotion to default requires the predefined gate review
(`evaluate_promotion`: recall gain, CI lower bound, `no_auth_leak`,
unsupported-claim-rate delta), not an automatic flip. A deterministic surrogate
may satisfy that gate for pipeline verification, but it is not evidence of
real-model quality; a promotion backed by a surrogate must not be presented as
model performance.

**Implementation decision:** activating a model demotes its same-kind siblings to
`disabled`, so at most one model per kind is active in a workspace and a
seeded surrogate can never silently shadow a real model. `active_embedding_model`
and `active_reranker_model` still order defensively by creation time, but the
invariant is enforced at write time in `set_model_status`.

**Implementation decision:** reads enforce the embedding identity. The active
index's recorded `(model_revision, instruction, normalization)` must match the
serving provider, and every scored row's stored `embedding_key` must match the
key computed from the current identity; otherwise search returns an explicit
`revision_mismatch` diagnostic (surfaced as a route error) and scores nothing.
A provider that fails mid-call (`embed_query`, `reranker.score`) degrades to
the same explicit unavailable diagnostics instead of failing the whole run.

**Implementation decision:** the real embedding adapter applies its recorded
instruction to the query path (`Instruct: <instruction>\nQuery: <query>`);
documents are encoded bare per the asymmetric-encoder convention, and
`instruction_applied_to: "query"` is recorded in provenance (deterministic
surrogates record `"none"` and are byte-stable).

**Implementation decision:** promotion is fail-closed in `evaluate_promotion`.
A missing/non-finite baseline value, a missing/empty/non-finite candidate
metric or CI, missing/non-finite unsupported-claim rates, or a candidate whose
`is_real_model` is not `True` each block promotion with an explicit reason.
Surrogate arms can therefore never be promoted as model performance, and the
CI-lower-bound and gain thresholds are unchanged.

Alternative: pgvector HNSW now (rejected: exact scan is the measured baseline on
SQLite; HNSW plugs in as an index strategy with an ANN-vs-exact recall probe
when Postgres/pgvector is the backing store).
