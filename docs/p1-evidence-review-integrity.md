# P1 — evidence, reconciliation and exact-review integrity

## Implementation and requirements

Model role used: explicitly selected GPT-6.1 Sol implementation/integration
workflow. No Kimi/Gemini independent-review certification is claimed.

ADR 023 records the implementation decisions. The focused requirements are
CASE-04/05/06, EVT-03, REC-01–07, REV-04–06/09 and the EXP-01/06 review-approval
boundary. AI and caller flags propose data; authenticated human commands bind
evidence; deterministic software validates arithmetic and current authority.

- Durable exact-value verification records bind the source hash, processing run,
  region/cell, original/confirmed value, accepted correction, authenticated actor,
  visual confirmation, reason and UTC timestamp. Records and their audit/outbox
  event are atomic; identical replay creates no duplicate event.
- Control decisions require the current claim version, input role, exact target
  and explicit applicability dimensions. Matching target/run/scope provenance is
  rechecked for each controlled input; historical labels alone are insufficient.
- Every supplied arithmetic input, including optional adjustments, needs current
  durable verification for a complete result. Ad-hoc conversion reviewer/authority
  strings cannot establish approved rules. Reverification appends a computation;
  older runs and immutable input/output/digest history are retained.
- Canonical `review-material-v1` covers claim/version, requirements/coverage,
  policy, evidence and exact targets, controls, computation provenance, relevant
  corrections/disputes/alternatives, corpus/processing and disclosure state.
  Material changes revoke active and decided authority, preserving decisions.
- Challenge approval requires the configured number of distinct, currently
  eligible, unconflicted reviewers on the same current material. Authors/editors
  and material contributors cannot independently challenge their own work.
  Resolving a dispute is not challenge approval. Export request/approval/build
  consume current review eligibility; disclosure approval cannot replace it.
- The UI records and explicitly selects durable verification IDs, provides exact
  control forms for both quantity inputs, and displays server-owned provisional,
  legacy, freshness and quorum information without optimistic approval.

## API contract

The generated contract remains `packages/api-client/openapi.json`; FastAPI is its
source. All paths below are under `/api/v1`, with explicit workspace/case scope
and the existing authenticated case-capability checks.

### Value verification

`POST /cases/{case_id}/evidence-verifications?workspace_id={workspace_id}`
requires an active `review` capability. The strict request rejects extra fields,
including submitted reviewer/time fields:

```json
{
  "source_version_id": "<authorized-version-id>",
  "target_type": "region",
  "target_id": "<exact-region-id>",
  "confirmed_value": "1200 m",
  "reason": "Inspected this exact quantity against the rendered original",
  "visually_verified": true
}
```

`target_type` is `region` or `table_cell`; optional
`correction_annotation_id` must name the current accepted correction on that
exact region. Values must match extraction or that correction. Low confidence
requires explicit visual confirmation. A 201 response includes the server-owned
ID, reviewer/time, provenance, `current` and any `unmet_reason`. Identical replay
returns the same record, not another audit event.

`GET` at the same path requires source-read capability and supports optional
`source_version_id`, `target_type`, `target_id` filters. It returns scoped
`items` with current/stale eligibility. Browsing a record does not confirm it.

Examples of Problem Details codes: `invalid_target`, `verification_value_mismatch`,
`correction_target_mismatch`, `visual_verification_required` (422),
`stale_verification` / `state_conflict` (409), and `integrity_schema_required`
(503). Authorization errors do not create records or audit entries.

### Existing commands tightened

- Reconciliation inputs accept `verification_id`; reviewer/state/run/control
  provenance is resolved on the server. Caller enum/name/checkbox alone remains
  provisional. DTO `recorded_state` preserves history; effective `state` and
  `integrity_problems` expose stale or unbound recorded-complete results.
- Controlling decisions accept current `claim_version_id`, exact
  `selected_target`, role and dimensions. Omitting the version derives only the
  current scoped version; explicit old/foreign versions fail. Reasons are human
  decisions, not substitutes for exact evidence or applicability.
- Low-confidence link confirmation requires both a current durable visual-value
  `verification_id` and explicit `visual_verified: true`.
- Full readiness returns preparation gates plus top-level `material_digest`,
  `snapshot_id`, policy and `quorum` (`required`, `eligible`, reviewer IDs).
  Freshness additionally returns actual `fresh`, `reasons` and snapshot status.
  Readiness for preparation is distinct from approval eligibility.
- Invalid workflow preparation returns 422 `transition_blocked`. Duplicate
  challenge decisions and competing state changes return 409 rather than
  silently adding quorum or replacing an approver.

## Database and migration

