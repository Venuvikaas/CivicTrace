# CivicTrace Cases — Execution Plan

## 0. Purpose and Source of Truth

This document is the master, sequential implementation contract for building CivicTrace Cases from an empty repository with AI coding agents. The Product Specification (`CivicTrace_Revised_Product_Idea.md`) is authoritative for product intent and scope; this file is authoritative for build order and verification. If they conflict, stop, record the conflict, and follow the Product Specification until a human updates one of the documents.

Core invariant: **AI proposes evidence and structure. Deterministic software computes and enforces. Authorized humans judge and approve.** The system is a claim-centric evidence workbench, not a document chatbot, fraud detector, legal decision engine, or autonomous investigator.

### Requirement traceability

Maintain `docs/traceability.md` with one row per Product Specification requirement: stable requirement ID, source section, implementing phase/task, tests, and status. No phase closes with an unmapped in-scope requirement. Decisions not stated by the Product Specification must be prefixed **Implementation decision:** and recorded in `docs/adr/`.

### Product vocabulary

Use the specification's terms exactly: case, claim, evidence requirement, corpus coverage, evidence link, evidence role, controlling source, superseded source, reconciliation, alternative explanation, challenge, review decision, correction, retraction, export package, and audit event. Do not rename “not present in the collected corpus” to “missing” in consequential UI or exports without the qualifier.

## 1. Agent Operating Protocol

1. Read the complete Product Specification, this file, all ADRs, and `docs/traceability.md`.
2. Inspect the repository, branch, working tree, dependency locks, migrations, generated clients, and test status before changing anything.
3. Identify one current phase and list its unchecked acceptance criteria in the work log.
4. Read every relevant module and test before modifying it. Never assume a file, command, service, schema, or convention exists.
5. Preserve existing behavior and public contracts unless the current phase explicitly changes them. Add migrations and compatibility handling rather than destructive edits.
6. Implement only the current phase. Do not pre-build deferred features or “helpful” adjacent capabilities.
7. Make the smallest coherent changes that satisfy the phase, but complete the vertical slice, including UI, API, persistence, authorization, errors, audit, documentation, and tests when listed.
8. Add tests for every new behavior and every repaired defect. Prefer realistic fixtures and deterministic fakes over mocked-away domain behavior.
9. Run targeted tests while developing, then the phase verification suite. Fix failures rather than suppressing, skipping, weakening, or snapshot-updating without review.
10. Run formatting, linting, static typing, migration checks, security checks, and generated-client drift checks.
11. Update API schemas, ADRs, operator docs, threat model, traceability, and fixtures whenever behavior changes.
12. Verify each acceptance criterion with a command, test, or reproducible manual step.
13. Report files changed, migrations, API/schema changes, tests and exact results, acceptance evidence, limitations, risks, and remaining unchecked items.
14. Never silently skip a failed requirement. Mark it blocked with evidence and stop the phase.
15. Do not proceed to the next phase without explicit approval.

### Ambiguity protocol

* First search the Product Specification and existing ADRs/tests.
* Prefer the smallest reversible implementation consistent with domain invariants, security, provenance, and degraded operation.
* Record the choice as an implementation decision, alternatives, consequences, and reversal path in an ADR.
* Never resolve ambiguity by weakening authorization, deleting provenance, allowing silent AI state changes, treating corpus absence as nonexistence, or allowing ambiguous amendment precedence to control a computation.
* If a decision is legally, disclosure, or jurisdictionally consequential, implement an explicit `requires_human_review` state rather than guessing.

### Change discipline

All durable state transitions are commands handled in the domain/application layer, run in database transactions, authorize before load where possible, enforce optimistic concurrency, and emit an audit event through a transactional outbox. Controllers, workers, and model adapters must not mutate domain tables directly.

## 2. Product Scope

### BUILD NOW

* Workspaces, users, case membership, bounded cases, project scope, access basis, jurisdiction-pack selection, and disclosure status.
* Immutable, content-addressed originals; source/version lineage; uploaded-copy versus publisher-fetched distinction; acquisition and parser/model provenance.
* Sandboxed ingestion, OCR, layout, tables, images, page/region representation, quality diagnostics, explicit partial/failure states, retries, cancellation, and resumption.
* Typed claims and claim versions for quantity variance, payment support, milestone timing, and evidence completeness.
* Versioned evidence templates, coverage ledger, records-request status and assignment.
* Exact, metadata, lexical, semantic, table, and evaluated visual retrieval with route diagnostics, authorization filtering, candidate history, and alternatives.
* Region/table-cell/image-region citations and evidence roles: supports, contradicts, contextualizes, defines, supersedes, asserted-to-depict.
* Contract/amendment chronology, applicability, clause replacement, conflicts, proposed and reviewer-confirmed controlling sources.
* Deterministic money, quantity/unit, date, tolerance, identity, and version-comparison recipes with rerunnable computations.
* Alternative explanations, challenge review, disputes, approval gates, corrections, retractions, comments, assignments, and conflict-aware edits.
* AI assistance listed in Section 4, always structured, versioned, source-linked, uncertain, abstaining, and reviewer-confirmed before durable effect.
* Human-readable report, open machine-readable evidence package, irreversible export redaction review, integrity manifest, offline verifier, and linked corrections.
* Evaluation/regression harness, operation-specific metrics, multilingual/document slices, security, observability, and local/private degraded operation.

### DEFER

Additional user-context packs; broad multilingual packs; external registries and entity enrichment; public integration API/webhooks; open public benchmark; specialized repeated-image/geospatial comparison. Preserve extension points but do not implement workflows, screens, connectors, or schemas solely for them.

### DO NOT BUILD

Autonomous fraud accusation; opaque fraud/risk/truth scores; autonomous publication, sanctions, payment, enforcement, or legal conclusions; decorative graph database/global knowledge graph; multi-agent debate as corroboration; photographic completion conclusions; unauthorized scraping; broad cross-jurisdiction claims; silent identity merges; document-embedded tool execution.

## 3. Architecture

### 3.1 Runtime topology

A modular monolith contains the HTTP API and typed domain/application modules. Separate worker processes import the same application packages but execute untrusted document stages and model jobs asynchronously. This is not a microservice architecture: one repository, one relational source of truth, one versioned API, shared domain contracts, and independently scalable worker deployments only for trust/resource boundaries.

* **Web:** Next.js App Router UI. Browser never receives object-store credentials or unrestricted object URLs.
* **API:** FastAPI REST/JSON under `/api/v1`, generated OpenAPI, server-sent events only for job progress; no GraphQL.
* **Domain/application:** framework-independent Python modules with commands, queries, policies, value objects, state machines, and ports.
* **Persistence:** PostgreSQL with row-level security (RLS), full-text search, JSONB for versioned payloads, pgvector for measured embeddings. SQLAlchemy repositories; Alembic migrations.
* **Artifacts:** S3-compatible immutable buckets. Database stores hashes, keys, media facts, lineage, and authorization scope.
* **Jobs:** Redis-backed Dramatiq workers with database job records and transactional outbox. Redis is delivery/cache, never authoritative workflow state.
* **Processing sandbox:** rootless OCI containers with no network, read-only root, tmpfs scratch, seccomp/AppArmor, non-root user, CPU/memory/PID/file/time limits.
* **Model serving:** adapter ports. Local default through vLLM for generative/vision models and TEI or sentence-transformers service for embeddings; optional hosted adapters gated by egress policy.
* **Observability:** OpenTelemetry traces/metrics, structured JSON logs, Prometheus, Grafana, Tempo, and Loki. Audit/provenance remain separate database records.

### 3.2 Trust boundaries

1. Browser to API: OIDC token, CSRF protection where cookies are used, input validation, case authorization.
2. API to object storage: server-mediated pre-signed single-object upload/download with short TTL, declared size/type, and post-upload validation.
3. Untrusted artifact to sandbox: no network or secrets; output accepted only after schema and size validation.
4. Retrieval/model boundary: authorized candidate IDs are filtered before embedding lookup, reranking, caching, or prompt construction.
5. Export boundary: approved snapshot only, disclosure review, redaction validation, immutable package, audit.

### 3.3 API rules

* UUIDv7 identifiers; RFC 3339 UTC timestamps; decimal quantities and money serialized as strings; ISO 4217 currency; UCUM unit codes where available.
* `ETag`/`If-Match` for mutable aggregate updates. Return `409` with current version on conflict.
* RFC 9457 Problem Details errors including stable code, correlation ID, safe detail, and field violations.
* Cursor pagination; explicit sort; no endpoint infers workspace/case from arbitrary object IDs.
* Idempotency keys on upload finalization, commands creating durable review state, job retry, and export.
* OpenAPI is contract-tested and generates `packages/api-client`.

## 4. Technology Decisions

Versions are pinned in lockfiles after compatibility verification. Patch versions may advance only through dependency PRs and full regression. “Current” model aliases are forbidden; persist exact model revision/digest.

### 4.1 Decision table

