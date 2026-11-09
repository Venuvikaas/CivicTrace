# P1 PostgreSQL runtime, migration and tenant isolation — verification

## Checkpoint, model role and requirements

- Date: 2026-11-09; repository `Venuvikaas/CivicTrace`.
- Started with a clean checkout/index at
  `b5192e854506f5cc98abd4bb27c45d1017723743`, the authentication/workspace
  isolation checkpoint. Working branch: `p1/postgresql-rls-integrity`; HEAD is
  unchanged. This milestone is uncommitted and unstaged.
- GPT-6.1 Sol performed the explicitly authorized architecture, implementation,
  integration and critical self-review. This is **not independent-model or external
  security certification**, a production deployment or a complete Phase 12 rerun.
- Scope: the SEC-01/02/05/09/11/12 persistence/isolation slice in traceability;
  EXECUTION.md's trusted transaction-local identity, Phase 1 application/RLS,
  direct-SQL isolation and audit/outbox requirements; ADR002/005/009/023–026.
  Existing exact evidence verification, current controls, independent human review,
  disclosure and signed-export boundaries remain authoritative.

ADR026 defines the decision and trust boundaries. The exhaustive table inventory is
`docs/postgresql-rls-inventory.md`; reproducible setup, migration and recovery are
in `docs/runbooks/disposable-postgresql.md`.

## Actual runtime and provenance

Docker/PostgreSQL tools were absent from PATH, no installed PostgreSQL directory
was available and WSL was not installed. The gate therefore used real official
portable binaries, not SQLite or a simulated policy check. No Windows service,
shared database or production credential was used.

| Component | Executed version / location |
|---|---|
| PostgreSQL | `PostgreSQL 17.11 on x86_64-windows, compiled by msvc-19.44.35229, 64-bit` |
| Python | 3.12.10, `.venv-local\Scripts\python.exe` |
| psycopg | 3.3.6 |
| SQLAlchemy | 2.0.55 |
| Alembic | 1.20.1 |
| Binary directory | `%LOCALAPPDATA%\Temp\opencode\civictrace-pg17-portable\pgsql\bin` |
| Final test cluster | `%LOCALAPPDATA%\Temp\opencode\civictrace-pg-test-uvobhxzo`, loopback port 55973 |
| Initial migration probe | `%LOCALAPPDATA%\Temp\opencode\civictrace-pg-c731c528a94d`, loopback port 61669 |

The actual archive was downloaded from
`https://get.enterprisedb.com/postgresql/postgresql-17.11-5-windows-x64-binaries.zip`,
linked from the official EDB binaries download page. Its locally measured SHA-256
is `80379b2c04d51c30225532e0ae04509899141e9957ed096fe749d7fd9df8f82f`.
This records source/version and measured bytes, not independent binary certification.
Archive, extracted binaries, database files, logs, random test passwords, state
files, generated documents and test signing material remain outside the repository.
Windows temporary-directory ACL inheritance is not a production secret-store claim.

## Database, API and provenance impact

1. Historical migrations **0001–0014 are unchanged**. New forward-only
   `0015_postgres_tenant_security` uses committed `0015-ownership.json`, frozen
   from the 78 ORM tables at the parent checkpoint. It does not import mutable
   live models to define an already-applied migration.
2. After migration there are **80 public tables**: 78 ORM tables, `artifact_scopes`
   and the migration ledger. **79 public data/configuration tables have ENABLE and
   FORCE RLS** and are owned by the NOLOGIN `ct_owner`. The ledger is owner-only;
   three private security tables bring the documented inventory to **83**.
3. The migration corrects the historical outbox UUID/text ID mismatch without
   changing values, enforces frozen column/nullability requirements and adds
   ownership/reference/history/audit safeguards. Historical NULL/scope problems
   require explicit remediation; they are not silently repaired or backfilled.
