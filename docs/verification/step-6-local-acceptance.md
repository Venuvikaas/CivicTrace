# Step 6 local acceptance

Verified on Ubuntu 24.04 under WSL2 from the Step 5 branch at `f8f2e32`,
with the port-preflight fix in this checkpoint.

- **Strict processing and browser AI.** The guided demo processed all five synthetic
  PDFs through rootless Podman with cached processor image ID
  `sha256:a25991b3a6df253ae6e641e4880c4cf6b043e52aabcbc37a090306b8661dac66`.
  Chromium and Node 24.22.3 opened the claim and obtained a real Qwen summary of
  1200 m and 1260 m. The evidence citation opened, cancellation was recorded,
  the reviewer accepted a subsequent proposal, and both listeners stopped.
  The same AI workflow passed with synthetic processing. An initial strict
  run failed on one document while the recovery fixture was running. A
  separate strict run succeeded.
  Two additional real Linux checks passed for native PDF and image/CSV extraction.
- **Quantity workflow.** 21 focused Python tests and 25 frontend reconciliation
  tests passed, including evidence verification and provisional computation
  handling. These checks and the strict browser run cover separate portions
  of the workflow. A single browser session from text highlighting through
  verified computation and AI review remains due.
- **Browser identity and sessions.** A fresh disposable certificate and the
  local TLS Redis fixture passed 23 tests with zero skips through
  `verify_browser_identity.py`. This run built the local identity adapter.
- **Physical recovery.** The disposable PostgreSQL fixture passed all six
  checks with zero skips through `verify_physical_recovery.py`.

Immediate restart had falsely reported port 3000 as occupied while only
closed connections remained in TIME_WAIT. The Linux preflight now sets
SO_REUSEADDR, matching the listener's ability to restart.

## Production acceptance remains on hold

A final image qualification run, including the full 27-probe containment gate,
is still required on the named release image. The cached image above is a
local test input. Production also requires the approved HTTPS staging host,
registered provider-neutral OIDC issuer and client, production PostgreSQL and
Redis, server-side session storage and secret references, off-host restore
and signing-key recovery, and independent release approval. No deployment
or release promotion was performed. Follow the [deployment handoff](../deployment-readiness.md)
and the [local identity](local-browser-identity-2026-11-21.md),
[physical recovery](physical-recovery-2026-11-21.md), and
[containment](linux-containment-2026-11-21.md) procedures.
