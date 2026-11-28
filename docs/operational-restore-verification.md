# P2 operational restore — actual local acceptance

Date: 10 November 2026. Parent 1dcf0d4; branch p2/operational-restore.
Codex implementation and self-review under the Sol handoff, without independent
security certification. ADR033 and docs/runbooks/restore-drills.md define scope.

## Implemented and actually exercised

The guarded PostgreSQL drill backed up a freshly migrated synthetic database with
actual pg_dump and restored it with actual pg_restore into a different new database.
It restored the filesystem store to a new directory and checked all public rows,
original/derivative/export object references, migration history, audit chains and
the old signed export. Successful fixture counts: **80 public tables, 238 rows,
9 stored files, 7 row/object references, 4 workspace audit chains and 1 externally
trusted signed export**. A fresh test-only key/public trust policy was used; the
private key was removed from the environment before recovery.

The restored ct_runtime login actually passed contract/owner/FORCE-RLS checks and
saw zero unscoped cases. The acceptance test then used the restored ct_identity
grant issuer to read authorized scoped data, deny a foreign case and execute an
audited command. The resulting audit chains verified again. The original fixture
rows/store stayed unchanged in the successful drill.

Only recognized loopback disposable cluster state and a database-bound marked
synthetic store are accepted. There is no production URL/default store fallback,
existing-target overwrite, DROP DATABASE or recursive deletion. Passwords stay in
the child environment and private state files. Fresh databases, backups, restored
objects and safe failure reports are retained under the owned test-cluster root.

The older portable drill now restores into fresh targets and leaves its sources
intact. An explicitly supplied store is actually copied back and inventoried.
Omitting it reports export_only, not database/store recovery. Unrelated/default
runtime stores are not automatically selected. Missing stores, unsafe paths,
links/junctions and a CLI report that would overwrite source data are refused.

The canonical demo's former implicit dependency on inherited synthetic pins was
replaced by an explicit --unsafe-synthetic-fixtures opt-in. Corpus bytes are frozen
and digest-pinned; reports generated inside that TestClient-only workflow are
separately pinned. Strict defaults are unchanged, and this is not OS evidence.
The CLI and canonical tests now obtain durable predecessor/link visual proofs
through current public APIs. No product review, provenance, disclosure, model or
approval gate is weakened.

## Executed verification

- Expanded actual PostgreSQL gate: **512 passed / 42 SQLite deselected**, zero
  failures/errors/skips, 125.62 seconds. This includes **14 restore checks** plus
  the established SQL/auth/command/audit/delivery checks; counts overlap.
- Restore negatives include corrupted restored bytes, a changed dump archive and
  a real audited source write after the dump. All refuse success. Path/default
  store/report-output guards and source preservation were also exercised.
- Final canonical + operations selection: **8 passed**, zero failures/errors/
  skips, 66.29 seconds, including manual/fake-AI canonical, correction follow-up,
  authorization-negative retrieval, manifest, load, chaos and portable restore.
  Fake-model results are not real embedding/generative-model acceptance.
- Actual portable CLI --rebuild-demo --unsafe-synthetic-fixtures: **exit 0 / pass**;
  verified/restored export plus **21 store objects**, with unchanged source hashes.
  Its report explicitly excludes database/PITR/S3/KMS and external signer trust.
- Ruff over application/API/scripts/tests/migrations and strict mypy covering
  105 application/API/restore/demo source files passed. Whitespace checks passed.
  All **30 protected Riverside files** remained hash-identical with no SQLite
  companions. Frozen migrations/ownership contracts are unchanged.

Intermediate fixture failures were corrected and rerun: a wrong expected audit
workspace count, inherited subprocess pins, missing predecessor/AI-link proof and
the fixture's initially omitted case query. They are not counted as passing runs.
Evidence: chat work restore-acceptance.xml, restore-canonical-final.xml (intermediate),
canonical-ops-final.xml, restore-cli-report.json and the owned cluster's final
postgres-acceptance.xml. The successful restore evidence directory contains a
custom-format dump, backup/restored stores and report.json; failures retain a safe
failure.json. Credential-bearing state files are deliberately not copied to Git
or user-facing outputs.

## Remaining acceptance / next stage

This is same-cluster logical restoration on PostgreSQL 17.11 with a quiescent
synthetic filesystem fixture. Public-row identity is not internal-cluster byte
identity. It does not prove online snapshot consistency, PITR/WAL replay, role/
cluster-loss recovery, S3 versioning/replication or signing private-key/KMS recovery.
Those remain operator-run production gates, alongside real Redis/IdP/session/TLS,
container/deployment acceptance, 27 actual Linux containment probes and independent
review. No Riverside migration, processing, real approval or export occurred.

The next independent P3 slice is a measured deterministic retrieval optimization.
The metadata source lookup currently performs per-version source/artifact queries;
the next work will reproduce that cost, preserve scope/result semantics and reduce
database round trips before considering actual-model promotion. Real model
improvements still require pinned model assets/runtime and held-out benchmark
evidence. No model download, remote push, shared merge or deployment occurred.
