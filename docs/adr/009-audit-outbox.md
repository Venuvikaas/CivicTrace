# ADR 009 — Audit/outbox: commands in transactions, hash-chained audit

**Implementation decision:** durable state transitions are application-layer
commands in DB transactions: authorize-before-load, optimistic concurrency
(`ETag`/`If-Match`, `version_no`), mutate via SQLAlchemy repos + Alembic
migrations, emit audit via transactional outbox. AuditEvent is append-only,
hash-chained per workspace partition, with a consistency checker. Controllers/
workers/model adapters never mutate domain tables directly.

Alternative: log-table triggers only (rejected: bypasses authorization +
concurrency semantics).
