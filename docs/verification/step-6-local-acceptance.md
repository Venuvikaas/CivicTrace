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
  handling. The PR #6 follow-up ran the full browser journey in 18.8 seconds
  with strict processing. It uploaded and processed a new synthetic invoice,
  selected exact quantities in extracted prose, and recorded both verification
  IDs in the calculation. The delta was 60 m. Its disposition remained
  provisional because this journey creates no controlling-source decisions.
  The same claim then produced a real local AI summary over the selected
  passages, opened its citation, and recorded reviewer acceptance.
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

## Repeat the single-session browser journey

Start the [strict guided demo with local Qwen](../runbooks/local-dev.md#enable-local-ai-summaries).
Set `CIVICTRACE_JOURNEY_STATE` to the absolute path of `state.json` in the
session directory printed by the launcher. From `apps/web`, run
`npx playwright test -c playwright.verified-local.config.ts`. The journey uses
the demo's disposable case and creates new evidence and review records. Use
a fresh demo directory on each run. Playwright can use its installed Chromium
or a local executable supplied in `CIVICTRACE_CHROMIUM`.

The first implementation sometimes rejected its own inline citations in a
fresh session because the model had to copy the case-specific evidence IDs.
The repaired adapter gives the model short request-local labels, checks the
prose and citation fields against the provided labels, and then maps each
citation back to its original evidence record. Three consecutive fresh
strict browser journeys passed with the short-label prompt.
