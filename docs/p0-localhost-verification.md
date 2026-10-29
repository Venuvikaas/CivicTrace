# P0 localhost recovery — verification record

Branch: `p0/localhost-recovery`, based on `9c840e5`. Changes are uncommitted.
Verified on Windows, 2026-10-28, using GPT-6.1 Sol as requested.
This is localhost recovery evidence, not full-system/security certification.

## Root causes repaired

- Workspace hooks rendered before localStorage hydration. `/cases/layout.tsx`
  now gates initializing/setup/ready states, and switching discards old page state.
- Local startup had no usable Windows/dependency/environment/schema contract.
  `scripts/local_dev.py` provides explicit setup, new-file-only initialization,
  read-only diagnosis, loopback API/web startup and an opt-in HTTP smoke.
- Readiness always claimed success. It now checks database/schema/local storage
  and returns 503 with actionable diagnostics when prerequisites fail.
- Proxy configuration and UI failures lacked guidance. IPv4 loopback is the
  default; malformed API bases fail clearly and request errors link diagnostics.

## Exact checks and final results

Commands run from the repository root unless a directory is specified:

| Command | Final result |
|---|---|
| `python scripts/local_dev.py setup` | Passed; reused isolated `.venv-local`; no Paddle installation |
| `.venv-local\Scripts\python.exe scripts/local_dev.py doctor` | Passed against retained `var/local` database/store |
| `.venv-local\Scripts\python.exe -m pytest -q tests/test_phase1_cases_api.py tests/test_phase1_authz.py tests/test_api_health.py tests/test_p0_local_dev.py` | 29 passed, 0 failed |
| `node node_modules/vitest/vitest.mjs run --pool=forks --poolOptions.forks.singleFork` in `apps/web` | 137 passed, 0 failed |
| `node node_modules/next/dist/bin/next build` in `apps/web` | Passed without workspace seed |
| `node node_modules/typescript/bin/tsc --noEmit --incremental false` in `apps/web` | Passed |
| `node apps/web/node_modules/@playwright/test/cli.js test --config apps/web/playwright.config.ts --workers=1` | 18 passed, 1 expected model-weight skip, 0 failed; stubbed regressions only |
| `node apps/web/node_modules/@playwright/test/cli.js test --config apps/web/playwright.p0.config.ts localhost.spec.ts` | 3 passed, 0 failed; actual API, no route stubs |
| Same P0 config with `backend-outage.spec.ts`, `P0_EXPECT_API_OUTAGE=1`, actual API-returned `P0_WORKSPACE_ID`, and our own API stopped | 1 passed; API restarted and retained case read back |
| `.venv-local\Scripts\python.exe -m ruff check apps/api/readiness.py apps/api/routers.py scripts/local_dev.py tests/test_p0_local_dev.py tests/test_api_health.py` | Passed |
| Same files with `ruff format --check` | Passed |
| `.venv-local\Scripts\python.exe -m mypy apps/api/readiness.py apps/api/routers.py` | Passed |
| `.venv-local\Scripts\python.exe scripts/export_openapi.py --check --out packages/api-client/openapi.json` | Passed |

Warnings: existing Vitest CJS/baseline-browser data notices, pytest/AnyIO
deprecations and the installed PyMuPDF `fitz` deprecation. The jsdom canvas
warning comes from the intentional unavailable-canvas negative test.

## Real direct/proxy smoke

`.venv-local\Scripts\python.exe scripts/local_dev.py smoke --confirm-write`
passed all ten checks against the actual FastAPI/SQLite application:

- Direct and Next-proxied liveness/readiness: HTTP 200.
- Workspace creation: HTTP 201; empty case list: HTTP 200.
- Case creation through Next: HTTP 201.
- Direct/proxied list and direct case readback: HTTP 200.

API-returned workspace: `3d93842f-618a-47c9-b67f-c0a17ed19e5f`.
API-returned case: `6b1b01c9-f35a-4e44-be65-777314031e09`.
The same case remained readable after the outage/restart drill.
Auth was explicitly the existing fake-development mode with no identity
headers; these were real database records/grants, not real OIDC verification.

## Preservation and boundaries

The authorized `.venv-local`, new `var/local/civictrace.db` and filesystem store
were provisioned during P0 and then reused. Existing database initialization is
refused and covered by byte-hash preservation tests. No PostgreSQL migrations,
containers, environment-file writes, commits, branches beyond the requested P0
branch, or production data changes were performed.

The only API contract extension is truthful readiness (503 and diagnostic detail),
documented in OpenAPI. Domain authorization/provenance/review commands were not
changed. Case listing/creation is proven live; worker, real OIDC/OCR/AI,
reconciliation, review, redaction/export and broader audit defects remain outside
P0. Schema initialization does not seed claim packs/recipes. The existing Next
security advisory is also unchanged; this remains a loopback development profile.

See [local-dev runbook](runbooks/local-dev.md) for first-time and subsequent
startup commands and [ADR 021](adr/021-localhost-recovery.md) for decisions.
