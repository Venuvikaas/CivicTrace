# P1 audit context and append integrity — stage 2

Date: 10 November 2026. Parent `bbbfbd1`; branch `p1/audit-context-integrity`.
Codex implemented and self-reviewed this checkpoint under the Sol handoff from
“Research UI Vibecoding.” Independent security certification is not claimed.

## Reproduced defects and behavior

The historical hash excluded event ID, case, reason, request and trace metadata.
The verifier also accepted a foreign workspace if a caller recomputed its hash;
timestamp/UUID ordering could fork history under a clock rollback or tie.
New audit events put an exact, reserved `audit-context-v2` envelope in the hashed
payload. The verifier checks its agreement with all five external metadata fields,
workspace membership, links, canonical hashes and strictly increasing new-event
timestamps. Malformed input produces a failed verdict. Historical v1 events remain
readable with an explicit unbound-context count; strict verification can reject
them. This is detection of tampering, not a claim of authenticity against an
administrator able to rewrite all history and its trust anchor.

Append uses the logical graph head rather than wall-clock/UUID ordering. SQLite
uses a UTC monotonic floor and rejects multiple/no tips on nonempty history.
PostgreSQL issues the next hash position and timestamp under the existing workspace
lock. Its private transaction/backend-bound scope grant stores a single-use append
position; the insert trigger checks and consumes it. A runtime caller cannot choose
a far-future timestamp or replay a position after rollback. Request correlation
is bounded/validated before persistence; the reviewer reason is fully hash-bound.
Audit and outbox remain in the caller's transaction.

## Database and compatibility

Forward migration 0016 adds two owner-private context-grant columns, two unique
audit-chain indexes, scope-checked position issuance and stricter audit triggers.
Runtime requires contract 16 and fails closed on an older security contract.
Preflight refuses invalid hashes/context, forks and disconnected/cyclic history;
failure leaves both rows and migration ledger unchanged. It never repairs history.
Valid historical rows survive unchanged. Frozen migration 0015 and its ownership
inventory are byte-for-byte unchanged. The runner recognizes LF/CRLF fingerprints
of that same frozen source, while changed content is refused. New migration
fingerprints normalize platform line endings.

Only owned disposable PostgreSQL 17.11 databases were migrated. Riverside and
shared/production databases were not migrated or processed. The owner-private
grant table remains inaccessible to runtime; role/capability and human-review
requirements are retained. The envelope is additive to audit output; no OpenAPI
change or new user authority is introduced.

## Executed evidence

- Final standard PostgreSQL gate: **461 passed, zero failures/errors/skips**,
  54.65 seconds, with **20 SQLite cases deselected**. The gate includes real
  restricted-role SQL/migrations, API/worker isolation, transaction races, audit
  attacks and pure verifier checks. Counts are not all SQL-only tests.
- Broader P1 evidence/control/review/read-only, authentication/workspace/worker
  authorization and processing-boundary regression: **326 passed**, zero failures.
- Separate SQLite/pure audit selection: **34 passed**, 22 PostgreSQL cases
  deselected at that run. Later additions are PostgreSQL-specific.
- Migration refusal probes cover canonical hash corruption, a fork and a
  correctly hashed but invalid context. Valid old history survives upgrade.
- Ruff/format, strict mypy, migration/OpenAPI checks and whitespace checks run
  before checkpoint. Protected local corpus/database hashes are rechecked.

Evidence lives in this chat's work directory (`audit-*.xml`) and the owned cluster's
`postgres-acceptance.xml`. No secrets are copied into reports or source control.
Initial red tests and intermediate migration/fixture failures were repaired and
rerun; they are not described as passing evidence.

## Remaining gates

Nested public command commits during AI acceptance are the next transaction slice.
The ten legacy Phase 4/7/8 fixture/expectation failures reproduced at the parent
baseline remain tracked; full-release acceptance stays open. Production identity
and deployment integration, actual Linux containment (27 previously skipped
probes), independent review, development dependency/lint debt and real-model
evaluation are separate gates. No push, merge, deployment or production-readiness
claim is made by this checkpoint.
