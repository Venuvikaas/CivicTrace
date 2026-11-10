# Traceability (F-09: one row per PRODUCT_SPEC requirement)

## Deployment-readiness handoff

The current code checkpoint is 5ba48df, with model, frontend lifecycle and
development dependency verification preserved in separate commits. Final strict
processing preflight returned exit 1/sandbox_unavailable before any Linux probe;
no actual containment result is claimed. [Deployment readiness](deployment-readiness.md)
records the current candidate, concrete external service/Linux/independent gates,
protected-data and teardown state. Production acceptance remains open.

## Development dependency security acceptance

The 14-entry development audit backlog is remediated: clean lockfile install,
full and production-only zero-vulnerability npm audits, 79 unchanged production
lock entries, strict lint/types, 350 tests, production build and 22 presentation
browser journeys pass. Vitest 4.1.12/Vite 6.4.6 replace the old test stack; a scoped
lint-parser minimatch 11.0.5 override and compatible Undici 8.12.4 address remaining
findings. See [dependency verification](development-tool-security-verification.md).
The next stage is actual deployment/service/Linux/independent acceptance.

## Frontend lifecycle and full lint acceptance

The full frontend lint backlog (17 errors/7 warnings) is repaired without relaxing
rules: strict lint/types, 350 unit tests, production build, 22 presentation browser
journeys plus the real synthetic native-PDF P1 journey pass. The PDF task leak and
stuck-busy checks fail in the pre-change isolated checkout and pass after repair.
Scope-keyed state and a hydration-safe workspace preference store preserve stale
response/abort protections. See [frontend verification](frontend-lifecycle-verification.md).
The development dependency audit is the next local repair, not declared accepted.

## P3 actual local retrieval models and observed ordering

ADR035 records hash-pinned offline GPU embedding/reranker development benchmarks,
an isolated reproducible runtime, actual returned-order measurement and stable
equal-score ordering. Nonfinite rerank scores fail closed to explicit fallback.
Both the CLI and case-level semantic evaluator measure applied reranks. The real
embedding underperformed the fused baseline; reranking matched recall with better
MRR but met no recall-gain/confidence promotion threshold. Neither model is
promoted. See [model verification](local-model-benchmark-verification.md) and its
runbook for evidence and remaining release/production acceptance.

## P3 truthful evaluation baseline

ADR034 repairs durable input/control setup, actual digest replay equality, typed
gold comparison, measured cross-case denial and requested/effective OCR reporting.
The final affected selection passed 157 tests, including the older failures and
metric fault injection. Gold data, thresholds and the locked release ledger remain
unchanged; no official test split was executed. See
[evaluation verification](evaluation-integrity-verification.md). Real-model,
production and independent acceptance remain open.

## P3 measured metadata lookup optimization

The scoped metadata-parent lookup uses bounded 500-ID batches without changing
field/selected-corpus/order semantics. Measured SELECTs for twelve versions fell
from 25 to 3 on SQLite and restricted PostgreSQL; 513 versions required four.
The focused eight checks and expanded 516-check PostgreSQL gate passed. Two older
evaluation failure causes were independently reproduced before optimization and
remain the next repair slice. See [query-cost verification](metadata-query-cost-verification.md).
This is database-query evidence, not a production latency or real-model claim.

## P2 operational restore evidence

ADR033 adds actual guarded PostgreSQL logical restore, public-row fingerprints,
row/object hashes, all workspace audit chains, signed-export verification and
restored restricted-runtime RLS/new-append acceptance. The portable drill now
preserves sources and restores an explicitly supplied store. See
[operational restore verification](operational-restore-verification.md). This is
local synthetic logical recovery, not production PITR/S3/KMS or cluster-loss
acceptance; Riverside remains untouched. Canonical fixture proof repairs preserve
the product's provenance, review and strict-processing gates.

## P2 durable delivery and bounded crash recovery

