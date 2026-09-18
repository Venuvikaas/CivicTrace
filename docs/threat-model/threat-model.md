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
