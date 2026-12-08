# Processing isolation: Linux target and Windows behavior

See ADR027 and `docs/processing-boundary-inventory.md`. The implementation target is
**local rootless Podman 5.x on Linux, cgroup v2 with delegated CPU/memory/PID controls,
user namespaces/subuid/subgid ranges and seccomp**. The native Windows application remains fail closed. The repaired Linux follow-up
passed **27 actual probes, 0 failed, 0 skipped** on 21 November 2026; see
[the measured WSL2 record](../verification/linux-containment-2026-11-21.md).
Each different host/image still requires its own complete actual gate.
Do not infer containment from an ordinary subprocess, container arguments, mocks,
WSL's presence, a successful import or synthetic compatibility tests.

## Linux prerequisites and image

An operator must supply an existing reviewed Linux environment and install/configure
the maintained rootless runtime, subordinate IDs and cgroup delegation. This work
does not enable Windows features, install a VM/daemon or configure production hosts.
Do not expose a Docker/Podman/WSL control socket to a processing container or HTTP.
Runtime-control access remains privileged, even with a rootless daemonless runtime.

Build from repository root using the minimal appliance Containerfile:

```sh
podman info --format=json
podman build --file deploy/processing/Containerfile --tag localhost/civictrace-processor:p1 .
podman image inspect localhost/civictrace-processor:p1
# Copy the full image ID, not its mutable tag or a guessed manifest digest:
export CIVICTRACE_PROCESSING_IMAGE="sha256:<full-64-hex-image-ID>"
export CIVICTRACE_PROCESSING_ISOLATION=strict
python -B scripts/verify_processing_isolation.py
```

The Containerfile pins Python 3.12.16, PyMuPDF 2.1 and Pydantic 2.14.1. The repaired
WSL2 build and actual strict gate were executed; optional ONNX layout inference is
explicitly disabled and recorded in processor provenance. Code readability is
independent of the checkout umask. Independent dependency/kernel security review
remains open; exact identities and observed controls are in the measured record.
The base tag is not a production image attestation; review/pin the resulting image,
SBOM, base digest, patches and native libraries before deployment. Jobs never build,
pull images, install dependencies, download model weights or select executables.

The scan OCR candidate packages checksum-verified English Tesseract language
data for PyMuPDF's bundled engine. The strict worker uses page-level OCR for
raster-only PDFs, raster images, and pages with sparse native text over a
large image. It starts up to four OCR pages per request within a ten-second
page-start window and caps working rasters at 10 million pixels. The existing
hard container deadline and resource controls still apply. When OCR is
unavailable, skipped, or yields no usable text, the result records a
page-level diagnostic and the processing run becomes partial. OCR observations
require visual verification. See the [candidate evidence](../verification/scan-ocr-and-blank-fields.md).

The gate refuses missing/unsupported runtime/image configuration before pytest.
Calling pytest directly without an explicitly selected actual runtime skips Linux
nodes; that is a blocked gate, not success. All filesystem/network/resource attack
nodes and normal PDF/image/table fixtures must actually pass on the target host.

## Exact controls and limits

Strict commands are argument arrays, never shell snippets. Runtime uses an allowlisted
environment, disables proxy/host ENV inheritance, has no host mounts, and receives
authorized input bytes only over a bounded stdin pipe. No writable host output
directory exists: JSON observations and one permitted report PDF leave bounded stdout.
Application/store/database credentials and file descriptors are not passed to parsers.

