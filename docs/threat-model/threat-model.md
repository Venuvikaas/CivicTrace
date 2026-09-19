# Threat model (skeleton — Phase 0; completed Phase 12 per EXECUTION.md §10)

Trust boundaries: browser→API (OIDC, case authz), API→object storage
(pre-signed short-TTL), artifact→sandbox (no net/secrets), retrieval/model
(authz-filtered candidates), export (approved snapshot + disclosure review).

Top risks carried forward: cross-case leak via cache/index/model context;
insecure object links; parser/archive bombs; prompt injection via document
bytes; unredacted hidden text/metadata in exports; audit tamper; supply
chain. Each gets abuse case + control + test in its phase (§10.2).

## Phase 1 evidence

* IDOR/RLS: `tests/test_phase1_cases_api.py` (cross-case reads/writes/audit
  return 404, enumeration returns empty); PostgreSQL RLS policies in
  `migrations/versions/0002_phase1_identity.py` with direct-SQL test in
  `tests/test_rls_postgres.py` (integration, `TEST_POSTGRES=1`).
* Auth: Keycloak OIDC Authorization Code + PKCE in production
  (`civictrace/infrastructure/oidc_real.py`, JWKS, allowlisted issuer
  schemes); deterministic fake issuer only when `AUTH_MODE=fake` (dev/test).
* Audit tamper: hash-chained per-workspace audit (`civictrace/domain/audit.py`),
  tamper/link-break unit tests, end-to-end chain verification in API test.
* Privilege escalation: role matrix + separation-of-duties unit tests;
  no inference of case grants from workspace role (tested via viewer + Bob).

## Phase 2 evidence

* Malicious uploads: EICAR quarantine test, MIME-spoof/polyglot rejection,
  oversized (413), zip-bomb ratio/entry limits, truncated-PDF detection,
  qpdf-or-fallback provenance (`civictrace/infrastructure/safety.py`).
* Storage: content-addressed `originals/sha256/..` conditional create, never
  mutated; quarantine records keep rejected bytes out of the corpus;
  cross-case byte sharing invisible in finalize responses (no leak signal).
* Jobs: transactional job+outbox creation, retry eligibility taxonomy,
   cancel preserves committed outputs, stale-lease sweeper, outbox redelivery
   after simulated outage (`tests/test_phase2_ingest.py`).

## Phase 12 evidence

* Canonical E2E runs in core and ai profiles from empty services through
  public APIs only (`scripts/demo.py`, `tests/test_phase12_canonical.py`):
  ingestion, processing, claim/coverage, retrieval, controlling amendment,
  Decimal variance computation, challenge, unresolved-qualified approval,
  export and offline verification — plus correction follow-up, zero-leakage
  (cross-case lookalike produces no foreign candidates) and manifest checks.
* Hardening drills (`tests/test_phase12_ops.py`, `make load-test`,
  `make chaos-test`, `make backup-restore-drill`): p95 latency gates,
  worker-kill cancel/rerun with original intact, idempotent re-finalize,
  model-outage degradation without fabricated candidates, partial-OCR
  citability, export fail-closed for unapproved claims, byte-identical
  backup/restore with re-verification.
* Upload sessions are short-lived single-object grants (15-minute TTL,
  `session_expired` → 410); pre-signed semantics stay server-mediated.
* No deferred or excluded feature leaked into release: no fraud accusation,
  risk/truth scores, autonomous legal/payment/publication decisions, or
  cross-case retrieval (zero-leakage test guards the last one).