`0013_evidence_review_integrity`, following `0012_phase11_export`, adds only
`evidence_value_verifications` and `integrity_bindings`, their constraints/indexes
and append-only/scope triggers. Existing columns, originals, computations and
decisions are not backfilled, replaced or promoted.

The historical Alembic environment is not repaired by this change. The explicit
runner executes only the frozen additive revision and does not stamp the legacy
chain. Inspect the database and establish a verified independent backup before
separately authorizing any existing-database apply:

```powershell
# Default is check-only. This does not authorize or perform an upgrade.
& ".venv-local\Scripts\python.exe" scripts/migrate_p1_integrity.py --database-url "sqlite:///<existing-disposable-db>"
```

Apply requires both `--apply` and `--backup <verified-existing-backup>` and is
tested only on disposable data here. Partial/existing sidecars fail closed, rather
than being certified by table presence. New disposable databases use registered
ORM metadata, including the same immutable triggers.

**Riverside has not been migrated.** Source/manual/provisional reads work without
the sidecars; new trust-establishing actions return a clear missing-schema error.

## Verification record

Run from the repository root, except npm commands which run in `apps/web`.
The initial P1 implementation used existing dependencies; the
[frontend lint follow-up](p1-frontend-lint-verification.md) adds the matching
development-only ESLint toolchain. No deployment or original-data migration was
performed.

| Command | Executed result |
|---|---|
| `.venv-local\Scripts\python.exe -m pytest -q --tb=short --show-capture=no` | 599 passed, 1 skipped (PostgreSQL RLS requires `TEST_POSTGRES=1`); 796.69 s |
| `python -m pytest -q tests/test_p1_evidence_verification.py tests/test_p1_readonly.py --tb=short --show-capture=no` | 60 passed after final audit-reason/readonly-verifier integration fix |
| `python -m mypy civictrace apps/api` | Passed, 80 source files |
| `python -m ruff check civictrace apps/api scripts tests` | Passed |
| `python -m ruff format --check civictrace apps/api scripts tests` | Passed after formatting |
| `npm test -- --pool=forks --poolOptions.forks.singleFork` | 196 passed across 25 test files after lint follow-up; initial P1 run had 195 |
| `npm run typecheck -- --incremental false` | Passed |
| `npm run build` | Passed: Next.js production compilation, TypeScript and static generation |
| `npm run lint` | Tooling restored; exits 1 for 16 pre-existing errors / 10 warnings outside P1. Strict lint on all 14 P1/config source files passes with 0 errors / 0 warnings. See follow-up ledger. |
| `python scripts/export_openapi.py --out packages/api-client/openapi.json --check` | Passed |
| `python scripts/check_migrations.py` | Passed its existing migration-file presence check; not a runtime migration proof |
| `python scripts/security.py` | Wrapper passed locally; Trivy/Semgrep/Gitleaks unavailable, not executed; no full scanner/SBOM certification |
| `python scripts/verify_p1_readonly.py --root .` | Passed: 38 GET checks, all 30 protected files/directories inventory unchanged |
| `python scripts/p1-browser.py` | 1 integrated real-backend Chromium journey passed; loopback services stopped and ports 3000/8000 free |

The full backend result preceded the final addition of the verification reason to
the new audit event. The affected verification/readonly suites were rerun after
that fix; the full suite was not needlessly repeated. Model evaluation was not
run: this change does not introduce model behavior or retrieval changes.

The opt-in real browser command is
`.venv-local\Scripts\python.exe scripts/p1-browser.py`. Its one integrated
Chromium journey uses a newly created SQLite/store and two actual native PDFs,
explicit human UI verifications, both exact control roles, complete/replayable
60 m arithmetic and blocked incomplete review. Results and traces are retained
under the printed temporary directory; runner-owned services are stopped in
`finally`. See `apps/web/e2e/p1/README.md` for scope and reproducibility.
The passing run retained evidence in
`C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\p1-browser-n6to088k`, including
`playwright-results.json`, traces/screenshots and `teardown.json`.

The live test found a missing reason on the new verification audit event; the
reason is now stored both on the audit record and in its hashed `after` payload,
and the focused unit test asserts both. An incorrect test expectation for the
existing `transition_blocked` preparation code was corrected to the actual
contract, retaining the 422/no-snapshot/no-quorum-change assertions.

## Riverside preservation

The verifier uses SQLite `mode=ro&immutable=1`, `query_only` and a denying SQL
authorizer; existing journals/WALs are refused. It uses an existing principal
without auto-provisioning, a read-only store and in-process GETs, with before/after
SHA-256 inventories. No services or existing database writes are required.

