# Security review and approval decision — 22 November 2026

**Current acceptance update:** local implementation review and hosted CI now pass. Production release remains HOLD. See the [current approval checklist](release-approval-2026-11-22.md). Earlier review/evidence below remains historical.

**Release decision: HOLD.** A separate GPT-6.2 Astra reviewer identified a confirmed
HIGH defect in the earlier security gate. It has been reproduced, repaired and locally
verified. Astra then reached its service usage limit before completing the review;
the repair still needs independent re-review. This report is not independent release
approval. Repair code `89e51c08a078cfb3c3396d553daae2093bd10b02` on `p3/security-review-20261122`, parent
`3dbde912422ab87c982460af48f2bc9d352518ef`.
[Machine-readable decision](security-review-2026-11-22/approval-decision.json),
[review status](security-review-2026-11-22/independent-review-status.json).

## Confirmed HIGH finding and repair

At the parent commit, scripts/verify_image_inventory.py:55 treated missing
Vulnerabilities sections as an empty result. Removing all **237 finding records**
from the actual web report preserved its image identity/package inventory/SBOM yet
made --require-no-high exit **0**. Image identity proves neither vulnerability scanner
selection nor the absence of filtering. The separate reviewer found this; the
implementation agent reproduced it without starting services or touching evidence.
[Before proof](security-review-2026-11-22/package-only-before-proof.json).

The JSON reader is now **inventory-only schema v2**. It explicitly reports that
vulnerability acquisition is not verified and grants no security clearance. Both
former security-gate flags are removed and refused with exit **2**, without creating
a security verdict. Historical raw finding counts remain valid; the former reusable
JSON security-gate semantics are withdrawn.
[After proof](security-review-2026-11-22/package-only-after-proof.json).

A separate verify_runtime_image_security.py always performs **fresh vulnerability
acquisition** from an image archive. It accepts no existing scan-report input.
The caller must independently pin the scanner binary, archive and advisory-record
hashes. The archive config must match the immutable image ID, and every layer must
match the config's diff-ID hash. Advisory bytes/metadata are checked against the pinned
record and limited to 72 hours old; they are copied into a fresh private cache without
importing supplied image-analysis caches. The scanner runs with a fresh HOME/config
directory, an environment allowlist and fixed flags: vulnerability scanner enabled,
OS/library packages, every severity retained, no ignorefile/status/unfixed/policy/VEX/
external-SBOM suppression, no automatic DB update or telemetry. Required package types
and application versions must appear. A failed scan, missing coverage, tampering or
stale advisory record grants no pass. The unsigned result receipt is **not an offline
approval token**, and production_acceptance stays false.

## Verification of the actual repaired path

**16 targeted tests pass**, zero failures/errors/skips. These cover the retired flags,
package/image/SBOM mismatches, substituted layers/scanner/database, stale advisory data,
hostile filter/config environment, supplied analysis-cache isolation, missing inventory
types and output symlinks. Ruff, formatting and strict mypy pass for both helpers.
Fake scanner subprocesses in unit tests are explicitly not native image acceptance.
[JUnit](security-review-2026-11-22/review-tests.xml).

The actual pinned Trivy **0.76.2** then rescanned all four unchanged images with fresh
private analysis caches. Every live gate exits **1** and refuses clearance: web **38**,
processor **101**, PostgreSQL fixture **117**, Redis **38** high/critical package records.
These reproduce the prior total **294**, without filters or ignored findings.
[Live results](security-review-2026-11-22/live-final-gates.json). Per-image receipts retain
exact scanner/archive/DB/report/SBOM hashes and actual policy flags. Full raw reports
and SBOMs are in the separate handoff archive; no cache/database/archive/private key is
copied. The earlier 75 image/browser/containment/recovery checks remain historical
evidence for the exact unchanged image IDs; they were not unnecessarily repeated.

## Vendor and critical-component review

All **294 records map to 39 unique CVEs across 12 Debian source packages**. Every row
was matched to the official security tracker's bookworm record, with installed binary
and source versions retained. The vendor database reports all 39 as open; an ignored,
minor/no-DSA or postponed issue is not automatically an accepted application risk.
No VEX, severity downgrade, risk exception or blanket approval has been created.
[Complete triage](security-review-2026-11-22/vendor-triage.json).

