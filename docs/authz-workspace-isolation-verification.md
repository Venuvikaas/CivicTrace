# P1 authentication, authorization and workspace isolation — verification

## Checkpoint and scope

- Repository: `Venuvikaas/CivicTrace`.
- Started clean on `p1/secure-disclosure-export`, HEAD
  `7131d1c2f275f076ca7bc9c7b5426357a61848a7`.
- Working branch: `p1/authz-workspace-isolation`, same HEAD. Changes remain
  **uncommitted and unstaged**. No push, merge, deployment or Riverside migration.
- GPT-6.1 Sol performed the explicitly authorized architecture, implementation,
  integration and separate critical self-review. **Not independent-model security
  certification.** AGENTS, ADR005/023/024, threat model, requirements/traceability,
  current identity/scope/worker entry points and relevant tests were inspected.
  A separate original backend-audit report was not found in this checkout; the
  supplied findings were reconciled against the actual current implementation.
  This was a targeted repair, not another full repository audit.

ADR025 specifies the contract. `docs/runbooks/authentication-profiles.md` gives
local/production configuration and compatibility requirements.

## Implemented boundaries

1. Production-default explicit authentication: real OIDC configuration required,
   fake mode forbidden, no localhost issuer/client fallback. Development/test fake
   mode requires an explicitly selected non-production profile. Startup and request
   resolution both validate policy. Local launchers bind loopback and label fake
   identity selection non-production; Riverside keeps its existing development user.
2. Existing PyJWT adapter repaired: trusted discovery, exact issuer, bounded
   same-origin JWKS, no redirects/token URLs, strict RS256/ES256 keys/signatures/
   claims, bounded caching/rotation and controlled 401 versus provider-unavailable
   503. Raw tokens, private material and sensitive claims are not error messages.
3. Persisted authorization: current user, parent workspace, actual case ownership,
   exact scoped case grant and child identity precede sensitive results/mutations.
   Shared role lookup, P1 eligibility, typed child resolution and router scope setup
   enforce the same relationships. No role is inferred from a token/body/header.
4. Proposal acceptance retains its originally authorized operation, case, selected
   claim/version/image/source and fingerprints. Extras cannot redirect it. Current
   references are checked before nested commands can commit. Summary links must
   belong to the selected claim version. Legacy unbound proposals cannot be accepted.
5. Global maintenance requires a separate server operator allowlist or trusted
   purpose-specific in-process service context. Ordinary workspace/case roles and
   headers cannot dispatch global outbox rows or sweep leases.
6. Worker authority is job-ID-only and bound by authenticated enqueue/retry commands
   in existing progress JSON (`processing-authority-v1`), not a nonexistent job
   submitter column or the first user/source creator. Execution checks exact job/
   source parents, identity profile/issuer/audience and current actor capability.
   Legacy unscoped actors fail before DB access; worker connections require an
   explicit existing database and never initialize schema or select fake auth.
7. Next's explicit streaming `/api/v1/[...path]` transport removes production
   development headers/fake bearer tokens, preserves binary/error responses and
   forwards only to a configured origin. The external rewrite bypass is removed.
   Browser tokens are not stored in localStorage; cookie login is not implemented.

### Compatibility / database / provenance

No ORM table, column, constraint or migration was added. Existing JSON contracts
gain server-only proposal authorization metadata and job execution bindings.
Legacy records are not backfilled or promoted; explicit new proposal/retry commands
are necessary. API paths remain; OpenAPI now records bearer security on protected
operations. Unauthorized workspace enumeration returns 404 rather than empty success.
Raw network exception text is no longer shown in the UI. Case Ledger routes and
viewer geometry are preserved. Job execution bindings do not confer evidence,
review, quorum or disclosure approval. ADR023/024 human and deterministic gates stay.

## Critical self-review findings and corrections