ADR032 supplements Phase 2 transactional outbox and RLB-09/10/13 with event-bound
broker receipts, explicit job envelopes, separate maintenance/consumer workloads,
finite generation leases, atomic stale recovery, queued redelivery backoff and
native attempt limits. Controlled broker tests and actual restricted PostgreSQL
checks are recorded in [queue verification](queue-delivery-verification.md).
Real Redis outage/persistence/TLS/ACL and deployment acceptance remain open; no
legacy authority/lease backfill or Riverside mutation is performed. The historical
RLB-13 done row is not a claim of operational recovery acceptance.

## P1 provider-neutral browser identity

ADR031 supplements SEC-01/02/05/09/12 with a confidential OIDC BFF, cryptographically
verified ID/API tokens, shared encrypted opaque sessions, CSRF, logout/replay denial,
private token transport and a validated production startup artifact. Local evidence:
343 unit/contract tests and 21 production browser journeys, with the one existing
model-weight skip explicit. Actual provider/Redis/TLS/container and independent
acceptance remain open; no Riverside identity/data conversion occurs. See
[browser identity verification](browser-identity-verification.md) and the operator
runbook. This supersedes the older absence of a browser login implementation,
without turning historical demo/CI/deployment rows into production claims.

## P1 composed command transactions and current workflow fixtures

ADR030 closes nested command commits during AI acceptance and other guarded
command composition, supplementing SEC-01/02/09/11/12 and atomic outbox rules.
Focused checks: 65 passed; actual PostgreSQL gate: 467 passed. The broad regression
passed 783 with one reproduced baseline fixture failure; the final repaired
Phase 4/7/8/9 selection passed all 36, closing the eleven reproduced legacy fixture
failures noted below. Product proof/approval gates are unchanged. See
[nested command verification](nested-command-verification.md). Production identity,
Linux containment and final release/independent acceptance remain open.

## P1 audit context and append integrity

ADR029 supplements SEC-09/11 and the atomic audit/outbox requirements with protected
v2 metadata, workspace checks, monotonic graph-head append and database-issued
single-use positions. Forward migration 0016 preserves valid history and refuses
corruption without repair; frozen 0015 is unchanged. The final actual PostgreSQL
gate passed 461 checks; broader P1 regression passed 326. Nested-command atomicity,
legacy fixture debt and full release/independent acceptance remain open. See
[audit verification](audit-context-verification.md).

## P1 command transaction and revocation ordering

ADR028 repairs the reproduced stale case/claim and caught-audit-failure defects.
SEC-01/02/11/12 and Phase 1 optimistic-concurrency/atomic-outbox requirements have
20 independent-session SQLite/PostgreSQL checks, including both revocation race
orders. The shared guard refreshes cached write state and covered commands roll
back failures. Actual PostgreSQL acceptance is retained in the standard runner.
Ten pre-existing Phase 4/7/8 workflow tests fail identically at f8efe98; wider audit
content integrity and release acceptance remain open. See
[transaction verification](transaction-revocation-verification.md).

## P1 Next.js security upgrade

SEC-10 framework remediation is verified locally with Next.js and the matching
ESLint preset pinned to 16.4.6. Production dependency audit: zero known findings;
the full tree retains 15 existing development-tool findings. Verification includes
273 frontend unit tests, production build/transport/SSR/hydration, 18 passing
production browser regressions (one existing model-weights skip), and the actual
disposable P1 browser journey. Updated browser fixtures preserve explicit proof,
review material and v2 disclosure contracts. Full lint retains its unchanged
19 errors/7 warnings. Linux containment and full release acceptance remain open.
See [upgrade verification](nextjs-security-upgrade-verification.md).

## P1 untrusted-file isolation (ADR027)

ARC-06/SEC-03 are **partial / actual Linux gate blocked**. The old callback helper
was not OS isolation. Strict processing now fails closed without a local rootless
Linux Podman/cgroup-v2/seccomp backend. Closed request/result contracts, environment
allowlisting, bounded pipe handoff, generation/current-actor rechecks and atomic
import supplement SEC-01/02/04/09/11/12 and RLB-10/13. Windows synthetic compatibility
is explicitly unsafe and pinned; it is not OS evidence. See ADR027, the parser
inventory, `docs/runbooks/processing-isolation.md` and
`docs/processing-isolation-verification.md`. No Riverside migration/reprocessing.

