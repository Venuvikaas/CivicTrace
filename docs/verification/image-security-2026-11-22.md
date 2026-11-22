# Runtime image inventories and remediation — 22 November 2026

> **Review correction:** The former JSON-only --require-no-high and
> --require-no-fixable-high semantics below are historical and withdrawn. They could
> accept package-only output without proving vulnerability acquisition. Use the fresh
> scanner path in [the review repair and HOLD decision](security-review-2026-11-22.md).
> The measured raw counts/image tests remain valid; independent release approval was never granted.

**All fixable scanner findings are removed from the four measured runtime images.**
The strict release security gate still refuses the remaining high/critical findings;
this is not production security acceptance. Code `a362dc2458076e5b273b1e7232eae543314c17c3` on
`p3/image-security-20261122`, based on `bfe62a9e2ccbeea2e6e4a06087590bd89b6ec420`.
Codex implementation/self-review under the existing Sol handoff. Independent review remains open.

## Measured remediation

| Image role | Fixable high/critical package records | Remaining raw high/critical | Current package records |
|---|---:|---:|---:|
| web | 6 → 0 | 38 | 109 |
| processor | 50 → 0 | 101 | 122 |
| postgres | 26 → 0 | 117 | 155 |
| redis | 0 → 0 | 38 | 89 |

The initial catalog identified **82 fixable high/critical package records** across
three images. These are scanner observations, including repeated CVEs across packages,
not 82 independently proven exploitable defects. No current image has a reported fix
available at any severity in this pinned advisory snapshot. **294 raw high/critical
records remain**; no ignorefile, ignore-unfixed, severity exclusion or VEX suppression
was used. The separate strict --require-no-high check actually exits **1 for all four
images**. It is not presented as a passing release gate.
[Comparison](image-security-2026-11-22/image-comparison.json),
[strict gate results](image-security-2026-11-22/release-security-gates.json).

The standalone web image runs directly with Node, so npm/npx and their vulnerable
bundled tools are removed from its final filesystem. Node **24.22.3**, application
dependencies and lockfile are unchanged. The actual image/browser matrix proves that
sign-in/out, shared encrypted Redis sessions, CSRF/replay, upload/download and assets
still work. Only the build stage retains npm. Removed base-layer bytes can still exist
in an archive; the scan describes the final runtime filesystem, not a layer-erasure claim.

The processing base advances from Python **3.12.10 to 3.12.16**, with an immutable
official Python registry digest. The sealed runtime removes pip after installing its
dependencies; its remaining five medium and one low fixable pip observations disappear.
All 12 copied processor source files match the checkout inside the actual image.
PyMuPDF **2.1**, MuPDF **1.28.6**, Pydantic **2.14.1**, strict isolation and table geometry
are retained. Download timeout/retry settings handle a measured PyPI read timeout;
the failed initial build remains private and is not counted as successful evidence.
No model-weight download, model promotion, corpus change or old-evidence overwrite occurs.

A separate **local synthetic PostgreSQL fixture** image removes the unused gosu
helper and defaults to UID **999:999**. The PostgreSQL **17.12** server, pg_basebackup,
pg_verifybackup and entrypoint are hash-identical to the accepted upstream image.
Its PGDATA must already be owned by UID 999; root startup is intentionally unsupported.
This fixture Dockerfile is not a production PostgreSQL migration or automatic
deployment configuration. Redis **7.4.12** is unchanged and is inventoried as-is.

## Immutable current images

- Web: `sha256:82b71604b6b5750a0d58faef6cf21fbc58c86cc9e212165c6496ea2f8d1f741c`
- Processor: `sha256:a25991b3a6df253ae6e641e4880c4cf6b043e52aabcbc37a090306b8661dac66`
- PostgreSQL fixture: `sha256:c869a0da3d95b9c7c0e23b5c69fbca96d40439155946f93684f491dd81376415`
- Redis: `sha256:3a17a97bb6c7d9a7ee1bd3d5ecf7c6d02adf4bfd9fe73a974b3767b442dfbfaa`

The official Python source is pinned to registry index
`sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df`.
The Node base remains `sha256:0e2646ab57e77b7a384a0cb59b6815b182c77e1f9c3ba36bd8435bd9c4e6680e`.
The PostgreSQL fixture source uses the verified upstream registry reference
`docker.io/library/postgres@sha256:837bed18782820fe967067cb5328b02b0d9992c1be9a37ee0c9c492cfc03af3b`,
whose local config image ID is `sha256:39d36505873241b90584a61078c0a3af0a226a363854fcc2d722a72ce7a00500`.
Registry manifest digests and local config image IDs are recorded separately.

## Executed verification and scanner trust

**75 targeted tests pass with zero failures/errors/skips:** 34 actual TLS/OIDC-fixture/
session/Chromium/runtime checks, 27 actual processing containment probes, 2 exact native
table geometry cases, 6 physical/WAL recovery cases and 6 adversarial inventory cases.
The final recovery uses both repaired images, source offline, and verifies the named
post-backup WAL point, roles/RLS, signed objects, audits, negative inputs and source
preservation. Ruff/formatting pass for the new helper/tests and strict mypy passes for
the helper. Earlier broad suites are historical and were not unnecessarily repeated.
[Counts](image-security-2026-11-22/acceptance.json),
[recovery](image-security-2026-11-22/physical-recovery-report.json),
[observed web controls](image-security-2026-11-22/web-runtime-controls.json).

Trivy **0.76.2** assets match official release checksums and GitHub asset SHA256 values.
Cosign **3.1.4**, bootstrapped from checksum-verified official HTTPS assets, verifies
Trivy's Sigstore bundle against the exact reusable-release workflow/tag and GitHub
Actions issuer. An incorrect workflow identity actually fails verification. Cosign's
own bootstrap publisher signature was not independently verified. No signing/login
credential is used and no release signature is created for CivicTrace.
[Scanner provenance](image-security-2026-11-22/scanner-provenance.json),
[signature results](image-security-2026-11-22/scanner-identity-results.json).