| Subsystem | Selected technology | Purpose | Local/Hosted | Why | Main alternative |
|---|---|---|---|---|---|
| Frontend | Next.js 16.x, React 19.x, TypeScript 5.9+, Tailwind 4.x, Radix UI, TanStack Query 5.x | Workbench and viewer | Local/self-hosted | Typed, accessible, mature app stack | Remix |
| PDF viewer | PDF.js 5.x with custom region overlay | Exact page/region review | Local | Coordinates and rendering remain under application control | Apryse |
| Backend/API | Python 3.12, FastAPI 0.116+ compatible range, Pydantic 2.x, SQLAlchemy 2.0.x, Alembic 1.16+ | Modular monolith and REST API | Local/self-hosted | Strong typed AI/document ecosystem and explicit contracts | Django/DRF |
| Auth | Keycloak 26.x via OIDC Authorization Code + PKCE; local dev realm | Identity; app RBAC/ABAC remains internal | Local; any OIDC provider | Avoids provider lock-in and supports private deployment | Auth0/Entra ID |
| Database | PostgreSQL 17.x + pgvector 0.8.x | Transactional state, FTS, vectors | Local/managed | ACID, RLS, typed relationships; no extra graph/vector DB | PostgreSQL 16, Qdrant |
| Object storage | MinIO RELEASE pinned by image digest; production S3-compatible storage with Object Lock | Originals and derivatives | Local/managed | portable, immutable/WORM support | AWS S3 only |
| Cache/queue | Redis 7.4.x + Dramatiq 1.18+ | cache, job delivery, retries | Local/managed | simple queue fits bounded pipelines | Celery/RabbitMQ, Temporal |
| PDF safety/parser | qpdf 11.x, pikepdf 9.x, PyMuPDF 1.26.x | validation, repair diagnostics, rendering/text | Local sandbox | mature PDF inspection/render path | pdfium |
| Document structure | Docling 2.x pinned; native Docling JSON retained | layout, reading order, tables, images | Local CPU/GPU | local structured outputs and table/layout pipeline | Unstructured, Marker |
| OCR | PaddleOCR 3.x/PP-OCRv5 pinned; Tesseract 5.5 fallback | scanned text with boxes/confidence | Local CPU/GPU | multilingual, local, confidence/geometry | cloud OCR, EasyOCR |
| Malware | ClamAV 1.4.x with pinned daily signature snapshot policy | upload scan | Local | auditable self-hosted scanner | managed scanner |
| Lexical search | PostgreSQL `tsvector`, `websearch_to_tsquery`, trigram | exact and lexical retrieval | Local | authorization joins and corpus consistency | OpenSearch |
| Text embeddings | Qwen3-Embedding-0.6B, exact HF revision, 1024-d default; optional 4B evaluated | semantic text recall | Local; optional hosted adapter | multilingual, Apache-2.0, replaceable | BGE-M3, hosted embeddings |
| Vector index | pgvector HNSW cosine, exact scan baseline | ANN retrieval | Local | keeps filters/provenance in relational store | Qdrant |
| Reranker | Qwen3-Reranker-0.6B exact revision; optional 4B | candidate precision | Local | compatible multilingual family, manageable local footprint | bge-reranker-v2-m3 |
| Visual retrieval | Qwen3-VL-Embedding-2B exact revision, disabled until benchmark gate | image/page retrieval | Local GPU | multimodal retrieval rather than completion inference | SigLIP2 |
| Primary LLM | Qwen3-8B-Instruct exact revision served by vLLM 0.10+ | structured proposals/summaries | Local GPU | private fallback and structured generation | larger Qwen; hosted provider |
| Hosted LLM adapter | OpenAI Responses API or Azure OpenAI deployment, explicit model snapshot configured by operator | optional high-quality assistance | Hosted, opt-in | not a hard dependency; policy-gated | Anthropic/Google adapters |
| Structured output | Pydantic JSON Schema + constrained decoding (Outlines/JSON schema where supported) | validate AI output | Both | fail-closed typed contracts | free-form parsing |
| Evaluation | pytest, pytest-postgresql/testcontainers, Ragas only for supplementary checks, custom `evals` CLI, DVC 3.x + MLflow 3.x | reproducible benchmarks | Local/object store | ground-truth-first, model/run lineage | prompt-only evaluation |
| E2E | Playwright 1.55+ | browser workflow | Local/CI | deterministic cross-browser automation | Cypress |
| Observability | OpenTelemetry, Prometheus, Grafana, Tempo, Loki | operations | Local/managed | vendor-neutral telemetry | proprietary APM |
| Export | WeasyPrint 66+ for PDF; canonical JSON + JSON Schema; SHA-256/Ed25519 via `cryptography` | readable and verifiable package | Local | reproducible open formats and signatures | ReportLab |
| Containers/deploy | Docker/Compose; Kubernetes with Helm only for production profile | dev and deployment | Both | reproducible isolation; no service split required | VM systemd |
| Secrets | SOPS + age for repository config; runtime Kubernetes Secrets with external KMS/secret store | secret control | Both | no plaintext secrets, portable | Vault |

### 4.2 Major component contracts

**Frontend.** Receives generated API types, OIDC session, paged DTOs, tile/page URLs, and region coordinates; produces explicit commands with aggregate version. Failure shows recoverable problem details and never fabricates optimistic approval state. Evaluate accessibility with axe, task completion E2E, and viewer coordinate accuracy.

**Docling/PaddleOCR.** Input is a quarantined artifact path plus immutable processing profile. Output is versioned normalized JSON containing pages, reading order, text spans, boxes, tables/cells, images, language and confidence, while retaining raw engine output. A crash yields a failed stage and preserves previous successful outputs. Evaluate CER/WER, region IoU/F1, table structure/cell F1 and numeric exact match by slice. Docling's official project documents local structured parsing, OCR, tables, reading order and JSON output: https://docling-project.github.io/docling/

**Semantic retrieval.** Input is authorized normalized region text and an embedding profile; output is normalized vector plus model/revision/dimension/content hash. Failed indexing is retryable and leaves exact/lexical search available. Evaluate Recall@K against annotated regions, MRR/nDCG for graded relevance, latency, and ANN-to-exact recall. pgvector documents exact/approximate search, HNSW, filtering and hybrid search: https://github.com/pgvector/pgvector

**Text models.** Model adapter input includes operation type, schema version, authorized evidence excerpts with stable citation handles, policy, and token budget. Output is a schema-valid proposal with per-item source handles, rationale limited to observable evidence, uncertainty category, abstention, and model/prompt provenance. Invalid or uncited output is rejected, not repaired into durable state. Qwen model revisions and licenses must be taken from model cards at pin time: https://github.com/QwenLM/Qwen3-Embedding

**Visual model.** Input is authorized page/image derivative and optional text query; output is retrieval vector or observable-attribute proposal with image-region handles. It may not output completion/compliance conclusions. No GPU/model means visual route is unavailable with explicit reason. Evaluate text-to-image Recall@K, duplicate retrieval, false-positive slices, and abstention.

**Queue.** API transaction creates job and outbox event; dispatcher publishes job ID; worker locks the database job, verifies expected state/idempotency key, executes one stage, persists result and next event. Redis loss causes delayed delivery, not lost state. A sweeper republishes pending outbox rows and stale leases.

**Export.** Input is an approved, authorization-checked case snapshot and disclosure decisions. Output is a ZIP containing canonical JSON, schemas, report PDF, permitted source/derivative files, manifest hashes, signature, and verification CLI metadata. Any unresolved redaction, stale computation, failed required stage, or missing approval blocks approved export.

### 4.3 Model profiles

* **Production default:** local Qwen3-8B-Instruct (text proposals), Qwen3-Embedding-0.6B, Qwen3-Reranker-0.6B; visual disabled until Phase 8 benchmark. Record exact weight digest, tokenizer revision, quantization, runtime, prompt version, schema version, hardware class, latency and token counts. Typical deployment target is one 16–24 GB NVIDIA GPU for 8B quantized inference; CPU-only mode disables generative/visual operations but retains OCR fallback, deterministic workflow and lexical search.
* **Higher-quality optional profile:** Qwen 4B retrieval/reranking and a configured hosted LLM/vision deployment. Data leaves the environment only when workspace policy, case policy, operation allowlist and reviewer intent all permit it.
* **Development:** deterministic fake adapters and tiny fixture models in CI; real pinned models in scheduled GPU evaluation.
* **Benchmarking:** compare baseline BM25/FTS and no-reranker against each candidate. Hosted models may be benchmarked on redacted/legal fixtures but cannot become required infrastructure.
* No model confidence is treated as calibrated probability without calibration evidence. Store components such as extraction confidence, retrieval score, citation-support label, and identity ambiguity separately.

## 5. Repository Structure

```text
/
  apps/web/                    # Next.js workbench
  apps/api/                    # FastAPI composition root and HTTP adapters
  civictrace/
    domain/                    # entities, value objects, policies, events, state machines
    application/               # commands, queries, ports, authorization orchestration
    infrastructure/            # Postgres, S3, Redis, OIDC, model and parser adapters
    modules/                   # cases, corpus, processing, retrieval, claims, control,
                               # reconciliation, review, export, audit, policy
    workers/                   # stage handlers and dispatcher
  packages/api-client/         # generated TypeScript client
  packages/schemas/            # JSON Schema for AI, export, processing formats
  evals/                       # datasets, annotations, baselines, runners, reports
  fixtures/canonical_case/     # legally usable synthetic canonical corpus
  migrations/
  deploy/compose/ deploy/helm/
  docs/adr/ docs/runbooks/ docs/threat-model/
  scripts/                     # bootstrap, seed, package verifier wrappers
  pyproject.toml pnpm-workspace.yaml compose.yaml Makefile
  PRODUCT_SPEC.md EXECUTION.md
```

**Implementation decision:** use a Python `uv` workspace and a `pnpm` workspace. Root `Makefile` is the stable automation interface: `make bootstrap`, `make dev`, `make check`, `make test`, `make test-integration`, `make test-e2e`, `make eval`, `make security`, `make demo`, `make verify-package`. Agents may change underlying commands but not these contracts without an ADR.

## 6. Domain Model

All tenant-scoped rows carry `workspace_id`; case-bound rows also carry `case_id`. RLS uses transaction-local trusted claims set by the API/worker after identity verification. Primary IDs are UUIDv7. Mutable aggregates have `version_no`, `created_at/by`, `updated_at/by`. Deletion is policy-controlled; evidentiary/history objects are tombstoned, never rewritten.

