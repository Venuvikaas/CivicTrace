# Physical PostgreSQL/WAL recovery and native table geometry — 21 November 2026

**The local physical recovery gate passes all six cases with no failures, errors or skips.**
Code `49c3592b59f455d8cfe4a3c737240c8d0a05ec79` on `p2/physical-recovery-20261121`, based on
`3c7048fab99d9ced195fd0778ea0f0720edf3498`. Codex implementation and self-review
under the existing Sol handoff; independent security/release review remains open.

## Reproduced application defect and repair

A valid generated grid PDF exposed that native table cells all received the invented
rectangle `[0, 0, 100, 16]`. The processing child now retains each detected row/cell's
actual PDF-point rectangle. Missing geometry is omitted; nonempty missing-geometry
cells receive the existing damaged_table diagnostic. Tests assert six distinct exact
rectangles and a merged header without fabricating an absent cell.
[Before](physical-recovery-2026-11-21/native-table-geometry-before.json),
[repair](../../civictrace/infrastructure/document_engine.py),
[native tests](../../tests/test_native_table_geometry.py).

New processing image:
`sha256:872c300db441a1805f03bb9818f77cd079ed3c344bbd0fc0cf1de5ec04cd0f2b`.
All 12 copied source files were hashed inside the actual image and matched this
checkout. The strict processing cache key already includes the immutable image ID,
and processor provenance records it; old cached/derived evidence is not overwritten.
The original accepted image and environment remain intact. No extraction schema,
canonical corpus, migration, model registry or retrieval model changed.
[Image/source record](physical-recovery-2026-11-21/processor-image.json).

The recovery fixture alone replaces legacy malformed PDF byte constants with valid
generated tables. Upload, strict processing, visual review/link proofs, human approval
commands and signed-export gates remain real application paths. All evidence,
reviewers and signing material are synthetic. This is not a real Riverside approval.

## Executed checks

| Gate | Passed | Failed/errors | Skipped |
|---|---:|---:|---:|
| Actual native PDF exact/merged geometry | 2 | 0 | 0 |
| Full actual Linux processing containment on the new image | 27 | 0 | 0 |
| Actual poisoned-child output and atomic rejection | 3 | 0 | 0 |
| Affected processing/compatibility regressions | 53 | 0 | 0 |
| Actual physical backup/WAL recovery and negative cases | 6 | 0 | 0 |

The final physical run took **57.43 seconds**. Ruff and formatting pass for
all seven changed files; strict mypy passes for both new operator helpers with
follow-imports=silent. Earlier web/service suites remain their historical results;
they were not repeated. Compatibility fixtures are not Linux containment evidence.
[Recovery JUnit](physical-recovery-2026-11-21/physical-recovery.xml),
[log](physical-recovery-2026-11-21/physical-recovery.log),
[all measured counts](physical-recovery-2026-11-21/acceptance.json).

## What the physical drill proves locally

An owned PostgreSQL 17.12 source runs from the already local immutable image
`sha256:39d36505873241b90584a61078c0a3af0a226a363854fcc2d722a72ce7a00500`.
Checksums, fsync, full_page_writes, synchronous_commit and WAL archiving are on.
A separate restricted REPLICATION role makes an actual plain pg_basebackup with
streamed WAL and SHA256 backup manifest. Actual pg_verifybackup runs in a separate
network-disabled, read-only verification container. No native PostgreSQL installation
or system database service is needed.

After the backup completes, the fixture switches WAL, commits an authorized audited
case update, creates a named restore point and commits a different later update.
The required post-backup segment must actually exist in the archive before shutdown.
The source is stopped before recovery. A fresh target with a different directory,
port and container replays only the read-only archive, with no streaming connection.
It must reach the named point before promotion; hot_standby=off refuses SQL readiness
during incomplete recovery.

The recovered database contains **80 public tables / 258 rows**, matches the chosen
post-backup snapshot and excludes the later committed update. It retains the physical
system identifier and advances timeline **1 to 2**. Five canonical role flags and
frozen migration history survive; runtime sees no unscoped cases, reads its authorized
case and cannot read the other tenant. All **9 stored files / 7 row-object references**,
**4 workspace audit chains with v2 command context**, and **1 externally trusted signed
export** verify. A new authorized command adds exactly one audit event and the chains
verify again. The restored ct_identity grant issuer remains usable. No signing private
key is needed for old-export verification. Restarting the source confirms its later
snapshot and object hashes are unchanged.
[Measured recovery report](physical-recovery-2026-11-21/physical-recovery-report.json).