| Control | Configuration / validation |
|---|---|
| User / capabilities | UID/GID 65532; subordinate user namespace; drop ALL; no_new_privileges |
| Namespaces | Private PID/IPC/UTS/cgroup; network none; no host network/PID or socket sharing |
| Filesystem | Read-only image/dependencies; no host home/input/store mounts; only private 64MiB noexec,nodev,nosuid tmpfs |
| Memory / CPU / processes | 512MiB; no added swap; one CPU quota; 32 PIDs; child refuses missing cgroup ceilings |
| Time | 20 seconds attached processing; 12 seconds report work; local control operations have separate 5-second deadlines |
| Streams / descriptors | 24MiB request, 12MiB result, 64KiB stderr; 64 descriptors; zero core; 12MiB file-size limit |
| Input / output | 16MiB input; 100 pages; 10,000 regions; 100 tables / 20,000 cells; 128 images; 40M pixels/image; finite boxes; closed schemas |
| Text / CSV | 4096 chars/field; 1M aggregate raw+normalized chars; 1000 rows / 100 columns; no formulas/macros/converters |
| DEFLATE | 8192-byte input/output chunks, 8MiB expanded member; CRC/length/digests/signatures checked in trusted verifier |

The parent first creates/inspects the configured container; the entry checks actual
UID/PID, NoNewPrivs, seccomp, read-only root, scratch size, ulimits and cgroup/swap
ceilings before native imports. Those checks do
not replace runtime attacks. AppArmor and a complete syscall/covert-channel proof
are not claimed. Limits for every PDF embedded-object nesting/decompression strategy
are not independently measured; outer memory/CPU/deadline ceilings reduce impact.

Timeout, output overflow, revocation/cancellation polling and exceptions destroy the
whole container before the attach CLI is killed. Cleanup errors fail visibly. A
supervisor crash, host/runtime outage or hard power loss still needs operator-owned
orchestration/reaping; this implementation does not certify crash recovery.

## Windows strict default and explicit unsafe synthetic profile

Strict is the default regardless of authentication profile. Windows responds with
`sandbox_unavailable`; it does not silently parse locally. The historical Riverside
SQLite database is not migrated/reprocessed. Existing manual read/citation remains.
WSL2 is an optional operator-provided Linux environment, not an isolation guarantee;
the complete rootless runtime/control/attack gate must pass inside it.

For **deliberately trusted disposable synthetic fixtures only**, an operator can set:

```powershell
$env:CIVICTRACE_ENV = "development"
$env:CIVICTRACE_PROCESSING_ISOLATION = "unsafe-synthetic"
$env:CIVICTRACE_UNSAFE_PROCESSING_ACK = "I_ACCEPT_UNCONFINED_SYNTHETIC_FIXTURES_ONLY"
$env:CIVICTRACE_PROCESSING_FIXTURE_SHA256 = '["<exact-trusted-input-sha256>"]'
```

Each actual request (including report/decoder input) must be pinned independently.
No request field/header can enable the profile. Production refuses it. Test harnesses
explicitly register their generated request hashes; they exercise native execution
and application contracts with **no OS containment claim**. Do not use this for
arbitrary uploads, private cases or resource-exhaustion/escape probes. Windows
subprocess timeout/pipe limits do not guarantee memory/PID/network/filesystem or
descendant containment. Heavy probes cannot run in this profile.

## Operation and recovery

The trusted worker resolves its persisted job and current actor grants. It commits
an audited running generation, executes without holding a DB scope lock, then
reauthorizes and rechecks run ID/nonce/source/digest under the guard before atomic
import. The sandbox has no DB session or ability to establish tenant context.
Result confidence never grants verification; new observations require explicit human
visual verification regardless of processor confidence. Existing approvals remain
bound to their exact material; reprocessing does not promote old or new evidence.

Cancellation changes scoped durable state; the running trusted supervisor polls it
and destroys the sandbox. Retries are explicit authenticated commands; active-run
identity prevents late output from overwriting a newer generation. Broker delivery,
multi-host lease correctness, instantaneous revocation and broad concurrency are
not certified. A revoked/dead worker may leave running metadata for authorized
recovery; no parser output or bypass credential resolves it automatically.

Do not replay failed JSON, mutate original bytes, adopt caller-supplied output paths,
backfill legacy unbound jobs or repair/migrate Riverside. Native parser errors are
stable codes, not document content. External ClamAV is refused until its service
isolation is separately specified; EICAR screening is not a production malware scan.
Store objects orphaned by rolled-back imports can be retained for later reviewed GC.

## Evidence classification