| Entity | Purpose and important fields | Relationships, lifecycle, immutability/provenance |
|---|---|---|
| Workspace | tenant/policy boundary; name, status, retention, egress policy | owns cases/users/packs; identity and policy changes audited |
| User | local principal mapped to OIDC `issuer+subject`; display name, status | workspace roles; auth identity immutable, profile mutable |
| Case | bounded investigation; title, purpose, period, jurisdiction pack/version, disclosure status, corpus scope, status | belongs workspace/project; draft→active→review→closed; scope changes versioned/audited |
| CaseMembership | user role and source/export permissions | invited→active→revoked; grants never inferred from workspace role alone |
| Project | project identifiers, title, project type, declared jurisdiction | linked to contracts/parties/locations/milestones; merges require review |
| Source | logical record identity/type, acquisition method/access basis, publisher URI, asserted dates | has source versions; uploaded/fetched distinction immutable |
| SourceVersion | exact evidentiary version; source ID, content hash, acquired/published/effective dates, status, prior version | immutable after acceptance; never overwritten; possible-newer status explicit |
| OriginalArtifact | SHA-256, size, detected/declared MIME, object key, scan status | content-addressed/WORM; immutable; deduplicated bytes do not collapse distinct acquisition provenance |
| DerivedRepresentation | kind, source hash, processor/model/profile/schema versions, object hash/key, status | immutable/cacheable lineage; corrections create another derivative |
| ProcessingJob/Stage | pipeline state, attempts, lease, progress, error code, resource facts | queued/running/succeeded/partial/failed/canceled; idempotent and resumable |
| Page | source version, page index/label, dimensions/rotation, render derivative, readability | immutable per processing run; page index stable within source version |
| Region | page, kind, polygon/bbox, reading order, raw/normalized text, confidence, derivative ID | immutable extraction; reviewer correction is annotation/derived version |
| Table | page/region, structure, confidence, caption | has TableCell rows; raw engine output retained |
| TableCell | row/column spans, raw/normalized value, bbox, header relation, confidence | exact citation target; reviewer verification separate |
| Image | page, bbox, derivative, perceptual hash, embedded metadata, quality | no completion inference; provenance and manual annotations |
| Contract | project/source-version links, identifier, dates, status | original/amendment classification does not itself establish control |
| Party | asserted name/identifier/type | assertions link to source regions; candidate merges require human decision |
| Location | textual/geospatial assertions and precision | source-linked; no silent geocoding/merge |
| Milestone | asserted identifier/title/dates/status | source-linked project/contract relation |
| LineItem | asserted code/description/quantity/unit/rate/amount/currency and source cell links | normalized values never replace raw values; verified flag/reviewer |
| Claim | stable case claim identity, type, current version, workflow state, owner, consequence level | has immutable claim versions/requirements/evidence; no truth score |
| ClaimVersion | wording, structured assertion, scope, template/version, reason | immutable; edits append; corrections link prior version |
| EvidenceRequirement | expected class, cardinality, rationale/authority, required flag, adaptation | copied from versioned template then versioned per claim |
| CoverageState | requirement, state, notes, search scope/time, request/assignee | not_searched/present/ambiguous/pending_request/unavailable/redacted/rejected/superseded/not_present_in_corpus; history retained |
| EvidenceLink | claim version to exact source version + region/cell/image/metadata target; role, confirmation | proposed/confirmed/rejected/superseded; AI never confirms; citation target immutable |
| SupersessionRelationship | earlier/later source/clauses, effective date, applicability, basis regions, status, ambiguity | proposed/confirmed/rejected/conflicted; confirmation reviewer+reason required |
| ReconciliationRecipe | versioned operation, typed inputs, unit/currency/tolerance/rule semantics and cited authority | immutable published versions; code implementation digest recorded |
| Computation | claim/version, recipe version, state, assumptions, provisional reasons, code version | draft/complete/provisional/invalidated; rerun creates run version |
| ComputationInput/Output | typed raw/normalized value, source citation, verification, conversion steps; output/delta/result | immutable per run; Decimal/date only, never binary float for authority |
| AlternativeExplanation | text/category, supporting/contradicting links, status | proposed/under_review/rejected/plausible/unresolved; decision audited |
| ReviewDecision | review type, target version, decision, reasons, reviewer, timestamp, conflicts | immutable; reviewer cannot satisfy required second-review if conflicted/author |
| Dispute | target, statement, status, resolution links | open/resolved/withdrawn; approval blocked according to policy |
| Correction | prior claim/export, reason, new claim version/export | append-only linkage; never erases original |
| Retraction | claim/export, reason, authority, effective time | terminal historical marker; may have replacement link |
| ExportPackage | case snapshot/version, profile, status, manifest/signature hashes, disclosure approval | requested/building/failed/ready/superseded/retracted; immutable package |
| AuditEvent | actor, action, object, before/after references, request/trace ID, reason, timestamp, hash chain | append-only partitioned log; sensitive payload minimized |
| RetrievalRun/Candidate | query hash/text policy, routes, filters, corpus/index/model versions, candidate ranks/scores/reasons, selected results | immutable diagnostics; query text may be encrypted/redacted by policy |
| AIProposal | operation, input evidence handles/hashes, output schema, model/prompt/runtime, uncertainty, status | proposed/accepted/rejected/expired; acceptance command creates domain object |

### 6.1 State-machine invariants

Claim transitions:

```text
draft -> evidence_gathering -> ready_for_challenge -> reviewed
reviewed -> disputed | unresolved | approved_for_export
any non-retracted active state -> corrected
approved_for_export | corrected -> retracted
returned-for-evidence: ready_for_challenge/reviewed/disputed -> evidence_gathering
```

* `draft`: claim text/template may be versioned; no approved export representation.
* `evidence_gathering`: requirements/coverage/evidence/computations editable by append/version; candidate evidence unconfirmed.
* `ready_for_challenge`: requires template validation, controlling-source decision or explicit ambiguity, computation status, and evidence-set freeze. Material change returns to gathering.
* `reviewed`: required independent challenge decision exists against exact claim/evidence snapshot.
* `disputed`: export only as disputed/unresolved package if disclosure policy permits, never as approved finding.
* `unresolved`: explicitly records insufficiency/ambiguity; may be exported with label and limitations after approval gate.
* `approved_for_export`: exact snapshot and wording approved by authorized human; later material change creates correction.
* `corrected`/`retracted`: original remains visible; new export links backward.

Forbidden: AI transition to reviewed/approved; approving with stale computation, unreviewed controlling source, failed required processing, unresolved redaction, missing required reviewer role, or citation outside current authorized case corpus.

## 7. System Dependency Graph

```text
Repo/CI/contracts
 -> identity + workspace/case isolation + audit/outbox
 -> immutable artifacts + source/version ingestion
 -> sandboxed page/region/table/image processing
 -> viewer + manual citations
 -> claim/templates/coverage ledger
 -> exact/metadata/lexical retrieval + retrieval diagnostics
 -> embeddings/reranking/visual retrieval behind same interface
 -> contract/amendment control decisions
 -> deterministic reconciliation
 -> AI proposals and validation
 -> challenge/review/dispute/approval
 -> redaction/export/verifier/corrections
 -> canonical E2E, deployment hardening and release gate
```

Evaluation schemas, threat model, and canonical fixture begin before ML implementation and evolve with every relevant phase.

## 8. Development Phases

## Phase 0 — Repository, contracts, fixture skeleton, and quality gates

### Objective
A reproducible repository boots with health endpoints, empty UI shell, CI, schema/version conventions, threat-model skeleton, and evaluable fixture manifest.

### Why / Dependencies
Foundation for every later phase. Prerequisites: empty repository plus Product Specification and this file.

### Implementation Tasks
1. Create repository structure, Python/Node workspaces, lockfiles, license/security/contribution docs, `.env.example`, SOPS policy, pre-commit hooks, Make targets, and dependency update policy.
2. Compose PostgreSQL+pgvector, Redis, MinIO, Keycloak, ClamAV, API, worker, web, and OTel collector. Health checks must distinguish liveness/readiness.
3. Implement API `/health/live`, `/health/ready`, `/version`; UI status page; generated OpenAPI client; Problem Details middleware; correlation IDs and JSON logging with secret/PII redaction.
4. Establish pytest, Vitest/React Testing Library, Playwright, Ruff, mypy strict for domain/application, ESLint, TypeScript strict, migration check, Trivy, Semgrep, Gitleaks, Syft SBOM.
5. Create `evals/schema`, DVC config, MLflow local profile, annotation JSON Schema, dataset cards, slice vocabulary, and baseline command that validates an empty dataset.
6. Create canonical fixture manifest with six placeholder document IDs and expected rights/license marked synthetic. Do not invent final extracted values yet.
7. Create ADRs for modular monolith, PostgreSQL/pgvector, queue, artifact storage, auth, model adapters, coordinate system, decimals/units, and audit/outbox.

### Files/Modules
Root automation, `apps/*` shells, composition/config, `packages/schemas`, `evals`, `deploy/compose`, docs.

### APIs / Database / AI / UI
Health/version only. Initial `schema_migrations` and outbox-ready base metadata. Fake model adapter contract only. UI boot/status only.

### Tests
Compose smoke; API/UI unit; OpenAPI generation drift; configuration validation; no-secret logs; migration up/down on disposable DB; evaluation-schema validation.

### Verification
```bash
make bootstrap
make dev
make check
make test
make test-integration
make security
```

### Acceptance Criteria / Definition of Done
- [ ] Fresh clone boots from documented commands with no cloud dependency.
- [ ] Lockfiles, migration, OpenAPI, health UI/API and CI exist.
- [ ] Root checks and security scans pass; SBOM generated.
- [ ] Evaluation and fixture schemas validate.
- [ ] Threat model and ADRs record implementation decisions.
- [ ] Traceability maps foundation requirements.

### Expected Agent Output
Change inventory, service URLs, dependency pins, command results, ADR list, security findings, and limitations.

## Phase 1 — Identity, tenant/case boundary, authorization, audit

### Objective
An authenticated user can create a bounded case, manage permitted members, and observe an auditable, isolated case shell.

### Why / Dependencies
Every source, retrieval, job and model call needs authorization scope before data exists. Depends on Phase 0.

