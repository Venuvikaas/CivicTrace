# P3 pinned local retrieval-model benchmark

10 November 2026; parent 42f688b; branch p3/local-model-benchmarks.
Implementation and self-review under the referenced Sol handoff, without
independent model/security certification.

## What changed

The existing offline SentenceTransformer and CrossEncoder adapters were exercised
with actual Qwen3 0.6B weights on the local RTX 5060 Laptop GPU. The project Python
environment was preserved. A separate Python 3.12 environment/cache contains the
recorded CUDA 13.0 runtime and exact public model revisions. No runtime workspace
model was activated, and no Riverside database/store/document was used.

The committed profile records SHA-256 and size for every required snapshot file,
including the reranker's chat_template.jinja. The initial data-only download
omitted that file: loading succeeded, but the first actual score call refused the
wrong template. Adding the exact pinned upstream template fixed the offline run;
no remote Python code or fallback model was introduced. Sources:
[embedding snapshot](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/tree/97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3),
[reranker snapshot](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B/tree/e61197ed45024b0ed8a2d74b80b4d909f1255473),
[official PyTorch CUDA packages](https://pytorch.org/get-started/previous-versions/).
Both upstream model licenses were recorded as apache-2.0.

The new scripts/local_model_benchmark.py verifies complete snapshots and exact
runtime versions before inference. It refuses extra/changed/missing assets,
existing report directories, reports inside the repository/cache, missing GPU or
runtime mismatches. It exposes only canonical@v1 dev/ci with explicit unsafe
synthetic consent. Ambient model/token/database/Redis settings cannot select a
production provider/store. It records source hashes, clean/dirty Git state,
loaded model classes/device/dtype, elapsed time and peak CUDA allocation. It
requires real pinned model observations and valid applied counts for every
rerank query; passing baseline gates cannot hide model fallback/degradation.
The Python loopback socket guard is diagnostic defense, not OS containment.

## Defects found by actual inference

The first model benchmark exposed two older measurement defects. The CLI sorted
returned candidates by fused_rank even when the API supplied an applied rerank
order. The case-level semantic evaluation likewise measured original fused ranks.
Both now use the applied order with the unscored fused tail preserved. The CLI
rejects foreign, duplicate and missing applied IDs and records applied-query count.
Fallback remains explicitly unavailable; it never receives applied-model credit.

Repeat runs then exposed UUID-dependent ties: the API used fresh candidate IDs to
break equal model scores. A shared deterministic rule now preserves fused order
on equal scores, and both API and case-level evaluation use it. NaN and infinity
provider scores, which produced HTTP 500s in fault checks, now produce an explicit
unavailable rerank record and preserve the fused response before JSON persistence.
No fusion weights, gold labels, thresholds, schema, RLS grants or default serving
model changed. Earlier fused-order and UUID-tie reranker measurements are retained
as diagnostic evidence and are superseded for quality comparisons.

## Executed evidence

The actual GPU smoke passed: 1024 finite normalized embedding coordinates;
positive/negative cosine 0.7328/0.1011; reranker logits 8.25/-10.5. Both loaded on
cuda:0 as bfloat16; these scores are ranking outputs, not confidence in evidence.

On the 30-query development retrieval set after both ordering repairs:

| Arm | Recall@5 | MRR | Recall 95% bootstrap CI |
|---|---:|---:|---|
| No-model fused baseline | 0.9111 | 0.8222 | 0.8167–0.9833 |
| Real embedding only | 0.6333 | 0.6167 | 0.4667–0.8000 |
| Fusion with real reranker | 0.9111 | 0.8556 | 0.8167–0.9833 |

All 30 rerank queries applied, without model-arm errors. Peak Torch GPU allocation
was 2,469,365,760 bytes for both models. The small fixture profile and concurrent
test load do not establish production latency, capacity or memory sizing. Reports
retain timing observations, and final clean-checkpoint reruns are exported
separately with their actual commit SHA.

The existing 0.05 recall-gain requirement and candidate lower-confidence-bound
requirement are not met. **Neither model is promoted.** A better reranker MRR does
not substitute for the recall gate. Release-level unsupported-claim and actual
model egress/isolation/authorization acceptance are also separate requirements.
The ordinary dev gate passing means the deterministic workflow passed, not that
these models qualify for default use.

The final affected regression passed **179 tests**, zero failures/errors/skips,
in **346.21 seconds**. This includes actual PostgreSQL metadata cases after the
owned loopback cluster was resumed, the real-API/legacy order controls, equal-score
and NaN/infinity faults, and asset/template/hash/environment/network checks.
The final focused numeric-typing selection passed 10 tests; the tool selection
passed 12. Selections overlap and are not additive. The earlier 170-pass run had
four explicitly skipped PostgreSQL cases and is superseded by the 179-pass run.
Evidence is in chat work local-model-regression-final.xml, ordering-final.xml and
local-model-tool-final.xml. Broad Ruff, strict mypy over 103 application/API/evaluator
files, unchanged OpenAPI and whitespace checks passed. All 75 recorded project
environment package versions are unchanged; Torch is still absent there. The
previous 516-check restricted PostgreSQL gate is preserved, not claimed as a fresh
full SQL gate in this stage.

## Boundaries and next acceptance

No held-out split was run or release ledger consumed. Frozen migrations 0015/0016,
datasets and gates are unchanged. The protected 30-file Riverside inventory remains
hash-identical without SQLite companions. No real source processing, review,
computation approval or export was performed. No remote push, deployment, system
service, cloud model, paid resource or account token was used.

Pinned model inference is now locally measurable; quality promotion is rejected.
Visual/generative models, production OCR, real IdP/Redis/TLS, deployment/PITR/S3/KMS
and independent review remain unaccepted. The deferred Linux appliance still needs
27 actual passes with zero skipped containment probes. The explicit Windows
synthetic profile is not an alternative production sandbox.