| Severity / file or module | Problem and why it matters | Evidence / correction |
|---|---|---|
| High — identity config / OIDC | Fake default and malformed-credential exceptions can undermine identity authority | Production-default explicit profile; 41 local-issuer/authentication cases, including bare `Bearer`, nonfinite dates and recursive headers; no fake fallback |
| High — OIDC real adapter | JWKS document was treated as a URL; token/discovery/key confusion and unbounded cache/reads | Parse actual trusted keys; issuer/origin/algorithm/claim validation, bounded reads/timeouts/cache; real local RS256/ES256 signatures, rotation, malformed keys and outages |
| High — authz / P1 eligibility | Case grants could be checked without the actual workspace/user/parent state | Parent-aware SQL joins/current grant checks; persisted multi-workspace matrix and P1 regressions |
| High — AI acceptance | Extras could select a different original target, including direct summary/image records | Persist/recheck exact original subject and fingerprints; all targets preflighted; negative and legitimate persisted acceptance flows |
| High — maintenance / worker actors | Global operations lacked independent authority; legacy actors selected first user/default scope and initialized schema | Separate operator/service contexts; server-bound queued job authority; legacy payloads refused; fresh real processing and revocation tests |
| High — production web transport | Pinned Next on Windows did not register the attempted root proxy hook; an external rewrite also bypassed a dynamic filtering route | Remove both approaches, use explicit API route without external rewrite; built-server loopback forwarding probe passes all three checks |
| Medium — disclosure generated IDs | A valid prior package UUID with numeric groups could randomly be detected as a phone, blocking supersession | Deterministic numeric-UUID reproduction failed with `protected_operational_field`; classify `package_id` like other generated UUID fields; protected literals/operational phone blocking still enforced; ten relevant cases pass |

This is a bounded self-review, not a penetration test or independent certification.
No claim is made that timing is constant, database administrators are constrained
by application checks, or later offline package withdrawal is cryptographically known.

## Exact executed verification

Python commands below use `$py = ".venv-local\Scripts\python.exe"` at repository
root; frontend commands use cwd `apps/web`. All mutable test databases/stores/
keys/documents are disposable. Unless stated otherwise, completed passing pytest
commands have **0 failed, 0 skipped**. Deselected nodes are not skipped tests.

### Authentication / IDOR / worker / local compatibility — 140 passed

```powershell
& $py -B -m pytest -q tests/test_authentication_boundary.py tests/test_authz_workspace_isolation.py tests/test_worker_identity_boundary.py tests/test_security_release.py tests/test_p0_local_dev.py --tb=short --show-capture=no
```

Breakdown: **41 authentication**, **71 persisted authorization/worker-scope**,
**5 worker transport/DB**, **8 security-release**, **15 local-dev** cases.
The IdP is a real controlled loopback discovery/JWKS HTTP server, with ephemeral
RSA/EC keys. No public issuer, production SSO configuration or paid service is used.
The matrix has two primary workspaces/four populated cases, separate principals,
actual grants, native-PDF sources, historical versions, alternatives, disputes,
proposals and unapproved legacy challenge/export rows. Negative request snapshots
assert no record/audit/outbox changes. Supporting temporary identity workspaces
provision distinct users without mocking authorization decisions. Legacy fixture
rows do not manufacture independent challenge or disclosure approval.

### Broad application/P1 regression — 339 passed

```powershell
& $py -B -m pytest -q tests/test_phase1_authz.py tests/test_phase1_cases_api.py tests/test_phase2_ingest.py tests/test_phase3_processing.py tests/test_phase4_claims.py tests/test_phase5_retrieval.py tests/test_phase6_semantic.py tests/test_phase6_providers.py tests/test_phase7_control.py tests/test_phase8_reconcile.py tests/test_phase9_ai.py tests/test_p1_evidence_verification.py tests/test_p1_control_integrity.py tests/test_p1_review_integrity.py tests/test_phase10_review.py --tb=short --show-capture=no
```

Completed after the final job-authority changes: **339 passed**, 0 failed/skipped.
An earlier run was **336 passed / 3 failed**: two fixtures used free-form assignee
labels, and a compiled-query test used nonexistent `u/w/c` principals. Labels remain
non-authoritative workflow text; target/requirement scope checks remain. The query
test now uses real persisted membership and checks both scope predicates. The
complete command above was then repeated successfully. Initial legacy enumeration/
verification assertions were updated to uniform 404 concealment, without weakening
negative mutation/audit checks. A prior 120-second interrupted run is not counted.