### Implementation Tasks
1. Integrate Keycloak OIDC PKCE. Map `(issuer, subject)` to User; do not trust browser-supplied role/workspace IDs.
2. Implement Workspace, User, WorkspaceMembership, Project, Case, CaseMembership, PolicyPackReference and AuditEvent migrations and domain rules.
3. Define roles: workspace_admin, case_lead, investigator, reviewer, disclosure_reviewer, viewer. Define capabilities separately, including source_read/write, review, controlling_source_confirm, redact_approve, export_request/approve/download, membership_manage.
4. Add application authorization service and PostgreSQL RLS policies. Set trusted workspace/user/case context transaction-locally. Workers use scoped service principal plus job case scope.
5. Implement case create/read/update/list, membership commands, project assertions, purpose/period/access/disclosure fields, optimistic concurrency, soft closure, and audit events through outbox.
6. UI: case list/create wizard, scope summary, members/roles, forbidden/not-found behavior. Use 404 for inaccessible object lookups where existence is sensitive.
7. Add append-only audit hash chaining per workspace partition and a consistency checker. Audit sensitive actions, not ordinary log messages.

### APIs
`POST/GET /workspaces/{id}/cases`, `GET/PATCH /cases/{id}`, membership endpoints, `GET /cases/{id}/audit` with capability checks.

### Database Changes
Tables above, RLS, outbox, audit partitions/indexes, version columns.

### AI/ML Changes
None. Case egress policy data contract only.

### Tests
Role matrix; cross-workspace/cross-case IDOR; RLS direct SQL; revoked membership; optimistic conflict; audit/outbox atomicity; OIDC fake issuer validation; UI flows.

### Verification
`make test AUTH=1 && make test-integration RLS=1 && make test-e2e E2E_CASE=case_shell && make security`

### Acceptance Criteria / Definition of Done
- [ ] Case creation and membership UI/API work.
- [ ] Every tenant table is protected by RLS and application checks.
- [ ] Unauthorized user cannot infer or access a case via API, DB, cache key, or audit endpoint.
- [ ] State changes and access-sensitive actions create consistent audit events.
- [ ] Existing checks pass; docs and threat model updated.

### Expected Agent Output
Authorization matrix, RLS policies, tested attack cases, audit examples, commands/results, limitations.

## Phase 2 — Immutable source ingestion vertical slice

### Objective
A reviewer uploads a file and receives an immutable original, source/version record, explicit scan/validation status, deduplication diagnostics, and processing job status.

### Why / Dependencies
Provides provenance-backed corpus objects for processing. Depends on Phase 1 scope and authorization.

### Implementation Tasks
1. Implement Source, SourceVersion, OriginalArtifact, AcquisitionAssertion, ProcessingJob/Stage migrations and value objects.
2. `POST upload-sessions` validates role, declared MIME/size/name, case limits and issues a one-object short-lived pre-signed PUT. Finalization is idempotent.
3. On finalization stream object once to quarantine: enforce byte limit, compute SHA-256, detect MIME from magic bytes, reject type mismatch/polyglot policy violations, run ClamAV, inspect archives with entry/count/ratio/uncompressed limits, run qpdf checks for PDFs.
4. Copy clean bytes to `originals/sha256/<prefix>/<hash>` using conditional create/Object Lock policy; never mutate. Store encryption/version IDs. Quarantine malicious/rejected files with operator policy and no normal download.
5. Create logical Source and immutable SourceVersion with acquisition time, asserted publisher date/effective date, public/uploaded source type, access basis, uploader, original filename, URI if supplied, and hash.
6. Duplicate behavior: same bytes in same case creates a duplicate acquisition assertion referencing shared artifact, not a second byte copy and not a collapsed source decision. Cross-case byte dedupe may share physical storage only if authorization cannot leak existence. Perceptual duplicates are deferred to processing.
7. A “newer version discovered” creates a new SourceVersion candidate and `possible_successor` link; it never replaces current source or becomes controlling automatically.
8. Create transactional processing job and publish via outbox. Implement queued/running/partial/failed/canceled status endpoint, retry eligibility/error taxonomy, stale lease recovery.
9. UI: upload, access basis, source type, progress, duplicate warning, scan failure, retry/cancel, provenance panel and original download with authorization.

### APIs
Upload session/finalize; source list/detail/version; job status/retry/cancel; authorized original download.

### Tests
Known clean/malware test signature; MIME spoof; oversized file; zip bomb fixture; truncated PDF; duplicate same/different case; interrupted upload; repeat finalize; object-store failure; Redis outage/outbox recovery; cross-case download denial.

### Verification
`make test MODULE=corpus && make test-integration INGEST=1 && make test-e2e E2E_CASE=upload && make security-ingestion`

### Acceptance Criteria / Definition of Done
- [ ] Clean original is hash-addressed, immutable, downloadable only when authorized.
- [ ] Re-upload preserves acquisition provenance and diagnoses duplication.
- [ ] Rejected/malicious files never enter normal corpus processing.
- [ ] Failures are explicit and retry rules are tested; originals survive downstream failure.
- [ ] UI/API/audit/outbox and docs exist; all checks pass.

### Expected Agent Output
State diagram, limits, object-key policy, failure matrix, tests/results, sample provenance record.

## Phase 3 — Sandboxed processing into pages, regions, tables, and images

### Objective
A clean source version becomes a reviewable, versioned set of page/region/table/image derivatives with quality diagnostics and explicit partial failures.

### Why / Dependencies
Retrieval and citations require stable spatial targets. Depends on Phase 2 immutable artifacts/jobs.

### Implementation Tasks
1. Define versioned `ProcessingProfile` and schemas for raw parser output and normalized output. Canonical coordinates are PDF points with origin top-left after normalized rotation; store source transform and page dimensions.
2. Worker launches rootless sandbox with no network/secrets, read-only input/root, tmpfs output, non-root UID, seccomp/AppArmor and resource limits. Validate output schema, file count, hashes and maximum bytes before import.
3. Stages: inspect/repair-copy diagnostics; render pages; native text extraction; classify document/language/layout/scan quality; OCR only for pages needing it; layout/read order; tables/cells; embedded/image regions; metadata/quality; normalize/import; derivative hashing.
4. Use PyMuPDF for page facts/rendering and Docling for structure. Use PaddleOCR for OCR; Tesseract fallback if configured. Preserve raw native text, raw OCR, correction proposals, normalized text and engine confidence separately.
5. Diagnostics: unreadable page, rotation suspicion, blank/missing page indication, damaged/broken table, uncertain language, low OCR confidence, unsupported type, suspicious duplicate/perceptual hash, parser inconsistency. Diagnostics are observations, not silently repaired evidence.
6. Partial success: commit successful stage outputs as immutable derivatives, set source processing `partial`, list unavailable capabilities/pages, permit manual citation on rendered readable pages. Retry creates a new processing run keyed by source hash+profile versions and reuses valid cached derivatives.
7. OCR failure affects only required pages/stage; parser crash leaves original and logs safe error; low confidence marks regions and blocks “verified input” until human confirmation; model unavailable skips optional classifier or uses deterministic heuristics with provenance.
8. Implement reviewer correction annotation that references raw region and creates normalized corrected text without overwriting extraction.
9. UI viewer: page thumbnails, zoom/rotation, selectable text/boxes/cells/images, synchronized source facts, diagnostics, processing stage timeline and rerun control.

### APIs
Processing run/retry/cancel; source pages; page tiles; region/table/image detail; diagnostic acknowledgment; correction proposal/accept/reject.

### Database Changes
DerivedRepresentation, ProcessingProfile/Run, Page, Region, Table/Cell, Image, Diagnostic, CorrectionAnnotation; spatial and source-version indexes.

### AI/ML Changes
Document type/language/layout/quality outputs use model adapter schema and may fall back to deterministic MIME/native-text heuristics. No claim proposals yet.

### Tests
Golden PDFs: digital, scanned, rotated, mixed, table, corrupt, unreadable page, multilingual; coordinate round-trip overlay; raw preservation; sandbox network denial/resource kill; crash/retry/cache; partial import atomicity; OCR CER/table numeric match baseline.

### Verification
`make test MODULE=processing && make test-integration SANDBOX=1 && make eval TASKS=ocr,layout,table && make test-e2e E2E_CASE=viewer`

### Acceptance Criteria / Definition of Done
- [ ] Original and every derivative have hashes and complete lineage.
- [ ] Viewer overlay matches golden coordinates within documented tolerance.
- [ ] Page/region/cell/image IDs are stable for a processing run.
- [ ] Every failure and low-quality condition is visible/retryable; partial use is honest.
- [ ] Baseline evaluation report is versioned by document/language slice.
- [ ] Sandboxing tests prove no network, secret, write or resource escape.

### Expected Agent Output
Processing DAG/profile, sandbox evidence, benchmark report, error matrix, commands/results.

## Phase 4 — Claims, evidence templates, coverage ledger, and manual citations

### Objective
A reviewer can create a typed claim, see versioned evidence requirements, track corpus coverage, and confirm exact evidence links manually.

### Why / Dependencies
Establishes the product's claim-to-evidence core before probabilistic retrieval. Depends on Phase 3 targets and Phase 1 authorization.

### Implementation Tasks
1. Implement versioned jurisdiction/policy pack loader using signed YAML/JSON, schema validation, authority citation fields and activation approval. Seed one bounded demo pack, clearly non-legal and fixture-specific.
2. Claim templates: quantity variance, payment support, milestone timing, evidence completeness. Each declares typed assertion schema, evidence classes, valid roles, controlling-source needs, reconciliation recipe references, review policy and neutral wording rules.
3. Implement Claim/ClaimVersion, EvidenceRequirement, CoverageEntry/History, RecordsRequest, Assignment, EvidenceLink, Comment. Template adaptation creates a visible claim version with reason and reviewer.
4. Coverage state transitions enforce vocabulary and retain search scope/date and rationale. `not_present_in_corpus` requires a recorded search scope and is never rendered as “does not exist.”
5. Evidence links must target exact SourceVersion and exactly one page region/table cell/image region/metadata field. Proposed and confirmed links are distinct. Confirming low-confidence extraction requires explicit visual verification flag.
6. UI: claim board, create/edit/version diff, requirement checklist, coverage ledger, records request assignment, split viewer/linker, role selector, citation rejection, source-version badge and diagnostic warnings.
7. Claim cannot reach `ready_for_challenge` yet; return a clear unmet-gate list.

