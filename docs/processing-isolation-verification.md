# P1 processing isolation — execution ledger

## Actual Linux follow-up — 21 November 2026

**27 actual strict containment passes, 0 failed, 0 skipped** on repaired code
`714c2814b9adb9670a0da408d5fc44612941a216` (`p1/linux-containment-acceptance-20261121`), with
Podman 5.8.10 rootless in Ubuntu 24.04.5/WSL2. Three real poisoned-container output
checks and 46 affected application regressions also pass; kernel counters prove
CPU throttling, 512 MiB OOM enforcement and zero swap.

See the [complete measured record](verification/linux-containment-2026-11-21.md)
for image/base identity, corrections, commands, per-control evidence, retained
limitations and remaining production/independent-review gates. The frozen aa221bf
RC and Windows checkout were not changed or merged. The records below describe
the earlier Windows state; their blocked/skipped results remain historical.


The original Windows build/verification history below is retained. The later
[checkpoint and Linux acceptance follow-up](#checkpoint-and-linux-acceptance-follow-up)
records the pushed implementation SHA and the fresh host/gate assessment.

## Status and checkpoint

**Partial implementation with the required actual Linux OS gate BLOCKED.** The
Windows host has no Docker/Podman and WSL reports not installed. No virtualization
feature, runtime service, production deployment, commit or push is performed.
Configured container flags, synthetic subprocess tests and mocked refusals are
not reported as OS-containment evidence.

Started clean at `031bc40e249df82cacac08b8f33be299a05fedbb` on
`p1/postgresql-rls-integrity`; working branch `p1/untrusted-file-isolation`.
GPT-6.1 Sol performs the authorized implementation and critical self-review, **not
independent-model or external security certification**. Scope: ARC-06/SEC-03 and
related provenance/worker/authorization requirements; ADR023–027.

Architecture, complete parser inventory and supported/unsafe profiles are in
ADR027, `docs/processing-boundary-inventory.md` and
`docs/runbooks/processing-isolation.md`. No migration is introduced; no Riverside
record is migrated, regenerated, reprocessed or promoted.

## Environment and execution record (updated during verification)

Windows 11 Home Single Language x64, version 10.0.26200; Python 3.12.10;
PyMuPDF distribution 2.0; Pydantic 2.14.1; FastAPI 0.118.3; Starlette 0.48.0;
cryptography 50.0.2; zlib runtime 1.3.1. Linux/Podman/image build versions are
unavailable/unverified. All mutable test data is disposable.

- Initial contract/default-refusal tests: **21 passed**, then **22 passed** with
  an explicitly pinned real native **unsafe synthetic** subprocess.
- First processing/geometry/contract batch: **37 passed**, 31.13s.
- Expanded boundary/staging/application/worker batch: **66 passed**, 62.10s;
  JUnit `%LOCALAPPDATA%\Temp\opencode\isolation-core-a4d782.xml`.
- Focused signed-export compatibility: **21 passed**, 278.48s;
  JUnit `isolation-export-a4d782.xml` under that disposable parent.
- Strict command `python -B scripts/verify_processing_isolation.py`: exits **1**,
  `BLOCKED: sandbox_unavailable; no actual Linux containment result`.
- Initial direct Linux attack-file collection: **26 skipped**, not passing OS controls;
  a private-scratch exhaustion case was subsequently added to the blocked matrix.
  Final collection is **27 skipped**; the actual strict gate still exits **1/BLOCKED**.
- Initial crypto/renderer combined run: **262 passed, 9 failed, 43 errors**. Module
  fixtures preceded the function-scoped synthetic opt-in; legacy child-launch
  tests expected the old executable/protocol, and CLI accidentally imported the
  application adapter. Corrected scope/explicit child envelope and restored a
  DB/application-independent CLI decoder port; no policy fallback was enabled.
- Relevant failure rechecks: **18 renderer passed / 123 deselected**, 13.48s;
  **7 CLI/DEFLATE passed / 166 deselected**, 9.08s, followed by the full corrected
  **314-pass** command below. Deselection is not a skipped/passed test.
- The extraction compatibility batch initially had **4 passed / 3 failed** because
  old OCR tests supplied zero-dimension malformed PNG headers. Replaced those
  synthetic fixtures with a valid generated PNG, retaining strict output validation;
  the complete seven-case file then passed. Parent-injected OCR plugins remain unused.

## Final executed commands and results

Use `$py = ".venv-local\Scripts\python.exe"` at repository root. These are separate,
overlapping focused batches, not a full release-suite or unique-test total. Every
passing batch below has **zero failures/errors/skips**; the disclosure selector
additionally has 50 deselected cases. The Linux gate remains separate and blocked.

```powershell
# Boundaries, staging, failed/poisoned/canceled import, real synthetic child, worker:
& $py -B -m pytest -q tests/test_processing_boundary.py tests/test_processing_isolation_integration.py tests/test_phase2_ingest.py tests/test_phase3_processing.py tests/test_phase3_rotation.py tests/test_worker_identity_boundary.py --tb=short --show-capture=no
# 72 passed, 36.60s. Final JUnit: isolation-core-final-d0e615.xml.

# Complete signed-package/renderer adversarial regression:
& $py -B -m pytest -q tests/test_secure_package_integrity.py tests/test_secure_report_renderer.py --tb=short --show-capture=no
# 314 passed, 138.32s. JUnit: isolation-crypto-final-b7c493.xml.

# Authentication, current authority, P1 evidence/control/review:
& $py -B -m pytest -q tests/test_authentication_boundary.py tests/test_authz_workspace_isolation.py tests/test_worker_identity_boundary.py tests/test_phase1_cases_api.py tests/test_phase2_ingest.py tests/test_p1_evidence_verification.py tests/test_p1_control_integrity.py tests/test_p1_review_integrity.py tests/test_phase10_review.py --tb=short --show-capture=no
# 312 passed, 397.88s. JUnit: isolation-p1-final-b7c493.xml.

& $py -B -m pytest -q tests/test_phase11_export.py tests/test_phase12_signed_export.py --tb=short --show-capture=no
# 21 passed, 278.48s. JUnit: isolation-export-a4d782.xml.

& $py -B -m pytest -q tests/test_secure_disclosure_integration.py -k "approved_whole or unreviewed_sensitive or invalid_redaction or redaction_approval or stale_revoked" --tb=short --show-capture=no
# 19 passed / 50 deselected, 240.00s. JUnit: isolation-disclosure-b7c493.xml.

& $py -B -m pytest -q tests/test_extraction_pymupdf_fallback.py --tb=short --show-capture=no
# 7 passed, 69.02s; repeatability, valid synthetic PNG and no parent OCR plugin.

$pg = "C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\civictrace-pg-test-1e_kpfo2\state.json"
& $py -B scripts/run_postgres_tests.py --state $pg
# 428 passed, 85.44s, actual PostgreSQL 17.11; 0 failures/errors/skips.
```

JUnit files named above are under `%LOCALAPPDATA%\Temp\opencode`; mutable tests used
the matching disposable `*-tmp` basetemp directories. The final core command used
`--junitxml <parent>\isolation-core-final-d0e615.xml --basetemp
<parent>\isolation-core-final-d0e615-tmp`; the crypto/P1/disclosure commands used
their named `*-b7c493` XML/tmp paths and export used `*-a4d782`. PostgreSQL's runner
writes `postgres-acceptance.xml` under its guarded cluster root. Password-bearing
state files/test databases/signing fixtures stay outside Git; never print/copy them.

PostgreSQL was freshly provisioned from the existing official portable binaries,
loopback port **49289**, with real ct_runtime/control/maintenance/migration roles.
The actual 0001–0015 chain, 79 ENABLE/FORCE RLS data/config tables, nonspoofable
context/pool tests, ownership/audit/history tests, actual API signed-export journey
and bound worker all passed. No new migration or role bypass was added. Parser work
in those integration journeys is explicitly unsafe synthetic compatibility; this
does not turn PostgreSQL evidence into Linux sandbox proof.

Final configured checks:

```powershell
& $py -B -m ruff check civictrace apps/api scripts tests --output-format=concise
& $py -B -m ruff format --check civictrace apps/api scripts tests
& $py -B -m mypy civictrace apps/api
& $py -B scripts/export_openapi.py --out packages/api-client/openapi.json --check
git diff --check
```

Ruff passed; **182 files formatted**; mypy **97 source files** passed; OpenAPI drift
and whitespace passed. The public route set/DTO schema is preserved; processing
unavailability now has safe 503/conflict status semantics and uploads stream with
the 16MiB cap. Frontend is unchanged, so no frontend suite/build is newly claimed.
No locked evaluation split, model-quality evaluation, image build, production
rollout, paid provider, Redis delivery certification or independent review was run.

## Required attack outcomes, individually classified

| # | Attack / control | Evidence status |
|---|---|---|
| 1 | Read protected host file | Linux fixture/probe implemented; OS gate blocked |
| 2 | Read private application credential file | Linux fixture/probe implemented; OS gate blocked; portable environment canary passes |
| 3 | Obtain DB credential/connection | Linux private-file/live-listener probes implemented; OS gate blocked; no inherited DB environment in actual synthetic child |
| 4 | Read signing-key fixture | Linux fixture/probe implemented; OS gate blocked; signing environment canary passes |
| 5 | Read another workspace input | No shared file staging; binding/nonce app tests pass; Linux host-file probe blocked |
| 6 | Modify immutable input | Input hash/size checked in app; no input mount; Linux mutation probe blocked |
| 7 | Write outside allowed output | Output paths/files unsupported by protocol; malformed/path-bearing outputs rejected; Linux root/traversal writes blocked from verification |
| 8 | Outbound connections/DNS/host socket | Actual listener/DNS/socket Linux probes implemented; OS gate blocked, not a Windows guarantee |
| 9 | Unlimited descendants/unexpected exec | Exec inside appliance may occur under PID/namespace limits; actual PID-exhaustion probe blocked |
| 10 | Unlimited memory | 512MiB configured/startup-checked; actual OOM probe blocked |
| 11 | Unlimited CPU | One CPU quota plus deadline configured; actual CPU attack blocked |
| 12 | Exceed deadline | Actual portable parent timeout passes; entire-container/descendant termination proof blocked |
| 13 | Unbounded stdout/stderr | Actual bounded subprocess tests pass; 12MiB stdout / 64KiB stderr |
| 14 | Symlink/hard-link/path escape | No shared staging/output-path import; actual Linux symlink/hard-link probes blocked |
| 15 | Malformed/oversized/contradictory output | Application-tested: duplicate/deep JSON, closed archive/observation fields, text/count/geometry/numeric caps |
| 16 | Assert verified evidence/reviewer authority | Application-tested: fields rejected and atomic import fails; new observations need visual verification regardless of confidence |
| 17 | Foreign job/input/stale replay | Application-tested: exact binding/nonce/hash/profile and active-run identity; old unbound jobs denied |
| 18 | Authoritative partial state on failure | Application-tested: poisoned/failed/canceled result creates no pages/regions; original digest survives; DB import rollback |

Resource/file/kernel controls remain **configured but runtime-unverified** on Linux
and **unsupported** in Windows unsafe mode. The actual Linux suite additionally
tests private tmpfs exhaustion, UID/seccomp/NoNewPrivs/cgroup values and no surviving
job containers. Mocked metadata and skipped nodes are not substituted for these.

## Control classification

| Control group | Actual status in this environment |
|---|---|
| Default strict refusal; explicit production/ACK/hash gates | Application-tested; no parser fallback |
| Identity/hash/profile/nonce, closed fields, numeric/geometry/text/size limits | Application-tested; not proof that observations are true |
| Forged reviewer/verified fields, malformed output, cancellation before import, unbound jobs | Application-tested against actual DB commands and synthetic child output |
| Secret-free child environment, portable stdout/stderr caps and timeout | Actual subprocess-tested; no Windows filesystem/network/memory/PID containment claim |
| Host/credential/DB/signing files, other workspace input, input mutation, output traversal/symlinks/hardlinks | Linux configuration/actual attack tests implemented; **OS gate blocked** |
| No network/DNS/control sockets; no inherited app descriptors | Linux configuration/actual attack tests implemented; **OS gate blocked** |
| Non-root/user namespaces, no_new_privileges, seccomp, read-only root | Configured and runtime-checked by appliance; **not runtime-verified here** |
| CPU/memory/PIDs/tmpfs and whole-container descendant cancellation | Configured; actual heavy attack tests **blocked**; unsupported for Windows unsafe profile |
| Real model OCR, Office conversion, external scanner confinement, AppArmor certification | Unsupported/unverified; no implicit fallback |

The Linux suite requires a real local rootless runtime and checks exact failures,
positive extraction and absence of surviving job containers. Its skips do not
close acceptance. Kernel/runtime/image vulnerabilities, trusted control credentials,
browser PDF.js/user-agent isolation, multi-host delivery/revocation and crash recovery
remain deployment boundaries. A compromised parser can fabricate observations;
human value verification/review remains authoritative regardless of confidence.

## Critical self-review and residual implementation boundaries

| Severity / module | Problem and why it matters | Evidence / correction |
|---|---|---|
| Critical — old sandbox callback | A separate network probe did not restrict the callable; native code had worker access | Callback path now always refuses; one-job pipe/appliance path and strict-denial tests |
| High — ingestion / native parser paths | qpdf, ZIP construction and extraction ran in trusted processes | API PDF check reduced to bounded envelope predicates; ZIP/native interpretation confined or refused; no external scanner fallback |
| High — returned authority / confidence | Syntactic JSON, guessed IDs or a processor confidence score must not establish evidence/review | Closed bound schemas, aggregate/geometry checks, current active-run validation and explicit visual verification for new origin-tagged observations |
| High — transactions / cancellation | Holding a workspace lock across a parser prevents effective cancellation; partial imports can survive careless exception handling | Audited prepare and guarded atomic import, released execution lock, current cancellation/authority checks, rollback and poisoned-result tests |
| High — renderer / verifier | A raw child is not confinement; native decompression and application-loaded offline CLI expanded the privileged boundary | Report work uses the same supervisor; native DEFLATE through an explicit port; full 314-case renderer/crypto regression including guarded DB-independent CLI |
| High — actual OS acceptance | Windows cannot establish Linux filesystem/network/resource containment | Strict refuses; the OS gate exits blocked; no mock, skipped test, image arguments or synthetic child is counted as Linux proof |

The parser is not a truth oracle. Schema/binding checks do not prove that its
observations are accurate; authorized human verification remains necessary. Existing
passive/native report validation and cryptographic contracts are retained, not an
independent proof against arbitrary compromised kernel/runtime/native code. There
is no claim of complete protection against every parser vulnerability, PDF object
nesting/decompression strategy, browser PDF.js exploit, covert channel or resource
amplification across arbitrarily many authorized concurrent jobs.

The current container target/image build has not run. Podman JSON/flag compatibility,
subordinate IDs, cgroup delegation/swap limits, seccomp policy, native Linux wheels,
base-image patches and host-kernel/runtime security remain required deployment
verification. Child startup refuses missing resource/UID/PID/root/tmpfs conditions;
unsupported controls cannot become an unsafe fallback. AppArmor, complete syscall
denial and crash/power-loss descendant reaping are not certified. Executing another
process inside the appliance is constrained by namespaces/cgroups, not universally
forbidden. Windows unsafe execution has no descendant/memory/network/FS guarantee.

Compatibility changes are deliberate: strict unavailable denies new native work;
input cap is 16MiB; old in-process callable hooks are gone; real OCR/model downloads,
Office conversion and external scanner are unsupported; old canonical malformed
fixtures work only under explicit synthetic compatibility. Prior stored results
are historical; no record is backfilled. Signatures/manifests/trust policy are not
changed. No production browser login, queue/broker ACL or broader concurrency/revocation
claim is added. Orphaned non-authoritative store objects and running metadata after
a revoked/crashed worker require reviewed recovery, not a parser/service bypass.

## Exact intended file manifest

37 paths: 23 modified tracked files and 14 added/untracked source/documentation files.
The extraction implementation moves behind the private appliance engine; the facade
remains at its original import path. No local DB, private key, uploaded document,
generated PDF/package, JUnit file, container image or runtime state belongs here.

```text
.env.example
apps/api/routers_corpus.py
apps/api/routers_processing.py
civictrace/application/export.py
civictrace/application/ingest.py
civictrace/application/integrity.py
civictrace/application/processing.py
civictrace/domain/package_integrity.py
civictrace/infrastructure/document_engine.py
civictrace/infrastructure/extract.py
civictrace/infrastructure/processing_contract.py
civictrace/infrastructure/processing_runner.py
civictrace/infrastructure/processor_worker.py
civictrace/infrastructure/report_renderer.py
civictrace/infrastructure/report_worker.py
civictrace/infrastructure/safety.py
civictrace/infrastructure/sandbox.py
civictrace/infrastructure/sandbox_probe.py
deploy/processing/Containerfile
docs/adr/010-processing-profile.md
docs/adr/027-untrusted-file-processing-isolation.md
docs/architecture.md
docs/processing-boundary-inventory.md
docs/processing-isolation-verification.md
docs/runbooks/processing-isolation.md
docs/threat-model/threat-model.md
docs/traceability.md
scripts/verify_package.py
scripts/verify_processing_isolation.py
tests/conftest.py
tests/test_extraction_pymupdf_fallback.py
tests/test_linux_processing_isolation.py
tests/test_phase3_processing.py
tests/test_processing_boundary.py
tests/test_processing_isolation_integration.py
tests/test_secure_package_integrity.py
tests/test_secure_report_renderer.py
```

## Riverside baseline

All **30 files** matched the recorded baseline before implementation; SQLite
journal/WAL companions were absent. Inventory digests (relative paths/content):

- `var/local/civictrace.db` (1): `f932ac2360da8d7c8cd1d72dfc791c5dcd3c37465b7be788a5f30f9350ca5b03`
- `var/local/store` (23): `76e4689fab3b4a41c02d7dd2936ddf24ddb52c2064706fadd91590dc9b7d2b21`
- `var/local/investigation-demo/state.json` (1): `cca57c9484e569d0336bc3b62a95117161922b43a8370e9491e67ac6920a6c5e`
- `fixtures/demo/riverside-2024/generated` (5): `c32dc997230153e39604579970c71fb593e084f7bf38b1b7dc212560c7a9f4c2`

Final inventory verification matched **all four baseline digests / all 30 files**,
with no SQLite journal/WAL companions. This preserves the original five PDFs,
six pages, 123 regions, table/cell/link/provisional-computation records and existing
development dispositions byte-for-byte. No human approval, redaction, export or
identity record was created in Riverside. Its originals were not reprocessed to
obtain test coverage; the final check was hashing only.

## Final cleanup and Git state

The owned disposable PostgreSQL instance was stopped successfully with:

```powershell
& $py -B scripts/disposable_postgres.py stop --state $pg
```

Post-shutdown checks found **0 PostgreSQL/pg_ctl processes, 0 parser/worker/pytest
processes and 0 listeners on 49289/3000/8000**. Logs/databases/keys/generated fixtures
and JUnit evidence remain outside the workspace for inspection; no evidence was
deleted to make a check pass. No OCI container ran because the strict OS gate is
unavailable; the implementation's container cleanup is not certified by this.

Branch `p1/untrusted-file-isolation`, HEAD
`031bc40e249df82cacac08b8f33be299a05fedbb`, index empty, working tree contains exactly
the 37 implementation/documentation paths above (23 modified / 14 new). No commit,
push, merge, deployment, history rewrite or Git configuration change. No production
credentials or runtime state is included. The preexisting development placeholders
in `.env.example` are not newly introduced secrets.

Until the actual Linux gate runs, full mission acceptance remains **BLOCKED** even
though the recorded application, P1, cryptographic and PostgreSQL regressions pass.

## Checkpoint and Linux acceptance follow-up

### Auditable implementation checkpoint

- Commit: **`a39719aad010a38cf2dc69f43d9127744d2a6ca8`**.
- Message: `feat(security): isolate untrusted file processing`.
- Parent: `031bc40e249df82cacac08b8f33be299a05fedbb`.
- Branch pushed: `origin/p1/untrusted-file-isolation`.
- Exactly the 37 manifest paths above, 3518 insertions / 924 deletions; reviewed
  staged tree `c9dfb9da9b108d2bbd5407f02ed98408bd761fd7`.
- Local HEAD, explicitly fetched remote-tracking ref and `git ls-remote` branch
  all matched the full commit SHA. Working tree/index were clean after push.
- Complete staged diff and credentials/artifact paths reviewed;
  `git diff --cached --check` passed. No new password-bearing URL/private key/token,
  local DB, runtime log, generated screenshot/report or environment was included.
  The old `.env.example` development-placeholder URL was verified against the parent.
  Git text EOL normalization was the only byte difference from the verified source.
- The existing commit author identity was supplied through command-local environment
  variables and restored afterwards; no Git configuration/history rewrite.

This checkpoints implementation, **not Linux containment acceptance**. All earlier
"uncommitted"/"no push" statements are the preserved pre-checkpoint build record.
The previously reported Windows/P1/crypto/PostgreSQL tests were not relabelled as
new executions, rerun unnecessarily or treated as OS-isolation evidence.

### Read-only host capabilities

| Probe | Actual observation |
|---|---|
| `Get-CimInstance Win32_OperatingSystem` | Microsoft Windows 11 Home Single Language, 10.0.26200, 64-bit |
| Processor / address width | Intel Core 7 240H, 64-bit |
| Processor virtualization flags | VirtualizationFirmwareEnabled, VMMonitorModeExtensions and SecondLevelAddressTranslationExtensions all reported false |
| Hypervisor / DeviceGuard | HypervisorPresent **true**; VirtualizationBasedSecurityStatus **2 (running)**; SecurityServicesRunning `[2]` |
| Optional feature state | VirtualMachinePlatform, HypervisorPlatform and Microsoft-Windows-Subsystem-Linux each report InstallState **2 (disabled)** |
| `Get-Command` runtime/VM tools | Only `wsl.exe` and `ssh.exe` found among WSL/Docker/Podman/SSH/Multipass/Lima/Vagrant/QEMU/VirtualBox/VMware commands |
| Runtime services | No matching Docker/Podman/WSL/vmcompute service returned; no VM/SSH execution endpoint established |
| `wsl.exe --status` | Exit **50**: "The Windows Subsystem for Linux is not installed" |
| `wsl.exe --list --verbose` | Exit **1**, same not-installed diagnostic; no usable distribution |
| Endpoint environment (presence only, no secret values dumped) | SSH connection/agent, WSL distribution, container/Docker host/connection, CivicTrace Linux/sandbox host and pinned processing-image variables absent |
| GitHub CLI | `gh auth status`: not logged into any GitHub host; Git push authentication is not an interactive Linux execution session |
| Existing repository CI | `ubuntu-latest` jobs exist, but no strict appliance build/pinned image/`CIVICTRACE_LINUX_SANDBOX_TESTS=1` gate is configured; ordinary CI pytest skips are not containment proof |
| Existing appliance build path | `deploy/processing/Containerfile` and strict supervisor/gate present at the checkpoint |

The false processor flags are **not a conclusive statement that hardware lacks
virtualization or BIOS virtualization is disabled**: a hypervisor and VBS are already
running and may mask those flags. The decisive blocker is the absence of a usable
Linux/rootless Podman session, not an inferred BIOS repair. An SSH client alone is
not an accessible Linux host. No authorized target was supplied/discovered in the
selected runtime/environment/repository probes; no LAN scan, private-key access or
unsolicited remote connection was performed. Existing CI configuration was inspected,
not changed or dispatched as a substitute strict gate.

### Fresh gate attempt and exact outcome

From repository root using the project Python 3.12.10 environment:

```powershell
& ".venv-local\Scripts\python.exe" -B scripts/verify_processing_isolation.py
# Exit 1: BLOCKED: sandbox_unavailable; no actual Linux containment result

& ".venv-local\Scripts\python.exe" -B -m pytest -q tests/test_linux_processing_isolation.py --tb=short --show-capture=no --junitxml "C:\Users\VENUVI~1\AppData\Local\Temp\opencode\isolation-checkpoint-linux-attempt-e2f726.xml" --basetemp "C:\Users\VENUVI~1\AppData\Local\Temp\opencode\isolation-checkpoint-linux-attempt-e2f726-tmp"
# 27 skipped; 0 passed, 0 failed/errors. These probes did not execute against Linux.
```

No appliance image was built: image identity/digest and actual Linux/Podman/kernel
versions remain **unavailable / unverified**. No new OS-enforcement control is proven
by this attempt; the earlier application-validation classifications remain intact.
No source repair, weaker assertion, privileged container, unsafe fallback, mocked
Linux result or new database migration was introduced.

No WSL/runtime installation, optional-feature enablement, BIOS/UEFI edit, host reboot,
system-wide virtualization change, paid resource, merge or deployment was performed.
Installing/configuring such a facility requires explicit authorization first.

### Follow-up state and exact next action

Follow-up branch: `p1/processing-isolation-linux-acceptance`, at the checkpoint SHA.
Only this ledger and `docs/runbooks/processing-isolation.md` are amended, uncommitted
and unstaged, to record the assessment and reproducible handoff. The implementation
branch remains pushed at the matching SHA; no post-checkpoint security repair exists.

All 30 protected Riverside files again match their four recorded inventory digests;
no SQLite journal/WAL companions, migration, PDF reprocessing, review approval/export
or provisional computation change. Checks use hashing only and disposable synthetic
test fixtures. The index remains empty and the two documentation paths are the only
follow-up working-tree changes.

**Required next action:** provide a reviewed non-root Linux session with local
rootless Podman 5.x, delegated cgroup v2 CPU/memory/PID/swap controls, subordinate
UID/GID ranges and seccomp. Then execute the runbook's
[checkpoint acceptance handoff](runbooks/processing-isolation.md#reproducible-checkpoint-acceptance-handoff),
record the actual image ID/runtime versions and require **27 passed, zero skipped**.
If it finds defects, fix them on this follow-up branch and rerun relevant regressions;
do not silently loosen required controls. Until then Linux acceptance remains
**BLOCKED**, and implementation/self-review is not independent security certification.