### Cryptography / renderer / migration regression — 441 passed

```powershell
$run = "C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\authz-verification-icpjdhdx"
& $py -B -m pytest -q tests/test_secure_package_integrity.py tests/test_secure_report_renderer.py tests/test_secure_disclosure_migration.py tests/test_p1_integrity_migration.py --tb=short --show-capture=no --basetemp "$run\crypto_renderer_migrations-tmp"
```

**173 package**, **141 renderer**, **101 disclosure migration**, **26 prior P1
migration** cases passed. Migrations operate on disposable databases only.

### Secure disclosure integration — all 69 distinct cases passed across batches/recheck

Four completed selectors used `tests/test_secure_disclosure_integration.py`,
`--tb=short --show-capture=no`, and a distinct `--basetemp` under `$run`:

```text
-k "policy or inventory_handles or whitespace or json_escaped or detectable_phone or revoked_public or withdrawal or review_reason or sensitive_operational or incomplete_pdf"
  --basetemp <run>/integration_a-tmp: 26 passed, 43 deselected
-k "approved_whole or unreviewed_sensitive or invalid_redaction or redaction_approval or stale_revoked"
  --basetemp <run>/integration_b-tmp: 19 passed, 50 deselected
-k "(postapproval or sibling or contaminated or protected_operational or api_verification or api_verifier or missing_disclosure) and not policy"
  --basetemp <run>/integration_c-tmp: 18 passed, 51 deselected
-k "decimal_financial or configured_signing or word_boundaries or supersession_cannot"
  --basetemp <run>/integration_d-tmp: initially 5 passed / 1 failed, 63 deselected
```

The fourth batch exposed the numeric-UUID false positive. Reproduction and repair:

```powershell
& $py -B -m pytest -q tests/test_secure_disclosure_integration.py::test_supersession_cannot_be_suppressed_by_changing_a_legacy_status --tb=short --show-capture=no
# Deterministic reproduction: 1 failed, confirming protected_operational_field.
& $py -B -m pytest -q tests/test_secure_disclosure_integration.py -k "decimal_financial or configured_signing or word_boundaries or supersession_cannot or protected_operational or sensitive_operational" --tb=short --show-capture=no
# After repair: 10 passed, 59 deselected; includes every fourth-batch node.
```

This establishes 69 distinct passing cases across recorded completed runs, not one
final whole-file invocation. The temporary serial runner logged exact commands,
exit codes and summaries in `$run/*.json` and `*.log`; it did not patch application
code/tests or use external services. A combined 600-second interrupted run was
replaced by these batches and is not counted as complete verification.

### Legacy export/canonical/ops — 34 passed initially; three failed fixtures corrected

```powershell
& $py -B -m pytest -q tests/test_phase11_export.py tests/test_phase12_signed_export.py tests/test_phase12_canonical.py tests/test_phase12_ops.py tests/test_security_release.py --tb=short --show-capture=no --basetemp "$run\legacy_export-tmp"
```

Completed: **34 passed / 3 failed**. All failures were security-release fixtures
using nonexistent `reg-1` targets and missing ADR024 proposal/approval reasons.
They now select actual narrative inventory fields and supply reasons; capability
denial, unchanged pending state and authorized positive controls are retained. All
eight security-release cases pass in the final 140-case command. The other four
files passed here. The entire 37-case command was not redundantly repeated.

### Frontend / real transport / real browser

```powershell
node node_modules/vitest/vitest.mjs run --pool=forks --poolOptions.forks.singleFork
# 273 passed, 26 files, 0 failed/skipped.
node node_modules/typescript/bin/tsc --noEmit --incremental false
# Passed.
node node_modules/eslint/bin/eslint.js lib/api.ts lib/api.test.ts lib/server-api-proxy.ts lib/server-api-proxy.test.ts "app/api/v1/[...path]/route.ts" next.config.ts next.config.test.ts "app/cases/[id]/timeline/page.test.tsx" "app/cases/[id]/reconcile/page.test.tsx" --max-warnings=0
# Passed: 0 errors/warnings.
$env:NEXT_PUBLIC_API_BASE_URL = "http://127.0.0.1:8000/api/v1"
$env:NEXT_TELEMETRY_DISABLED = "1"
npm run build
# Passed Next16 production compilation, typing and static generation.
```