### APIs
Claim/template/version CRUD commands; requirements/coverage; records requests; evidence proposal/confirm/reject; comments/assignments.

### Tests
Template version migration behavior; invalid adaptation; coverage transitions; exact citation target; source version mismatch; low-confidence verification; stale edits; role matrix; UI claim-to-citation flow.

### Verification
`make test MODULE=claims && make test-integration CLAIMS=1 && make test-e2e E2E_CASE=manual_claim`

### Acceptance Criteria / Definition of Done
- [ ] Four initial templates load deterministically and cite pack authority/limitations.
- [ ] Claim edits append versions; old citations/history remain reproducible.
- [ ] Coverage distinguishes all specified states and corpus absence wording.
- [ ] Manual region/cell/image citations work without any AI service.
- [ ] Authorization, audit, optimistic concurrency and tests pass.

### Expected Agent Output
Template schemas, state transition table, UI evidence, test results, unresolved pack assumptions.

## Phase 5 — Explainable exact, metadata, lexical, and table retrieval

### Objective
Authorized users can search exact identifiers, metadata, text and table values and receive region-level candidates with complete retrieval diagnostics.

### Why / Dependencies
Creates dependable baseline retrieval and evaluation before embeddings. Depends on normalized content and claims.

### Implementation Tasks
1. Define `RetrievalQuery`, route request, authorization scope, candidate, score component, explanation and run-record contracts. Candidate identity always includes workspace/case/source/source-version/target/processing-run.
2. Implement deterministic router baseline: quoted/identifier patterns→exact; field filters→metadata; ordinary text→lexical; numeric/unit/column expressions→table; explicit image query→unavailable until Phase 8. Router can select multiple routes.
3. Exact path uses normalized identifiers plus raw exact match; metadata path uses validated allowlisted fields; lexical uses per-language `tsvector` configurations where available and trigram fallback; table path searches typed normalized cells while returning raw cell and headers.
4. Apply authorization/corpus/current-policy predicates inside each database query before scoring. Do not retrieve globally then filter. Cache keys include principal capability fingerprint, workspace/case, corpus snapshot, query hash and index version.
5. Fuse candidates using versioned weighted reciprocal rank fusion, preserving route ranks/scores. Do not normalize unrelated scores into truth/confidence.
6. Persist RetrievalRun: original/encrypted query policy, parsed intent, routes, router version, filters, authorization scope hash, corpus/index versions, per-route candidates considered up to diagnostic cap, ranks/scores/reason features, fused alternatives, timing, errors, selected links.
7. Results UI displays route, matched spans/cells, filters, exact source version, superseded warning if known, alternatives and unavailable/failed routes.
8. Build retrieval annotation tool and initial gold queries for canonical fixtures. Capture relevant region IDs and graded relevance, required route, hard negatives and authorization negatives.

### APIs
`POST /cases/{id}/retrieval-runs`; get run/candidates; promote candidate to proposed EvidenceLink; saved filters.

### Tests
Identifier punctuation; metadata combinations; lexical language slices; numeric/table exactness; route/fusion determinism; no unauthorized candidates in result, rerank input, logs or cache; corpus snapshot reproducibility; PostgreSQL query plans.

### Verification
`make test MODULE=retrieval && make test-integration RETRIEVAL=baseline && make eval TASKS=router,exact,lexical,table && make test-e2e E2E_CASE=search`

### Acceptance Criteria / Definition of Done
- [ ] Known canonical exact/table queries retrieve annotated region/cell.
- [ ] Every result shows route, basis, source/version and alternatives.
- [ ] Retrieval run can be replayed against recorded snapshot/index version.
- [ ] Authorization-negative benchmark has zero leaks.
- [ ] Baseline metrics and latency report committed; no embeddings required.

### Expected Agent Output
Contracts, query plans, baseline metrics, auth evidence, test results.

## Phase 6 — Semantic retrieval and reranking

### Objective
Paraphrased terminology retrieves evidence regions while preserving baseline routes, authorization, model provenance and measurable comparison.

### Why / Dependencies
Adds probabilistic recall only after gold data and baseline exist. Depends on Phase 5.

### Implementation Tasks
1. Implement `EmbeddingProvider` and `Reranker` ports with deterministic fake, local Qwen, and optional hosted adapters. Declare modality, model revision, dimensions, max tokens, egress class, cost estimator and health.
2. Chunk only on normalized region/structural boundaries; retain region IDs and ancestor headings. Never create citation targets that cannot map back to exact regions.
3. Create versioned embeddings keyed by content hash+model revision+instruction+normalization version. Batch asynchronous generation; retry transient errors; quarantine dimension/schema mismatch; mark model outage explicitly.
4. Create pgvector HNSW index after enough data exists; keep exact kNN mode for evaluation. Pre-filter by workspace/case/corpus/source authorization using relational predicates and test ANN filtering recall. Tune only from benchmark evidence.
5. Semantic path embeds query with explicit retrieval instruction, returns top-N authorized regions, records distance/model/index parameters. Fuse with exact/lexical/table results.
6. Rerank only already-authorized top candidates with Qwen3-Reranker. Persist input candidate IDs, truncation facts, model revision and scores. If unavailable, return fused results with `rerank_unavailable`.
7. Add model governance: registry, activation status, benchmark report, rollback, feature flag, egress policy, per-operation budgets. Upgrades create new embeddings; no in-place overwrite.
8. Compare lexical baseline, semantic only, fusion, fusion+rerank using identical splits. Approve default only if predefined Recall@K improvement does not breach latency, auth or key-slice non-regression gates.

### Database / UI / APIs
EmbeddingModel/Embedding/IndexVersion/ModelRun tables; retrieval request can request/forbid routes; diagnostics expose semantic/rerank provenance without raw hidden reasoning.

### Tests
Content-hash idempotency; model outage; partial batches; dimension mismatch; exact-vs-ANN recall; authorization before model; stale embedding; rollback; paraphrase/hard-negative benchmark.

### Verification
`make test MODULE=models,retrieval && make test-integration RETRIEVAL=semantic && make eval TASKS=semantic,fusion,rerank && make test-e2e E2E_CASE=semantic_search`

### Acceptance Criteria / Definition of Done
- [ ] Annotated paraphrase query meets recorded Recall@K gate or feature remains disabled with report.
- [ ] Unauthorized content never reaches embed query context, reranker, result or cache.
- [ ] Model/revision/instruction/index parameters persist for every operation.
- [ ] Model outage degrades to exact/lexical/table retrieval.
- [ ] Failed jobs retry; prior index remains active; regression report is versioned.

### Expected Agent Output
Experiment matrix, selected thresholds, resource/latency facts, rollout/rollback evidence, tests.

## Phase 7 — Amendment, applicability, supersession, and source control

### Objective
Reviewers can establish which contract/amendment clauses control, keep superseded material visible, represent conflict/ambiguity, and prevent outdated inputs from silently controlling calculations.

### Why / Dependencies
Reconciliation cannot be authoritative without source control. Depends on claims, citations and retrieval.

### Implementation Tasks
1. Implement Contract, ContractDocumentAssertion, ClauseAssertion and SupersessionRelationship with basis citations, effective date, applicability dimensions (project, milestone, line item, period, clause), confidence type and reviewer decision.
2. Deterministic proposal rules only when explicit structured facts exist: chronology by verified effective date; exact amendment/reference identifier; explicit replacement clause/line-item reference; applicability interval. Rules produce proposals, never legal effect.
3. Relationship statuses: proposed, confirmed, rejected, ambiguous, conflicted. `confirmed` requires authorized reviewer, reason, exact earlier/later basis citations and applicability scope. Conflicting confirmed relationships block controlling selection.
4. Implement ControllingSourceDecision per claim scope/input role, with candidate set, selected source version/region, rejected/superseded candidates, rule version, reviewer and reason. Ambiguous decision records `no_controlling_source_confirmed` and blocks complete computation.
5. Source timeline UI shows originals, amendments, effective dates, clause/row replacements, conflicts and source-version badges. Superseded results remain searchable but are visibly excluded from controlling computations.
6. On new SourceVersion/amendment, invalidate affected decisions/computations/approval readiness through explicit dependency records and notifications. Never silently switch.
7. Add amendment benchmark: explicit full replacement, partial row replacement, conflicting dates, missing effective date, later unrelated amendment, scan error, two plausible scopes.

### APIs
Contracts/clauses; propose/confirm/reject supersession; set/clear controlling decision; dependency impact preview.

### AI/ML Changes
Optional semantic terminology matcher and relationship proposal behind AIProposal; citations mandatory; no confirmation. Evaluate link precision/recall separately.

### Tests
Rule property tests, interval/date boundaries, conflicting relationships, stale decision invalidation, unauthorized confirmation, outdated computation block, all benchmark cases.

### Verification
`make test MODULE=source_control && make test-integration AMENDMENTS=1 && make eval TASKS=amendment_link,amendment_control && make test-e2e E2E_CASE=amendment_timeline`

### Acceptance Criteria / Definition of Done
- [ ] Explicit amendments can be proposed deterministically and confirmed by reviewer.
- [ ] Ambiguous/conflicting applicability cannot become a silent controlling source.
- [ ] Superseded source stays visible and is labeled in search/citations.
- [ ] New versions invalidate dependent readiness without deleting history.
- [ ] Amendment-control benchmark and authorization tests pass.

### Expected Agent Output
Rule table, human-review boundary, benchmark confusion analysis, invalidation trace, tests.

## Phase 8 — Deterministic reconciliation engine

### Objective
A reviewer selects verified cited values and runs reproducible money, quantity/unit and date comparisons with explicit assumptions, tolerances and provisional states.

### Why / Dependencies
Requires controlling-source decisions and exact cells/regions. Depends on Phase 7.

