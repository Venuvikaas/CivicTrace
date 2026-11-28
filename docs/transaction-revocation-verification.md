# P1 transaction, concurrency and revocation — stage 1

Date: 10 November 2026. Parent: `f8efe98`; branch:
`p1/transaction-revocation-hardening`.

Codex performed implementation and self-review under the Sol handoff from
“Research UI Vibecoding.” Independent security certification is not claimed.

## Defects reproduced and repaired

Independent file-SQLite and restricted PostgreSQL sessions reproduced stale case
and claim overwrites, two successful edits with the same expected case version,
and partial case/membership changes becoming committable after an audit exception.
The initial 14-case run reported 12 failures/2 passes; two of those failures were
an incomplete synthetic claim fixture. After correcting that fixture, both claim
overwrite tests also reproduced the real defect.

`application.transactions.lock_workspace` now takes the existing workspace write
guard without an implicit pre-lock flush. After a wait, clean cached ORM objects
expire so commands reload current state before checking aggregate versions.
Pending changes belonging to an enclosing command are preserved. Actual capability
checks still precede and follow the serialization boundary.

Case/workspace creation, case edits and membership changes roll back on every
failure. Case edits lock before inspecting `version_no`. Previously unguarded
records-request, assignment/comment, contract/document/clause, upload-byte/session,
job-cancellation/retry and diagnostic commands now use the existing guarded
command contract. Pack/recipe seeding uses its existing workspace capability with
the same serialization/rollback discipline. Existing P1 guards share the freshness
repair. Case HTTP errors expose controlled conflict/denial codes, preserving the
existing If-Match conflict response and current-version information.

No database migration, new schema/API payload, role-capability change, human
approval, historical backfill or Riverside mutation was introduced.

## Revocation ordering

The application workspace guard is the ordering boundary. If revocation commits
before a waiting writer acquires it, the writer rechecks authority and is denied
without an authoritative write/audit. A writer already holding the guard may
commit first; the revoker follows it, and later writes are denied. Tests observe
actual database lock attempts with events, not timing sleeps. This does not claim
instant recall of delivered bytes, serializability of every historical adapter,
or control over privileged out-of-band database administration.

This follows PostgreSQL’s documented
[Read Committed locking behavior](https://www.postgresql.org/docs/17/transaction-iso.html)
and accounts for SQLAlchemy’s
[identity-map refresh/expiration behavior](https://docs.sqlalchemy.org/en/20/orm/session_state_management.html#refreshing-expiring).

## Executed checks

- New independent-session suite: **20 passed**, zero failures/errors/skips;
  ten scenarios each on file SQLite and actual restricted PostgreSQL 17.11.
  Coverage includes stale case/claim versions, parallel edits, three audit-failure
  operations, failed workspace bootstrap, reused-session revocation, and both
  real waiting-writer/revoker orders.
- Existing PostgreSQL acceptance before extending the runner: **428 passed**,
  zero failures/skips. This covers real migrations, RLS, scope/pool behavior,
  history/ownership, API workflow and bound worker execution.
- Broader affected regression: **333 passed / 10 failed / zero errors/skips**.
  An isolated source-only `f8efe98` checkout reproduced the **identical ten failing
  tests** (25 passed/10 failed in the three affected legacy files). These are
  existing Phase 4/7/8 fixture/expectation gaps involving explicit proof, scoped
  controlling decisions, current visual checks and a malformed table fixture.
  They are tracked debt, not passing gates. No assertion was weakened to hide them.
- Ruff, format, mypy (98 source files), OpenAPI drift and Git whitespace checks
  passed at the implementation checkpoint. Final runner/race additions are checked
  again before commit.

Final standard PostgreSQL runner: **438 passed / 10 SQLite cases deselected /
zero failures, errors or skips**, 46.88 seconds. These comprise the existing 428
acceptance cases plus the ten actual PostgreSQL transaction scenarios.

The standard `scripts/run_postgres_tests.py` now includes the new transaction
suite, with its SQLite parameterization deselected. Missing runtime still blocks
the runner; a skip cannot count as PostgreSQL evidence.

Disposable runtime: PostgreSQL 17.11, owned root
`%LOCALAPPDATA%\Temp\opencode\civictrace-pg-test-qqg2n0or`, loopback port 58882.
Tests create separate owned `ct_test_*` databases. No shared/production cluster is
used and no credentials are copied into the repository or reports.

Chat-workspace evidence: `transaction-before.xml`, `transaction-claim-before-tmp`,
`transaction-order-final.xml`, `transaction-regression.xml`,
`transaction-baseline-owned.xml`, `transaction-baseline-comparison.json`.
The first restricted baseline launch stalled and was stopped by its unique owned
process arguments; its rerun is the executed baseline evidence above.

## Remaining work

Audit metadata/hash/ordering hardening is the next part of this milestone.
The ten legacy workflow failures require a separate explicit fixture repair;
full-release acceptance remains open. Production identity/deployment integration,
Linux containment acceptance (previous 27 skipped probes), development-tool
vulnerabilities and global frontend lint debt remain outstanding. No model-quality
evaluation, independent-model review, push, merge or deployment is claimed.
