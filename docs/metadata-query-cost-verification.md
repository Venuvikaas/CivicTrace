# P3 metadata lookup — measured database query reduction

Date: 10 November 2026. Parent 59ef249; branch p3/metadata-query-cost.

The metadata route formerly fetched each source and original artifact in separate
queries after loading versions. It now fetches only the required parent fields in
scope-filtered batches of at most 500 IDs. The existing authorized version lookup,
selected-corpus semantics, iteration order, returned fields and missing-parent
fallback remain intact. Artifact visibility still uses the established RLS rules
for globally deduplicated bytes; source parents are explicitly workspace/case bound.
No new cache, model, schema, index, grant or ranking change is introduced.

## Actual measurements

These counts cover the metadata fact SELECTs, excluding authorization queries and
the rest of a retrieval request. They are not production latency or memory claims.

| Database | One version, before/after | Twelve versions, before/after |
|---|---|---|
| File SQLite | 3 / 3 | 25 / 3 |
| Restricted PostgreSQL 17.11 | 3 / 3 | 25 / 3 |

That is 88% fewer measured fact queries for the twelve-version corpus. A separate
513-version synthetic metadata corpus required four SELECTs on each database,
with a measured maximum of 502 bound parameters. Larger parent sets use bounded
batches rather than an unbounded IN list. No constant-query or speedup claim is
made for an arbitrarily large complete retrieval workload.

## Verification

- Pre-change probes: two expected query-budget failures and four scope/field tests
  passed. Both databases actually measured 25 queries for twelve versions.
- Final focused cost/field/selected-corpus/revocation/large-batch suite: **8 passed**,
  zero failures/errors/skips, 10.78 seconds. A revoked PostgreSQL principal can be
  denied at grant issuance before the application lookup; that legitimate earlier
  denial is explicitly asserted, with zero metadata queries.
- Expanded standard PostgreSQL gate: **516 passed / 46 SQLite deselected**, zero
  failures/errors/skips, 109.62 seconds. The two JUnit custom-property compatibility
  warnings are reporting warnings; focused measurements use xunit1 serialization.
- Broader retrieval/provider/semantic/evaluation regression: **144 passed / 3 failed**,
  zero errors/skips, 169.06 seconds. The failures are the older computation-eval
  completion/reproducibility gate and an auto-OCR expectation. An isolated 59ef249
  checkout reproduced the end-to-end computation gate and auto-profile failures,
  confirming both causes predate this optimization. The third failure repeats the
  same computation gate in a reproducibility test.
- Ruff, strict mypy (102 application/API files), OpenAPI/whitespace and protected
  data preservation checks passed. All 30 Riverside files remained unchanged;
  frozen migration/ownership files were untouched.

Evidence: chat work retrieval-baseline.xml, retrieval-cost-final.xml,
retrieval-regression.xml, retrieval-eval-baseline.xml and the owned cluster's
postgres-acceptance.xml. The baseline checkout is isolated and retained; no older
code was substituted into the active project. Test selections overlap.

## Next P3 slice and remaining acceptance

The evaluation harness needs current durable input/control proofs and an actual
replay equality check: its digest-equality metric previously counted only digest
presence. The effective OCR profile must remain truthful when auto is requested
but the isolated processor supports heuristic extraction. These will be repaired
without changing gold labels, held-out split policy or gate thresholds.

Real-model promotion still requires actual pinned assets/runtime, measured
quality/latency/safety evidence and the existing promotion policy. This metadata
optimization is deterministic and does not activate an AI model. Actual IdP/Redis,
Linux containment, deployment/PITR/S3/KMS and independent release acceptance remain
open. No Riverside processing/approval/export, push, merge or deployment occurred.
