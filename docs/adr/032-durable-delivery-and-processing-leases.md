# ADR 032 — Acknowledged delivery and fenced, bounded processing

Date: 10 November 2026. Supplements ADR003/025/026/027/028/029/030.

## Problem and decision

The HTTP maintenance hook previously acknowledged an in-memory list append as
publication, and prepared parser jobs had no expiring lease. Both defects were
reproduced independently on file SQLite and actual restricted PostgreSQL. Redis
loss after acknowledgement could also strand queued jobs. Repeated process deaths
and the older run-retry path could exceed the persisted native attempt budget.

Publication now requires a typed receipt binding the exact outbox event to a
broker message ID. The bounded transaction marks at most 20 rows published after
acknowledgements; failure rolls the batch back. A crash after broker acknowledgement
and before SQL commit can redeliver. This is at-least-once delivery. Message IDs
do not promise Redis deduplication or exactly-once execution.

Authenticated finalize/job-retry/run-retry commands create explicit processing-job
envelopes alongside their audit event. The job ID is also inside the hashed audit
payload. Dispatch checks persisted workspace/case relationships. Queue messages
carry only a job ID; the consumer re-derives identity, source bytes and current
permission from the existing server-written binding. Legacy payloads gain no new
authority. Non-processing notifications use a bounded Redis stream; that stream
is expendable delivery metadata, never the audit record.

The dedicated dispatcher holds only the existing ct_maintenance login. Its narrow
column grants suffice; no schema, RLS, grant issuer or frozen migration changes
are needed. PostgreSQL publishers use SKIP LOCKED. Development SQLite can duplicate
publication between dispatchers; consumer idempotency remains authoritative.

Parser preparation commits a generation-owned lease lasting the 20-second native
wall bound plus 60 seconds of import grace. Native execution retains no workspace
or job row lock. Result/failure import reacquires workspace and job locks and checks
current permission, state and generation. Maintenance atomically requeues expired
running jobs and rearms their explicit envelopes. A canceled/completed job cannot
be overwritten by a stale recovery selection or parser failure.

An acknowledged job still queued after 60 seconds can be rearmed with delivery
backoff of 60/120/240/480/900 seconds, capped at 900. These queued delivery leases
do not consume native attempts or replace authorization. New native generations
cannot exceed max_attempts; exhaustion records a terminal failed job and an audit
event, without rewriting historical runs. Explicit retry cannot replace a running
generation. Completion, failure and either cancellation command clear the lease.

## Failure boundaries

The consumer and dispatcher are separate entry points. Missing/invalid broker or
database settings fail startup; no schema initialization or in-memory/no-op broker
fallback exists. Production Redis requires rediss; development/test plaintext is
limited to local compose/loopback hosts. URL query overrides are refused. Network
timeouts/retries are bounded and raw connection exceptions stay out of responses.

Automatic recovery covers new, bound, finite-lease jobs. It does not backfill old
NULL leases or manufacture identity bindings. A historical run can remain recorded
as running after a worker dies; authoritative job state/generation governs recovery.
Changing those historical records requires a separate provenance-aware procedure.

## Evidence and limits

21 November follow-up: the [actual local service record](../verification/real-service-recovery-2026-11-21.md)
now measures 9 real Redis/PostgreSQL process cases, 428 SQL role/RLS checks and
27 strict containment probes. All pass without skips. Production TLS/ACLs, real
identity/session services, HA/recovery infrastructure and independent review remain
separate gates. The original implementation evidence below is historical.

See queue-delivery-verification.md and the queue-delivery runbook. Actual PostgreSQL
tests exercise restricted maintenance/runtime/identity separation. Redis transport
tests use real Dramatiq producer code with an explicit stub transport. They are
not proof of real Redis delivery, outage persistence, TLS/ACLs, deployment or Linux
containment. Those operational acceptance gates and independent review stay open.
No Riverside processing, database conversion or human evidence approval occurs.
