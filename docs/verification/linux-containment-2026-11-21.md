# Actual Linux containment acceptance — 21 November 2026

**Passed on the repaired follow-up, not the frozen release candidate.** Starting RC
`aa221bf6b42c3eb1ea4144978cca7bcd9dd95569` exposed real defects. Verified code commit:
`714c2814b9adb9670a0da408d5fc44612941a216` on `p1/linux-containment-acceptance-20261121`.
The native Windows checkout remains clean at the starting RC; no merge or deployment.

Codex performed implementation and critical self-review. This record is not independent
security certification or production release acceptance. Earlier Windows skips remain
historical blocked evidence, not Linux passes.

## Actual results

| Execution | Passed | Failed/errors | Skipped | Evidence |
|---|---:|---:|---:|---|
| Exact strict gate, all original containment probes | 27 | 0 | 0 | [JUnit](linux-containment-2026-11-21/linux-containment.xml), [log](linux-containment-2026-11-21/linux-containment.log) |
| Actual compromised-container stdout and atomic HTTP rejection | 3 | 0 | 0 | [JUnit](linux-containment-2026-11-21/actual-output-rejection.xml), [log](linux-containment-2026-11-21/actual-output-rejection.log) |
| Affected application/extraction regressions | 46 | 0 | 0 | [JUnit](linux-containment-2026-11-21/affected-application-regressions.xml), [log](linux-containment-2026-11-21/affected-application-regressions.log) |

The 46 application checks include explicitly unconfined synthetic compatibility tests;
they are separate from OS containment. The three additional attacks use actual pinned
rootless containers, real native PDF parsing, fake test identity and a disposable SQLite
application database. They do not accept production PostgreSQL or OIDC. Changed-file
Ruff lint and formatting pass. Recorded dependency deprecations are warnings, not skips.

## Reviewed installation and build

The supplied prerequisites were rechecked: Ubuntu 24.04.5 LTS, Python 3.12.3, Git 2.43.0,
non-root UID/GID 1000, systemd PID 1 and running user manager, cgroup v2, delegated
CPU/memory/PID controllers, subordinate UID/GID 100000:65536, newuidmap/newgidmap and
fuse-overlayfs. The checkout is on Linux-native ext4 under
`/home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace`, outside `/mnt/c`.