## PostgreSQL runtime and RLS

ADR026, the frozen 0015 ownership contract and `docs/postgresql-rls-inventory.md`
account for all persistence tables. SEC-01/02/05/09/11/12 and P1 evidence/review/
disclosure boundaries have actual PostgreSQL 17 restricted-role SQL, migration,
pool/savepoint, API/signed-export and worker evidence in `test_postgres_runtime.py`
and the corrected `test_rls_postgres.py`. See `docs/postgresql-runtime-verification.md`
for exact execution, migration states and residual risks; the runbook is
`docs/runbooks/disposable-postgresql.md`. Production rollout, database covert-channel
elimination, full domain enforcement for arbitrary SQL and external certification
are not implied. Riverside remains unmigrated local SQLite.

## P1 authentication and workspace isolation

ADR025 and `docs/runbooks/authentication-profiles.md` cover the focused SEC-01/02/05/
09/12 identity and application-authorization slice, with CASE-03/06/07/08,
EVT-03, REC and EXP review/disclosure boundary regressions. Tests:
`test_authentication_boundary.py` (local real JWT/discovery/JWKS),
`test_authz_workspace_isolation.py` (persisted resource/grant matrix), existing P1
verification/control/review and secure-disclosure tests, API client/proxy UI tests.
See `docs/authz-workspace-isolation-verification.md` for exact executed evidence.
No migration or Riverside identity/data conversion is performed. Production login,
PostgreSQL/RLS, full transaction linearizability and file sandbox certification are
not implied by these application-boundary results or historical "done" rows.

## Secure disclosure/export v2

EXP-01–06/08–10 and the ADR023 review/export-boundary slice have focused v2
implementation evidence in `test_secure_package_integrity.py`,
`test_secure_report_renderer.py`, `test_secure_disclosure_integration.py` and
`test_secure_disclosure_migration.py`, with updated Phase11/signing/canonical
regressions, export UI tests and opt-in secure-export Playwright journeys.
ADR024 and `docs/disclosure-content-inventory-v2.md` specify inclusion/exclusion,
redaction, passive rendering, exhaustive signatures and external trust.
`docs/secure-disclosure-export-verification.md` records executed checks and limits.
This supplements historical rows; it does not certify production isolation,
PostgreSQL/RLS, universal PII discovery, model accuracy or factual truth.

## P1 evidence and review integrity

EVT-03/CASE-04, REC-01–07, REV-04–06/09 and the EXP-01/06 approval-boundary
slice now have exact-target, authenticated verification and current-material
bindings (ADR 023). `tests/test_p1_evidence_verification.py`,
`test_p1_control_integrity.py`, `test_p1_review_integrity.py`,
`test_p1_integrity_migration.py` and `test_p1_readonly.py` cover forgery,
staleness, reviewer independence/quorum, atomic conflicts and legacy behavior.
The opt-in `apps/web/playwright.p1.config.ts` exercises real native PDFs, explicit
verification/control actions and deterministic reconciliation on disposable data.
See [P1 contract and verification](p1-evidence-review-integrity.md) for commands,
results and migration boundaries. This does not close PostgreSQL runtime/RLS,
OIDC, worker, redaction, signing or model-evaluation limitations.

## Live investigation milestone

CASE-01/02, EVT-03/05, RET-01/03/08 and the REC-02/07 partial local journey have
live evidence in [Riverside demonstration](demo-investigation.md), backed by
`tests/test_investigation_demo.py` and the opt-in investigation Playwright suite.
Actual uploaded native PDFs, versions, proposed citations and provisional
computations persist. Human confirmation, independent review and trustworthy
disclosure remain blocked/unverified; no broader security or production gate is
closed by this milestone. ADR 022 records these boundaries.

