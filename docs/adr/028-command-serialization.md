# ADR 028 — command serialization, fresh aggregates and revocation ordering

Extends ADR 009/023/025/026. Scope: existing workspace-serialized application
commands; SQLite manual mode and the restricted PostgreSQL runtime. No schema
change and no independent security certification.

## Decision

Acquire the shared workspace write guard before flushing command changes or
reading state used for optimistic-version/authority decisions. Invalidate clean
ORM identity-map entries after acquiring the guard so `expire_on_commit=False`
cannot preserve an obsolete aggregate across commits or lock waits. Preserve
pending enclosing-command changes. Recheck persisted capabilities after the wait.

Every covered public command rolls back its entire transaction on exceptions,
including errors raised after flush by the audit/outbox path. Public success paths
retain their existing single commit. Processing’s intentional prepare/execute/
import transaction boundaries are retained; no workspace lock is added around
untrusted parser execution.

Application revocation and writes use the same ordering boundary. A revocation
that commits first blocks the waiting writer. A writer holding the guard may
finish before a waiting revocation; later writes are denied. Do not describe this
as instantaneous revocation of already-served data or universal linearizability
of unguarded/privileged external writers.

## Compatibility and verification

Existing If-Match/version-conflict behavior, capability matrices, human-review
gates, parser policy, schema and historical data remain authoritative. New tests
use independent connections on file SQLite and actual restricted PostgreSQL,
explicit barriers/database execution events, and bounded waits. Both race orders
and caught-error-then-commit behavior are asserted. The standard PostgreSQL gate
includes these tests; SQLite results and deselections are reported separately.

See [stage verification](../transaction-revocation-verification.md). Wider audit
content integrity, old fixture debt, identity integration, Linux runtime acceptance
and production rollout remain separate gates.
