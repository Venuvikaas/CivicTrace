# P2 durable delivery — local implementation checkpoint

## Actual local Linux follow-up — 21 November 2026

Verified code `34f13524003cb49466667c75fee9636121f1f8e2` on
`p2/real-service-recovery-20261121` now passes **9 actual Redis/PostgreSQL process
recovery cases, 428 PostgreSQL role/RLS checks and 27 strict Linux containment
probes**, all without failures/errors/skips. Nine context-bound audit chains and
all original-byte assertions pass. See the [measured follow-up](verification/real-service-recovery-2026-11-21.md)
for immutable images, real clock delays, credential separation, commands and limits.
The local broker uses authenticated plaintext loopback; production TLS/ACLs, real
OIDC/session infrastructure, recovery infrastructure and independent review stay open.
The original stub-transport record below remains historical, not relabeled evidence.

Date: 10 November 2026. Parent 1234d0f; branch p2/queue-delivery-reliability.
Implementation and self-review under the Sol handoff; independent acceptance
remains a separate gate. See ADR032 and docs/runbooks/queue-delivery.md.

## Result

The former in-memory HTTP publication hook is replaced by a configured Redis /
Dramatiq adapter. Bounded outbox transactions require event-bound broker receipts.
Explicit server-bound job envelopes are emitted by finalize and retry; queued
messages carry only a persisted job ID. Other audit notifications use a bounded
stream, while the PostgreSQL audit remains authoritative. Missing or insecure
broker configuration fails closed and raw connection failures are sanitized.

A dedicated dispatcher uses only the existing restricted ct_maintenance role.
Parser consumers keep the separate ct_runtime/ct_identity execution boundary.
Both entry points refuse missing dependencies without initializing a schema or
falling back to no-op delivery. No migration or database privilege expansion occurs.

Prepared parser jobs now have an 80-second generation lease, and native parsing
still runs outside database locks. Import and failure persistence lock and fence
the current job. Atomic recovery cannot resurrect canceled work; expired runs and
acknowledged-but-unstarted jobs are rearmed. Delivery backoff is capped at 15
minutes and does not consume native attempts. Crashes cannot expand max_attempts;
exhaustion fails the job with an audit event while preserving historical runs.
Explicit run retry cannot replace an active generation, and cancellations clear
the lease. Partial/successful cache reuse stays idempotent.

At-least-once publication can duplicate after an acknowledgement/SQL-commit gap.
No message-ID deduplication or exactly-once guarantee is asserted. Legacy NULL
leases/unbound envelopes are not backfilled; a dead historical run can remain
recorded running while the current job is recovered. These limits are in the
operator procedure rather than hidden behind fabricated completion.

## Executed checks

- Initial defect probes: **4 failed** as intended on file SQLite and actual
  restricted PostgreSQL (no-op publication and missing expiring parser lease).
- Affected ingest/processing/worker/isolation regression: **102 passed**, zero
  failures/errors/skips, 27.63 seconds. Processing is the existing explicitly
  SHA-pinned, unsafe synthetic test profile on Windows; it is not OS evidence.
- Final targeted delivery/envelope/backoff/race/startup/operations check:
  **49 passed**, zero failures/errors/skips, 21.90 seconds. It includes actual
  duplicate worker invocations, lost delivery, late failure fencing, attempt
  exhaustion, same-row cancellation/recovery ordering and separate dispatcher role.
- Final expanded PostgreSQL runner: **498 passed / 42 SQLite deselected**, zero
  failures/errors/skips, 82.19 seconds, PostgreSQL 17.11. The count also includes
  pure migration/verifier/broker-policy checks, not 498 network-delivery tests.
- Broader authentication/authorization/evidence/review/disclosure regression:
  **374 passed / 1 failed**, zero errors/skips, 717.402 seconds. The single
  test still expected 200 for an operator with an unconfigured broker. Its updated
  contract first requires sanitized 503 and then an explicit controlled receipt;
  both operator cases passed in the final 49-test run. The broad run is retained
  honestly rather than relabeled green or repeated after a fixture-only change.
- Ruff over civictrace/apps/api/scripts/tests/migrations, strict mypy (101 source
  files), OpenAPI drift and whitespace checks passed. All **30 Riverside files**
  remain hash-identical, with no SQLite companions. Frozen 0015, its ownership
  contract and 0016 were unchanged.

Evidence is in chat work queue-before.xml, queue-regression-final.xml,
queue-final-targeted.xml, queue-security-regression.xml and the owned cluster's
postgres-acceptance.xml. Test selections overlap; these counts are not summed.

## Acceptance still open / next stage

Redis tests use real Dramatiq producer semantics with a stub network transport;
no Redis server was available on this host. Actual Redis acknowledgement, outage,
persistence loss, TLS/ACLs and multi-service restart acceptance remain unexecuted.
The dispatcher role and database state transitions were actually exercised on
restricted PostgreSQL. These are distinct claims.

The next P2 work is operational recovery: the historical portable drill copies an
object store but only restores/verifies the export artifact. A database/object
restore needs actual row-to-object, RLS, audit-chain and export evidence before a
broader recovery claim. Production PITR/object versioning/KMS, real OIDC/shared
session infrastructure, deployment, 27 actual Linux containment probes and
independent review remain separate requirements. P3 benchmark/model improvements
follow the operational work. No push, merge, deployment or real review/export of
Riverside data occurred.
