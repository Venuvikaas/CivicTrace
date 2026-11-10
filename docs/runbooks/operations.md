# Runbook: operations (Phase 12)

## Observability (`GET /api/v1/metrics`)

Unauthenticated JSON endpoint (same posture as the health endpoints):
per-(method, route, status) counters plus latency sums, held in process
memory behind a lock. Counters reset on process restart and are never
persisted; they exist for operator visibility, not for billing or SLO
accounting. Unmatched (404) request paths are normalized to the constant
label `unmatched` so arbitrary URLs cannot create unbounded metric keys.

Explicitly out of scope: distributed tracing. `trace_id` fields stay
unpopulated and no OTel SDK is wired.

## Canonical demo

1. `make demo` — core profile (manual workflow, no AI services required).
2. `make clean-room-demo` — core profile, then ai profile (semantic +
   proposals + visual gate). Both must print `PASS`.
3. `make verify-package PACKAGE=build/canonical.zip` — offline verification.

## Load probe (`make load-test`)

Runs 20 upload + retrieval + viewer iterations locally and writes
`build/load.json`. Gates: zero failures, retrieval p95 < 2000 ms, upload
finalize p95 < 2000 ms (see `evals/gates.yaml`). Record hardware and dataset
size alongside the JSON; do not claim unmeasured scale.

## Chaos drill (`make chaos-test`)

Injects worker-kill cancel/rerun, idempotent re-finalize, model-outage
degradation, partial-OCR citability and export fail-closed; writes
`build/chaos.json`. All five scenarios must pass: no original/state loss,
no duplicate effects, no fabricated completion.

## Durable queue recovery (P2)

The dedicated dispatcher, explicit receipts, finite parser leases and bounded
redelivery/attempt policy are defined in [queue delivery](queue-delivery.md),
ADR032 and the queue verification ledger. The old in-memory publication hook is
removed. Actual Redis outage and deployment acceptance remain unexecuted.

## Backup and recovery (`make backup-restore-drill`)

The portable drill restores a verified package and an explicitly selected store
into fresh targets; it preserves its source files. Omitting the store yields only
export-artifact evidence. It no longer selects a runtime/default store or deletes
the input package. On Windows, synthetic demo rebuilding requires explicit
`--unsafe-synthetic-fixtures`; strict processing does not fall back automatically.

The separate guarded PostgreSQL drill actually restores synthetic rows and
objects, verifies audit chains and signed exports, and checks the restored runtime
RLS/command boundary. See [restore procedures](restore-drills.md), ADR033 and the
operational restore verification ledger. Same-cluster logical recovery does not
establish production PITR/S3/KMS readiness.

Production procedure (operator):

1. PostgreSQL PITR enabled; object versioning/Object Lock on; signing keys
   backed up under KMS policy, never in images.
2. Quarterly restore drill: restore rows + objects, then prove restored
   row-to-object hashes, RLS checks, audit-chain verification and
   `make verify-package` success. Record the drill transcript.
3. Redis is never restored as authoritative state; the outbox/sweeper
   repopulates jobs after restart.

## Model rollout / rollback

1. Register exact weight digest, tokenizer revision, quantization, runtime,
   prompt and schema versions before activation.
2. Benchmark against the frozen baseline first; promote only if Recall@K
   improves without breaching latency, auth-leak or slice-floor gates.
3. Rollback re-activates the prior registry entry; embeddings are versioned
   by content hash + model revision and never overwritten in place.

## Key rotation

1. Generate a new Ed25519 deployment key; register its public key with a new
   key ID alongside (not replacing) the old one.
2. New packages sign with the new key; old packages keep verifying under
   the old key ID. Retire the old private key only after its packages expire
   per retention policy.

## Incident response

1. Preserve evidence: freeze affected case snapshot, export audit excerpt,
   snapshot object store prefixes before any delete.
2. Diagnose via trace/correlation IDs; safe retries only through idempotent
   commands (finalize, job retry, export build).
3. Never delete provenance to "fix" state — append corrections/retractions.
4. File a follow-up correction export linking the affected package ID/hash.