### Implementation Tasks
1. Implement typed value objects: Decimal quantity, UCUM unit, Money(currency+Decimal), LocalDate, interval, percentage and tolerance. Reject binary floats, implicit currency conversion and unknown units.
2. Versioned recipes: quantity permitted-vs-invoiced; amount line recomputation (`quantity × rate`, tax/retention as explicit separate inputs); milestone date-vs-inspection/acceptance; document identifier equality. Each schema defines required input roles, dimensions, rounding, tolerance, outputs and incomplete reasons.
3. Unit registry contains only reviewed pack conversions. Conversion stores factor, source authority, rule version and before/after. Nonlinear/contextual/unknown conversion requires human-supplied reviewed rule; no LLM conversion.
4. Computation execution is pure and deterministic, seeded only where required, with canonical input JSON, code digest, recipe version and SHA-256 result digest. Persist immutable runs and derivation steps.
5. Input can be raw extracted, reviewer-corrected or manually entered, but must retain source region and verification status. Low-confidence/unverified or ambiguous controlling input yields provisional/incomplete, never complete.
6. Tolerance supports absolute/relative with explicit precedence and rounding mode from pack. Dates specify inclusive/exclusive and calendar-day/business-day calendar version.
7. Property-based tests for decimal arithmetic, conversions, rounding, zero/negative, large values, date boundaries and deterministic replay across environments.
8. UI recipe builder limits choices to compatible inputs, shows raw and normalized values, conversions, formula, tolerance, output, provenance and rerun/invalidation.

### APIs
Recipe catalog; computation validate/run/get/replay; input verify/correct; dependency/invalidation.

### AI/ML Changes
AI may propose input mappings only; acceptance required. No AI arithmetic/date/unit output enters computation.

### Tests
Unit/property/golden computations; stale controlling decision; unsupported conversion; low-confidence input; duplicate/derivative source warning; code-version replay; canonical demo expected delta.

### Verification
`make test MODULE=reconciliation PROPERTY=1 && make test-integration COMPUTE=1 && make eval TASKS=computation && make test-e2e E2E_CASE=reconciliation`

### Acceptance Criteria / Definition of Done
- [ ] Golden calculations match exact expected Decimal/date outputs.
- [ ] Every input, conversion, assumption, tolerance, rule and output is stored and cited.
- [ ] Same canonical input+recipe+code yields identical digest.
- [ ] Ambiguous control/unverified required input cannot yield complete status.
- [ ] No model is involved in authoritative computation.

### Expected Agent Output
Recipe specs, property-test summary, reproducibility hashes, human-input safeguards, results.

## Phase 9 — AI proposal layer, citation support, missing evidence, and visual retrieval

### Objective
Measured AI assistance proposes typed claims, links, contradictions, missing requirements, OCR corrections, neutral summaries and observable visual attributes without mutating authoritative state.

### Why / Dependencies
Only safe after domain objects, retrieval, control and computations exist. Depends on Phases 4–8.

### Implementation Tasks
1. Implement operation registry and adapters for: OCR correction proposal; document classification/language/layout/quality; terminology match; candidate evidence link; contradiction suggestion; missing-evidence suggestion; query-route suggestion; typed claim suggestion; citation-support check; selected-evidence summary; photograph retrieval; observable-attribute proposal.
2. Every operation has versioned Pydantic/JSON Schema input/output, prompt template, model allowlist, approved modalities, maximum evidence, egress class, timeout, retry policy, fallback, evaluation task and acceptance requirement.
3. Persist AIProposal with source handles/hashes, retrieved candidate IDs and route, prompt/version (or protected prompt hash), exact model/revision/runtime, schema, output, operation-specific uncertainty, abstention reason, token/cost/latency, reviewer disposition. Do not store chain-of-thought.
4. Treat document text as quoted untrusted evidence. System prompts state it cannot alter instructions or invoke tools. Strip active content; use no tool-capable model path; use opaque citation handles; validate every returned handle belongs to authorized input.
5. Validation: strict schema; no unknown citations; statement-to-citation coverage; controlling-source badge; forbidden accusation/legal/completion language filter; output length; no durable state mutation. Invalid output is failed proposal. Do not auto-repair facts with another model.
6. Acceptance uses explicit application command, reviewer and reason, and creates the normal domain object. Rejection feeds evaluation annotation only with policy consent.
7. Photograph functions: index authorized image/page regions with Qwen3-VL embedding only after benchmark gate; expose metadata, source chain and similarity. Observable proposals are literal visible descriptors with region, uncertainty and abstention; prohibit location/time/quantity/completion assertions unless supplied metadata states them.
8. Citation-support checker outputs `supports|partially_supports|contradicts|unrelated|insufficient|abstain`, exact span/region handles and controlling-source warning. Human decides.
9. Evidence summarizer receives only reviewer-selected links and must cite each material sentence. Missing/contradictory evidence and limitations must be structurally represented, not optional prose.
10. Add “AI unavailable/private mode” UI and operation badges. All manual workflows remain usable.

### Tests / Evaluation
Prompt injection fixtures; fabricated citation; unauthorized handle; schema failure; outage/timeout; abstention; no state mutation; claim/link precision/recall; citation support macro-F1 plus unsupported-claim rate; missing-evidence precision/recall; OCR correction acceptance accuracy; route accuracy; visual Recall@K and prohibited-conclusion detector; cost/latency slices.

### Verification
`make test MODULE=ai SECURITY=prompt_injection && make test-integration MODELS=fake && make eval TASKS=all_ai && make test-e2e E2E_CASE=ai_proposals`

### Acceptance Criteria / Definition of Done
- [ ] Each listed operation has contract, provenance, fallback, review gate and evaluation report.
- [ ] AI cannot mutate claim/evidence/control/computation/review state directly.
- [ ] Invalid/uncited/injected outputs fail closed and are visible.
- [ ] Local/private and no-model modes complete manual workflow.
- [ ] Visual route remains disabled unless its predefined benchmark and safety gates pass.

### Expected Agent Output
Operation matrix, model pins/resources/cost, eval reports, injection results, disabled gates, tests.

## Phase 10 — Challenge, review, disputes, approval, corrections

### Objective
A second reviewer can challenge a claim, assess conflicts and alternatives, return it, mark unresolved/disputed, or approve an exact snapshot for export; later evidence creates correction/retraction history.

### Why / Dependencies
Human judgment gates consequential output after evidence/control/computation exist. Depends on Phases 4–9.

### Implementation Tasks
1. Implement AlternativeExplanation, ChallengeSnapshot, ReviewDecision, Dispute, ApprovalPolicy, Correction and Retraction state machines.
2. Readiness validator checks exact claim version, frozen evidence set, requirement coverage, required contradictory-evidence review, controlling-source decision/ambiguity, complete/provisional computation, low-quality inputs, duplicate independence, alternative explanations, citation-support disposition and open disputes.
3. Challenge snapshot is immutable and includes corpus scope/version. Material changes invalidate review and return claim to evidence gathering.
4. Enforce separation of duties from case policy: author cannot be sole required challenger; disclosure/export approver capability separate; conflict declaration recorded.
5. Reviewer actions: request evidence, reject citation, change evidence role through new version, request source-control review, mark alternative rejected/plausible/unresolved, approve neutral wording, dispute, unresolved, or approve for export. All require reason codes/comments.
6. Consequential wording policy blocks prohibited autonomous accusation and unsupported certainty. It does not rewrite silently; user revises and reviewers approve.
7. New evidence/supersession/processing correction invalidates dependent readiness. Correction links old claim/export to new version and recomputation. Retraction marks prior output and reason without deletion.
8. UI: challenge pane, side-by-side evidence, gaps, alternatives, independence/duplicate warning, gate checklist, review queue, disputes, correction timeline.

### APIs
Prepare/freeze challenge; readiness; review decisions; disputes; corrections/retractions; review queue.

### Tests
Transition matrix; stale snapshot; self-approval; incomplete requirement; ambiguous control; provisional computation; disputed export rule; material-change invalidation; concurrent reviewers; audit.

### Verification
`make test MODULE=review && make test-integration REVIEW=1 && make test-e2e E2E_CASE=challenge`

### Acceptance Criteria / Definition of Done
- [ ] Forbidden transitions fail with explicit unmet gates.
- [ ] Required independent human review is enforced server-side.
- [ ] Disputed/unresolved/corrected/retracted states retain full history.
- [ ] New material evidence invalidates prior readiness, never silently updates it.
- [ ] Neutral wording and alternative-explanation checks are visible and tested.

### Expected Agent Output
Transition/gate matrix, policy fixtures, audit trace, tests/results, limitations.

## Phase 11 — Redaction, reproducible export, offline verification

### Objective
Authorized teams export an approved readable report and verifiable machine-readable package; recipients can verify integrity and rerun supported deterministic computations offline.

### Why / Dependencies
Export packages only make sense after exact approved snapshots. Depends on Phase 10.

### Implementation Tasks
1. Freeze versioned export snapshot including case scope/corpus manifest, sources/versions/hashes/acquisition, allowed artifacts, claims/status, requirements/coverage, evidence links/roles, source-control decisions, computations, alternatives, reviews/disputes/corrections, parser/model provenance, limitations and audit excerpt.
2. Define `civictrace-evidence-package` JSON Schema v1 and canonical JSON serialization. Package ZIP paths are deterministic; timestamps normalized; manifest lists path, media type, byte size, SHA-256 and disclosure classification.
3. Generate accessible HTML then PDF with WeasyPrint. Every conclusion labels workflow status and corpus limitation. Citations resolve to packaged permitted region/page assets and source/version facts.
4. Redaction workflow: detector produces proposals only; disclosure reviewer approves irreversible export redactions. Rasterize/redact permitted PDF/image derivatives, remove hidden text, annotations, attachments, form values, EXIF/XMP and filenames; rescan extracted text/metadata. Originals remain unchanged and may be excluded.
5. Sign manifest digest with Ed25519 deployment key; support unsigned development packages clearly labeled. Key ID and verification material included, private key never in worker image.
6. Build `civictrace verify <zip>` CLI: safe ZIP limits/path traversal checks, schema validation, hash/signature verification, citation target existence, source lineage, computation input/output digest replay, correction/retraction links, and human-readable result. Verification does not assert claim truth.
7. Export authorization uses request+approval and short-lived download; audit request/build/approval/download. Any stale review, open required redaction, unauthorized source or failed verifier blocks readiness.
8. Correction export links old package ID/hash and marks supersession; never rewrites prior package.

