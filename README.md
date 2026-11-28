# CivicTrace

Claim-centric post-award evidence workbench for small public-interest investigation teams.

## Current verification

The localhost and hardening implementation passed all seven hosted CI jobs,
with 1,386 Python tests passed and 622 skipped. Production remains **HOLD**
pending final image, staging, identity and recovery acceptance.
See the [current verification checkpoint](docs/verification/production-hardening-2026-11-29.md)
and [local startup instructions](docs/runbooks/local-dev.md).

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
        OCR[OCR: PaddleOCR, lazy import]
        DB[(Postgres + pgvector\nSQLite for tests)]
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
- **Deterministic handling:** extraction falls back deterministically when a parser finds nothing; retrieval fuses exact/lexical/table arms with reciprocal-rank fusion; equal-score candidates keep stable corpus order (never random-UUID order) so the same corpus and query always produce the same ranking on any Python version.
- **Evaluation honesty:** the canonical `canonical@v1` eval (gates in `evals/gates.yaml`) pins a deterministic extraction profile (`CIVICTRACE_OCR=heuristic`) so floors measure retrieval behavior, not the local OCR substrate; every report records its effective `extraction_profile`. Results measure deterministic corpus reproducibility — not production OCR quality. See `docs/evaluation.md`.

## AI Architecture

- **Deterministic / no-AI workflow:** the default. Everything above works end-to-end with no model; the AI page states plainly when no operations exist and the manual path stays fully available.
- **AI proposal workflow:** `fake-assistant-v1` executes deterministic proposals in-process; real local inference (`qwen3` ids) fails closed with `model_unavailable` — no pinned weights ship in this repository.
- **Provenance & uncertainty:** proposals carry model/revision, uncertainty category, and abstention states; unsupported content is never presented as found.
- **Unavailable-model behavior:** outage/degraded paths are first-class (chaos drill covers model outage; AI page degrades to manual review without blocking the reviewer).

## Security / Trust

Implemented and tested controls (see `docs/threat-model/threat-model.md`):
- Workspace/case scoping on every endpoint; cross-case reads return 404 and cross-case evidence citations are rejected (`source_version_mismatch`) — covered by `tests/test_security_release.py` with real foreign-case fixtures.
- PostgreSQL RLS policies (`migrations/versions/0002_phase1_identity.py`) plus a direct-SQL integration test.
- Keycloak OIDC (Authorization Code + PKCE) in production; allowlisted issuer schemes; deterministic fake issuer only under `AUTH_MODE=fake`.
- Hash-chained per-workspace audit log with tamper/link-break tests.
- Signed export packages (Ed25519) with offline verification and key rotation.
- CI supply chain: trivy/semgrep/gitleaks/SBOM gate, SHA-pinned GitHub Actions, checksum-verified tool installers, non-root container users, `read_only` runtime hardening.

## Quickstart

For a populated localhost investigation, see the
[Riverside live demonstration](docs/demo-investigation.md): five explicitly
synthetic PDFs, stored evidence links, actual search, a provisional quantity
comparison, and visible review/export blockers. It uses the persistent local
API rather than the ephemeral canonical test harness.

For Windows, follow the [local development runbook](docs/runbooks/local-dev.md):
`python scripts/local_dev.py setup`, then explicitly initialize a new local DB
with `.venv-local\Scripts\python.exe scripts/local_dev.py init-db`. Run its
`api` and `web` commands in separate terminals. This manual SQLite/filesystem
profile needs no Docker or workspace placeholder and preserves existing config/data.

```bash
make bootstrap   # install deps, generate API client, validate config
make dev         # API :8000, web :3000
make check       # ruff + mypy + migrations + OpenAPI drift + tsc
make test        # pytest (344 tests, 1 postgres-gated skip)
make demo        # canonical quantity-variance workflow, core profile
make clean-room-demo  # both profiles from empty services
make verify-package PACKAGE=build/canonical.zip
make eval        # canonical@v1 dev-split harness
make eval-data   # verify dataset reproducibility
make security    # trivy/semgrep/gitleaks/SBOM (warn if missing)
```

## Repository layout

Modular monolith: `apps/api` (FastAPI routers + composition) + `civictrace/` (`domain/` pure rules, `application/` commands, `infrastructure/` adapters, `modules/`, `workers/`) + `apps/web` (Next.js workbench) + `packages/` (`api-client`, `schemas`) + `evals/` (datasets, gates, runner, reports) + `fixtures/` (`canonical_case`, `packs`) + `migrations/` (Alembic, 12 heads) + `deploy/` (compose, Helm placeholder) + `docs/` (ADRs, evaluation, runbooks, threat model).

## Product vocabulary

case, claim, evidence requirement, corpus coverage, evidence link, evidence role, controlling source, superseded source, reconciliation, alternative explanation, challenge, review decision, correction, retraction, export package, audit event. Never render "not present in the collected corpus" as "missing"/"does not exist" in consequential UI or exports.

## Validation (release `18c08a2`)

Hosted CI (run `37196119440`), **7/7 jobs green** — check chain ruff → mypy → migrations → OpenAPI → pytest fully executed:
- Tests: **344 passed / 1 skipped / 0 failed** (skip: postgres-gated integration)
- Security: Semgrep **0 findings**, Gitleaks clean, SBOM generated
- Deploy: DB/Redis/API healthy, schema init passed, DB-aware probe passed (`db_write 201, db_read 200`)
- Live E2E: real-backend browser journey passed (status → workspace → claim board read → claim create → detail)
- Demo core/AI + package verification passed; RLS execution passed; nightly load/chaos/backup-restore passed with artifacts

## Release

```bash
make release-manifest  # needs build/canonical.zip from make demo
```

`build/release-manifest.json` records the git SHA, demo package hash (+ verify verdict), fixture manifest hash, eval report hashes, Helm chart version, and explicitly passed container tags. Absent evidence is recorded as absent, never fabricated; unsigned by default; generation refuses dirty trees; `generated_at` timestamps the mint (reproducibility lives in artifact hashes, not manifest bytes).

What a release may truthfully claim is listed under "Release claims" in `docs/traceability.md`: in particular, **no** production deployment, real model inference, measured production load, or passed held-out evaluation may be claimed from automated evidence alone.

## Limitations / Deferred Work

Explicitly out of scope for this release (see `docs/traceability.md` F-gaps and phase-12 notes):
- The RLS job proves execution against Postgres, not complete policy-enforcement semantics.
- Alembic migration wiring for upgrades remains deferred (test/dev use `create_all`).
- Dependency/CVE maintenance (e.g., Next.js advisories) remains deferred.
- Real PaddleOCR model inference is unvalidated by design (lazy import; heuristic/OCR-fallback paths covered).
- The locked immutable test split (`make eval-release`, one run per release tag) remains intentionally unexecuted.
- Nightly evidence is point-in-time validation (plus one observed scheduled run), not a perpetual guarantee.
- Canonical evaluation uses the explicit deterministic extraction profile (`CIVICTRACE_OCR=heuristic`, recorded per report); it measures retrieval reproducibility, not production OCR quality.
