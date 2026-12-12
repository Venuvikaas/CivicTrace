# CivicTrace

Claim-centric post-award evidence workbench for small public-interest investigation teams.

## Project status

CivicTrace runs locally with a Next.js frontend, FastAPI backend, SQLite and
filesystem storage. The local profile supports workspace and case workflows
using development authentication. Document processing has separate Linux
containment requirements.

The source viewer can find printed reconciliation fields on processed bid
tabulations, pay applications and change orders. Scanned selections support
manual review with the PDF crop and OCR when available. The local AI demo
can select cited excerpts from supported native PDF evidence. Production
remains **HOLD** pending final-image qualification, staging with a registered
OIDC issuer, off-host recovery and independent release approval.

At the recorded hardening checkpoint, all seven hosted CI jobs passed on
`8102c5ed`, with **1,386 Python tests passed and 622 skipped**. The corrected
nightly demo, load, chaos and restore drills passed on `9d63108`.

[Implementation CI](https://github.com/Venuvikaas/CivicTrace/actions/runs/46177136324)
· [Nightly drills](https://github.com/Venuvikaas/CivicTrace/actions/runs/46180874165)
· [Verification checkpoint](docs/verification/production-hardening-2026-11-29.md)

> **AI proposes evidence and structure. Deterministic software computes and enforces. Authorized humans judge and approve.**

CivicTrace helps reviewers turn piles of contract documents — schedules, amendments, invoices, measurements, site photos — into structured, traceable claims about what was agreed, what changed, and what the evidence actually supports. Every assertion links to the exact source version, page, and region it came from, and nothing consequential happens without human approval.

CivicTrace is **not** an autonomous fraud detector, an autonomous auditor, or an AI that decides whether a claim is true. AI proposes; people decide.

## The Problem

After a public contract is awarded, the real work starts: someone must verify that quantities delivered, amendments issued, and invoices paid line up with the controlling schedule. That work today lives in spreadsheets, PDF viewers, and email threads — with no durable link between a claim ("LI-042 was over-invoiced by 60 m") and the exact document regions supporting it. Amendments supersede schedules silently, measurements contradict invoices, and reviewer challenges vanish into chat history. When a finding is disputed, reconstructing *why* it was believed is manual archaeology.

## What CivicTrace Does

CivicTrace is a claim-centric workbench: sources are ingested once as immutable originals, evidence is extracted into citable regions/cells, claims link to those regions with explicit roles (`supports`, `refutes`, ...), deterministic rules check amendment precedence and arithmetic, reviewers challenge and decide through a recorded workflow, and approved exports carry signatures that anyone can re-verify offline.

## Core Workflow

```
Source (PDF / scan / photo / CSV / XLSX)
  → upload session → bytes stored once (immutable original)
  → processing job (extract pages, regions, tables, cells)
  → evidence region (page + bbox + normalized text + confidence)
  → evidence link (claim version ↔ region, role: supports/refutes/...)
  → review & challenge (readiness → snapshot → decisions → disputes)
  → AI proposal, when available (otherwise the manual path)
  → human approval (reviewer / disclosure reviewer roles)
  → redaction (custom/detect, approval-gated)
  → export package (signed zip: manifest + hashes + signature)
  → offline verification (scripts/verify_package.py)
```

In the UI this maps to: workspace setup → case → **Sources** (document viewer + region overlay) → **Claim board** (`/cases/[id]/claims`: "New quantity-variance claim") → claim detail (requirements, coverage, evidence links with propose/confirm, provenance) → **Challenge** (readiness, snapshots, decisions, alternatives, disputes) → **AI proposals** (or the explicit no-AI manual path) → **Export** (redactions, approvals, package build, download, verify).

## Architecture

```mermaid
flowchart TB
    subgraph Web["apps/web — Next.js workbench"]
        UI[Case pages: sources, claims, challenge,\nreconcile, ai, export, timeline]
    end
    subgraph API["apps/api — FastAPI composition"]
        R1[routers_cases / claims / corpus]
        R2[routers_retrieval / reconcile / control]
        R3[routers_review / ai / semantic]
        R4[routers_export / processing]
    end
    subgraph APP["civictrace/application — commands"]
        CMD[ingest · claims · retrieval · review\nreconcile · export · semantic]
    end
    subgraph DOM["civictrace/domain — pure rules"]
        RULES[amendment control · reconciliation ·\nretrieval fusion · review state machine]
    end
    subgraph INFRA["civictrace/infrastructure"]
        EXT[extract: PyMuPDF / heuristic fallback]
        OCR[OCR: strict Tesseract scan processing]
        DB[(Postgres + pgvector\nSQLite for local development)]
        STORE[object store: fs / S3]
        OIDC[OIDC / fake issuer]
        SANDBOX[worker sandbox]
    end
    subgraph WORKERS["civictrace/workers"]
        W[dramatiq actors + Redis queue]
    end
    subgraph EVAL["evals/ — harness + gates"]
        EV[canonical@v1 datasets · gates.yaml\nrunner · ledger · reports]
    end
    UI --> R1 & R2 & R3 & R4
    R1 & R2 & R3 & R4 --> CMD
    CMD --> RULES
    CMD --> EXT & OCR & DB & STORE & OIDC
    CMD --> W
    W --> SANDBOX
    EV -.->|measures| CMD

    style DOM fill:#e8f5e9
    style EVAL fill:#fff3e0
```

**Trust boundary.** AI adapters (`civictrace/infrastructure/*ai*`, semantic providers) sit *outside* the authoritative core: they may propose candidates, never confirm, approve, redact, export, or compute. All consequential state transitions run through domain commands guarded by workspace/case capabilities and role checks, with every step hash-chained into the per-workspace audit log. See `docs/architecture.md` for the full treatment.

## Retrieval / Evidence Integrity

- **Provenance chain:** `OriginalArtifact` (sha256, immutable) → `Source` → `SourceVersion` → pages → `Region`/`TableCell`/`ImageRegion`. Nothing is ever overwritten; supersession creates new versions with explicit links.
- **Deterministic handling:** the synthetic fixture profile supports deterministic extraction fallback. The strict processor uses bounded OCR on eligible scanned pages. Retrieval fuses exact, lexical and table results with reciprocal-rank fusion. Equal scores keep stable corpus order.
- **Evaluation honesty:** the canonical `canonical@v1` eval (gates in `evals/gates.yaml`) pins a deterministic extraction profile (`CIVICTRACE_OCR=heuristic`) so floors measure retrieval behavior, not the local OCR substrate; every report records its effective `extraction_profile`. Results measure deterministic corpus reproducibility — not production OCR quality. See `docs/evaluation.md`.

## AI Architecture

- **Deterministic / no-AI workflow:** the default. Everything above works end-to-end with no model; the AI page states plainly when no operations exist and the manual path stays fully available.
- **AI proposal workflow.** The development demo uses on-device Qwen3 to select verbatim excerpts from reviewer-selected evidence. Each excerpt carries its source citation. Scanned selections go to the viewer for human comparison with OCR. The new recipe gate is pending independent qualification. [Local model setup](docs/runbooks/local-dev.md#enable-local-ai-summaries) · [Recipe evidence qualification](docs/verification/recipe-evidence-qualification.md)
- **Provenance & uncertainty:** proposals carry the model revision, uncertainty category and abstention state. Citation checks verify selected source handles. Reviewers check each statement and its qualifications against the original evidence.
- **Unavailable-model behavior:** outage/degraded paths are first-class (chaos drill covers model outage; AI page degrades to manual review without blocking the reviewer).

## Find reconciliation evidence

1. Open a processed PDF under **Sources** and choose **Find reconciliation evidence**.
2. Select the document family and field type. Enter the exact printed label
   and any printed row or group labels needed to identify the value.
3. Check each returned quotation against its page and region. For a missing
   field, the viewer displays **Not found, check the source**. For scans,
   compare the original crop and available OCR directly.

The worker prepares the evidence during ingestion, and the case-scoped request
reads it without a model call. Matches come from the original extraction.
Review and verify the evidence through the existing workflow before using it
in a computation. Older documents may need reprocessing.

The development roster accounts for 101 cases. The replay covered 89 cases
with eligible typed fields, and the remaining 12 had no eligible field or
lacked a required printed role in the selected crop. In the scan-assisted
replay, OCR readback was available for 41 of 52 selections, and all 87
requested scan fields were sent to human review without AI assertions.
The independent native-text acceptance gate is still pending.
[Method and qualification requirements](docs/verification/recipe-evidence-qualification.md)

## Scanned-document benchmark

The strict Linux processor uses Tesseract for scanned PDFs. Extracted text and
table cells carry page coordinates for visual review. The comparison used the
same frozen image-only pages from four public procurement records. Three were
rasterized digital bid tables and one was an original scanned payment form.

| Measure | Strict Tesseract | Offline Docling candidate |
| --- | ---: | ---: |
| Exact value at the labeled location | 8/19 | 16/19 |
| Exact table value with correct row and column | 0/13 | 0/13 |
| Blank probes without localized letters or digits | 3/4 | 4/4 |
| Median page time in the measured configurations | 6.59 s | 67.13 s |

Docling ran only in the offline evaluation. The higher recognition score
still left every measured table value without verified row and column binding.
The blank probes measure OCR output only. [Full benchmark, source manifest and reproduction steps](docs/verification/document-model-scan-benchmark.md)

## Security / Trust

Implemented and tested controls (see `docs/threat-model/threat-model.md`):
- Workspace/case scoping on every endpoint; cross-case reads return 404 and cross-case evidence citations are rejected (`source_version_mismatch`) — covered by `tests/test_security_release.py` with real foreign-case fixtures.
- PostgreSQL RLS policies (`migrations/versions/0002_phase1_identity.py`) plus a direct-SQL integration test.
- Provider-neutral OIDC browser sessions with Authorization Code + PKCE, shared encrypted server-side sessions and CSRF protection. Registered issuer/client and production HTTPS integration require environment acceptance.
- Hash-chained per-workspace audit log with tamper/link-break tests.
- Signed export packages (Ed25519) with offline verification and key rotation.
- CI supply chain: trivy/semgrep/gitleaks/SBOM gate, SHA-pinned GitHub Actions, checksum-verified tool installers, non-root container users, `read_only` runtime hardening.

## Run locally on Windows

Use Python 3.12+ and Node.js 24 LTS (24.15+) from the repository root.
The manual SQLite/filesystem profile runs without Docker, cloud credentials,
a GPU or downloaded OCR models. Existing environment configuration takes precedence.

Install dependencies, then initialize a **new** local database once.

```powershell
python scripts/local_dev.py setup
.\.venv-local\Scripts\python.exe scripts/local_dev.py init-db
.\.venv-local\Scripts\python.exe scripts/local_dev.py doctor
```

For an existing local database, run `doctor` and reuse it. The initializer
refuses an existing database. Consult the local development runbook before
changing an existing SQLite schema.

Start the API in one terminal.

```powershell
.\.venv-local\Scripts\python.exe scripts/local_dev.py api
```

Start the frontend in a second terminal.

```powershell
.\.venv-local\Scripts\python.exe scripts/local_dev.py web
```

Open **http://127.0.0.1:3000** and keep that browser origin consistent.
The API uses **http://127.0.0.1:8000/api/v1**, with interactive docs at
**http://127.0.0.1:8000/api/v1/docs**. This loopback profile uses development
identities. Authorization still requires workspace and case grants.

To create a workspace and case through the real API and frontend proxy,
run the opt-in smoke command. It retains the created records and prints
the workspace ID to select in the UI.

```powershell
.\.venv-local\Scripts\python.exe scripts/local_dev.py smoke --confirm-write
```

For a populated investigation, follow the
[synthetic Riverside demonstration](docs/demo-investigation.md).
Processing uploaded documents requires the runtime and profile described in the
[processing isolation runbook](docs/runbooks/processing-isolation.md).

The [local development runbook](docs/runbooks/local-dev.md) covers configuration,
health checks, troubleshooting and browser verification.

## Development checks

With dependencies installed and the intended virtual environment active,
the existing Make targets provide the automation interface.

```bash
make check       # lint, types, migrations, OpenAPI drift and frontend types
make test        # Python test suite
make eval        # canonical dev-split evaluation
make eval-data   # dataset reproducibility check
make security    # source, dependency, secret and inventory checks
```

Additional frontend checks run from `apps/web`.

```bash
npm run lint -- --max-warnings=0
npm run typecheck
npm test
npm run build
```

Demo and drill commands require an explicit processing profile. Hosted fixture
jobs use acknowledged, hash-pinned synthetic inputs. Follow the
[frontend verification](docs/runbooks/frontend-verification.md) and
[operations](docs/runbooks/operations.md) runbooks for each verification scope.

## Repository layout

Modular monolith: `apps/api` (FastAPI routers + composition) + `civictrace/` (`domain/` pure rules, `application/` commands, `infrastructure/` adapters, `modules/`, `workers/`) + `apps/web` (Next.js workbench) + `packages/` (`api-client`, `schemas`) + `evals/` (datasets, gates, runner, reports) + `fixtures/` (`canonical_case`, `packs`) + `migrations/` (Alembic migrations) + `deploy/` (development Compose, guarded Helm templates) + `docs/` (ADRs, evaluation, runbooks, threat model).

## Product vocabulary

case, claim, evidence requirement, corpus coverage, evidence link, evidence role, controlling source, superseded source, reconciliation, alternative explanation, challenge, review decision, correction, retraction, export package, audit event. Never render "not present in the collected corpus" as "missing"/"does not exist" in consequential UI or exports.

## Verification

The [recorded implementation CI](https://github.com/Venuvikaas/CivicTrace/actions/runs/46177136324)
passed API lint, typing, migrations, OpenAPI drift and tests, frontend types,
security checks, PostgreSQL RLS checks, demo profiles, deployment fixtures and
a live browser journey against migrated disposable PostgreSQL.

The [nightly verification](https://github.com/Venuvikaas/CivicTrace/actions/runs/46180874165)
passed the synthetic demo, 20-iteration load probe, chaos scenarios and package
backup/restore drill. These in-process fixtures exercise application behavior.
Production infrastructure acceptance is tracked separately.

See the [current checkpoint](docs/verification/production-hardening-2026-11-29.md)
for exact commits, measurements, publisher evidence and remaining requirements.
The test suite includes optional environment-specific checks, reflected in its
recorded skips.

## Release

```bash
make release-manifest  # needs build/canonical.zip from make demo
```

`build/release-manifest.json` records the git SHA, demo package hash (+ verify verdict), fixture manifest hash, eval report hashes, Helm chart version, and explicitly passed container tags. Absent evidence is recorded as absent, never fabricated; unsigned by default; generation refuses dirty trees; `generated_at` timestamps the mint (reproducibility lives in artifact hashes, not manifest bytes).

What a release may truthfully claim is listed under "Release claims" in `docs/traceability.md`: in particular, **no** production deployment, real model inference, measured production load, or passed held-out evaluation may be claimed from automated evidence alone.

## Remaining acceptance work

- Final immutable runtime images need vulnerability review, bundled-component
  provenance and containment verification on the selected Linux host.
- Production PostgreSQL role separation, Redis delivery and session storage,
  ingress/network policies, trusted TLS and managed secrets need verification
  in the actual staging environment.
- Provider-neutral OIDC needs a registered issuer/client and real HTTPS
  callback, token, expiry, replay, logout and session-outage checks.
- Production backup/PITR, off-host object recovery and managed signing-key
  recovery require isolated drills and measured recovery objectives.
- Model weights are provisioned separately. Real OCR and model inference
  acceptance follow their own recorded configurations and evaluation gates.
- Canonical deterministic evaluation measures corpus and retrieval behavior.
  The locked release split follows the existing one-run accounting policy.
- Independent security review and human release approval are required for
  the final production candidate.

See [deployment readiness](docs/deployment-readiness.md),
[browser identity](docs/runbooks/browser-identity.md),
[restore drills](docs/runbooks/restore-drills.md) and
[evaluation integrity](docs/evaluation-integrity-verification.md).
