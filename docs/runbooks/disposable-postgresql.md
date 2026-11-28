# Disposable PostgreSQL runtime and security gate

## Scope

This is a **real local PostgreSQL** gate, not SQLite, create_all, a mocked SQL
policy or a production deployment. The executed environment was Windows x64 with
PostgreSQL **17.11**, EDB portable binaries and psycopg/SQLAlchemy from `.venv-local`.
Docker/PostgreSQL were absent from PATH and WSL was not installed. No system
service, shared database or Riverside file is used. No frontend behavior changes.

Dependencies: Python project dependencies (`psycopg[binary]`, SQLAlchemy, Alembic,
pytest), existing PostgreSQL 17 binaries (`initdb`, `pg_ctl`, server/share libraries),
and a writable existing disposable parent. PostgreSQL 17 is the tested version.
Vector fields currently migrate as JSONB; pgvector extension/HNSW behavior is not
claimed by this persistence/security test.

For Windows binaries, the official EDB download page is
`https://www.enterprisedb.com/download-postgresql-binaries`. The actual archive
used was `postgresql-17.11-5-windows-x64-binaries.zip` from
`https://get.enterprisedb.com/postgresql/`. Download/extract outside the repository.
This archive provenance/version is recorded, not external binary security certification.

## Start, check, migrate, test, stop

From repository root (PowerShell); select the **existing** binaries and temporary
parent deliberately. Do not point these commands at a shared/production cluster.

```powershell
$py = ".venv-local\Scripts\python.exe"
$parent = "C:\Users\Venuvikaas V\AppData\Local\Temp\opencode"
$bin = "$parent\civictrace-pg17-portable\pgsql\bin"
& $py -B scripts/disposable_postgres.py start --bin $bin --parent $parent
# Copy the printed state-file path; it contains disposable credentials. Never commit it.
$state = "<printed-owned-cluster-directory>\state.json"
& $py -B scripts/disposable_postgres.py status --state $state
& $py -B scripts/migrate_postgres.py --state $state
# Default CHECK ONLY: no schema/data writes.
& $py -B scripts/migrate_postgres.py --state $state --apply
& $py -B scripts/migrate_postgres.py --state $state
& $py -B scripts/run_postgres_tests.py --state $state
& $py -B scripts/disposable_postgres.py stop --state $state
```

Start creates a fresh random directory, loopback-only free port, SCRAM cluster,
random test-only credentials, NOLOGIN owner and separated runtime/control/
maintenance/migration logins. The state file is local secret material, not an
environment file to copy into Git. On Windows it inherits the user's temporary
directory ACLs; no claim of a production secret store follows from file mode bits.

Guarded commands require the recognized state marker, root/path relationship,
loopback host, `ct_test_` database prefix and a live server whose actual data
directory matches that owned root. They do not fall back to DATABASE_URL. Tests
create additional isolated databases in that owned cluster. Teardown stops only
that cluster; evidence/logs/databases remain for inspection. No automatic file
deletion, schema repair, migration stamp or downgrade is offered.

`run_postgres_tests.py` refuses a missing/unrecognized state or unavailable server
before pytest. Tests collected without the explicit runtime state are skipped,
which is **not** a passed PostgreSQL gate. The actual executed gate has zero skips.

## Application credentials and context

Use `DATABASE_URL` for **ct_runtime**, `CIVICTRACE_AUTH_DATABASE_URL` for the
separate **ct_identity** metadata/context broker, and only if needed a separately
configured **CIVICTRACE_MAINTENANCE_DATABASE_URL** for **ct_maintenance**. The test
fixture derives URLs privately from state; commands/reports never print passwords.
The schema/migration login must never be the API/worker runtime login. SET ROLE
masking elevated credentials is rejected by checking session_user too.

ADR025 still controls HTTP identity. Context is provisioned only after real identity
resolution and actual membership checks, via narrow grant-issuer functions on the
control connection. Runtime receives a transaction/backend-bound opaque token;
app.workspace_id/app.user_id are not authority. Normal request paths cannot choose
the maintenance login or issue a grant directly. A trusted processing worker first
resolves its persisted ADR025 job binding through the limited broker function,
then receives the same runtime scope and current actor checks.

For local PostgreSQL test execution, select `CIVICTRACE_ENV=test`, `AUTH_MODE=fake`
explicitly. This does not configure production OIDC, TLS, production roles/secrets,
broker ACLs or a browser login. The old dev-grade compose superuser credentials
are refused by the new PostgreSQL runtime guard, not silently elevated. The local
SQLite launcher remains the supported unchanged Riverside environment.

## Migration compatibility and recovery

The runner executes the real 0001–0014 files, followed by forward-only 0015. Their
dependency chain is validated before apply. Each executed revision is recorded
only after its SQL succeeds, in the same encompassing transaction. A failure
rolls back schema/history changes; the gate simulates failure after complete DDL,
checks the empty state, then successfully retries. Check-only/status is repeated
and runs inside a PostgreSQL READ ONLY transaction.

Partial tables, non-prefix history and incompatible column inventories are refused.
Historical NULL or parent-scope violations are reported, not silently repaired.
For a real preexisting database, take/verify a backup and explicitly review each
diagnostic and remediation outside this automated disposable-only runner. No
upgrade path from an unversioned create_all database is claimed. The production
migration/provisioning rollout is an operator-reviewed dependency, not performed here.

See `docs/postgresql-runtime-verification.md` for exact executed tests/results,
`docs/postgresql-rls-inventory.md` for every table, and ADR026 for privileges,
audit integrity, control-role trust and residual side-channel boundaries.