## P0 localhost recovery

FND-01/FND-02 and the CASE-01 local slice have focused coverage in
`tests/test_p0_local_dev.py`, `tests/test_api_health.py`, workspace-context tests
and opt-in `apps/web/playwright.p0.config.ts` real-backend journeys. ADR 021 and
the local-dev runbook define setup, configuration precedence, initialization
safety, workspace gating and verification. This supplements historical rows;
it does not close the broader security, RLS, domain, worker or export findings.
Current commands and executed results: [P0 verification record](p0-localhost-verification.md).

Source: `CivicTrace_Revised_Product_Idea.md`. Status: done = verified by test/artifact;
partial = implemented with known gap; pending = not yet started.

## §5.A Case and claim layer

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| CASE-01 | Durable cases with scope, participants, disclosure status | Phase 1,4,10 | tests/test_phase1_cases_api.py, test_audit_chain.py | done |
| CASE-02 | Typed claims (quantity variance, milestone timing, etc.) | Phase 4 | tests/test_phase4_claims.py | done |
| CASE-03 | Claim versions with visible changes | Phase 4 | tests/test_phase4_claims.py | done |
| CASE-04 | Evidence roles (supports, contradicts, contextualizes, defines, supersedes) | Phase 4 | tests/test_phase4_claims.py | done |
| CASE-05 | Workflow states (draft → gathering → ready → reviewed → approved → corrected → retracted) | Phase 4,10 | tests/test_phase4_claims.py, test_phase10_review.py | done |
| CASE-06 | Reviewer decisions and comments | Phase 10 | tests/test_phase10_review.py | done |
| CASE-07 | Alternative explanations | Phase 10 | tests/test_phase10_review.py | done |
| CASE-08 | Disputes | Phase 10 | tests/test_phase10_review.py | done |
| CASE-09 | Corrections create linked versions | Phase 10 | tests/test_phase10_review.py | done |
| CASE-10 | Retractions | Phase 10 | tests/test_phase10_review.py | done |

## §5.B Evidence sufficiency layer

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| EVT-01 | Configurable evidence templates per claim type | Phase 4 | tests/test_phase4_claims.py | done |
| EVT-02 | Templates versioned | Phase 4 | tests/test_phase4_claims.py | done |
| EVT-03 | Corpus coverage ledger per expected record | Phase 4 | tests/test_phase4_claims.py | done |
| EVT-04 | Coverage states: found, pending, unavailable, redacted, rejected, superseded, not_searched | Phase 4 | tests/test_phase4_claims.py | done |
| EVT-05 | "Not present in corpus" ≠ "does not exist" | Phase 4 | tests/test_phase4_claims.py | done |
| EVT-06 | Missing-record items with assignment + tracking | Phase 4 | tests/test_phase4_claims.py | partial (assignment UI pending F-07) |
| EVT-07 | Records request workflow | Phase 4 | tests/test_phase4_claims.py | partial (request tracking UI pending F-07) |

## §5.C Retrieval and reconciliation layer

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| RET-01 | Exact identifier retrieval | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-02 | Metadata filter retrieval | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-03 | Lexical search | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-04 | Semantic retrieval | Phase 6 | tests/test_phase6_semantic.py, tests/test_phase6_providers.py | done (provider ports + deterministic surrogate; real local model adapter available but requires pinned weights in the environment) |
| RET-05 | Table/cell queries | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-06 | Visual retrieval (gated) | Phase 6 | tests/test_phase6_semantic.py | done (gate closed) |
| RET-07 | Query router selects routes | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-08 | Route visibility (why each candidate appeared) | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-09 | RRF fusion with diagnostics | Phase 5 | tests/test_phase5_retrieval.py | done |
| RET-10 | ANN overlap metric | Phase 6 | evals/metrics.py, evals/runner.py | done |
| REC-01 | Monetary amount reconciliation | Phase 8 | tests/test_phase8_reconcile.py | done |
| REC-02 | Quantity/unit reconciliation | Phase 8 | tests/test_phase8_reconcile.py | done |
| REC-03 | Date/deadline reconciliation | Phase 8 | tests/test_phase8_reconcile.py | done |
| REC-04 | Contractual version reconciliation | Phase 8 | tests/test_phase8_reconcile.py | done |
| REC-05 | Document identity reconciliation | Phase 8 | tests/test_phase8_reconcile.py | done |
| REC-06 | Deterministic digests + replay equality | Phase 8 | tests/test_phase8_reconcile.py | done |
| REC-07 | Provisional computation when input unverified | Phase 8 | tests/test_phase8_reconcile.py | done |