Negative cases corrupt a fresh backup copy (refused before target allocation), remove
the required WAL, request an unknown restore point, corrupt a fresh restored object
and forge the expected owned image. Both incomplete PostgreSQL targets actually exit
nonzero with the required fatal diagnostic; neither is accepted as ready. The forged
state cannot stop the still-responsive source. Original backup/object hashes remain
unchanged. PostgreSQL stderr is explicitly captured for the failure assertions.
[Incomplete-target results](physical-recovery-2026-11-21/incomplete-recovery-results.json).

Only labeled, exact-image rootless containers and recognized native owned state are
accepted. Source/targets use UID 999, read-only roots, dropped capabilities,
NoNewPrivs, bounded resources and loopback database publication. Generated passwords
remain in private state/PGPASSFILE, never argv or Git. A guarded finally block stops
all owned services even when test setup fails. All **9 retained
targets and the source are stopped**; private databases, backups, archives and objects
remain available for inspection. Nothing is deleted or copied into this evidence bundle.
[Shutdown](physical-recovery-2026-11-21/final-runtime-state.json).

## Exact next local Linux session prerequisites

Use the retained native Ubuntu-24.04 WSL2 checkout/venv, reviewed rootless Podman and
user-systemd runtime with delegated cgroup-v2 CPU/memory/PIDs and subordinate UID/GID
mapping. Both immutable processing/PostgreSQL images above must already be local.
Keep the private owned fixture state and data/archive/backup directories at their
recorded native paths; this command accepts no arbitrary database URL or source store.
This recovery gate needs no registered OIDC, TLS fixture, cloud credential or Windows
evidence. Retained backups are local synthetic test data, not deployment credentials.

```sh
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
. /home/venuvikaas/civictrace-linux-acceptance-20261121/runtime-env.sh
. /home/venuvikaas/civictrace-physical-recovery-20261121/geometry-appliance-env.sh
root=/home/venuvikaas/civictrace-physical-recovery-20261121
state=$(cat "$root/active-state-path.txt")
.venv/bin/python -B scripts/verify_physical_recovery.py --state "$state"
.venv/bin/python -B scripts/disposable_physical_postgres.py stop --state "$state"
```

The runner requires exactly six passes and no failures/errors/skips, refuses unsafe
processing fallback, and creates new synthetic databases, backups and targets on
repetition. It stops its owned services on exit. For a fresh fixture, the guarded
disposable_physical_postgres.py start command requires an explicit existing native
parent and the recorded PostgreSQL image. Retain its returned private state path.
The scripts never pull/build images, install services, connect to production or deploy.

## Release-candidate acceptance checklist

- [x] Local geometry repair, rebuilt immutable appliance and actual containment verified.
- [x] Local physical backup/manifest/WAL target recovery, role/RLS/audit/signed-object
  verification, negative cases and source preservation verified.
- [x] Original Windows HEAD remains aa221bf; all 30 protected Riverside files unchanged,
  no SQLite companions. Complete Git ancestry and reachable/staged blobs checked for
  forbidden artifacts, protected content, generated credentials and key/token signatures.
- [ ] Repeat containment on the intended Linux deployment host/runtime/security policy;
  WSL evidence does not certify a different host or hostile supervisor hard-crash reaping.
- [ ] Actual production PostgreSQL roles/FORCE RLS/revocation/concurrency and broker/session
  Redis TLS, ACLs, persistence, HA and actual delivery/session behavior.
- [ ] Registered provider-neutral OIDC issuer/client/audience/scopes and HTTPS callback;
  the earlier local issuer/browser checks remain fixtures.
- [ ] Deployed TLS/ingress/private-backend certificate validation, shared session storage,
  approved secret distribution and session/certificate/key rotation.
- [ ] Independent failure-domain backup/PITR, durable/versioned object retention, backup
  access/restore monitoring and measured disaster RPO/RTO; signing private-key/KMS recovery.
- [ ] Actual image SBOM/CVE/signature review and independent security/release acceptance.

This is separate-container recovery on the same local WSL host/storage, with quiescent
synthetic objects. It does not prove live database-plus-object snapshot consistency,
off-host archive durability, WAL retention/monitoring, full host-loss recovery, S3
Object Lock/versioning/replication, signing-key recovery, production credentials or
deployment acceptance. Roles are recovered physically, including local fixture
password catalog state; production secret recovery still needs its own approved plan.
No cloud creation, main merge, deployment/publication, real evidence processing or
export, held-out release evaluation or model promotion occurred.

References: [PostgreSQL continuous archiving](https://www.postgresql.org/docs/17/continuous-archiving.html),
[pg_basebackup](https://www.postgresql.org/docs/17/app-pgbasebackup.html),
[recovery targets](https://www.postgresql.org/docs/17/runtime-config-wal.html),
[PyMuPDF table geometry](https://pymupdf.readthedocs.io/en/latest/page.html#Page.find_tables).
