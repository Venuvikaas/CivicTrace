# P1 nested-command atomicity and workflow compatibility — stage 3

Date: 10 November 2026. Parent `550c3e4`; branch `p1/nested-command-atomicity`.
Codex implementation and self-review under the Sol handoff; no independent
security certification is claimed.

## Defect and repair

Both file SQLite and restricted PostgreSQL reproduced three failures: two nested
case edits survived a late parent exception, an AI acceptance audit failure left
a newly committed draft claim behind, and successful acceptance committed twice.
After correcting an initial test-only outbox counting mistake, all six probes
failed for those actual defects on the unchanged implementation.

Existing guarded commands now share a session-local command transaction. A child
command flushes, retaining the parent's lock and transaction; the outer command
owns the existing explicit commit. A child error rolls back and aborts the entire
operation even if its parent catches the error. A later explicitly reauthorized
operation can reuse the session. Database conflicts retain their controlled 409
behavior. There are no implicit retries, Session monkeypatches, savepoint commits
or new human permissions.

The change covers established case/workspace, claim, control, value-verification,
review, disclosure/export, ingestion and correction command boundaries. Existing
private computation/export helpers join their caller. Native processing's deliberate
prepare/execute/import transactions are unchanged: no lock is held across parser
execution. This is a contract for these guarded synchronous commands, not a claim
that arbitrary raw Session commits, external file effects, or legacy unguarded
background helpers have become universally atomic.

## Compatibility fixture repairs

The broader run found one manual Phase 9 fixture failing for missing durable visual
proof. An isolated `f8efe98` source checkout reproduced it. Together with the ten
previously reproduced Phase 4/7/8 failures, these are now repaired in test fixtures
through the existing public review APIs. Synthetic low-confidence sources obtain
exact target-bound visual proofs; link confirmation also records explicit visual
intent. Supersession/control fixtures preserve reviewed provenance. An amount-table
fixture now uses additional rows instead of drawing extra columns outside its
612-point page. Investigator confirmation still returns 403. No product gate,
expected denial or approval requirement was weakened.

## Executed checks

- Focused nested, concurrency, audit and migration suite: **65 passed** on file
  SQLite, restricted actual PostgreSQL and pure verifier/migration checks.
- Expanded standard PostgreSQL gate: **467 passed**, **26 SQLite deselected**,
  zero failures/errors/skips, 63.84 seconds. This includes the six new PostgreSQL
  nested-command scenarios. Pure checks are included in the count.
- Broad affected security/authorization/processing/AI/review/export regression:
  **783 passed / 1 failed**, zero errors/skips, 1056.95 seconds. The one failure
  was the Phase 9 baseline fixture above; no new application failure was observed.
- Final repaired Phase 4/7/8 plus the failed Phase 9 journey: **36 passed**, zero
  failures/errors/skips, 71.61 seconds. This closes all eleven reproduced fixture
  failures. The broad 784-case run was not unnecessarily repeated after test-only
  fixture changes; its original result remains explicit.
- Ruff/format, strict mypy (98 source files), OpenAPI drift and whitespace checks
  passed. All **30 protected Riverside files** remained hash-identical, without
  SQLite companions. Frozen 0015/ownership files remain unchanged.

Evidence: chat work files `nested-before-repaired.xml`, `nested-focused.xml`,
`nested-regression.xml`, `nested-baseline-phase9.xml`, `workflow-fixtures-final.xml`
and the disposable cluster's `postgres-acceptance.xml`. Intermediate fixture field/
visual-intent errors were corrected and rerun, not counted as passing evidence.

## Remaining roadmap

The transaction/concurrency/revocation/audit implementation slice is checkpointed
locally. Production identity/session and deployment configuration are next, with
provider-neutral OIDC selected by the user. Actual Linux containment acceptance,
external identity/hosting integration, independent review and final release
regression remain open. P2 queue/operations and P3 optimization/model work follow.
No schema/API payload change, Riverside migration/reprocessing, real approval,
push, merge, deployment or production-readiness claim accompanies this checkpoint.