Earlier frontend tests were **264 passed / 2 failed** because they expected raw
network exception strings. They now assert safe generic errors, retaining retry/
failure/not-empty-state behavior. A scoped existing unused test argument warning
was corrected, not suppressed. Intermediate root-proxy tests were replaced with
explicit server-route tests; the final count above is authoritative.

From repository root:

```powershell
& $py -B scripts/verify_auth_transport.py
# 3 production-Next / controlled-upstream checks passed; owned services stopped.
& $py -B scripts/secure_export_browser.py
# 2 real-backend Chromium journeys passed; 0 skipped/unexpected/flaky.
```

Production transport evidence:
`C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\auth-transport-7qzie_go`.
An earlier probe failed because the external rewrite preceded the dynamic route;
the rewrite was removed and actual forwarding reverified. The attempted root
proxy hook was also absent from the Windows production manifest, so it is not
relied on. No claim of middleware certification or live SSO follows from this.

Browser evidence:
`C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\secure-export-browser-v4la72at`.
Real SQLite/API/Next, distinct explicit test identities and grants, current P1
review, redaction, signed disclosure, recipient upload, trusted/untrusted/invalid
results, unchanged synthetic originals and stale-download denial all passed.
Teardown errors are empty; ports 3000/8000 are free. No production keys were used.

### Static / contract checks

```powershell
& $py -B -m mypy civictrace apps/api
# Passed: 91 source files.
& $py -B -m ruff check civictrace apps/api scripts tests --output-format=concise
# Passed.
& $py -B -m ruff format --check civictrace apps/api scripts tests
# Passed: 166 Python files formatted.
& $py -B scripts/export_openapi.py --out packages/api-client/openapi.json --check
# Passed.
git diff --check
# Passed.
```

No model/retrieval-quality evaluation or full repository lint/dependency-advisory
remediation was attempted. Existing deprecation notices/jsdom canvas-negative
diagnostic remain. No single complete final full-backend/Phase12 release run or
production security certification is claimed.

Final read-only scope verification matched all **61** documented paths against
Git status, confirmed the expected branch/unchanged HEAD and an empty index,
verified the bearer OpenAPI contract and protected Riverside inventory, and
found zero private-PEM/provider-token/AWS-key markers in changed source. This is
a bounded heuristic scan, not independent secret/security certification. No owned
pytest, renderer, Next or verification-runner process remained. `postman status`
reported CLI 1.84.0, uninitialized resources and no account; verification reused
local OpenAPI/pytest/HTTP/browser fixtures without initializing remote resources.
That CLI status check created an incidental `.opencode/opencode.json` containing
only a `list` plugin entry. It was inspected and removed as a tool-generated
artifact; no OpenCode configuration change is part of this milestone.

## Riverside preservation — before and after passed

The read-only verifier was run before editing and again after implementation:

```powershell
$env:CIVICTRACE_ENV = "development"
$env:AUTH_MODE = "fake"
& $py -B scripts/verify_p1_readonly.py --root "C:\Users\Venuvikaas V\Desktop\Projects\CivicTrace"
```

It uses immutable/query-only SQLite and a read-only store, with the existing
principal and no identity auto-provisioning. **38 GET checks passed; all 30 protected
files unchanged; changed paths empty.** Five PDFs/sources, six pages, 123 regions,
five tables/97 cells, nine proposed links and five provisional computations remain.
The two existing development review dispositions remain, with no human challenge
approval or export. Neither P1 sidecar migration was applied, no job/proposal
bindings were backfilled, and missing integrity schema still blocks trust.

| Protected root | Files | Before = after inventory SHA-256 |
|---|---:|---|
| `var/local/civictrace.db` | 1 | `f932ac2360da8d7c8cd1d72dfc791c5dcd3c37465b7be788a5f30f9350ca5b03` |
| `var/local/store` | 23 | `76e4689fab3b4a41c02d7dd2936ddf24ddb52c2064706fadd91590dc9b7d2b21` |
| `var/local/investigation-demo/state.json` | 1 | `cca57c9484e569d0336bc3b62a95117161922b43a8370e9491e67ac6920a6c5e` |
| `fixtures/demo/riverside-2024/generated` | 5 | `c32dc997230153e39604579970c71fb593e084f7bf38b1b7dc212560c7a9f4c2` |