- Five native synthetic PDFs, six pages, 123 regions, five tables and 97 cells.
- Nine proposed links; five provisional computations; no challenge approvals or
  exports. Two retained development dispositions (source-control request and an
  unresolved alternative) remain history, not independent human approval.
- P1 sidecars remain absent; value-verification read returns the expected 503;
  readiness is blocked, no material authority/quorum invented.
- All 30 protected files remain byte-identical across the check, including the
  database, store, state JSON and generated PDFs. Inventory roots:

| Protected path | Inventory SHA-256 |
|---|---|
| `var/local/civictrace.db` | `f932ac2360da8d7c8cd1d72dfc791c5dcd3c37465b7be788a5f30f9350ca5b03` |
| `var/local/store/` | `76e4689fab3b4a41c02d7dd2936ddf24ddb52c2064706fadd91590dc9b7d2b21` |
| `var/local/investigation-demo/state.json` | `cca57c9484e569d0336bc3b62a95117161922b43a8370e9491e67ac6920a6c5e` |
| `fixtures/demo/riverside-2024/generated/` | `c32dc997230153e39604579970c71fb593e084f7bf38b1b7dc212560c7a9f4c2` |

These are inventory digests (relative paths and content digests), not plain file
hashes. Original PDF content hashes are checked independently by the verifier.

## Remaining verification boundaries

PostgreSQL runtime migration/triggers/concurrency/RLS, real production OIDC,
external scanner gates, complete export redaction/signature verification, worker
isolation and model evaluation remain unverified by P1. Frontend ESLint now runs
and P1's scope passes strict lint; full-project lint still reports separately
classified pre-existing violations. See
[frontend lint verification](p1-frontend-lint-verification.md) for exact package
changes, intentional reset exceptions and remaining debt. Broad audit findings
are not closed by these focused repairs.

Work is retained uncommitted on `p1/evidence-review-integrity`, based on checkpoint
`9dcff5858efc49296db5381ef94c40620993858c`. No commit, push, merge, database upgrade
or deployment is included.

## Exact changed-file manifest

Paths are relative to the repository root. Existing runtime data is absent;
the web dependency lockfile changes only for the lint follow-up.

```text
apps/api/errors.py
apps/api/main.py
apps/api/readiness.py
apps/api/routers_claims.py
apps/api/routers_control.py
apps/api/routers_reconcile.py
apps/api/routers_review.py
apps/api/routers_verification.py
apps/web/app/cases/[id]/challenge/page.test.tsx
apps/web/app/cases/[id]/challenge/page.tsx
apps/web/app/cases/[id]/claims/[claimId]/page.test.tsx
apps/web/app/cases/[id]/claims/[claimId]/page.tsx
apps/web/app/cases/[id]/reconcile/page.test.tsx
apps/web/app/cases/[id]/reconcile/page.tsx
apps/web/components/EvidenceValueVerification.test.tsx
apps/web/components/EvidenceValueVerification.tsx
apps/web/components/ExactControlSelection.test.tsx
apps/web/components/ExactControlSelection.tsx
apps/web/components/ReviewMaterialStatus.tsx
apps/web/eslint.config.mjs
apps/web/e2e/p1/README.md
apps/web/e2e/p1/integrity.journey.ts
apps/web/package.json
apps/web/package-lock.json
apps/web/playwright.p1.config.ts
civictrace/application/cases.py
civictrace/application/claims.py
civictrace/application/control.py
civictrace/application/evidence_verification.py
civictrace/application/export.py
civictrace/application/ingest.py
civictrace/application/integrity.py
civictrace/application/processing.py
civictrace/application/reconcile.py
civictrace/application/review.py
civictrace/domain/integrity.py
civictrace/infrastructure/extract.py
civictrace/infrastructure/models_integrity.py
docs/adr/023-evidence-review-integrity.md
docs/p1-evidence-review-integrity.md
docs/p1-frontend-lint-verification.md
docs/threat-model/threat-model.md
docs/traceability.md
migrations/versions/0013_evidence_review_integrity.py
packages/api-client/openapi.json
scripts/demo.py
scripts/local_dev.py
scripts/migrate_p1_integrity.py
scripts/p1-browser.py
scripts/verify_p1_readonly.py
tests/evidence_fixtures.py
tests/test_p1_control_integrity.py
tests/test_p1_evidence_verification.py
tests/test_p1_integrity_migration.py
tests/test_p1_readonly.py
tests/test_p1_review_integrity.py
tests/test_phase10_review.py
tests/test_phase11_export.py
tests/test_phase12_canonical.py
tests/test_phase12_ops.py
tests/test_phase4_claims.py
tests/test_phase7_control.py
tests/test_phase8_reconcile.py
```
