# Opt-in P1 live browser verification

From the repository root (Windows, existing `.venv-local`, web dependencies and Chromium):

```powershell
& ".\.venv-local\Scripts\python.exe" "scripts/p1-browser.py"
```

The runner checks ports 3000/8000, creates a unique `p1-browser-*` directory under
`C:\Users\VENUVI~1\AppData\Local\Temp\opencode`, exclusively creates a new SQLite
file and filesystem store, registers current models with
`scripts.local_dev.register_models`, and creates the schema with `create_all`.
It generates actual native PDFs with PyMuPDF. It starts loopback-only FastAPI and
Next.js, runs the explicit P1 Playwright config and stops only its own process
trees in `finally`. No dependency installation or migration is performed.

`*.journey.ts` is explicitly matched by `playwright.p1.config.ts` and is outside
default Playwright `*.spec.*` / `*.test.*` discovery. The test requires the runner's
fixture manifest and identity; do not aim it at an existing development server.

One integrated Chromium journey uses real HTTP endpoints and browser actions:

- Create a new workspace/case/quantity-variance claim (`line_item_ref: LI-042`),
  seed templates/recipes using application commands, upload/process two PDFs and
  assert exact native extracted `1200 m` / `1260 m` regions and original hashes.
- Use the same dedicated fake-auth principal in API requests and browser
  `extraHTTPHeaders`; assert the API-created active case-lead membership. No
  anonymous/default identity or existing Riverside state is used.
- Render both originals, inspect their exact regions, supply real reasons and
  explicit visual confirmation, create two durable verification records via UI,
  and explicitly select the returned IDs.
- Use both exact control forms, declaring `line_item: LI-042` and reasons; assert
  the actual submitted target, claim version and verification IDs.
- Confirm no-proof UI input and forged flags-only HTTP input remain provisional,
  even with real controls and existing durable proofs. Run the UI arithmetic and
  assert complete, delta `60 m`, exact digest replay, durable reload and audit.
- Assert current material/quorum and blocked review with unsearched evidence and
  no confirmed links. The UI freeze attempt must fail server-side; no challenge
  approvals or evidence coverage are fabricated.

The printed temp directory retains `api.log`, `next.log`, PDFs, `fixture.json`,
database/store, `playwright-results.json`, traces, screenshots, result attachments
and `teardown.json`. A passing result covers this local SQLite/fake-auth native-PDF
journey only; it does not establish OIDC/RLS, scanned OCR, reviewer quorum approval,
exports, production deployment, model evaluation or the full Phase 12 release gate.