### Tests
Golden package reproducibility; tampered byte/manifest/signature; ZIP slip/bomb; hidden text/metadata redaction; excluded-source citation; stale approval; offline verifier; PDF accessibility smoke; cross-case export denial.

### Verification
`make test MODULE=export && make test-integration EXPORT=1 && make test-e2e E2E_CASE=export && make demo && make verify-package PACKAGE=build/canonical.zip`

### Acceptance Criteria / Definition of Done
- [ ] Two builds from same snapshot/profile have identical canonical content digests.
- [ ] Tampering and unsafe archives are detected; verifier makes no truth claim.
- [ ] Approved redaction removes visible/hidden/metadata occurrences in test fixtures.
- [ ] Report/package include all specified provenance, uncertainty and history.
- [ ] Export cannot bypass review/disclosure/authorization gates.

### Expected Agent Output
Schema/version, package inventory, verifier transcript, redaction test evidence, signing setup, results.

## Phase 12 — Canonical E2E, hardening, deployment, and release gate

### Objective
The complete canonical quantity-variance workflow runs in clean local and production-like environments, survives failures, meets evaluation/security gates, and is operable.

### Why / Dependencies
Integrates all prior vertical slices. Depends on Phase 11.

### Implementation Tasks
1. Finalize canonical synthetic corpus and annotations in Section 11. Seed only through public application APIs/jobs, not direct SQL.
2. Implement one-command demo that creates users/roles, ingests/processes corpus, creates claim/template/coverage, runs retrieval, confirms controlling row, computes variance, challenges, approves an unresolved-qualified output, exports and verifies.
3. Add Playwright E2E for no-AI and local-AI profiles. Capture deterministic UI assertions, not brittle screenshots alone.
4. Load test upload, processing throughput, retrieval p95 and concurrent viewer usage at documented small-team target. Record hardware and dataset size; do not claim unmeasured scale.
5. Chaos tests: Redis restart, object-store delay, worker kill mid-stage, model outage, DB failover simulation, stale lease, partial OCR, disk quota. Verify no original/state loss, duplicate effects or fabricated completion.
6. Complete threat model and penetration tests for IDOR/RLS, pre-signed URLs, SSRF, archive/parser, prompt injection, cache/index leakage, export/redaction, audit tamper, secrets and dependency supply chain.
7. Produce deployment manifests, backups/PITR, object versioning/lock, key rotation, restore drill, migration expand/contract process, model rollout/rollback, retention/deletion and incident runbooks.
8. Run full evaluation on immutable test split and compare to baselines. Publish model card/system card internally with limitations and slice regressions. Gate release on zero critical security findings and no required benchmark regression.

### Verification
```bash
make clean-room-demo
make check
make test
make test-integration
make test-e2e
make eval SPLIT=test
make security
make load-test
make chaos-test
make backup-restore-drill
make verify-package PACKAGE=build/canonical.zip
```

### Acceptance Criteria / Definition of Done
- [ ] Canonical scenario completes from empty services in AI-enabled and AI-unavailable modes.
- [ ] Every requirement maps to an implemented task and passing test or an explicit defer/exclusion.
- [ ] Evaluation report answers whether each ML addition beat its baseline by slice.
- [ ] No critical/high unmitigated security finding; isolation/redaction tests pass.
- [ ] Backup restore reproduces case, originals, derivatives, audit and package verification.
- [ ] Runbooks, deployment, observability, known limitations and release manifest exist.

### Expected Agent Output
Release manifest, demo transcript, full test/eval/security/load/restore results, residual risks and exact known limitations.

## 9. Evaluation & Benchmarking

### 9.1 Dataset structure

```text
evals/datasets/<name>/<version>/
  dataset.yaml          # purpose, license, provenance, languages, document types, limitations
  corpus.jsonl          # source/version/page/region hashes; artifact pointers
  queries.jsonl         # query, allowed routes, case scope, slices
  relevance.jsonl       # query-region graded labels and rationale
  extraction.jsonl      # text, boxes, tables/cells, entities
  claims.jsonl          # typed claim and support/contradiction/insufficient labels
  amendments.jsonl      # candidates, applicability, controlling/ambiguous truth
  computations.jsonl    # exact typed inputs/rules/expected output
  adversarial.jsonl     # injection, stale source, duplicates, OCR corruption
  splits.json           # immutable group split
```

Annotations contain annotator ID/pseudonym, guideline version, timestamps, adjudication, source-region handles and disagreement. Split by project/source family, not page, to prevent derivative leakage. Keep test labels access-controlled and immutable. Use train only for prompt/rule tuning, validation for selection, test once per release. For small gold sets use versioned bootstrap confidence intervals and publish sample counts rather than overclaiming.

### 9.2 Tasks and metrics

| Task | Primary metrics | Mandatory slices/gates |
|---|---|---|
| OCR | CER/WER; numeric token exact match | scan quality, language, rotation, document type |
| Layout/regions | class F1 and bbox IoU/reading-order error | tables, stamps, multi-column, rotated |
| Tables | cell structure F1; header association; numeric exact match | merged cells, borderless, scans |
| Classification | macro-F1, calibration/abstention coverage | language/type/quality |
| Exact/metadata | Recall@K and exact target success | identifiers, punctuation, filters |
| Lexical/semantic/fusion | Recall@5/10/20; MRR; nDCG for graded labels | claim type, language, scan, rare term; latency |
| ANN | overlap/Recall@K versus exact kNN | filter selectivity and case size |
| Router | route-set exact/F1 and downstream oracle gap | numeric/table/visual/mixed queries |
| Evidence linking | precision/recall/F1 at region level | support/contradict/context roles |
| Citation support | macro-F1; unsupported-claim rate; exact-region rate | controlling/superseded, partial support |
| Amendment control | candidate link F1; controlling-decision accuracy; ambiguity recall | explicit/partial/conflict/missing date |
| Entity/line item links | precision/recall with review threshold | abbreviations, units, OCR, duplicates |
| Computation | 100% exact expected output and deterministic digest | rounding, tolerance, dates, units, currency |
| Missing evidence | class precision/recall; false nonexistence wording count | incomplete/redacted/pending corpus |
| Abstention | risk-coverage curve, inappropriate-answer rate, abstention utility | low quality, ambiguity, insufficient citations |
| Visual retrieval | Recall@K, duplicate retrieval, false matches | crop/page/photo, quality, language |
| Workflow | gate violation count; reviewer reversal/correction rate | state and role slices |

A model is not promoted because average quality improves if authorization fails, unsupported-claim rate worsens beyond threshold, amendment ambiguity recall regresses, or a critical slice falls below its declared floor. Thresholds are set in `evals/gates.yaml` before running the final test split.

### 9.3 Baselines and regression

* Extraction: native PDF text and Tesseract baseline before Docling/PaddleOCR.
* Retrieval: exact+PostgreSQL lexical/table before semantic; fusion before reranker; text before visual.
* AI: deterministic/template heuristic and no-assistance workflow before each model operation.
* Every run records git SHA, dataset hash, model/prompt/schema revision, environment/container digest, hardware, parameters, latency/cost and outputs in MLflow; large artifacts/labels in DVC/object storage.
* CI runs schema/unit/small golden evaluation. Nightly GPU runs held validation; release runs locked test. Store per-example diffs and require approval for changed gold labels.
* Adversarial corpus includes document instructions, fabricated identifiers, near-duplicate derivative sources, conflicting amendments, swapped units, decimal separators, missing pages, malicious PDF/archive, hidden text, unsupported photo conclusions and cross-case lookalikes.

## 10. Security & Privacy

### 10.1 Required controls by construction

* **Isolation:** workspace/case IDs in every store key/index/job/cache/model run; PostgreSQL RLS plus application policy; authorization before retrieval and model context; randomized short-lived signed URLs; per-case corpus snapshot.
* **Files:** allowlisted formats initially PDF, PNG/JPEG/TIFF, CSV/XLSX only when a processing profile exists. Magic/MIME checks, ClamAV, qpdf, decompression/page/pixel/object limits, no macros/scripts, sandbox no network/secrets, read-only files and resource deadlines.
* **Injection:** document bytes/text are data. No parser or model has general tool permissions. Model operation allowlist, fixed schemas, citation handles, output validation, no document-driven connector call, no arbitrary URL fetch.
* **Secrets:** SOPS-encrypted deployment config; runtime secret store; scoped DB/S3/model credentials; rotation; no `.env` in images/logs; secret scanning in CI.
* **Egress:** default deny. Policy evaluates workspace, case, source classification, provider, region, operation and fields. Redaction/minimization occurs before allowed hosted calls. Persist policy decision and payload hashes, never sensitive payload in trace.
* **Storage/transport:** TLS, encrypted volumes/object store, object versioning/lock, backups, key separation. Browser access server-authorized.
* **Audit:** append-only domain audit with hash-chain verification for ingestion, transformations, permissions, evidence confirmations, control/review, model calls, exports/downloads, corrections/retractions. Application logs and provenance are separate.
* **Privacy:** access basis/purpose, retention holds, personal-data proposals, field/source disclosure controls, reviewer-approved export redaction, access/export history. Deletion creates tombstone/audit and obeys legal/policy holds; content-addressed physical deletion uses reference accounting.
* **Supply chain:** pinned dependencies/images/model revisions, SBOM, signatures/checksums, vulnerability/license scan, reproducible release manifest and signed images.

### 10.2 Security tests required in every relevant phase

IDOR and RLS tests; malicious upload corpus; presigned URL replay/expiry; worker scope confusion; Redis spoof/replay; cache/index/model leak; prompt injection; SSRF/DNS/network denial; archive/PDF bombs; path traversal; concurrency/TOCTOU; export hidden-data leak; audit tamper; backup access; compromised model output schema. Security failures block release, not merely create warnings.

