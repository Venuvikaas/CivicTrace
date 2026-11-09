# ADR 027 — Fail-closed untrusted-file processing boundary

Extends ADR010/023–026. GPT-6.1 Sol performs implementation and critical self-review;
this is not independent security certification.

## Decision and status

**Implementation decision:** strict processing defaults to a local **rootless Linux
Podman** appliance, with cgroup v2 delegation and seccomp required. No native Windows,
Docker-daemon, remote Podman, WSL-command or in-process fallback is selected. The
available Windows 11 host has neither Podman/Docker nor installed WSL. Consequently
the actual Linux OS-enforcement gate is **BLOCKED**, not verified by unit tests.
No virtualization feature is installed/enabled by this work.

The old `sandbox.execute_stage(callable)` did not isolate its callable. It now
refuses execution. The native extraction engine is private to the processor entry;
application adapters and report inspection use the same supervisor. The child has
no database/store/identity/signing adapter. A response is observations, never
verification, reviewer identity, capability, controlling source or approval.

## Trusted / untrusted separation

- The application authenticates/authorizes first, resolves actual job/source parents,
  checks the ADR025 execution binding, reads the authorized original, recomputes its
  size/hash and supplies a server-generated run ID/nonce and immutable profile.
- Requests use a bounded, strict versioned JSON/base64 contract. Inputs are **pipes,
  not shared host files**: there is no per-job bind mount, host output directory,
  extraction path or document-selected argv. This removes shared-staging symlink,
  hard-link, traversal and input-path TOCTOU surfaces from the handoff.
- The trusted runtime supervisor may access rootless runtime state; it receives an
  environment allowlist, not app secrets. Runtime control is a privileged boundary
  and is never mounted into, passed as a descriptor to, or exposed by the appliance.
- The container is pinned by local immutable `sha256:<image-ID>`, with no implicit
  pull. Only a deliberately built/reviewed minimal image is supported. Its source
  excludes application models, DB drivers, private artifacts, credentials and keys.
- Results have exact job/run/nonce/source/hash/profile binding, closed observation
  shapes, aggregate/count/text/numeric/geometry limits and no file paths. Reject all
  unknown authority fields. Trust comes from application commands, not parser flags.
- PDF rendering/inspection is also confined. Passive HTML/Latin-1, canonical PDF,
  v2 redaction, signed manifest and external signer policy remain the contracts.
  The pure verifier keeps bounded six-member ZIP framing, hashing, CRC, signatures
  and external trust; native DEFLATE uses an explicit isolated decoder port. No
  decoder means `zip_processing_required`, not privileged native decompression.

## Linux controls (implemented, not runtime-verified on this host)

The runner requires rootless Podman, seccomp enabled and cgroup v2. It creates then
inspects the container before attach. The entry additionally refuses missing
NoNewPrivs/seccomp/nonzero UID/cgroup ceilings before importing native parsers.

- UID/GID 65532; automatically allocated subordinate UID namespace; no capabilities,
  privilege escalation, host PID/IPC/UTS/network sharing or privileged mode.
- Network `none`, no DNS/proxy inheritance, no runtime socket, host mounts, home,
  database/private sockets or shared writable staging.
- Read-only image/dependencies; only private 64MiB tmpfs scratch (nodev/nosuid/noexec),
  no read-only-root automatic extra writable tmpfs mounts.
- 512MiB memory, no swap allowance, 32 PIDs, one CPU quota, 64 descriptors, zero core,
  12MiB file size, twenty-second processing deadline (report deadline twelve seconds).
- Bounded stdin/stdout/stderr; timeout/cancellation/overflow remove the whole named
  container/cgroup before killing an attached runtime CLI. Cleanup failure fails the
  command; a mere subprocess kill is not described as descendant containment.

Seccomp is the maintained runtime default, not a hand-built shell sandbox. AppArmor
and stronger kernel policies are deployment-dependent, not claimed enforced here.
The kernel/runtime/image/configuration remain trusted deployment dependencies.

## Windows and synthetic compatibility

Windows strict processing fails closed. Manual existing-source browsing remains;
new untrusted binary parsing and report-native work require a supported backend.
WSL2 by itself is not the boundary: Linux Podman/user namespaces/seccomp/cgroup
delegation and the actual attack gate must work inside the selected environment.

`unsafe-synthetic` requires all of: explicit development/test environment, explicit
`I_ACCEPT_UNCONFINED_SYNTHETIC_FIXTURES_ONLY` acknowledgement and a server-configured
exact input SHA-256 allowlist. It is never enabled by a request/header/MIME/filename
or by choosing fake authentication. Production refuses it. It uses a secret-free
bounded subprocess but has **no filesystem/network/memory/PID containment claim**.
Heavy attack probes are forbidden in this profile. The regression harness explicitly
pins its trusted generated requests; its positive results are compatibility evidence.
It is not a profile for arbitrary uploads, sensitive cases or parser attack testing.

## Transactions, cancellation and compatibility

Prepare and audit a run atomically, release DB scope locks while the sandbox executes,
then recheck current authorization, source identity, active run/nonce and cancellation
under the scope guard before one atomic import. No pages/cells/derivatives are imported
before the entire result validates. Exceptions roll back the import. Existing immutable
originals/history remain; store writes can leave unreferenced content-addressed objects
on a later DB failure, not authoritative partial evidence. No automatic GC is added.

Concurrent duplicate running jobs are rejected. Explicit retries bind a fresh command;
late results cannot overwrite another active run. PostgreSQL uses the existing
transaction/backend grant and same-transaction audit. Multi-host broker delivery,
instant revocation, worker death recovery and broad concurrency remain deployment
limits. A revoked actor may leave a non-authoritative running job for authorized
recovery, not gain a bypass to persist a final disposition.

No database migration or Riverside reprocessing is required. The new isolation run-key
revision separates new derivatives from old cached extraction. Originals and previous
results remain historical; the scanner stub is only an EICAR byte signature screen,
not antivirus certification. External ClamAV processing fails closed pending a reviewed
isolated scanner deployment. XLSX archive inspection is supported in the appliance;
Office/XML document conversion and real model OCR are unsupported and fail/degrade
explicitly. No weights, plugins, fonts or remote resources are downloaded by a job.

See the parser inventory, Linux/Windows runbook and verification ledger for measured
limits and the distinction between application checks and actual OS evidence.