Ubuntu noble offered Podman 4.9.3. Upstream's [5.8.10 security release](https://github.com/podman-container-tools/podman/releases/tag/v5.8.10)
was published 10 November 2026. Following the official [source-build method](https://podman.io/docs/installation#building-from-source),
its signed source was built as the non-root user at commit
`eacf7fc89d8980899f687f53f657ae40e2597954`, with the official Go 1.26.11 archive verified
against its published SHA-256. The release signature matches the key in the upstream
release-keys repository (fingerprint DE8B74AD67CA2C1D2F56C4EEEB145DD938A3CAF2);
GnuPG correctly does not claim independent Web-of-Trust certification.

Reviewed build/runtime dependencies came from signed Ubuntu noble/noble-updates/
noble-security sources. No foreign Ubuntu suite, third-party repository, remote installer
script or host-security setting was added. Sudo and GitHub browser authentication were
performed personally in a terminal; no credential was incorporated into project files.
Podman is a task-local binary, not an apt-managed installation; its future security updates
remain an operator responsibility. Only the engine features needed here were installed;
this does not verify Quadlet, port forwarding or general Podman features.

Actual runtime: **Podman 5.8.10**, runc **1.3.4-0ubuntu1~24.04.1**, conmon **2.1.10**,
libseccomp **2.5.5**, kernel **6.18.58.1-microsoft-standard-WSL2**. Native overlay on ext4
was used. [Runtime metadata](linux-containment-2026-11-21/runtime.json),
[packages](linux-containment-2026-11-21/runtime-packages.tsv),
[signature](linux-containment-2026-11-21/podman-tag-verification.log) and
[toolchain checksum](linux-containment-2026-11-21/go-checksum.log) preserve the facts.
The task-owned configuration selects runc and the current signed Podman source's
vendored seccomp profile rather than relying on an older distro profile.

The rootless build used `deploy/processing/Containerfile`. Actual dependencies include
Python 3.12.10, PyMuPDF 2.1 and Pydantic 2.14.1; the host venv's resolved package list
is retained separately. The appliance package inventory is in the resource evidence.

- Runtime pin (local immutable image ID): `sha256:c76b2e442ed64c935ee3b306ff9fc74b025a26e47b787e1c8fb995e749e0637d`.
- Local image manifest digest: `sha256:90bc4dff122d64d74cd2ac719d0e2038897b2103cc2e5c5c167cdd2d14e823a1`. This is distinct from the required runtime image-ID pin.
- Base Python image ID: `acf8897bf01a3a0ea273a50a58fc10b6317a3e360bd29aa7c9246a54d7c63e88`.
- Base reported digest: `sha256:97983fa8cc88343512862c62307159a82261c3528dc025f79e5a3f7af43e50b4`; all reported repository digests are in [acceptance.json](linux-containment-2026-11-21/acceptance.json).

The base tag and transitive build dependencies are not a reproducible production
supply-chain attestation. A rebuild can produce another ID and must be reverified.
The older Python base, OS/native libraries, complete SBOM and vulnerability/patch review
remain production acceptance work. No image was published to a registry.

## Reproduced defects and smallest corrections

1. Podman rejects `--dns=none` together with `--network=none`. Removed the incompatible
   DNS argument; the private network namespace remains `none`. Actual host-loopback,
   DNS and host Unix-socket attacks all pass. No network fallback was enabled.
2. A checkout created with umask 077 copied mode-600 worker code into the image.
   UID 65532 received permission denied. The build explicitly gives immutable code
   read/traverse permissions while retaining root ownership and a read-only runtime.
3. PyMuPDF 2.0 eagerly activated ONNX layout pools. The normal PDF timed out at the
   unchanged 20-second deadline; diagnostics reproduced native thread exhaustion.
   The [upstream issue](https://github.com/pymupdf/PyMuPDF/issues/5196) is fixed in 2.1.
   The appliance now pins 2.1 and uses its documented `use_layout(False)` API. The
   returned processor provenance records `pymupdf_layout=disabled`. No retrieval
   model was promoted. Parser quality beyond the affected fixtures is not certified.

The image ID participates in the existing strict processing cache key, so the new
appliance cannot reuse a successful run keyed to the old image. No schema/migration,
authorization grant, approval, source bytes or original artifact was changed.

## Per-control evidence

| Control | Actual observed result |
|---|---|
| Rootless / identity | UID/GID 65532, PID 1; rootless parent maps host 1000 plus subordinate 100000:65536; child has a private automatic user namespace |
| Seccomp / privilege | Seccomp mode 2, NoNewPrivs 1, effective/permitted/bounding capabilities all zero |
| Filesystem / cross-workspace | Host, credential, database, signing and other-workspace sentinels unreadable; originals unchanged; symlink/hard-link and traversal attacks denied |
| Mounts / scratch | Root, /dev and /dev/shm read-only; /tmp is 67,108,864-byte rw,noexec,nodev,nosuid tmpfs; scratch probe wrote 67,108,864 bytes before its bounded failure |
| Network | Private namespace has only loopback; host TCP listener, DNS and host Unix-socket access denied |
| CPU | cpu.max=100000 100000; four competing processes increased nr_throttled by 16 and throttled_usec by 4,748,893 |
| Memory / swap | memory.max=536870912; memory.peak=536870912; one cgroup OOM kill, signal 9; memory.swap.max=0 and memory.swap.current=0 under pressure |
| PID ceiling | pids.max=32; exactly 31 descendants spawned before refusal |
| FD / file / core | Actual limits: 64 FDs, 12 MiB file size, zero core |
| Deadline / cancel / descendants | Actual timeout, cancellation and stream-overflow probes destroy the container; per-test ownership checks and final inventory found no surviving containers |
| Malformed / forged output | Actual child emitted duplicate-key JSON, a foreign workspace binding or forged verification authority; each application run failed with its exact validation code |
| Atomicity / original bytes | All three real-output attacks imported zero derived/page/region/table/cell/image/diagnostic rows; original download SHA-256 stayed identical |

[Kernel counters and mounts](linux-containment-2026-11-21/resource-enforcement.json),
[probe payloads](linux-containment-2026-11-21/control-probe-results.json),
[effective controls](linux-containment-2026-11-21/effective-controls.json) and
[namespace/startup evidence](linux-containment-2026-11-21/base-canary-result.json) are retained.
The resource fixture and launcher are archived as `.py.txt` files next to those records;
they execute inside the same restricted appliance, not an ordinary host subprocess.
The test-only adversarial images are deliberately poisoned and must never be selected
for normal application processing. Their builder never pulls a base or weakens controls.

## Exact acceptance commands and next session

The isolated venv was created with `python3.12 -m venv .venv` and installed using
`python -m pip install -e '.[dev]'`. Inside the existing Ubuntu session:

```sh
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
. ../runtime-env.sh
. ../appliance-env.sh
. .venv/bin/activate
# appliance-env selects the normal immutable c76b2e... image, strict/test/fake auth,
# and unsets both unsafe-processing acknowledgement variables.
export PYTEST_ADDOPTS="--junitxml=../evidence/linux-containment.xml --basetemp=../evidence/pytest-containment"
python -B scripts/verify_processing_isolation.py
unset PYTEST_ADDOPTS

export CIVICTRACE_LINUX_SANDBOX_TESTS=1
export CIVICTRACE_LINUX_OUTPUT_ADVERSARY_IMAGES="$(python -B tests/fixtures/processing-output-adversary/build.py --work-dir ../adversarial-build)"
python -B -m pytest -q tests/test_linux_processing_output_rejection.py --tb=short --show-capture=no --junitxml=../evidence/actual-output-rejection.xml
python -B -m pytest -q tests/test_processing_boundary.py tests/test_processing_isolation_integration.py tests/test_phase3_processing.py --tb=short --show-capture=no --junitxml=../evidence/affected-application-regressions.xml
python -B ../resource-enforcement.py
```

From Windows, enter this distribution using `wsl.exe -d Ubuntu-24.04`. The next session
requires the retained non-root account, subordinate IDs, running user systemd, delegated
CPU/memory/PID controllers, seccomp, native ext4 storage, task-local Podman binary and
profile, venv and exact locally pinned image. Recheck actual versions/image/source before
relying on this record. A changed host, kernel, runtime, image or native source requires
affected checks and a fresh complete strict gate. No WSL/Podman reinstall or host-security
change is needed for this retained session. A fresh host needs the same reviewed setup,
network only for trusted checkout/build dependencies and secure GitHub login if required.

## WSL limitations and release-candidate checklist

AppArmor and SELinux are unavailable in this WSL configuration; neither was disabled by
this work or claimed by ADR027. The non-shared root-mount warning was retained; the
contract does not use host bind mounts and all actual probes pass. Broader LSM policy,
kernel escape resistance, covert channels, hostile Windows administrators, host failure,
VM shutdown and supervisor-crash recovery are not certified. The Windows host controls
the WSL VM and its lifecycle. These results apply to this measured configuration.

- [x] Actual Linux strict gate: 27/0/0 on the repaired follow-up; local build, image pin,
  resource counters, 3 actual atomic-rejection attacks and 46 affected regressions pass.
- [x] Windows checkout remains clean at aa221bf; all 30 protected Riverside hashes match,
  with no SQLite companions. No Riverside data, credentials, .env, signing keys or old
  runtime artifacts were copied. Only disposable synthetic fixtures were processed.
- [ ] Actual production PostgreSQL role separation, frozen schema/FORCE-RLS,
  revocation/concurrency/audit acceptance — [deployment handoff](../deployment-readiness.md).
- [ ] Actual Redis broker/worker outage, acknowledgement-window, redelivery, lease,
  cancellation and duplicate-import recovery — [runbook](../runbooks/queue-delivery.md).
- [ ] Real provider-neutral OIDC issuer/client/audience and exact HTTPS callback; TLS,
  dedicated session Redis/ACLs, secret-managed encryption/signing/application secrets,
  expiry/replay/CSRF/logout/401/403/outage/multi-replica checks — [identity runbook](../runbooks/browser-identity.md).
- [ ] Independent-cluster backup/PITR, retained/versioned objects, managed signing-key
  rotation/recovery and externally trusted post-restore signatures — [restore runbook](../runbooks/restore-drills.md).
- [ ] Independent security, authorization/provenance, image/supply-chain and release
  review, plus remaining evaluation gates under the existing held-out accounting.

Those unchecked gates have no invented credentials or claimed pass. No production
service was created, no database migrated, no model promoted, no main merge made and
CivicTrace was not deployed or published.
