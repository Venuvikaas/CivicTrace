# Threat model (skeleton — Phase 0; completed Phase 12 per EXECUTION.md §10)

Trust boundaries: browser→API (OIDC, case authz), API→object storage
(pre-signed short-TTL), artifact→sandbox (no net/secrets), retrieval/model
(authz-filtered candidates), export (approved snapshot + disclosure review).

## Untrusted-file processing boundary (ADR027)

- Native PDF/image/CSV/archive/report parsing uses the processing supervisor and
  a closed, size/hash/job/profile/nonce-bound result contract. The old in-process
  callable helper is forbidden. No app credentials, DB handles, signing keys,
  object-store roots or caller-selected paths/argv enter the appliance.
- Strict target: local rootless Linux Podman, non-root/no capabilities, private
  namespaces/no network, read-only root, private bounded tmpfs and cgroup/PID/CPU/
  deadline controls. These are configured, **not runtime-verified on this Windows
  host**; Docker/Podman are unavailable and WSL is not installed. The strict gate
  exits blocked. Unit tests/mocked refusal/synthetic subprocesses are not OS proof.
- Windows strict processing fails closed. Unsafe synthetic compatibility requires
  explicit non-production selection, acknowledgement and operator-pinned request
  hashes. It has no filesystem/network/memory/descendant containment claim.
- Native DEFLATE uses an explicit isolated decoder; trusted code retains bounded
  ZIP framing, CRC/declarations, signatures and external trust. Result confidence
  does not waive new observations' human visual-verification requirement.
- Generation/nonce/current-actor checks and atomic import reject stale/malformed
  results, including cancellation before import. Existing originals/history and
  ADR023–026 authority remain. External ClamAV is unsupported pending a reviewed
  isolated service; signature screening is not antivirus certification.
- Kernel/runtime/image/control credentials, deployment prerequisites, multi-host
  broker/revocation/crash recovery and browser PDF.js security remain explicit
  boundaries. See inventory/runbook/verification ledger for each control's status.

## PostgreSQL runtime boundary (ADR026)

- Ordinary connections use a real non-owner, non-superuser, non-BYPASSRLS login.
  ENABLE/FORCE RLS covers public data tables, including indirect job/audit/outbox
  and shared-artifact ownership. Private security tables use owner ACLs.
- Runtime cannot choose authority through custom workspace/user settings. A separate
  control credential issues opaque grants bound to backend PID, transaction ID,
  actual actor/membership and a finite lifetime. Forged, old or cross-backend tokens
  do not authorize rows. Control/owner/process compromise is a privileged boundary.
- Parent/target/array checks and immutable ownership reject cross-tenant poisoning.
  History/revocation guards and deferred atomic-audit requirements apply at SQL level.
  Runtime has no DELETE/TRUNCATE, policy/trigger DDL or owner/control role inheritance.
- Real disposable PostgreSQL migration, runtime-role SQL, pool/savepoint and API/
  signed-export/worker evidence is recorded in the PostgreSQL verification ledger.
  Owner connections are setup/migration only, not evidence of runtime isolation.
- This is not an absolute no-inference/covert-channel guarantee: global uniqueness/
  FK errors, database catalogue metadata and timing require an explicit threat
  model. RLS is not every domain/state-machine rule for arbitrary own-tenant SQL.
  Production TLS/secrets, broker ACLs, wider concurrency and file isolation remain.

## P1 identity and workspace isolation (ADR025)

- **Fake-identity spoofing:** production is the default and requires explicit real
  issuer/audience configuration. Fake mode also requires an explicit development/
  test profile; real OIDC rejects test headers. Production browser transport strips
  development identity material. Local launchers are visibly development/loopback.
- **JWT/JWKS confusion:** exact trusted discovery issuer, same-origin bounded JWKS,
  no redirects/token URLs, strict algorithms/signatures/claims and bounded refresh.
  Invalid credentials return static 401 errors; provider failure returns 503.
- **Parent substitution/IDOR:** current user/workspace status and real case ownership
  participate in capability queries; typed child lookup and application gates are
  retained. Foreign IDs/claims/policies/proposals cannot borrow a caller's other case.
- **Proposal redirection:** original operation, scope, selected targets, source
  versions and fingerprints are persisted and rechecked before acceptance mutations.
  Actor/reviewer attribution remains server-derived. Legacy unbound proposals block.
- **Global maintenance escalation:** a separate server-controlled operator allowlist
  or purpose-limited in-process service context is required; workspace roles and
  request flags cannot grant global outbox/sweeper authority.
- **Unscoped worker impersonation:** a job-ID-only entry consumes a server-written
  `processing-authority-v1` binding in existing progress JSON, checks exact scope,
  identity profile and current actor grants, and resolves source parents. Legacy
  unbound messages cannot choose the first user/default scope, initialize schema
  or enable fake authentication. Broker/workload identity deployment is separate.