| Scanner-critical CVE | Verified review evidence | Decision |
|---|---|---|
| CVE-2023-45853, zlib1g, all four images | Installed zlib is 1:1.2.13.dfsg-1. Debian's packaging note explains the affected MiniZip code is not built into that bookworm binary package. This supports a component-specific non-applicability proposal, not clearance of every bundled native library. | Independent disposition pending; raw findings retained. |
| CVE-2025-7458, libsqlite3-0, processor and PG fixture | Installed 3.40.1-2+deb12u2; Debian still marks bookworm vulnerable. The issue requires crafted arbitrary SQL. No claim is made that container isolation or apparent application non-use is a verified exemption. | Open; no risk acceptance. |
| CVE-2026-6653, libxml2, PG fixture | Installed 2.9.14+dfsg-1.3~deb12u6. The actual PostgreSQL binary links libxml2.so.2. Debian postpones the bookworm issue; there is no evidence here that the deployed database or its XML input surface is safe. | Open; prioritize vendor/base/target review. |

[Installed package and linkage readback](security-review-2026-11-22/critical-package-exposure.json).
Diagnostics used bounded non-root, network-disabled, read-only containers with no
database/evidence mounts; no exploit was executed and no database server was started.
Primary vendor sources: [zlib](https://security-tracker.debian.org/tracker/CVE-2023-45853),
[SQLite](https://security-tracker.debian.org/tracker/CVE-2025-7458),
[libxml2](https://security-tracker.debian.org/tracker/CVE-2026-6653).

## Approval matrix and next review session

- Local defect reproduction/repair and regression verification: **PASS**, implementation
  agent validation only.
- Independent model review: **INCOMPLETE**. User authorized GPT-6.2 Astra instead of
  the unavailable Gemini role. Astra confirmed the original defect, then the service
  usage limit ended its turn. Resume that same authorized reviewer when available;
  do not label the repair independently approved before its recheck.
- Strict current image security gates: **HOLD**. Review the 39 unique CVEs and native
  code, apply reviewed vendor/base changes or obtain explicitly scoped independent
  dispositions; preserve the underlying findings. No exception has been approved.
- Intended deployment-host containment and real production PostgreSQL/Redis/OIDC/
  TLS/session/secrets: **UNVERIFIED**. An existing authorized staging target, registered
  provider/client/callback and secure secret references are required. Local fixture
  results cannot substitute for these targets.
- Independent failure-domain database/WAL/object backups, retention and signing-key/
  KMS recovery: **UNVERIFIED**. Approved off-host recovery infrastructure and a disposable
  target are required.
- Approved artifact signer and human release authority: **NOT RECORDED**. No model or
  generated local key has been presented as a production release approver.

The independent re-review must examine this exact repair and tests, the fresh acquisition
receipts and all open vendor dispositions, then produce severity/file/line/evidence/fix
findings. Its model substitution is already authorized; do not ask the user again.
No merge, publication, deployment, real evidence processing/approval/export, model
promotion, live database change or cloud resource creation occurred. All 30 protected
Riverside files and the original Windows aa221bf checkout remain unchanged.

For a new live scan, use the retained native Ubuntu-24.04 WSL2 checkout/venv, the verified
Trivy binary and private image archive under /home/venuvikaas/civictrace-image-security-20261122.
Supply --scanner/--scanner-sha256, --archive/--archive-sha256, --image, --cache,
--database-record/--database-record-sha256 and a **new** --output directory. Expected
hashes must come from trusted provenance/configuration, not the untrusted report being
reviewed. Use --required-type debian plus node-pkg for web or python-pkg for processing;
use --required-package next=16.4.6 or pymupdf=2.1/pydantic=2.14.1 respectively. Exact
current hashes and acquisition policy are retained in each per-image receipt. The
advisory snapshot must still be current; refresh and repin when it expires. Application
services, OIDC credentials and real evidence are not needed for this scan-only session.

## Complete residual high/critical CVE index

Counts below are package-image records, not independent vulnerabilities. Every item
still awaits an approved disposition.

| CVE | Scanner severity | Debian source | Records | Image roles |
|---|---|---|---:|---|
| [CVE-2023-2953](https://security-tracker.debian.org/tracker/CVE-2023-2953) | HIGH | openldap | 1 | postgres |
| [CVE-2023-45853](https://security-tracker.debian.org/tracker/CVE-2023-45853) | CRITICAL | zlib | 4 | postgres, processor, redis, web |
| [CVE-2025-6020](https://security-tracker.debian.org/tracker/CVE-2025-6020) | HIGH | pam | 16 | postgres, processor, redis, web |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | HIGH | ncurses | 14 | postgres, processor, redis, web |
| [CVE-2025-7458](https://security-tracker.debian.org/tracker/CVE-2025-7458) | CRITICAL | sqlite3 | 2 | postgres, processor |
| [CVE-2026-107364](https://security-tracker.debian.org/tracker/CVE-2026-107364) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112315](https://security-tracker.debian.org/tracker/CVE-2026-112315) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112316](https://security-tracker.debian.org/tracker/CVE-2026-112316) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112317](https://security-tracker.debian.org/tracker/CVE-2026-112317) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112318](https://security-tracker.debian.org/tracker/CVE-2026-112318) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112319](https://security-tracker.debian.org/tracker/CVE-2026-112319) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112320](https://security-tracker.debian.org/tracker/CVE-2026-112320) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112321](https://security-tracker.debian.org/tracker/CVE-2026-112321) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112322](https://security-tracker.debian.org/tracker/CVE-2026-112322) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-112323](https://security-tracker.debian.org/tracker/CVE-2026-112323) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-11822](https://security-tracker.debian.org/tracker/CVE-2026-11822) | HIGH | sqlite3 | 2 | postgres, processor |
| [CVE-2026-11824](https://security-tracker.debian.org/tracker/CVE-2026-11824) | HIGH | sqlite3 | 2 | postgres, processor |
| [CVE-2026-118380](https://security-tracker.debian.org/tracker/CVE-2026-118380) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-119079](https://security-tracker.debian.org/tracker/CVE-2026-119079) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-119373](https://security-tracker.debian.org/tracker/CVE-2026-119373) | HIGH | sqlite3 | 2 | postgres, processor |
| [CVE-2026-119374](https://security-tracker.debian.org/tracker/CVE-2026-119374) | HIGH | sqlite3 | 2 | postgres, processor |
| [CVE-2026-119379](https://security-tracker.debian.org/tracker/CVE-2026-119379) | HIGH | sqlite3 | 2 | postgres, processor |
| [CVE-2026-16742](https://security-tracker.debian.org/tracker/CVE-2026-16742) | HIGH | systemd | 10 | postgres, processor, redis, web |
| [CVE-2026-41992](https://security-tracker.debian.org/tracker/CVE-2026-41992) | HIGH | gzip | 4 | postgres, processor, redis, web |
| [CVE-2026-53613](https://security-tracker.debian.org/tracker/CVE-2026-53613) | HIGH | util-linux | 33 | postgres, processor, redis, web |
| [CVE-2026-53615](https://security-tracker.debian.org/tracker/CVE-2026-53615) | HIGH | util-linux | 33 | postgres, processor, redis, web |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | HIGH | acl | 4 | postgres, processor, redis, web |
| [CVE-2026-6653](https://security-tracker.debian.org/tracker/CVE-2026-6653) | CRITICAL | libxml2 | 1 | postgres |
| [CVE-2026-71199](https://security-tracker.debian.org/tracker/CVE-2026-71199) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-71200](https://security-tracker.debian.org/tracker/CVE-2026-71200) | HIGH | krb5 | 8 | postgres, processor |
| [CVE-2026-74860](https://security-tracker.debian.org/tracker/CVE-2026-74860) | HIGH | libxml2 | 1 | postgres |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | HIGH | util-linux | 33 | postgres, processor, redis, web |
| [CVE-2026-85091](https://security-tracker.debian.org/tracker/CVE-2026-85091) | HIGH | zlib | 4 | postgres, processor, redis, web |
| [CVE-2026-86138](https://security-tracker.debian.org/tracker/CVE-2026-86138) | HIGH | libxml2 | 1 | postgres |
| [CVE-2026-86140](https://security-tracker.debian.org/tracker/CVE-2026-86140) | HIGH | libxml2 | 1 | postgres |
| [CVE-2026-86142](https://security-tracker.debian.org/tracker/CVE-2026-86142) | HIGH | libxml2 | 1 | postgres |
| [CVE-2026-86143](https://security-tracker.debian.org/tracker/CVE-2026-86143) | HIGH | libxml2 | 1 | postgres |
| [CVE-2026-86144](https://security-tracker.debian.org/tracker/CVE-2026-86144) | HIGH | libxml2 | 1 | postgres |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | HIGH | perl | 7 | postgres, processor, redis, web |