4. `scripts/migrate_postgres.py` executes actual ordered revision upgrades with
   Alembic Operations, and records revisions only after successful SQL in the same
   encompassing transaction. Default status uses PostgreSQL READ ONLY. It refuses
   incompatible/partial schemas, non-prefix history and changed applied 0015 source
   fingerprints. `migrations/env.py` remains the old unwired stub; ordinary
   `alembic upgrade head` and production rollout are **not** claimed to be repaired.
5. Runtime uses actual `ct_runtime` credentials: no table ownership, superuser,
   BYPASSRLS, CREATEDB, CREATEROLE, owner/control/maintenance membership,
   DELETE/TRUNCATE or schema/policy/trigger DDL authority in the tested setup.
   Runtime guards inspect both current_user and session_user; elevated credentials
   masked with SET ROLE are refused.
6. A separate `ct_identity` connection has limited directory metadata and narrow
   scope/artifact/job-binding functions. It cannot read case content/claims.
   Optional `ct_maintenance` has global outbox delivery and job lease/state columns,
   not claim/evidence content or job progress/authorization edits. Provisioning
   `ct_test_admin` and migration `ct_owner` connections are not runtime proof.
7. Trusted context is an opaque owner-private grant bound to actor, actual scope,
   backend PID, transaction ID and ten-minute expiry. Freely settable app.workspace_id,
   app.user_id and app.case_id do not grant authority. HTTP identity/membership checks
   precede issuing the grant. Request/worker sessions reauthorize their fixed scope
   across commits; bare sessions start unscoped, full rollback clears scope and
   savepoint rollback restores its deliberate enclosing state.
8. SQL checks cover scoped parents, supported reference arrays/polymorphic targets,
   inherited processing/coverage ownership, exact audit-parent outbox binding and
   immutable ownership/history. Deferred audit checks reject unaudited tenant writes
   at commit. Python remains responsible for canonical audit hash recomputation and
   application capability/business-state decisions.
9. No public endpoint or OpenAPI schema was added. PostgreSQL configuration now
   separates `DATABASE_URL` (runtime), `CIVICTRACE_AUTH_DATABASE_URL` (directory/broker)
   and optional `CIVICTRACE_MAINTENANCE_DATABASE_URL`. Existing outbox JSON gains
   workspace/case/audit-event IDs; old unbound rows remain owner/maintenance-only.
   Existing job authority JSON and human-review contracts are retained.
10. Original artifacts remain immutable/content-addressed. Runtime cannot grant
    itself arbitrary artifact visibility; registration follows actual server byte
    inspection/hash/scan and case write authorization through the trusted broker.
    SQLite remains supported, and Riverside is neither migrated nor switched to PG.

## Critical self-review findings and corrections

| Severity | File / module | Problem and why it matters | Evidence | Recommended fix / disposition |
|---|---|---|---|---|
| High | API context / old RLS | Runtime-settable workspace/user settings cannot authenticate tenant identity; recursive membership policies undermine a usable boundary | Old dependency SQL and actual restricted-role forged-setting tests | Replaced authority with private PID/transaction-bound grants and narrow membership functions; old permissive policies replaced |
| High | Sessions / worker execution | Stale pooled or post-commit scope can leak data or break fresh persisted processing | Pool commit/rollback, copied-token, cross-backend, savepoint and actual worker tests | Transaction-local grant installation, fixed request/execution actor, reauthorization and scope clearing |
| High | Ownership / indirect rows | Direct tenant columns alone miss processing stages, source-version links, arrays, foreign targets and global artifacts/outbox | Populated table matrix and forged own-row/foreign-parent cases | Frozen parent/target checks, inherited visibility, immutable job parent, scoped artifact broker and exact outbox audit parent |
| High | Runtime / global maintenance | Owner credentials or ordinary runtime access to maintenance can bypass isolation | Actual login flags/ownership checks, masked-superuser refusal and maintenance column tests | Separated owner/migrator/runtime/directory/maintenance roles and limited grants |
| High | Persistence / audit history | Mutable history and unaudited raw writes can bypass provenance expectations | Own-history SQL denials and unaudited commit rollback tests | Append-only guards, serialized previous-hash check and deferred same-transaction audit; canonical rehash remains the domain verifier |
| Medium | Migration chain / contract | Historical UUID/text mismatch, NULLs and falsely recorded/partial history can make a nominal upgrade misleading | Real 0001–0015 SQL, populated 0014 upgrade, NULL refusal, interruption/rollback and fingerprint tests | Forward 0015, explicit preflight diagnostics and atomic execution/history; no stamp, silent repair or automatic downgrade |
| Medium | Directory authorization / API | Runtime cannot resolve a new invitee through tenant-filtered users; foreign workspace failures must remain safe | Real PostgreSQL P1 API workflow exposed both integration issues | Limited directory lookup and early authenticated workspace gate with safe 404 |