All images are exported from exact already-local IDs. The exported config SHA256 must
match the image ID before scanning. One current advisory database from the official
GHCR repository is hashed and used with updates disabled, offline dependency analysis,
telemetry disabled and an explicitly empty ignorefile. It was less than 72 hours old.
[Database record](image-security-2026-11-22/advisory-database.json).
Current CycloneDX SBOMs retain actual image-ID properties. The offline validator binds
both report and SBOM to the expected immutable image, checks required Next/PyMuPDF/
Pydantic versions and rejects empty or missing inventories. It preserves every finding.

Curated reports retain every package/finding record with severity, status, fix version
and primary URL. Repeated advisory prose/CVSS details are omitted. Their original raw
report hashes are retained; the separate handoff ZIP includes those exact raw JSONs.
Scanner binaries, image archives/layers, advisory DB/cache, private state, certificates'
private keys and physical backups are excluded from Git and the handoff.
Package inventory is not exhaustive native-code assurance: bundled C/C++ libraries,
toolchain provenance, reachability, vendor backports and scanner blind spots still need review.

## Remaining acceptance and required external inputs

- [x] Local immutable images, SBOMs, available-fix remediation and actual functional
  checks measured. All owned PostgreSQL/web/session-Redis services are stopped.
- [x] Original Windows checkout remains at aa221bf; all 30 protected Riverside files
  are unchanged, without SQLite companions. No migrations, application lockfile, model
  registry or canonical evidence changed.
- [ ] Independent security disposition of residual high/critical/unknown findings and
  bundled native code. Review vendor applicability, approved base/distro updates or
  explicitly reviewed exceptions/VEX with expiry. No automatic waiver is supplied.
  For example, Debian explains that the zlib MiniZip finding involves code not built
  into the affected bookworm binary; the raw finding is still retained for review.
- [ ] Approved release signer/registry identity, image signature/attestation policy and
  independent release reviewer. No production signer identity or private key is invented.
- [ ] Intended deployment Linux host/runtime/security policy for actual containment,
  including the separate hostile supervisor hard-crash/reaping acceptance.
- [ ] Existing staging PostgreSQL and broker/session Redis endpoints/identities with
  TLS CA trust, required roles/FORCE RLS, ACLs, persistence/HA and authorized test scope.
- [ ] Registered provider-neutral OIDC issuer/client/audience/scopes and HTTPS callback,
  deployed ingress/private-backend TLS, shared session storage, approved secret-manager
  references and certificate/session/key rotation plan. Supply references through the
  intended secure configuration path; do not send passwords or tokens in chat.
- [ ] Independent failure-domain WAL/database/object backups and versioned retention,
  disposable restore target, measured disaster RPO/RTO and approved signing-key/KMS
  recovery. This host's physical fixture does not prove off-host durability or key recovery.

The previous local-fixtures instruction is preserved. No cloud resources, database
migration on real evidence, main merge, registry publication or CivicTrace deployment occurred.

## Exact next local Linux session

Retain the reviewed Ubuntu-24.04 WSL2 native checkout/venv and rootless Podman runtime,
user-systemd/cgroup delegation and the four immutable images above. Keep the private
owned fixture state/data at their recorded native paths. Browser verification additionally
needs the existing Node runtime, Chromium/NSS manifest and unexpired private TLS fixture;
create a fresh guarded fixture after expiry, without disabling certificate validation.

```sh
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
. /home/venuvikaas/civictrace-linux-acceptance-20261121/runtime-env.sh
. /home/venuvikaas/civictrace-linux-acceptance-20261121/appliance-env.sh
export CIVICTRACE_PROCESSING_IMAGE=sha256:a25991b3a6df253ae6e641e4880c4cf6b043e52aabcbc37a090306b8661dac66
root=/home/venuvikaas/civictrace-image-security-20261122
state=$(cat "$root/active-physical-state-path.txt")
.venv/bin/python -B scripts/verify_physical_recovery.py --state "$state"
# The runner stops all its owned PostgreSQL services on exit.
```

The offline inventory helper requires explicit report/SBOM/image/output arguments;
use --required-package next=16.4.6 for web and pymupdf=2.1/pydantic=2.14.1 for processing.
--require-no-fixable-high validates remediation; --require-no-high still refuses these
images. It never pulls, starts, signs or deploys anything and refuses output overwrites.
Reproduce scans with the recorded Trivy binary/database and exact private archives,
using image --input, --scanners vuln, --pkg-types os,library, --skip-db-update,
--skip-java-db-update, --offline-scan, --ignorefile '' and --disable-telemetry; convert
the JSON to CycloneDX with trivy convert. Hash-bind the archive config to its image ID.
Refresh the advisory database for a new session and record the new hash/date; this
snapshot is not a perpetual vulnerability clearance.

References: [Trivy archive scanning](https://trivy.dev/docs/latest/target/container_image/),
[Trivy signature verification](https://trivy.dev/docs/latest/getting-started/signature-verification/),
[Python 3.12.16](https://www.python.org/downloads/release/python-31216/),
[Node security release](https://nodejs.org/en/blog/vulnerability/november-2026-security-releases),
[PostgreSQL 17.12](https://www.postgresql.org/docs/17/release-17-12.html),
[Redis 7.4.12](https://raw.githubusercontent.com/redis/redis/7.4.12/00-RELEASENOTES),
[Debian MiniZip applicability](https://security-tracker.debian.org/tracker/CVE-2023-45853).
