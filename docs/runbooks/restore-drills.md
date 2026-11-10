# Restore drills: portable artifacts and guarded PostgreSQL

Use disposable synthetic evidence. Do not test disaster recovery by deleting a
live database, source store or export. ADR033 defines the implemented boundaries.

## Portable package / filesystem

```powershell
$py = ".venv-local\Scripts\python.exe"
& $py -B scripts/backup_restore_drill.py --package "<disposable-package.zip>" `
  --store "<explicit-disposable-store>" --json-out "<separate-report.json>"
```

The package must already pass offline content/signature verification. Store is
optional; omitting it explicitly produces export_only evidence, not store recovery.
No CIVICTRACE_STORE_PATH or default store is read. With a store, all regular files
are inventoried, backed up and restored to a new temporary directory; sources stay
unchanged. Report output must be separate from the source package/store. Reports
include evidence/restored paths, counts, hashes, pass/fail and limitations.

For a new synthetic demo on this Windows development host, use explicit opt-in:

```powershell
& $py -B scripts/backup_restore_drill.py --rebuild-demo --unsafe-synthetic-fixtures `
  --package "<new-disposable-package.zip>" --json-out "<separate-report.json>"
```

Only if the package is absent, the fixed demo builds its frozen synthetic corpus
and reports its new temporary store to the wrapper. The wrapper then restores both.
This mode is unconfined fixture testing, never Linux containment evidence. Without
the flag there is no automatic fallback from strict processing. A separate direct
demo invocation can use the same explicit flag. Generated report requests are pinned
inside that isolated demo; arbitrary external documents are not accepted by it.

## Actual PostgreSQL + object recovery

Start the owned loopback test cluster using disposable-postgresql.md and existing
PostgreSQL 17 binaries. No system installation/service is needed. The comprehensive
standard gate now includes the restore acceptance selection:

```powershell
& $py -B scripts/run_postgres_tests.py --state "<owned-cluster>\state.json"
# Focused executed acceptance, if needed:
$env:CIVICTRACE_POSTGRES_TEST_STATE = "<owned-cluster>\state.json"
& $py -B -m pytest tests/test_postgres_restore.py -q
```

The test creates a fresh database, migrates it, generates synthetic evidence and
an approved signed export through public commands, and creates a marked source
store with create_source_store. It backs up with pg_dump and restores with
pg_restore into a different fresh database/store. It verifies public rows,
original/derivative/export hashes, audit chains, offline export consistency and
external public signer trust. It then executes positive/cross-tenant runtime RLS
checks and an audited command through the restored grant issuer. A fresh test-only
signing key is removed from the environment before recovery; no live signing key
is read, rotated or exported.

The lower-level CLI can repeat only an already prepared, recognized fixture:

```powershell
& $py -B scripts/postgres_restore_drill.py --state "<fixture-state.json>" `
  --store "<owned-cluster>\recovery-source-...\store"
```

It refuses unrelated/unmarked stores, arbitrary URLs and existing restore targets.
It reports unscoped RLS denial; positive/cross-tenant/new-append acceptance belongs
to the test above. The CLI alone checks signature consistency without establishing
external signer trust. The acceptance API supplies the separately known public
trust policy. There is no trust derived from an archive's own key.

## Failure and production procedure

Keep the source quiescent for this logical drill. Corrupt backup bytes, changed
restored objects and a source write during backup must fail. Safe failure.json
records remain inside the owned evidence directory. Keep state files, archive and
objects private: state files contain disposable credentials. Do not commit or copy
them into deployment configuration. Stop only the owned test cluster using its
guarded stop command; files/databases are retained for review.

This drill does not prove online snapshot consistency, PITR/WAL replay, cluster
role recovery, S3 Object Lock/versioning/replication or KMS/private-key restoration.
Those require an operator-approved real deployment restore exercise. Redis is not
authoritative; after database/object recovery use queue-delivery.md. Actual Redis,
provider/session infrastructure, Linux containment and independent release review
remain separate requirements. See ../operational-restore-verification.md for counts.