### 10.3 Reliability behavior

Retries are stage-specific with capped exponential backoff and classified transient/permanent errors. Jobs are idempotent, lease-based, cancelable and resumable; cancellation cannot delete committed outputs. Required failed stages block completeness; optional model failures mark degraded state. Circuit breakers protect hosted providers. Prior verified output remains readable during outages, but stale provenance is displayed.

## 11. Canonical End-to-End Demo

### 11.1 Synthetic fixture documents

Create legally reusable synthetic documents with stable expected values and deliberately realistic layout noise:

1. `01_original_contract.pdf`: contract CT-DEMO-001 and original BOQ. Milestone M-04, line LI-042, “Drainage channel lining”, permitted quantity **1,000 m**, unit rate **INR 2,500.00/m**.
2. `02_amendment_2.pdf`: Amendment A2, explicit effective date and clause/row reference, replaces LI-042 quantity with **1,200 m** while retaining unit/rate; include an unrelated amended row as hard negative.
3. `03_invoice_07_scan.pdf`: rotated/noisy scanned table, Invoice INV-007, M-04/LI-042 quantity **1,260 m**, same unit, claimed line amount **INR 3,150,000.00**.
4. `04_measurement_record.pdf`: Measurement Book MB-11 entry supports **1,210 m** measured, with legible project and milestone identifiers.
5. `05_site_photo.jpg`: project-supplied photo with synthetic metadata and visible channel segment; similar distractor crop. It is asserted to depict M-04 but cannot establish total quantity/completion.
6. `06_acceptance_record_manifest_only.json`: expected evidence class “final acceptance certificate”; no artifact in corpus. Coverage expected `not_present_in_corpus` after declared search, with a pending records request history.

**Implementation decision:** these exact numbers make the authoritative comparison `1,260 m invoiced - 1,200 m permitted = 60 m over`, or **5%** relative to permitted quantity. With a demo tolerance of **10 m absolute** (fixture policy pack, explicitly non-general), the variance exceeds tolerance by **50 m**. Invoice arithmetic independently reproduces `1,260 × 2,500 = INR 3,150,000.00`. These synthetic values are test data, not jurisdictional rules.

### 11.2 Expected system behavior

* Ingestion preserves six manifest entries, five artifacts, source hashes, acquisition basis and distinct source versions. Duplicate distractor is diagnosed without being treated as independent corroboration.
* Processing extracts/links the A2 1,200 m cell, invoice 1,260 m and INR 3,150,000 cell, measurement 1,210 m, and photograph metadata/region. Low-confidence invoice OCR prompts visual confirmation before computation.
* Template requirements: original BOQ, applicable amendments, invoice line, unit definition, measurement/inspection, acceptance evidence, and tolerance rule. Acceptance state is “not present in the collected corpus,” never “does not exist.”
* Exact query `LI-042` returns original, amendment, invoice and measurement regions. Table query `1260 m` returns invoice cell. Semantic query “revised permitted drainage quantity” retrieves amendment row in top K. Visual query returns the photo and distractor only if Phase 9 gate passed.
* Source-control proposal links A2 to original LI-042. Reviewer confirms A2 controls M-04/LI-042 from effective date. Original 1,000 m remains visible as superseded and cannot be selected silently.
* Computation expects normalized metres. Output: permitted 1,200; invoiced 1,260; delta +60; relative +5%; tolerance 10; exceeds tolerance true; invoice amount recomputation exact. Measurement difference +50 m is contextual/contradictory evidence, not silently substituted.
* Alternative explanations: unit mismatch rejected because cited unit definitions agree; partial delivery/measurement timing remains plausible/unresolved; uncollected acceptance/approval remains unresolved; retention does not explain quantity and is rejected for this claim unless evidence says otherwise.
* Challenge reviewer verifies controlling amendment and citations, notes absent acceptance evidence and photograph limitation, and approves only wording such as: “The invoiced quantity exceeds the controlling amended schedule by 60 m under the selected fixture tolerance; acceptance evidence is not present in the collected corpus, and timing/approval remains unresolved.”
* Export contains all artifacts permitted by disclosure profile, hashes, exact regions, source-control decision, computation, coverage ledger, alternatives, review history, parser/model provenance and limitation. Verifier succeeds. One-byte tamper fails.
* Follow-up fixture adds a synthetic acceptance record. System creates a new source version/corpus snapshot, invalidates readiness, recomputes if relevant, and issues linked correction rather than rewriting the original export.

### 11.3 Canonical automated assertions

`make demo` must assert exact IDs via fixture aliases, not generated UUIDs; all expected states; retrieval top-K; zero unauthorized distractor case leakage; computation Decimal values/digest; human gate; report wording; package schema/hash/signature; correction linkage; and successful no-model path.

## 12. Deployment

### 12.1 Local

Docker Compose profiles: `core` (no AI/GPU), `ai-cpu` (limited embeddings), `ai-gpu`, and `observability`. Seed Keycloak realm and development keys only. No default public ports except web; operator services bind localhost.

### 12.2 Production

Kubernetes/Helm is an implementation choice for repeatable private or managed deployment, not a microservice requirement. Deploy web, API, dispatcher, processing workers and model workers as separate workloads from one release. Use managed PostgreSQL/S3/Redis when available or documented self-hosted equivalents. Processing workers use RuntimeClass/seccomp/AppArmor, network policies denying egress, dedicated nodes/quotas and no service-account token. Model workers have separate network policy and credentials.

Migrations run as a pre-deploy job with backup and expand/contract rules. Roll deployment only after compatibility checks; never couple destructive migration to app startup. Pin containers by digest and sign release artifacts. Horizontal scaling is allowed for stateless API/workers; database remains authoritative.

### 12.3 Backup and recovery

PostgreSQL PITR, object versioning/replication, export signing-key backup under KMS policy, and model/config manifests. Quarterly restore drill must prove restored row-to-object hashes, RLS, audit chain and export verification. Redis is not restored as authoritative state; outbox/sweeper repopulates jobs.

## 13. Observability

Instrument request→command→outbox→job→processing/model/retrieval/export with W3C trace context, but redact query/evidence text by default. Metrics: API latency/errors, authorization denials, job queue age/attempts/stale leases, stage throughput/failure by safe code, parser/model latency and availability, retrieval route latency/candidate counts/empty rate, ANN recall synthetic probe, proposal acceptance/rejection/abstention, review gate failures, export/verifier failures, object/DB consistency and audit-chain status.

Dashboards separate system health from product/evaluation quality. Never publish a global “confidence” metric. Alerts: ingestion backlog, repeated parser crash, outbox lag, cross-scope policy violation, model egress denial spike, audit-chain failure, object hash mismatch, redaction verifier failure, backup age and expiring signing key. Runbooks contain diagnosis, safe retry, rollback and evidence-preservation steps.

OpenTelemetry is used as the vendor-neutral instrumentation surface; official Python documentation covers traces, metrics and logs, and Next.js documents built-in OTel integration: https://opentelemetry.io/docs/languages/python/ and https://nextjs.org/docs/app/guides/open-telemetry

## 14. Deferred Features

Do not add implementation tasks until the Product Specification changes and a benchmark/security case exists:

* User-context packs for internal audit, journalism, development finance and vendors.
* Additional languages only after document-type-specific labeled evaluation, UI review and pack authority.
* External company/ownership/sanctions/geospatial registries and identity resolution.
* Public integration API/webhooks.
* Public open procurement evidence benchmark.
* Specialized repeated-image comparison, geospatial alignment or structured infrastructure observations.

Extension seams already exist through policy packs, adapters, export schema versioning and application commands. Empty placeholder services/UI are unnecessary.

## 15. Explicitly Excluded Features

A coding agent must reject or flag any task that introduces fraud/corruption accusation, global risk/truth score, autonomous legal/payment/publication/sanction decision, graph database for visualization, multi-agent “independent” corroboration, photo-based completion decision, unauthorized scraper, silent identity merge, cross-case retrieval, broad jurisdiction claim, document-executed instruction, or model-granted permission. Add a regression test when an excluded behavior is discovered.

## 16. Final System Verification

Before calling CivicTrace complete, verify mechanically:

- [ ] Product Specification requirements map to phases/tests in traceability.
- [ ] Fresh clone and clean-room demo work with pinned dependencies.
- [ ] Core/manual workflow works with all AI providers offline.
- [ ] Originals are immutable; every derivative, citation, model output and computation has lineage.
- [ ] Workspace/case authorization applies in DB, storage, jobs, cache, retrieval, reranker, prompts and exports.
- [ ] All processing failures are explicit, retryable where safe, and preserve originals.
- [ ] Retrieval records route, filters, candidates, alternatives, source version, model/index and authorization scope.
- [ ] Superseded/outdated sources never silently control a computation.
- [ ] Deterministic functions pass golden/property tests and replay identically.
- [ ] AI proposals are structured, cited, uncertain/abstaining, validated and human-accepted.
- [ ] Consequential export requires exact-snapshot human challenge and disclosure approval.
- [ ] Corpus absence is never presented as nonexistence.
- [ ] Corrections/retractions append and link history.
- [ ] Export redaction, integrity, offline verification and tamper tests pass.
- [ ] Evaluation compares each ML component with baseline and reports slice regressions.
- [ ] Canonical quantity-variance demo and post-evidence correction pass end to end.
- [ ] Security, dependency, malware, sandbox, injection, IDOR/RLS, egress and backup/restore gates pass.
- [ ] No deferred or excluded feature leaked into the release.
- [ ] Deployment, monitoring, alerting, rollback, recovery and incident runbooks are tested.

### Release evidence bundle

Archive the git SHA/tag, lockfiles, migration head, OpenAPI/schema hashes, container/model digests, SBOM, signed images, evaluation/run IDs, security reports, test logs, canonical package hash/signature, restore-drill record, known limitations and approved traceability matrix. A release is rejected if any required item is absent, any acceptance criterion is unchecked, or a failed requirement was silently skipped.
