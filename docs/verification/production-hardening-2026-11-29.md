# CivicTrace verification checkpoint

Recorded 29 November 2026 (IST).

## Source and hosted verification

The implementation branch is `p3/production-hardening-20261122`.
Source commit `8102c5ed415ca15a7e57096ec6552495935924a6` passed all seven
[hosted CI jobs](https://github.com/Venuvikaas/CivicTrace/actions/runs/46177136324).
The Python suite reported 1,386 passed, 622 skipped and one warning.
Deployment and browser jobs used disposable services.

That commit repairs request metrics after the FastAPI 0.165 upgrade. Included
router prefixes and parameterized templates are preserved. Four metrics tests
passed with both local framework environments. Independent review, OpenAPI
drift, Ruff, mypy, the Semgrep gate and staged Gitleaks checks passed.

Earlier commits updated the framework security range, verified complete Debian
package revisions, hardened Helm fixture validation and repaired PostgreSQL
physical recovery fixtures. See the branch history and
[deployment handoff](../deployment-readiness.md).

## MuPDF publisher evidence

The archived PyMuPDF 2.1 Linux wheel matches the PyPI SHA-256
`a9efa2e9e5f469d3b5749199329739cfef1ff1d1846538ced4885c544eecbcd9`.
PyPI provides no publish attestation for that release.

The separate PyMuPDF 2.2 Linux wheel has SHA-256
`62f4e616192d86419f94ce59c9de498e5f735c682908488c1305f4acec8b0dc0`.
The official `pypi-attestations 0.0.32` verifier accepted its attestation for
`ArtifexSoftware/aptest` and rejected the incorrect repository control.
The publishing workflow commit is `7b9f617c19fb47634fb26a468f2f129ecaa392a2`.
[PyPI provenance](https://pypi.org/project/PyMuPDF/2.2/#provenance)
[Publishing workflow](https://github.com/ArtifexSoftware/aptest/actions/runs/45720189724)

Both wheels contain identical `libmupdf.so.28.6` bytes with SHA-256
`4a0d48cae421ae57678372717c0f5fefa41c35502edeec5910b3cc4f50a3b420`.
Read-only probes in the cached API and processor image fixtures measured that
same loaded library and bundled zlib 1.3.2. The accompanying native library
inventory records the differing `_extra.so` hashes.

Independent review accepted the publisher binding for the matching MuPDF
library and verified the retained positive and negative logs. Source-to-binary
build provenance and bundled-library advisory dispositions remain open.

The sibling `production-hardening-2026-11-29/` directory retains public
attestation metadata, verifier output, native-library hashes and the scripts
used for these local measurements. The scripts refer to the retained WSL
workspace and cached image IDs. Reproduction elsewhere requires those inputs.

## Local demonstration

The [local development runbook](../runbooks/local-dev.md) describes the
loopback web/API profile, SQLite, filesystem storage and development identity.
It supports workspace and case workflows. Hosted live browser verification
passed on the source commit above. A fresh interactive demo on the intended
machine is still appropriate before presenting the project.

## Production acceptance

Production remains **HOLD**.

- Select supported immutable images, complete bundled-component review and
  scans, then requalify the final processor image with 27 containment passes
  and zero skips on non-root Linux with rootless Podman, delegated cgroup v2,
  subordinate UID/GID mappings and seccomp.
- Connect an approved staging host or Kubernetes context and namespace with
  enforced network policies, HTTPS DNS, trusted certificates and secret references.
- Verify PostgreSQL role separation, migrations and RLS, plus Redis TLS, ACLs,
  queue recovery and shared server-side session storage.
- Verify the registered provider-neutral OIDC issuer/client with exact HTTPS
  callback and audience, token validation, expiry, replay, CSRF and logout.
- Exercise physical backup/PITR, independent restore, off-host object recovery
  and signing-key recovery. Verify restored hashes, audit chains and signatures.
- Obtain independent security review and human release approval for the final
  images, configuration and acceptance evidence.

The session found no authenticated cloud or Kubernetes staging connection.
GitHub reported zero deployment environments. OpenSSL's published advisory
schedules the pending security releases for 1 December 2026.
[OpenSSL advisory](https://openssl-library.org/news/secadv/20261124.txt)

Follow [processing isolation](../runbooks/processing-isolation.md),
[browser identity](../runbooks/browser-identity.md),
[queue delivery](../runbooks/queue-delivery.md),
[restore drills](../runbooks/restore-drills.md) and
[operations](../runbooks/operations.md) for the acceptance procedures.

## Preservation

The original Windows checkout remains on `p3/deployment-readiness-handoff`
at `aa221bf6b42c3eb1ea4144978cca7bcd9dd95569`.
All 30 protected Riverside file hashes matched their saved baseline.
The implementation checkout was clean after its verified source push.
The tracked-file audit found zero protected Riverside paths and zero runtime
or credential filename candidates. Verification artifacts here contain public
publisher metadata and synthetic-fixture measurements.
