# Riverside investigation — live demonstration handoff

## Access

- Frontend: **http://127.0.0.1:3000**
- Workspace: `ddf9f031-2ad2-425f-9a3c-05a3ef5bc59c`
- Case: `f97bc654-b885-4c9f-9573-b4c2d389a575`
- Claim: `429fde68-5bd0-47e8-8244-830be2cc01d9`
- Case overview: http://127.0.0.1:3000/cases/f97bc654-b885-4c9f-9573-b4c2d389a575
- Claim dossier: http://127.0.0.1:3000/cases/f97bc654-b885-4c9f-9573-b4c2d389a575/claims/429fde68-5bd0-47e8-8244-830be2cc01d9

Use **Switch** in the header if another workspace is selected, enter the actual
workspace ID above, then open the overview. Use 127.0.0.1 consistently: localhost
has separate browser storage. IDs were returned by the real API, not invented.

## Investigation narrative and provenance

This is **SYNTHETIC DEMONSTRATION DATA, NOT genuine public records**. No complete
matched public contract/amendment/invoice/inspection corpus was established for
this bounded milestone. Instead, the authored fixture provides a consistent,
explicitly fictional scenario without suggesting official provenance.

Question: does INV-007 exceed the quantity **stated** in the latest collected
amendment, and what remains necessary before a reviewer can approve a finding?

| Stored PDF | Scenario date | What it states |
|---|---|---|
| `01_synthetic_original_contract.pdf` | 2024-01-01 | CT-DEMO-001 / M-04 / LI-042: 1,000 m at INR 2,500/m; original BOQ on page 2 |
| `02_synthetic_amendment_A2.pdf` | 2024-06-01 | Explicit replacement of LI-042 with 1,200 m, retaining rate; reviewer control confirmation is still required |
| `03_synthetic_invoice_INV007.pdf` | 2024-07-31 | Requests payment for 1,260 m, INR 3,150,000; not proof of payment or acceptance |
| `04_synthetic_measurement_MB11.pdf` | 2024-07-25 | Records 1,210 m six days before invoicing; not final acceptance |
| `05_synthetic_corpus_and_expenditure_register.pdf` | 2024-08-05 | Derived comparison, explicitly not independent corroboration; acceptance/payment evidence not collected |

All pages and PDF metadata carry synthetic labels. Source definitions are in
`fixtures/demo/riverside-2024/documents.json`, licensed CC0-1.0 by the fixture
author. Actual generated PDFs are under that directory's Git-ignored `generated/`.
The API stores them as **uploaded** sources with a synthetic access basis and
asserted scenario dates, not publisher-fetched originals.

All five upload sessions, byte uploads, finalizations and explicit processing
commands succeeded against the persistent application: **six pages, 123 native
text regions**. Downloaded original SHA-256 hashes match uploaded bytes. Quantity
regions were also checked independently against their actual PDF rectangles.
No extracted evidence was inserted with SQL or a mocked processing handler.

## Walkthrough

1. **Overview:** read the question, scope, source register and provisional result.
2. **Sources:** choose the original contract and v1; go to page 2 and select the
   `1000 m` region. Open A2 and INV-007 to inspect their stored PDFs and quantities.
3. **Search:** try `LI-042`, `Amendment A2`, `Invoice INV-007` or `1260 m`.
   Results are actual stored source-version/target references, not proof of a claim.
4. **Timeline:** the real contract loads automatically. The original and later
   amendment are distinguished chronologically; supersession is **proposed**,
   not reviewer-confirmed. No source silently becomes controlling.
5. **Claims:** the board loads automatically. The dossier has four manually
   proposed source links plus any accepted fake-provider recommendations.
   They remain **proposed**, not confirmed or approved.
6. **Reconcile:** inspect saved runs or select claim/version, A2's native `1200 m`
   region and the invoice's native `1260 m` region. The new UI submits real IDs
   with `extracted_unverified`. Result: **60 m**, relative `0.0500`, exceeding the
   selected **fixture-only 10 m tolerance**. Inputs/control are unreviewed, so
   the result remains **provisional**. Live UI tests create additional immutable
   provisional runs; these are history, not additional findings.
7. **Challenge:** load the claim ID above. Read actual unmet gates and the timing
   alternative, which remains unresolved. A separate, explicitly development-only
   reviewer principal requested source-control review. This is not an independent
   human assessment; no challenge approval or source confirmation was fabricated.
8. **AI:** the accepted proposal says `fake-assistant-v1`. Acceptance only created
   proposed links after checking their targets against this uploaded corpus.
   There was no real model inference and no automatic evidence confirmation.
9. **Export:** load the claim. Readiness is blocked and a real request returns 422.
   The UI also states the unresolved redaction/signature limitations. No package
   was approved, built, signed or represented as secure/disclosure-ready.

The measurement/invoice difference is 50 m, but timing or unaccepted work could
explain it. Final acceptance is **not present in the collected corpus**, not
proved nonexistent. A real in-application follow-up request records this gap;
no actual request to an external authority was sent.

## Executed verification

Commands run from the repository root unless otherwise noted:

| Exact command | Result |
|---|---|
| `.venv-local\Scripts\python.exe scripts/investigation_demo.py --confirm-write` | Live HTTP population/resume: all five processing runs succeeded; hashes/native regions verified; actual search, timeline, role and blocked-review/export checks recorded |
| `.venv-local\Scripts\python.exe -m pytest -q tests/test_investigation_demo.py tests/test_phase3_rotation.py tests/test_extraction_pymupdf_fallback.py` | **48 passed** (36 new fixture/unit cases plus native extraction/rotation regressions) |
| `node node_modules/vitest/vitest.mjs run --pool=forks --poolOptions.forks.singleFork` in `apps/web` | **169 passed** |
| `node apps/web/node_modules/@playwright/test/cli.js test --config apps/web/playwright.investigation.config.ts` | **7 passed**, actual browser/backend; no route stubs |
| `node apps/web/node_modules/@playwright/test/cli.js test --config apps/web/playwright.config.ts --workers=1` | **18 passed, 1 expected model-weight skip**; explicitly stubbed UI regressions, not live workflow proof |
| `node node_modules/typescript/bin/tsc --noEmit --incremental false` in `apps/web` | Passed |
| `node node_modules/next/dist/bin/next build` in `apps/web` | Passed without a workspace seed |
| `.venv-local\Scripts\python.exe -m ruff check scripts/investigation_demo.py tests/test_investigation_demo.py` | Passed |
| Same files with `ruff format --check` | Passed |
| `.venv-local\Scripts\python.exe scripts/export_openapi.py --check --out packages/api-client/openapi.json` | Passed; this milestone changes no API/schema contracts |

The live suite verifies stored case/claim/link refresh, byte-identical original
downloads, actual PDF painting, bbox scaling at two zoom levels, fit width,
search references, source-backed UI reconciliation, browser upload/processing,
blocked review/export, fake-provider labeling, and outsider denial on case,
source, claim, original-download and retrieval endpoints. These scoped negatives
do not close the audit's broader authorization/RLS findings.

Initial live testing exposed a history-fetch failure that disabled valid new
computations. The UI now separates history availability from submission and
provides explicit bounded GET retry, without retrying writes or relaxing any
source/backend gate. All final listed checks pass. Existing third-party
deprecation/browser-data notices remain; no full benchmark or held-out ML run
was performed.

Screenshots: `var/local/investigation-demo/screenshots/01-case-overview.png`
through `09-export-blocked.png`. Runtime IDs, hashes, returned results and HTTP
status records: `var/local/investigation-demo/state.json` (Git-ignored).

## Repairs and files from this milestone

- Overview: `apps/web/app/cases/[id]/page.tsx`, `page.test.tsx`;
  overview navigation in `apps/web/lib/workspace-context.tsx`.
- Removed the stale "no case workflow yet" home message and linked the real
  case register/readiness: `apps/web/app/page.tsx`.
- Automatic claim loading: `apps/web/app/cases/[id]/claims/page.tsx`, `page.test.tsx`.
- Real citation selection, provisional history/read retry:
  `apps/web/app/cases/[id]/reconcile/page.tsx`, `page.test.tsx`.
- Explicit supported processing action: `apps/web/app/cases/[id]/upload/page.tsx`, `page.test.tsx`.
- API-backed contract selection: `apps/web/app/cases/[id]/timeline/page.tsx`, `page.test.tsx`.
- Truthful export warning: `apps/web/app/cases/[id]/export/page.tsx`.
- Post-load fit-width measurement and scrollable zoom without coordinate changes:
  `apps/web/components/viewer/DocumentViewer.tsx`, `DocumentViewer.test.tsx`.
- Fixtures/tooling: `fixtures/demo/riverside-2024/{README.md,documents.json}`,
  `scripts/investigation_demo.py`, `tests/test_investigation_demo.py`, `.gitignore`.
- Browser verification: `apps/web/playwright.investigation.config.ts`,
  `apps/web/e2e/investigation/investigation.spec.ts`, exclusion in
  `apps/web/playwright.config.ts`, updated **stubbed** `apps/web/e2e/evidence-tools.spec.ts`.
- Documentation: this file, ADR 022, README and traceability.

P0 was already dirty; its uncommitted changes were carried intact onto
`demo/real-investigation` at the same HEAD. No commit, push, merge, stash, reset,
database replacement or destructive migration was performed.

## Startup and reproduction

Current database/store are preserved. Do **not** run init-db again.
From the repository root, use separate terminals:

```powershell
.\.venv-local\Scripts\python.exe scripts/local_dev.py api
.\.venv-local\Scripts\python.exe scripts/local_dev.py web
```

Both bind to loopback and use the existing fake-development auth profile; do not
expose it publicly. For a fresh local setup use the P0 runbook first. Then run
the explicit HTTP builder command above. It resumes its own unreviewed fixture
state; it must not be used to reset a case after actual human review advances it.
For ordinary exploration just open the persisted case. No paid APIs, models,
new services, dependency installations or migrations were required here.

## Remaining blockers / next actions

1. Real human verification of source values, A2 applicability and evidence roles
   is pending. Target-bound verification/control checks and exact-snapshot review
   invariants identified by the audit still need repair before trustworthy approval.
   Challenge/dispute attempts currently return **422 `transition_blocked`**;
   export request returns **422 `not_approved`**. These are retained blocks.
2. Independently review/fix complete redaction coverage and authenticate an
   exhaustive signed manifest with trusted keys before claiming secure disclosure.
   A blocked fixture does not prove export security for other cases.
3. Processing is explicitly invoked; reliable worker delivery remains unresolved.
   Table-cell extraction/geometry and effective parser-profile provenance remain
   audit limitations. This demo's cited quantities use independently checked
   **native text regions**, not placeholder table-cell boxes. Real OCR, model
   inference, production OIDC, PostgreSQL/RLS and operational hardening are not
   established by this SQLite demonstration.
