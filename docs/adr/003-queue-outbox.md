# ADR 003 — Redis 7.4 + Dramatiq queue; Redis never authoritative

**Implementation decision:** Redis is delivery/cache only. API transactions
create the job row + outbox event; dispatcher publishes; worker locks the DB
job row (lease, idempotency key). Sweeper republishes pending outbox rows and
stale leases so Redis loss delays but never loses workflow state.

Alternative: Celery/RabbitMQ, Temporal (rejected Phase 0: heavier ops for
bounded pipelines). Reversal path: swap broker behind dispatcher port.
