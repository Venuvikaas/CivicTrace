# ADR 033 — Guarded logical restore drills with preserved sources

Date: 10 November 2026. Supplements EXECUTION 12.3 and ADR024/026/027/029/032.

The older portable drill deleted its input export before restoring it, copied a
default/runtime store without restoring that store, and described this as a
row-to-object round trip. That was only export-artifact recovery evidence.

Portable recovery now reads the package and an explicitly supplied store, copies
to owned backup directories and restores into fresh empty targets. It compares
package hashes, verifies the restored signature/content, compares the whole store
inventory, and rechecks source preservation. A missing store is not an empty
successful store. Symlinks/junctions, traversal and a report path that would
overwrite source files are refused. No runtime/default store is selected implicitly.
The report distinguishes export_only from export_and_explicit_filesystem.

A separate PostgreSQL drill requires the existing recognized loopback disposable
cluster state and a newly created, database-bound synthetic-store marker inside
that cluster's owned root. It accepts no production URL, default database/store,
DROP/overwrite option or recursive deletion. Existing source rows and objects stay
intact. A new random ct_test_ database and a fresh store are the only restore targets.

The drill runs actual pg_dump/pg_restore using existing portable binaries, with the
separated migration login assuming ct_owner for this privileged test-only operation.
Passwords are supplied in the child environment, never connection URIs/argv/logs.
Archive and object hashes are checked. All public-table row fingerprints and the
migration history must match; every original/derivative/ready-export reference is
checked against restored bytes, all workspace audit chains are verified, and old
exports are verified with optional independently supplied public trust policy.

The restored ct_runtime connection actually checks the contract, owner and FORCE
RLS inventory and must see no unscoped cases. The acceptance test additionally
checks authorized scoped reads, cross-tenant denial and an audited command through
the restored ct_identity grant issuer. No signing private key is needed to verify
old exports. All backups, fresh databases/stores and safe failure reports remain
available for inspection; none is automatically deleted.

The source must be quiescent. A detected source write during backup refuses the
drill; this is not an online consistent database-plus-object-store snapshot protocol.
Fingerprint comparisons cover public rows, not byte-identical internal cluster
state or transient backend-bound grants. Restoration uses the same cluster roles.
PITR, complete cluster/role-loss recovery, S3 versioning/replication, KMS key recovery,
real Redis/identity infrastructure and production deployment remain open gates.

The canonical fixture CLI now has an explicit unsafe-synthetic-fixtures flag. It
freezes the known corpus bytes once and pins their SHA-256 hashes; generated report
requests are pinned only inside that TestClient-only synthetic workflow. Environment
and policy wrappers are restored afterward. This opt-in is not an application
fallback and does not accept arbitrary input documents. Strict defaults stay intact.
Fixture review/link/amendment proofs use current public APIs; no product approval,
visual-verification or provenance gate is relaxed. See the verification ledger.

## Local physical/WAL supplement — 21 November 2026

The original same-cluster logical scope above remains historical. A separate owned
Linux-only fixture now verifies actual physical pg_basebackup/manifest and archived
post-backup WAL recovery to a named target in a new container/data directory, with
the source offline. It restores canonical roles and checks scoped runtime access,
v2 audit chains and externally trusted signed objects before a new audited command.
Fresh corrupt-backup/object copies, missing WAL and unknown restore targets refuse
acceptance; exact-image/label/data-path guards constrain lifecycle operations. The
runner stops all owned services on failure or completion and never deletes inputs.
See ../verification/physical-recovery-2026-11-21.md for measured results and exact
prerequisites. This is same-host synthetic recovery, without independent failure-domain
durability, online object consistency, production secret/key recovery or release certification.