This is a bounded self-review; the passing tests below do not certify every SQL
statement, business workflow or production deployment.

## Exact executed verification

Commands use `$py = ".venv-local\Scripts\python.exe"` from repository root.
Completed passing pytest batches below have **0 failures and 0 skips**. They are
separate batches, not a claim that the entire backend/release suite was rerun.

### Real PostgreSQL gate — 428 passed

```powershell
$run = "C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\civictrace-pg-test-uvobhxzo"
& $py -B scripts/run_postgres_tests.py --state "$run\state.json"
```

Final JUnit: `$run\postgres-acceptance.xml`, **428 tests, 0 errors, 0 failures,
0 skipped; 41.093 seconds**, timestamp `2026-11-09T18:26:13.749990+05:30`.
The runner invokes `tests/test_postgres_runtime.py` and `tests/test_rls_postgres.py`.
Without an explicit recognized, live disposable runtime, the runner fails; normal
collection without that state skips PG tests and is not evidence of a passed gate.

Coverage includes:

- Every frozen ORM table populated with synthetic fixtures; both-direction
  restricted-role SELECT/guessed-ID checks, no-context reads and foreign DML matrix.
  Global read-only processing configuration is the documented non-tenant exception.
  Directory/artifact/outbox special privilege paths have dedicated tests.
- Cross-tenant joins, forged actual parent/claim/source/disclosure/job references,
  ownership/history mutation and outbox cross-audit injection; policy/trigger/schema/
  role escalation, private grant access and context-forgery attempts.
- Commit/exception rollback on pooled connections, backend/transaction replay,
  malformed context, SQLAlchemy session cleanup and nested savepoints.
- Real PG API ingestion, extraction, exact evidence verification, controlling source,
  reconciliation, independent review, disclosure approval, signing, download and
  externally trusted package verification; foreign workspace/claim denials.
  Only the helper's directory bootstrap uses the directory role; evidence/review
  authority is not mocked. A separate fresh bound worker performs actual processing.
- Full clean migration; 0012 → 0013/0014/0015; populated 0014 user/workspace/audit/
  outbox preservation; repeated check-only; partial schema and historical NULL
  refusal; simulated interruption after DDL with full rollback and successful retry;
  applied fingerprint drift refusal.

After the final gate, only an equivalent SQL literal line wrap in the maintenance
test and documentation were changed. No migration/security contract bytes changed.

Final live check-only evidence used the newly created compatible test database:

```powershell
& $py -B scripts/migrate_postgres.py --state "$run\state-ct_test_c91d6629218f57f0.json"
```

Result: **15 applied revisions, pending `[]`, 80 public tables, contract version 15**.
Two further check-only calls returned identical reports. Earlier development test
databases may contain older unreleased 0015 fingerprints; they must not be stamped
or silently remigrated to conceal that expected drift.

### SQLite authentication / application / P1 regression — 312 passed

```powershell
& $py -B -m pytest -q tests/test_authentication_boundary.py tests/test_authz_workspace_isolation.py tests/test_worker_identity_boundary.py tests/test_phase1_cases_api.py tests/test_phase2_ingest.py tests/test_p1_evidence_verification.py tests/test_p1_control_integrity.py tests/test_p1_review_integrity.py tests/test_phase10_review.py --tb=short --show-capture=no
```

**312 passed**, 163.86 seconds; disposable SQLite stores/databases only.

