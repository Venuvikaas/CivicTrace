# Opt-in real secure disclosure journey

From the repository root, using the **already installed** dependencies/Chromium:

```powershell
& ".venv-local\Scripts\python.exe" "scripts\secure_export_browser.py"
```

The runner requires free loopback ports **3000 and 8000** and refuses to stop an
existing listener. It creates a new exclusive SQLite file, filesystem store,
three valid ruled native-text PDFs, empty external public trust policy and
results directory under `C:\Users\VENUVI~1\AppData\Local\Temp\opencode`.
`register_models().metadata.create_all` includes the disclosure sidecar. It
does not load local environment files, reuse a database or run migrations.

Only the runner process holds the generated ephemeral Ed25519 private key; only
the API child receives it in its environment. Next, Playwright, JSON fixtures,
logs and packages never receive that secret. `fixture.json` contains only public
key/fingerprint and generated PDF paths. Do not use these disposable identities,
keys or trust policy in a deployed environment.

## What is exercised

- Real HTTP workspace/case creation and distinct fake-auth A case lead, B
  reviewer and C disclosure reviewer, with real case grants and no state patches.
- Three uploaded/processed PDFs: original **1000 m**, A2 **1200 m**, invoice
  **1260 m**, LI-042, metres, 10 m absolute fixture tolerance. Real native regions
  and table cells, durable verification, proposed/confirmed citations, exact
  controlling decisions and a complete replayable **60 m / 5%** computation.
- Actual coverage ledger and assigned pending acceptance records request;
  acceptance is explicitly **not present in the collected corpus**. The actual
  records-request API state is `open`. Timing stays
  a plausible explanation. Source material is complete before the first freeze.
- P1 author/challenger separation, current quorum, B wording/challenge approval
  and C independent claim-export approval. Browser field-inventory selection,
  literal and proposal reason, C's browser redaction approval with a reason,
  then genuine renewed review after invalidation.
- A requests export in the UI; C approves disclosure with a reason; A builds,
  downloads and verifies. Initially the operator trust policy has `keys: []`,
  so the genuine signature is **cryptographically consistent, untrusted**.
- The test updates only the disposable external **public policy** using the
  runner's public key and API-known workspace identity, simulating a separate
  operator trusted channel. It never imports trust from the archive. UI
  re-verification must report **trusted signer**, with the integrity-not-truth
  disclaimer retained.
- Python stdlib ZIP inspection requires exactly six fixed members, verifies
  manifest hashes/lengths and scans JSON, HTML and extracted native PDF text and
  metadata for the synthetic contact. No member is extracted to disk. Originals
  are checked unchanged through authorized HTTP downloads.
- Missing disclosure approval denies download. A real material coverage change
  after build makes download unavailable in the UI and API. No historical row
  or missing-schema metadata is manufactured through database mutation.
- A separate required test uploads the downloaded ZIP and a tiny invalid file
  through the **application's** recipient-verifier UI. If that control is absent,
  this requirement fails explicitly; download-time verification is recorded by
  the first test, but does not satisfy uploaded-file verification.

`*.journey.ts` filenames stay outside default Playwright spec/test discovery.
Only `playwright.secure-export.config.ts` opts them in. No browser routes are
mocked and no application DOM controls are injected.

## Evidence and checks

The printed `SECURE_EXPORT_RUN_DIR` retains `playwright-results.json`,
`playwright.log`, `api.log`, `next.log`, traces/screenshots under `artifacts/`,
`journey-results.json`, `disclosure.zip`,
`package-inspection.json` and `teardown.json`. On failure, later-stage artifacts
may be absent. Teardown always attempts every runner-owned process tree and
checks both ports; it never kills a process discovered by port.

Scoped frontend checks (cwd `apps/web`, no installs):

```powershell
node node_modules/eslint/bin/eslint.js playwright.secure-export.config.ts e2e/secure-export/disclosure.journey.ts
node node_modules/typescript/bin/tsc --noEmit --strict --skipLibCheck --target ES2022 --module esnext --moduleResolution bundler --types node playwright.secure-export.config.ts e2e/secure-export/disclosure.journey.ts
```

This is local SQLite/fake-auth/native-PDF execution evidence for ADR 024 and
EXP-01/02/03/05/06, PRV-04/05 and P1 review gates. It is not independent security
certification, PostgreSQL/RLS or OIDC validation, a full Phase 12 release gate,
OCR/model evaluation, production trust routing or Windows kernel sandbox proof.

## Final executed result in this checkout

Evidence directory:

```text
C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\secure-export-browser-zt71byx4
```

- Focused Chromium: **2 passed**, **0 skipped**, **0 unexpected/flaky results**,
  **216.9 seconds**, runner exit **0**. The core disclosure journey passed in
  **198.7 seconds** and the recipient-upload journey in **9.0 seconds**.
- `apps/web/app/cases/[id]/export/page.tsx` provides the actual recipient ZIP file
  input. Uploading the downloaded package exercised both consistent/untrusted and
  externally trusted results; uploading a tiny invalid ZIP produced an invalid
  result through the same application control.
- The signed package has exactly six members. Its generated PDF has **21 pages**,
  **0 attachments** and **0 links**. Case purpose, claim title/wording and all
  three source filenames are whole-field `[REDACTED]`; the synthetic contact is
  absent from JSON/HTML/PDF text and metadata. Unchanged original hashes passed.
- Untrusted verification returned `cryptographically_consistent`, then the
  separate disposable public operator policy yielded `trusted_signer`. Both
  results retain the integrity-not-truth disclaimer in the UI.
- Real post-build material change returned the claim to `evidence_gathering`,
  cleared eligible quorum to **0**, disabled the ready package's download and
  caused HTTP download to return **422**. The first server gate is
  `claim_state_not_exportable`, as implemented by `export._readiness`.
- Scoped ESLint and strict TypeScript checks passed. Python Ruff lint and format
  checks passed. The final run required no dependency installation or migration
  of an existing database.
- Owned API PID **18420**, Next PID **6532** and Playwright PID **29024** were
  recorded/stopped in `teardown.json`; teardown errors **[]**, ports **3000/8000
  free: true**. Playwright returned **0**; runner-owned services force-stopped
  during teardown returned 1, which is distinct from an assertion failure.

### Earlier failure retained as history

The earlier `secure-export-browser-a661oo4z` run recorded **1 passed, 1 failed**
and runner exit **1**: the core journey passed, but the required recipient-upload
assertion found no `input[type="file"]`. It did not establish invalid-upload
handling. The upload control was subsequently implemented; the final run above
passed both journeys. See the complete verification report for other interrupted
runs, targeted regression repairs and retained release-verification limits.

Fresh-schema execution cannot create a genuine historical package with absent
v2 sidecar metadata without mutating authoritative rows. This journey checks an
unapproved/missing-freeze package and real staleness; historical/missing-schema
fixtures remain the parent integration/unit suite's coverage. These two journeys
do not constitute a complete backend/Phase 12 release run or PostgreSQL/RLS check.