Inventory hashes include relative paths and file-content hashes, not plain root
file hashes. Local environment/signing material was not rewritten or committed.

## Remaining boundaries

- Actual production issuer/client/API audience, PKCE redirects, TLS, browser
  session/token/CSRF design and operator provisioning remain integration work.
  No real production SSO login was executed. Cross-origin JWKS and omitted key
  algorithm declarations are intentionally unsupported, not silently trusted.
- Five-minute key caching is not instant upstream revocation; rotation can require
  a retry during the five-second unknown-kid refresh cooldown. DNS resolution is
  not a hard process deadline. Gateway rate limiting remains deployment work.
- PostgreSQL/RLS runtime, auth-metadata/RLS bootstrap, direct-SQL isolation,
  least-privilege credentials and workload/broker ACLs were not verified. Application
  checks do not protect against privileged arbitrary SQL or Python execution.
- Cooperating case-membership/P1 commands share the workspace guard. In-flight
  reads/processing may complete after revocation; legacy nested staged commits and
  concurrent first identity provisioning need separate transaction/constraint
  hardening. Ambiguous duplicate identity mappings are refused, not auto-repaired.
- Job bindings are server-owned JSON within the existing DB trust boundary, not an
  immutable signed service credential. Legacy unbound jobs/proposals need explicit
  authorized retry/reproposal. Actual Redis delivery/outbox integration is not
  certified by local direct-worker tests.
- Windows native document/report confinement is not a kernel/network/memory
  sandbox. No file-processing isolation milestone was implemented. The existing
  Next.js advisory and unrelated repository lint/legacy typing debt remain.

## Exact changed files (61)

```text
.env.example
apps/api/config.py
apps/api/deps.py
apps/api/main.py
apps/api/routers_corpus.py
apps/web/app/api/v1/[...path]/route.ts
apps/web/app/cases/[id]/reconcile/page.test.tsx
apps/web/app/cases/[id]/timeline/page.test.tsx
apps/web/lib/api.test.ts
apps/web/lib/api.ts
apps/web/lib/server-api-proxy.test.ts
apps/web/lib/server-api-proxy.ts
apps/web/next.config.test.ts
apps/web/next.config.ts
apps/web/package.json
civictrace/application/ai.py
civictrace/application/authz.py
civictrace/application/cases.py
civictrace/application/claims.py
civictrace/application/disclosure.py
civictrace/application/export.py
civictrace/application/ingest.py
civictrace/application/integrity.py
civictrace/application/job_execution.py
civictrace/application/operations.py
civictrace/application/processing.py
civictrace/application/retrieval.py
civictrace/application/semantic.py
civictrace/infrastructure/auth_config.py
civictrace/infrastructure/oidc.py
civictrace/infrastructure/oidc_real.py
civictrace/infrastructure/worker_db.py
civictrace/workers/actors.py
civictrace/workers/main.py
compose.yaml
docs/adr/025-authentication-workspace-isolation.md
docs/authz-workspace-isolation-verification.md
docs/runbooks/authentication-profiles.md
docs/threat-model/threat-model.md
docs/traceability.md
packages/api-client/openapi.json
scripts/chaos_test.py
scripts/demo.py
scripts/gen_ai_report.py
scripts/gen_baseline_report.py
scripts/gen_semantic_report.py
scripts/load_test.py
scripts/local_dev.py
scripts/p1-browser.py
scripts/secure_export_browser.py
scripts/verify_auth_transport.py
tests/conftest.py
tests/test_authentication_boundary.py
tests/test_authz_workspace_isolation.py
tests/test_p1_evidence_verification.py
tests/test_phase1_cases_api.py
tests/test_phase2_ingest.py
tests/test_phase5_retrieval.py
tests/test_secure_disclosure_integration.py
tests/test_security_release.py
tests/test_worker_identity_boundary.py
```