Use `docs/processing-isolation-verification.md` for exact commands/results. It must
separate actual OS-tested controls, application-tested controls, configured but
unverified controls, unsupported capabilities and failures. No independent security
certification, production deployment or model-quality benchmark is implied.

## Reproducible checkpoint acceptance handoff

For final deployment acceptance, use the reviewed **current release-candidate** SHA
from [deployment readiness](../deployment-readiness.md). The frozen a39719a example
below reproduces the earlier isolated implementation only; it does not accept the
current integrated release. Re-run the actual strict gate and all 27 probes at the
reviewed current checkout before deployment.

Implementation checkpoint: `a39719aad010a38cf2dc69f43d9127744d2a6ca8`, pushed on
`p1/untrusted-file-isolation`. Its Windows reassessment found WSL/VMP features
disabled, no usable WSL distribution, no Docker/Podman command/runtime and no
provided authorized Linux endpoint. Windows VBS/hypervisor presence is not a Linux
runtime and the masked processor flags do not establish a BIOS deficiency.
No host feature/software installation or reboot has been authorized/performed.

**First provide an existing reviewed Linux host/session meeting the prerequisites
above.** If Windows WSL2/VM/runtime installation is desired instead, obtain explicit
authorization for the necessary system changes before executing them. WSL2 alone
does not satisfy the rootless runtime/security requirements. Do not use a rootful
daemon, host namespace or privileged-container fallback to make the test run.

On that Linux host, as a normal non-root user with Python 3.12 and the configured
local Podman 5.x runtime, use a new disposable checkout (no private case data,
Riverside files, app `.env`, DB credentials or signing keys need to be transferred):

```sh
git clone --branch p1/untrusted-file-isolation https://github.com/Venuvikaas/CivicTrace.git CivicTrace-isolation-check
cd CivicTrace-isolation-check
git checkout --detach a39719aad010a38cf2dc69f43d9127744d2a6ca8
test "$(id -u)" -ne 0

python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'

podman --remote=false version
podman --remote=false info --format=json
# Require rootless=true, seccompEnabled=true, cgroupVersion=v2, usable delegation
# and subordinate UID/GID ranges. Refusals are blockers, not optional warnings.
podman --remote=false build --file deploy/processing/Containerfile --tag localhost/civictrace-processor:p1 .
image_id=$(podman --remote=false image inspect --format '{{.Id}}' localhost/civictrace-processor:p1)
test -n "$image_id"
export CIVICTRACE_PROCESSING_IMAGE="sha256:${image_id#sha256:}"
export CIVICTRACE_PROCESSING_ISOLATION=strict
export CIVICTRACE_ENV=test
export AUTH_MODE=fake
unset CIVICTRACE_UNSAFE_PROCESSING_ACK CIVICTRACE_PROCESSING_FIXTURE_SHA256

python -B scripts/verify_processing_isolation.py
# Require exit 0 and 27 actual passing probes; no skipped containment control.

evidence_dir=$(mktemp -d)
CIVICTRACE_LINUX_SANDBOX_TESTS=1 python -B -m pytest -q tests/test_linux_processing_isolation.py --tb=short --show-capture=no --junitxml "$evidence_dir/linux-containment.xml" --basetemp "$evidence_dir/pytest"
# Preserve actual logs/JUnit, image identity, runtime/kernel versions and outcomes.
```

The primary gate already invokes the suite after real runtime preflight; the direct
invocation supplies a separate auditable JUnit capture. Either run with skipped probes
is a verification gap. Image build/dependency access is trusted setup work; processing
jobs still have no network, implicit pull, host mount, inherited app secret or runtime
socket. The pinned base/library compatibility, full image review/SBOM and actual Linux
enforcement must be measured on this host, not inferred from the Windows history.

Keep repairs scoped to a dedicated acceptance follow-up branch and review them
before checkpointing. The 21 November task explicitly authorizes committing and
pushing after all required acceptance gates pass; it does not authorize a merge
or deployment. Record
the failure first, add a regression and rerun only affected application/P1 paths; do
not weaken an assertion or rerun every historical suite without a reason.