## §5.D Challenge and review layer

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| REV-01 | Contradictory evidence tracking | Phase 10 | tests/test_phase10_review.py | done |
| REV-02 | Alternative explanations | Phase 10 | tests/test_phase10_review.py | done |
| REV-03 | Unresolved gaps visible | Phase 10 | tests/test_phase10_review.py | done |
| REV-04 | Reviewer sign-off enforced (state transition) | Phase 10 | tests/test_phase10_review.py | done |
| REV-05 | Challenge snapshot freshness | Phase 10 | tests/test_phase10_review.py | done |
| REV-06 | Separation of duties (author ≠ challenger ≠ export approver) | Phase 10 | tests/test_phase10_review.py | done |
| REV-07 | Correction linkage | Phase 10 | tests/test_phase10_review.py | done |
| REV-08 | Retraction | Phase 10 | tests/test_phase10_review.py | done |
| REV-09 | Dispute resolution | Phase 10 | tests/test_phase10_review.py | done |

## §5.E Reproducible evidence package

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| EXP-01 | Export package with manifest + integrity digest | Phase 11 | tests/test_phase11_export.py | done |
| EXP-02 | Offline package verification | Phase 11 | scripts/verify_package.py | done |
| EXP-03 | Ed25519 signed export path | Phase 11 | tests/test_phase11_export.py, test_phase12_signed_export.py | done |
| EXP-04 | Key rotation | Phase 11 | tests/test_phase12_signed_export.py | done |
| EXP-05 | Redaction review (hidden text, metadata, embedded) | Phase 11 | tests/test_phase11_export.py | done |
| EXP-06 | Disclosure controls | Phase 11 | tests/test_phase11_export.py | done |
| EXP-07 | Correction/retraction in export | Phase 10,11 | tests/test_phase10_review.py, test_phase11_export.py | done |
| EXP-08 | Source references, versions, hashes in package | Phase 11 | tests/test_phase11_export.py | done |
| EXP-09 | Parser/model provenance in package | Phase 11 | tests/test_phase11_export.py | done |
| EXP-10 | Known limitations in package | Phase 11 | tests/test_phase11_export.py | done |

