# ADR 035: pinned offline model benchmarks and observed rerank ordering

Status: accepted for local synthetic development verification; model promotion and
production acceptance remain open. Date: 2026-11-10.

Actual pinned Qwen3 embedding/reranker inference is evaluated in a separate GPU
environment/cache, preserving the project environment and runtime data. Exact
runtime versions and every required snapshot hash are committed as a measured
profile. The benchmark performs no downloads, production activation or held-out
execution. It requires explicit unsafe synthetic fixtures and records source,
model, device, dtype, timing and memory provenance. A diagnostic Python network
guard does not establish OS isolation.

Metrics must describe the returned arm: applied reranker order precedes the
unscored fused tail; malformed/foreign/missing order is a failed observation.
Unavailable models preserve explicitly labeled fused fallback. Equal model scores
preserve fused order rather than choosing newly generated candidate UUIDs. The
HTTP response, case-level semantic evaluation and CLI measurement follow this
rule. Nonfinite scores are rejected before persistence and degrade explicitly.

Passing deterministic dev gates does not promote a model. Existing recall-gain,
confidence, authorization, unsupported-claim and latency/slice requirements remain
unchanged. The measured embedding and reranker do not meet recall promotion;
default runtime model configuration remains unchanged. No labels, gates, schema,
RLS policy or production release ledger are modified.

See ../local-model-benchmark-verification.md and
../runbooks/local-model-benchmark.md for executed evidence, reproducible commands
and the external acceptance boundaries.