### Signed export compatibility — 21 passed

```powershell
& $py -B -m pytest -q tests/test_phase11_export.py tests/test_phase12_signed_export.py --tb=short --show-capture=no
```

**21 passed**, 142.12 seconds. This is the focused compatibility batch, not a new
execution of every secure-disclosure/browser/renderer test from the parent ledger.

### Static and contract checks

```powershell
& $py -B -m ruff check civictrace apps/api scripts tests migrations/versions/0015_postgres_tenant_security.py --output-format=concise
& $py -B -m ruff format --check civictrace apps/api scripts tests migrations/versions/0015_postgres_tenant_security.py
& $py -B -m mypy civictrace apps/api
& $py -B scripts/export_openapi.py --out packages/api-client/openapi.json --check
git diff --check
```

Ruff passed; **174 files already formatted**. Mypy passed for **92 source files**.
OpenAPI drift passed; no generated client/schema change. Git whitespace check
passed. Existing Windows LF/CRLF notices and fitz deprecation notices are not test
failures. Frontend is unchanged and was not rerun. No locked dataset, model-quality
evaluation, external AI provider or paid service was used.

### Failures encountered, not counted as passing evidence

- The initial 0015 driver execution interpreted PostgreSQL `%I` as psycopg
  placeholders. Executing the DDL through SQLAlchemy text fixed it; the complete
  chain was rerun against PostgreSQL.
- Fixture dependency ordering/required source-version parents and inherited-scope
  checks were corrected during real SQL runs. Policies were not weakened to admit
  foreign rows. Early 391/408/422/425/426-pass runs are superseded by the final 428.
- The actual API workflow exposed invitee directory lookup and safe foreign-scope
  mapping defects; both were repaired and the full gate repeated.
- An expanded run was **424 passed / 1 failed** because the fresh worker upload
  fixture omitted required source_type/access_basis. Supplying the actual required
  API fields fixed it; the targeted worker and later complete gate passed.
- An early interrupted 180-second run is not a completed gate. The initial cluster
  launcher also reported a harness child-process error despite successful startup;
  actual state/server inspection was used before continuing.
- Final Ruff found a long test SQL literal; it is now split into equivalent adjacent
  literals. The passing lint/format checks above were run after that correction.

## Riverside read-only preservation

```powershell
$env:CIVICTRACE_ENV = "development"
$env:AUTH_MODE = "fake"
& $py -B scripts/verify_p1_readonly.py --root "C:\Users\Venuvikaas V\Desktop\Projects\CivicTrace"
```

Final result: **passed, 38 GET checks, 30 protected files unchanged, changed_paths
`[]`**. The verifier opens existing SQLite immutable/query-only, uses an existing
principal and read-only storage, and opens no service ports or write path.

| Protected root | Files | Before = after inventory SHA-256 |
|---|---:|---|
| `var/local/civictrace.db` | 1 | `f932ac2360da8d7c8cd1d72dfc791c5dcd3c37465b7be788a5f30f9350ca5b03` |
| `var/local/store` | 23 | `76e4689fab3b4a41c02d7dd2936ddf24ddb52c2064706fadd91590dc9b7d2b21` |
| `var/local/investigation-demo/state.json` | 1 | `cca57c9484e569d0336bc3b62a95117161922b43a8370e9491e67ac6920a6c5e` |
| `fixtures/demo/riverside-2024/generated` | 5 | `c32dc997230153e39604579970c71fb593e084f7bf38b1b7dc212560c7a9f4c2` |

These hash relative-path/content inventories, not just individual file bytes.
Five sources/native PDFs, six pages, 123 regions, five tables/97 cells, nine proposed
links, five provisional computations and two existing development dispositions
remain. No human approval/export/new principal/migration was manufactured. Missing
integrity schema still returns the expected 503 and blocks review readiness.

## Final teardown and Git state

Both owned clusters were stopped successfully with fast, waited shutdowns:

```powershell
& $py -B scripts/disposable_postgres.py stop --state "$run\state.json"
# Initial one-off probe predates the v2 state format; its actual process/data
# directory was confirmed before this explicitly targeted native shutdown.
& "C:\Users\VENUVI~1\AppData\Local\Temp\opencode\civictrace-pg17-portable\pgsql\bin\pg_ctl.exe" -D "C:\Users\VENUVI~1\AppData\Local\Temp\opencode\civictrace-pg-c731c528a94d\data" -m fast -w stop
```

Post-shutdown process/listener checks found **0 PostgreSQL/pg_ctl processes,
0 listeners on 55973/61669/3000/8000 and 0 matching Python test/worker/renderer
processes**. Database files and external test evidence are retained; no files were
deleted to manufacture cleanup. A final inventory-only check again matched all
four baseline hashes/all 30 protected files, with no SQLite journal/WAL companions.

Git remains on `p1/postgresql-rls-integrity` at
`b5192e854506f5cc98abd4bb27c45d1017723743`; the index is empty and only the 24
intended paths below are changed/untracked. Whitespace and targeted credential/
private-key-pattern checks passed; they are not an external secret-scan certification.
No commit, push, merge, deployment or further milestone was performed.

## Changed-file manifest

The 24 intended paths (11 modified tracked paths; 13 added/untracked paths):

```text
.env.example
apps/api/deps.py
civictrace/application/authz.py
civictrace/application/cases.py
civictrace/application/ingest.py
civictrace/application/job_execution.py
civictrace/infrastructure/db.py
civictrace/infrastructure/oidc.py
civictrace/infrastructure/postgres_context.py
docs/adr/026-postgresql-runtime-rls.md
docs/postgresql-rls-inventory.md
docs/postgresql-runtime-verification.md
docs/runbooks/disposable-postgresql.md
docs/threat-model/threat-model.md
docs/traceability.md
migrations/contracts/0015-ownership.json
migrations/versions/0015_postgres_tenant_security.py
scripts/disposable_postgres.py
scripts/export_postgres_contract.py
scripts/export_postgres_inventory.py
scripts/migrate_postgres.py
scripts/run_postgres_tests.py
tests/test_postgres_runtime.py
tests/test_rls_postgres.py
```

No database, binary, password/state file, private key, package, fixture PDF or JUnit
runtime artifact belongs in this manifest. No commit, push, merge, deployment,
history rewrite or Git configuration change is authorized by this milestone.

## Unresolved items and known risks

- **Not absolute no-inference:** global uniqueness/FK error oracles, catalogue
  statistics, timing and other covert channels are not eliminated. Do not expose
  raw SQL through HTTP. RLS is not every business capability/state-machine rule for
  arbitrary SQL inside an authorized tenant.
- The owner, trusted host/process and separate directory/context-broker credentials
  are privileged boundaries. Tested grant forgery/replay resistance does not make
  arbitrary SQL injection or control credential theft harmless.
- Production role provisioning/rollout, TLS, credential rotation/secret storage and
  broker/workload ACLs are unverified. Direct worker execution/maintenance column
  tests do not prove actual Redis delivery or a production global dispatcher.
- Legacy multi-commit workflows, identity provisioning races, broader concurrency,
  in-flight revocation and crash/power-loss recovery are not certified. Audit checks
  require atomic audit/previous-head linkage, not independent canonical payload
  rehashing or proof that every audit rationale is true.
- Compatibility is established only for the tested migration states and frozen
  columns/nullability/reference checks. Arbitrary historical schemas, all types/
  defaults/indexes, unversioned create_all installs and production data remediation
  are not automatically supported. Source fingerprints are byte-sensitive.
- The PG API path includes approved disclosure and signed export, but not a separate
  exhaustive custom-redaction/browser matrix on PostgreSQL. Focused SQLite signed
  regressions passed; earlier parent-checkpoint results are not new executions here.
- pgvector extension/HNSW/performance, full backend/Phase 12 release gates, production
  browser login/session, the existing Next.js advisory and Windows file-processing
  confinement remain separate/unresolved. No model-quality evaluation was run.
- No independent-model review, penetration test or external security certification.