## §7 Essential features

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| FND-01 | Reproducible repo boots, health endpoints, UI shell, CI | Phase 0 | tests/test_api_health.py, test_phase0_contracts.py | done |
| FND-02 | Schema/version conventions, OpenAPI client, Problem Details | Phase 0 | test_api_health.py, export_openapi --check | done |
| FND-03 | Eval schema, gates, slice vocabulary, baseline | Phase 0,12 | evals/runner.py, evals/gates.py, evals/metrics.py | done |
| FND-04 | Canonical fixture manifest, synthetic rights | Phase 0 | test_phase0_contracts.py, fixtures/canonical | done |
| FND-05 | ADRs + threat-model skeleton + no-secret logging | Phase 0 | test_logging_redaction.py, docs/adr/* | done |
| FND-06 | Region-level citation workspace (viewer + overlay) | Phase 2 | tests/test_phase2_ingest.py | partial (API done; UI overlay pending F-07) |
| FND-07 | Amendment precedence + source-control view | Phase 7 | tests/test_phase7_control.py | done |
| FND-08 | Deterministic reconciliation engine | Phase 8 | tests/test_phase8_reconcile.py | done |
| FND-09 | Hybrid retrieval with diagnostics | Phase 5,6 | tests/test_phase5_retrieval.py, test_phase6_semantic.py | done |
| FND-10 | Challenge and approval workflow | Phase 10 | tests/test_phase10_review.py | done |

## §7 Supporting features

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| SUP-01 | Data-quality diagnostics (unreadable, rotated, broken tables) | Phase 3 | tests/test_phase3_processing.py | done |
| SUP-02 | Collaboration controls (roles, assignments, comments, queues) | Phase 1,4 | tests/test_phase1_authz.py, test_phase4_claims.py | done |
| SUP-03 | Citation support checking | Phase 9 | tests/test_phase9_ai.py | done |
| SUP-04 | Safe photograph handling (metadata, duplicates, annotations) | Phase 6,9 | tests/test_phase6_semantic.py | done |
| SUP-05 | Limited exploratory assistant (AI proposals) | Phase 9 | tests/test_phase9_ai.py | done |
| SUP-06 | Versioned policy/jurisdiction packs | Phase 4 | tests/test_phase4_claims.py | done |
| SUP-07 | Privacy-preserving deployment mode | Phase 11 | docs/adr/018-export-package.md | partial (egress policy documented; enforcement pending real hosted adapter) |
| SUP-08 | Evaluation and regression harness | Phase 12 | evals/runner.py, evals/datasets/canonical/v1 | done |

## §9 AI boundary

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| AI-01 | Structured, cited, abstaining AI proposals | Phase 9 | tests/test_phase9_ai.py | done |
| AI-02 | Human accept required for durable state | Phase 9 | tests/test_phase9_ai.py | done |
| AI-03 | Injection resistance | Phase 9 | tests/test_phase9_ai.py | done |
| AI-04 | Fabricated citation detection | Phase 9 | tests/test_phase9_ai.py | done |
| AI-05 | Unauthorized handle rejection | Phase 9 | tests/test_phase9_ai.py | done |
| AI-06 | Schema failure handling | Phase 9 | tests/test_phase9_ai.py | done |
| AI-07 | Model outage visible | Phase 9 | tests/test_phase9_ai.py | done |
| AI-08 | Abstention on weak evidence | Phase 9 | tests/test_phase9_ai.py | done |
| AI-09 | No state mutation by AI | Phase 9 | tests/test_phase9_ai.py | done |
| AI-10 | Unsupported claim rate zero | Phase 9 | tests/test_phase9_ai.py | done |

## §10 Architecture direction

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| ARC-01 | Modular monolith with typed domain core | Phase 0-12 | civictrace/domain/*, docs/adr/001-modular-monolith.md | done |
| ARC-02 | Asynchronous evidence-processing workers | Phase 11 | civictrace/workers/main.py, actors.py | done |
| ARC-03 | Content-addressed object storage for originals | Phase 2 | tests/test_phase2_ingest.py | done |
| ARC-04 | Transactional relational DB for state/permissions | Phase 1 | tests/test_phase1_authz.py | done |
| ARC-05 | Derivatives keyed by source hash + parser/model version | Phase 2 | tests/test_phase2_ingest.py | done |
| ARC-06 | Sandboxed processing boundary | Phase 3 / ADR027 | processing_runner.py; boundary/integration/Linux attack tests; isolation ledger | partial — strict fail-closed; actual Linux gate blocked |
| ARC-07 | Federated retrieval behind common interface | Phase 5,6 | civictrace/application/retrieval.py | done |
| ARC-08 | Versioned rule/jurisdiction packs | Phase 4 | tests/test_phase4_claims.py | done |
| ARC-09 | AI providers behind adapters with capability/cost/policy | Phase 9 | civictrace/infrastructure/models_*.py | done |
| ARC-10 | Export service with integrity manifest | Phase 11 | tests/test_phase11_export.py | done |
| ARC-11 | Degraded operation (models fail, workbench useful) | Phase 9,11 | tests/test_phase9_ai.py, test_phase11_export.py | done |

## §11 Security/Privacy/Reliability

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| SEC-01 | Workspace/case isolation across storage, indexes, caches, jobs | Phase 1 | tests/test_phase1_authz.py, test_rls_postgres.py | done |
| SEC-02 | Least-privilege roles | Phase 1 | tests/test_phase1_authz.py | done |
| SEC-03 | Sandboxed parsing (MIME verify, malware scan, limits) | Phase 3 / ADR027 | parser inventory; processing boundary and actual Linux attack gate | partial — no Linux runtime evidence; external scanner unsupported |
| SEC-04 | Content hashing + source-version preservation | Phase 2 | tests/test_phase2_ingest.py | done |
| SEC-05 | Authorization filtering before retrieval/generation | Phase 5,9 | tests/test_phase5_retrieval.py, test_phase9_ai.py | done |
| SEC-06 | Document content as untrusted data (no instruction execution) | Phase 9 | tests/test_phase9_ai.py | done |
| SEC-07 | Scoped model/connector credentials | Phase 9 | civictrace/infrastructure/models_*.py | done |
| SEC-08 | Encrypted storage and transport | Phase 11 | docs/adr/018-export-package.md | partial (transport via TLS termination; storage encryption via S3) |
| SEC-09 | Secret minimization + trace redaction | Phase 0 | test_logging_redaction.py | done |
| SEC-10 | Dependency pinning + SBOM + vulnerability scanning | Phase 0,12 | scripts/security.py, pyproject.toml | done |
| SEC-11 | Immutable/tamper-evident event history | Phase 1 | test_audit_chain.py | done |
| SEC-12 | Centralized authorization dependency (IDOR guard) | Phase 12 | apps/api/deps.py | done |
| PRV-01 | Purpose/access-basis metadata for sources | Phase 2 | tests/test_phase2_ingest.py | done |
| PRV-02 | Personal-data detection assists review | Phase 11 | tests/test_phase11_export.py | done |
| PRV-03 | Case-level retention/deletion policy | Phase 11 | docs/adr/018-export-package.md | partial (policy documented; UI pending F-07) |
| PRV-04 | Field/source-aware disclosure controls | Phase 11 | tests/test_phase11_export.py | done |
| PRV-05 | Reviewer-approved irreversible export redaction | Phase 11 | tests/test_phase11_export.py | done |
| PRV-06 | Explicit data-egress policy for hosted models | Phase 11 | docs/adr/018-export-package.md | partial (policy documented; enforcement pending real hosted adapter) |
| PRV-07 | Local/private deployment option | Phase 12 | deploy/helm/, compose.yaml, .github/workflows/ci.yml (deploy), scripts/deploy_probe.py | partial (CI deploy job lints/templates helm, validates compose config, boots the dev-grade compose stack with create_all schema init plus liveness and DB-aware probe; job is CI-unexecuted and validated locally only against a SQLite-backed API; helm self-describes as placeholder, images are dev-grade, no production parity — see F-05) |
| RLB-01 | Extraction accuracy by document/language type | Phase 12 | evals/runner.py, evals/datasets/canonical/v1 | partial (canonical fixture only; broader corpus pending) |
| RLB-02 | Retrieval recall measurement | Phase 12 | evals/runner.py | done |
| RLB-03 | Table/number correctness | Phase 12 | evals/runner.py | done |
| RLB-04 | Citation support and correct region | Phase 9 | tests/test_phase9_ai.py | done |
| RLB-05 | Amendment-control accuracy | Phase 7 | tests/test_phase7_control.py | done |
| RLB-06 | Deterministic computation correctness | Phase 8 | tests/test_phase8_reconcile.py | done |
| RLB-07 | Unsupported-claim rate | Phase 9 | tests/test_phase9_ai.py | done |
| RLB-08 | Abstention behavior | Phase 9 | tests/test_phase9_ai.py | done |
| RLB-09 | Preserve originals even when extraction fails | Phase 2 | tests/test_phase2_ingest.py | done |
| RLB-10 | Expose partial failures and low-quality inputs | Phase 3 | tests/test_phase3_processing.py | done |
| RLB-11 | Reviewer confirmation for ambiguous identity/precedence | Phase 7,10 | tests/test_phase7_control.py, test_phase10_review.py | done |
| RLB-12 | Prevent complete state when required stages failed | Phase 8 | tests/test_phase8_reconcile.py | done |
| RLB-13 | Idempotent, retryable, cancelable, resumable jobs | Phase 3 | tests/test_phase3_processing.py | done |
| RLB-14 | Model upgrade isolation behind regression testing | Phase 12 | evals/runner.py | done |
| RLB-15 | Case usability during model/connector outages | Phase 9,11 | tests/test_phase9_ai.py, test_phase11_export.py | done |
| RLB-16 | Distinguish independent sources from duplicates/derivatives | Phase 2 | tests/test_phase2_ingest.py | done |
| RLB-17 | Corpus scope and search limitations visible in export | Phase 11 | tests/test_phase11_export.py | done |

## §12 Criticism responses

| Req ID | Requirement | Phase | Tests / Artifacts | Status |
|---|---|---|---|---|
| CRT-01 | Case-centric (not document-centric) | Phase 0-12 | civictrace/domain/*, docs/adr/* | done |
| CRT-02 | Narrow target audience (civil-society teams) | Phase 0 | PRODUCT_SPEC.md §4 | done |
| CRT-03 | Evidence access as explicit go/stop condition | Phase 0 | PRODUCT_SPEC.md §12 | done |
| CRT-04 | Corpus coverage as first-class object | Phase 4 | tests/test_phase4_claims.py | done |

## Known gaps (require external resources)

| Finding | Blocker | Notes |
|---|---|---|
| F-05 | Real compose deployment | Load test needs live services for meaningful probe; deploy/helm is a self-described placeholder (Chart.yaml), images are dev-grade. A CI deploy job now exists (helm lint/template, compose config/boot, create_all schema init, liveness + DB-aware probe via scripts/deploy_probe.py) but has never executed in Actions, and the probe is validated only against a local SQLite-backed API — job existence is not deployment validation |
| F-06 | Real embedding/visual models | Real embedding/reranker dev runs measured and unpromoted; visual/generative and release/production acceptance remain open |
| F-07 | Product UI epic | Frontend workbench (PDF.js viewer, overlay, claim board, challenge pane) |

## Release claims (demo-validated only)

A release may truthfully claim ONLY the following until the rows above turn green.
Nothing here implies production deployment, real model inference, measured
production load, or a passed held-out evaluation.

- Deterministic canonical workflow passes via `make demo` (core profile) and
  `make clean-room-demo` (core + deterministic fake-AI profiles); the
  `build/canonical.zip` artifact verifies with `scripts/verify_package.py`.
- AI-unavailable/manual path works: no-AI operation degrades to manual
  review without blocking the reviewer (T5 banner + T7-A journey).
- Deterministic fake-AI proposals execute (`fake-assistant-v1`); real local
  model inference is explicitly excluded — qwen3 ids fail closed with
  `model_unavailable` and no pinned weights exist in this repository.
- Frontend reviewer journeys T1–T6 pass against stubbed APIs; the stubbed
  Playwright suite is NOT live-backend evidence.
- A live-backend Playwright job exists (`apps/web/playwright.live.config.ts`,
  seeded only through public HTTP endpoints). It has passed once locally
  (Windows; API on SQLite file DB with AUTH_MODE=fake + Next dev rewrite
  proxy: status, workspace setup round-trip, claims-board read, claim
  create + readback, detail render) but has never executed in CI, so it is
  not yet CI evidence. A passing CI run may be claimed only after one is
  observed and recorded.
- Dependency/SAST/secret/SBOM scanning runs in CI via `scripts/security.py`.
- CI defines demo, deploy, live-E2E, and nightly-drill jobs, but none has
  executed in Actions (unpushed work has no CI runs); executed evidence to
  date is local only. Job existence is not operational evidence.