- **Evidence/index leakage:** low-level retrieval, semantic and visual entry points
  authorize before reading candidates or contacting providers, as well as applying
  SQL case/workspace predicates. ADR023/024 review/disclosure gates remain in force.

Evidence: `test_authentication_boundary.py` uses real ephemeral signing keys and a
controlled loopback discovery/JWKS HTTP server. `test_authz_workspace_isolation.py`
uses populated persisted workspaces/cases and actual grants, with negative request
state comparisons. The verification ledger records exact results and earlier failures.
These are local tests and critical self-review, not independent-model certification
or a live production SSO/RLS assessment. In-flight read/revocation races, staged
legacy commits, broader SQL/state-machine enforcement, DNS latency, rate limiting,
production browser sessions and file-processing isolation remain explicit
deployment/separate-task limits.

Top risks carried forward: cross-case leak via cache/index/model context;
insecure object links; parser/archive bombs; prompt injection via document
bytes; unredacted hidden text/metadata in exports; audit tamper; supply
chain. Each gets abuse case + control + test in its phase (§10.2).

## Phase 1 evidence

* IDOR/RLS: `tests/test_phase1_cases_api.py` and the persisted ADR025 authorization
  matrix; ADR026's forward `0015_postgres_tenant_security` replaces the historical
  policies. Actual restricted-role SQL/API/worker gates use
  `scripts/run_postgres_tests.py --state <owned-disposable-state>`; the old
  `TEST_POSTGRES=1` path is not accepted as a runtime security gate.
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
  bounded envelope provenance (`civictrace/infrastructure/safety.py`). Native
  archive/PDF handling now requires ADR027; no API-side qpdf execution remains.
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

## P1 evidence/review integrity repairs

These are focused application-boundary repairs, not a new certification of the
historical Phase 12 claims above. See ADR 023 and the P1 verification record.

| Abuse case | Enforced control | Evidence |
|---|---|---|
| Caller submits verified/visual flags or another reviewer name | Authenticated, active case reviewer creates an append-only exact-value record; body cannot supply actor/time; flags alone remain provisional | `test_p1_evidence_verification.py`, live P1 browser journey |
| Verification borrowed from another target/run/case, or an unrelated correction | Original hash/run/page/target fingerprint and exact accepted correction checked before use; changed extraction or revoked reviewer invalidates proof | `test_p1_evidence_verification.py` |
| A confirmed label grants blanket source authority | Current claim version, input role, exact target and explicit matching scope must have a server-owned binding; ambiguous/partial/conflicting amendments fail closed | `test_p1_control_integrity.py` |
| Stale or self-authored decisions authorize review/export | Canonical current material, distinct eligible reviewer quorum, author/editor exclusion and current decision bindings checked at challenge and export boundaries | `test_p1_review_integrity.py` |
| Concurrent or failed command leaves partial authority/audit | Shared transactional locks, scoped rechecks, rollback and one public-command commit; sidecar update/delete/replacement rejected | P1 review/control/verification and migration tests |
| Legacy database silently acquires authority during upgrade | Two additive tables only, no backfill; check-only default and explicit apply/backup; missing schema blocks trust while source browsing remains readable | `test_p1_integrity_migration.py`, `test_p1_readonly.py`, read-only Riverside verifier |

Local tests establish SQLite/fake-auth behavior. PostgreSQL trigger/runtime
concurrency and RLS, production OIDC, comprehensive audit hardening, worker
isolation, redaction/signature correctness and external security scanner gates
remain separate verification requirements.

## Secure disclosure/export v2 (ADR 024)

The v2 builder uses a closed disclosure projection, exact approved raw/public
snapshots, current ADR023 review/quorum/control gates, reasoned content-bound
redactions and final-artifact inspection. Unknown fields are not serialized;
original binaries/images, raw assertion/audit/engine payloads and private keys are
excluded. Whole-field redaction preserves typed identities/math or blocks release.
The complete content policy is in `docs/disclosure-content-inventory-v2.md`.

Ed25519 authenticates a canonical domain-separated manifest covering all content
members. Fixed envelope members, safe bounded streaming ZIP/JSON parsing and
external signer trust are distinct from factual truth. V1/unsigned/weak signatures
cannot satisfy v2 verification. Downloads compare actual signed snapshot bytes
with the immutable disclosure approval, not mutable storage metadata alone.

Critical GPT self-review found and repaired JSON escaped-slash leakage, hidden
compressed PDF comments/orphan streams, operational phone-field leakage, revoked
key re-registration and mutable-status retraction resurrection. PDF parsing now
accepts only bounded canonical generated text streams; key identity/revocation and
withdrawal/supersession history have database-level guards. Regression evidence
and remaining limitations are recorded in the secure-disclosure verification log.

This is not independent-model certification. Windows child-process boundaries
are not kernel/network/memory sandboxes; production confinement, PostgreSQL/RLS
runtime verification, operator key/trust-store management and broader deployment
security remain separate requirements. The existing Next.js advisory is unresolved.
