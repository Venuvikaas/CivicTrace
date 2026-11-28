# Secure disclosure/export v2 — implementation and verification

## Scope and status

Base checkpoint: `c52fc8c649790ffe05d52f258a4e939aa4b67b36`.
Branch: `p1/secure-disclosure-export`. Work is uncommitted and unstaged; no push,
merge, deployment or non-disposable migration is part of this batch.

GPT-6.1 Sol performed the explicitly authorized architecture, implementation,
integration and critical self-review. This is **not independent-model security
certification**. ADR024 supersedes the weak export/signature/fallback decisions
in ADR018 and retains ADR023's evidence, control, material and reviewer gates.

## Enforced protections

- A closed v2 disclosure projection and deterministic inventory cover every public
  scalar/file. See [complete content policy](disclosure-content-inventory-v2.md).
- Authorized reasoned redactions bind exact content/provenance. Approved protected
  values remove whole narrative fields across representations; operational values
  block rather than corrupting identities, arithmetic or hashes. Pending/stale/
  unbound/ineligible decisions block. Automatic email/formatted-phone findings
  require review; decimal amounts are not mislabeled phones. Other sensitive
  information requires human classification and explicit protected literals.
- JSON/HTML/PDF/metadata/schema/envelope/names are inspected against protected
  values. Configured signing-secret hex/base64 echoes are prohibited. Internal
  originals/literals/rationale remain out of the public ledger.
- Passive escaped HTML and isolated complete native-text PDFs replace unsafe HTML
  interpolation, external fetches and title-only fallbacks. PDF comments, orphan
  streams, hidden payloads, unsafe operators/objects and unexpected metadata fail.
  Exact wrapped text comparison preserves word boundaries and citation semantics.
- Ed25519 authenticates the exhaustive canonical manifest, not merely a snapshot
  hash. Changed report bytes cannot pass by updating unsigned hashes. Every fixed
  content member, identity, version and signer field is bound.
- External operator policy is the only route to `trusted_signer`; package keys or
  client flags confer no trust. Unknown valid keys are only
  `cryptographically_consistent`; invalid/revoked/mismatched material is invalid.
- Build/download reuse the immutable approved public snapshot and recheck current
  P1 review/quorum/control/evidence/disputes/approver/redaction state. Downloaded
  bytes must match that approval, preventing legitimately signed sibling-package
  transplantation through mutable storage metadata.
- Immutable withdrawal/supersession dispositions and monotonic key-registry guards
  prevent ordinary registration or mutable status resets reviving old disclosure.

## API, schema and compatibility

All endpoints retain explicit workspace/case authorization.

| Contract | Change |
|---|---|
| `GET /claims/{claim_id}/disclosure-inventory` | Current internal field handles, JSON pointers, stable identity paths, content fingerprints and redactability; excluded field families |
| `POST /cases/{case_id}/redactions/custom` | Strict `{target_type,target_id,literal,reason}`; text region/cell or exact inventory field; unsupported binary transformation blocks |
| `POST /redactions/{proposal_id}/approve` | Strict nonempty `{reason}` and durable content/actor proof |
| Redaction collection | Additive `current` and `unmet_reason` distinguish labels from applicable decisions |
| Export DTO | Additive `disclosure_current`, `disclosure_problems`, `disclosure_blocked`, `current_review_stale` |
| Existing request/approve/build/download/retract | Current ADR023 gates plus immutable v2 disclosure approval, signing, inspection and terminal dispositions |
| `POST /export/keys/{key_id}/revoke` | Authorized reasoned local revocation; key reuse/revival blocked |
| `POST /exports/verify` | Authenticated bounded binary stream (16 MiB); typed consistency/trust/invalid result; operator trust only |

`packages/api-client/openapi.json` is regenerated. The trusted schema source is
`domain/package_contract.py`; `packages/schemas/disclosure-v2.schema.json` is its
drift-checked readable copy. The archive embeds its canonical schema bytes.
Unknown fields and unsupported/v1/unsigned layouts are invalid under v2, not
grandfathered. Historical stored v1 metadata remains readable; missing v2 approval
prevents newly disclosing its bytes. Existing v1 schema/digest records are retained.

Revision `0014_secure_disclosure` creates `disclosure_bindings` and adds key guards
to existing `export_keys`; it does not alter/backfill legacy columns or promote
old records. Kinds are `redaction`, `package`, `retraction`, `supersession`, with
scope/actor/target constraints and append-only ORM/SQL safeguards. Key identity
cannot change, inactive cannot become active, and delete/REPLACE/duplicates are
blocked. Legacy rows survive migration/downgrade unchanged.

The explicit runner `scripts/migrate_secure_disclosure.py` is check-only by default,
requires an explicit existing database URL and verified independent backup plus
`--apply` for writes, and refuses partial/conflicting installations. The prior P1
schema is a prerequisite; this does not repair/stamp the historical Alembic chain.
It was exercised only on disposable databases. **Riverside was not migrated.**

## Rendering, signing and trust policy

Canonical manifest JSON is UTF-8 with sorted ASCII keys, compact separators,
integer-only numeric metadata and no duplicate keys/nonfinite values. Ed25519
signs ASCII `CivicTrace:disclosure-manifest:v2`, one NUL byte, then the canonical
manifest bytes. The four content members have path/media/length/SHA-256 entries;
`manifest.json` and detached `signature.json` form the fixed authentication envelope.
Private keys are operator configuration, never package fields or error messages.
Builds require actual private material matching an active workspace public key.
Development key generation is explicitly restricted to fake-auth mode and returns
the secret once; production key provisioning is external.

External policy format is `civictrace-trust-policy-v1`, with explicit signer/key
IDs, full SHA-256 public-key fingerprint, public key and trusted/revoked status.
Multiple distinct current/historical keys implement intentional rotation. API policy
comes from `CIVICTRACE_EXPORT_TRUST_POLICY_FILE`; the offline CLI takes
`--trust-policy`. Neither consumes trust assertions from the archive/client.
CLI exit codes: **0 trusted**, **3 consistent/untrusted**, **1 invalid**.

```powershell
& ".venv-local\Scripts\python.exe" scripts/verify_package.py --package <package.zip> --trust-policy <operator-public-policy.json> --json
```

Renderer `pymupdf-passive-v2` uses a fixed isolated child argv and scrubbed
environment, no HTML/resource loader and no WeasyPrint alternate. Bounds include
256 KiB HTML, 100,000 text characters, 50 pages, 8 MiB PDF, 12-second child timeout,
16 KiB compressed/decompressed streams and 512 KiB aggregate decoded streams.
Generated PDF framing/objects/streams are compared to canonical reconstruction.
Unsupported glyphs/shaping fail (printable ASCII/Latin-1 is supported). Windows
process bounds are not a kernel/network/memory sandbox; POSIX rlimits are extra
defense and were not runtime-tested on this Windows host.

The verifier caps compressed and streamed uncompressed bytes at 16 MiB, individual
members at 8 MiB (envelopes 64 KiB), six members, ratio 200, JSON depth 32/nodes
100,000. Unsafe/duplicate/renamed/missing/extra/ambiguous entries, hidden framing,
encryption, symlinks, unsupported compression and malformed schemas/signatures
fail before unsafe decompression/access. No archive extraction or native PDF
parsing occurs in the offline verifier. Date replay has a cumulative work bound.
The explicit database projection has an 8,192-row budget, 8-second CPU budget and
30-second wall budget; JSON/field/render bounds apply independently.

## Critical self-review and repairs

| Confirmed issue | Repair/evidence |
|---|---|
| Valid signed sibling bytes borrowed through mutable package metadata | Actual signed snapshot digest compared to immutable approved projection; adversarial integration rejects transplant |
| JSON escaped slash could carry an approved literal | Supported JSON-string escapes normalized consistently; encoded-only actual-flow and escape tests |
| Protected values in compressed PDF comments/orphan streams | Bounded raw inflation, exact text grammar, referenced streams only and canonical PDF reconstruction; 28 added renderer regressions |
| Phone-shaped operational metadata bypassed blocking | Operational finding checks and generated-identity exemptions; explicit 415-555-0199 rejection; decimal-money regression preserves legitimate arithmetic |
| Re-registering revoked material restored local download | Application history check plus monotonic/identity/delete/REPLACE/duplicate SQL guards |
| Mutable retracted/superseded status could resurrect disclosure | Append-only dispositions checked independently; supersession cannot be suppressed by changing the prior label |
| PDF with same letters but changed word boundaries | Exact expected writer line plan checked, rather than whitespace-stripped equality |

No additional archive/canonical-envelope/external-trust bypass was confirmed by
the bounded GPT review. This is not a penetration-test or independent-model
certification. Universal sensitive-data discovery, cryptographic proof of factual
truth, and live revocation knowledge cannot be inferred from an offline signature.

## Executed checks

Commands below use `.venv-local\Scripts\python.exe` from the repository root;
frontend commands run in `apps/web`. All databases/stores/keys/packages are disposable.

| Check | Executed outcome |
|---|---|
| `-m pytest -q tests/test_secure_package_integrity.py --tb=short --show-capture=no` | **173 passed** |
| `-m pytest -q tests/test_secure_report_renderer.py tests/test_secure_disclosure_migration.py tests/test_p1_integrity_migration.py --tb=short --show-capture=no --durations=5` | **268 passed** (141 renderer; 101 new migration; 26 prior migration) |
| Disclosure integration, completed disjoint selectors below | **63 passed** across 26/19/18 completed batches |
| Added decimal/signing-secret tests | **4 passed**; the same run also passed the corrected scalar-legacy regression |
| Added exact-word-boundary/supersession tests | **2 passed**; total integration file **69 distinct passed cases** across recorded batches |
| Phase11/signing/canonical/P1review/Phase10/ops regression run | **80 passed / 9 failed initially**; all nine corrected/rechecked and passed in targeted reruns, detailed below |
| `npm test -- --pool=forks --poolOptions.forks.singleFork` | **263 passed**, 25 files; export UI 82 cases |
| `npm run typecheck -- --incremental false` | Passed |
| Strict ESLint on export page/test, secure-export journey/config, `--max-warnings=0` | Passed, 0 errors/warnings |
| `npm run build` with `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api/v1`, telemetry disabled | Passed Next16 production compilation/TypeScript/static generation |
| `scripts/secure_export_browser.py` | **2 real-backend Chromium journeys passed**; unknown/trusted/invalid recipient upload, PII removal, original hashes and stale-download denial |
| `-m mypy civictrace apps/api` | Passed, 87 source files |
| Scoped mypy on four new security test files and four schema/migration/browser/verifier scripts | Passed, 8 files |
| Full Python Ruff lint / scoped formatting | Passed after final formatting; final drift/whitespace checks recorded at completion |
| OpenAPI/schema generation and `--check` | Passed |
| Read-only Riverside verifier | **38 GET checks passed; 30 protected files unchanged** |

Disclosure integration selectors (each on `tests/test_secure_disclosure_integration.py`):

```text
-k "policy or inventory_handles or whitespace or json_escaped or detectable_phone or revoked_public or withdrawal or review_reason or sensitive_operational or incomplete_pdf"
  -> 26 passed
-k "approved_whole or unreviewed_sensitive or invalid_redaction or redaction_approval or stale_revoked"
  -> 19 passed
-k "(postapproval or sibling or contaminated or protected_operational or api_verification or api_verifier or missing_disclosure) and not policy"
  -> 18 passed
-k "decimal_financial or configured_signing"
  -> 4 added cases passed (executed with the scalar-legacy test: 5 passed)
-k "word_boundaries or supersession_cannot"
  -> 2 added cases passed
```

The latter two long remainder batches and legacy run used a temporary pytest API
ledger runner under the approved temp directory. It executed the exact arguments,
recorded every setup/call/teardown, exit code and final summary; it did not patch
tests or application code. Evidence names: `secure-final-integration-a`,
`secure-final-integration-b`, `secure-final-regressions` (`.log/.status.json/
.progress.jsonl`). Earlier interrupted/timed-out partial runs were not counted as
completed verification.

The legacy command was:

```text
-m pytest -q tests/test_phase11_export.py tests/test_phase12_signed_export.py tests/test_phase12_canonical.py tests/test_p1_review_integrity.py tests/test_phase10_review.py tests/test_phase12_ops.py --tb=short --show-capture=no --durations=5
```

Its nine failures were two positive-flow resource failures, a decimal-money phone
false positive, five old assertions inspecting v1 freeze fields, and one removed
private v1 citation helper. Repairs retained the negative/atomic/concurrency gates:
v2 tests inspect the immutable sidecar's review binding IDs, malformed computations
still block through current review gates, and financial decimals do not become
phones. Targeted reruns: detect flow **1 passed**; expiry flow **1 passed**;
canonical core plus all three freeze and two concurrency cases **6 passed**;
scalar-legacy plus four new policy/secret cases **5 passed**. All nine formerly
failing nodes passed. The entire 89-case command was not repeated after these
focused fixes; this is not a claimed single clean full-backend/Phase12 release run.

A supplementary strict mypy expansion to the legacy
`tests/test_p1_review_integrity.py` reported **127 fixture-typing diagnostics**.
Shadow-file comparison with the c52fc8c checkpoint's test/export modules produced
the same 127 diagnostics and **zero new diagnostic messages**. This older fixture
typing debt is outside the configured application check; it was not suppressed
or broadly refactored. The configured 87-file check and new eight-file scope pass.

One browser attempt under concurrent test load exceeded the initial 8-second wall
projection budget. The budget was calibrated to 30 seconds wall/8 seconds CPU,
retaining row/JSON/render/archive bounds; the final two journeys passed. The
earlier missing recipient-upload control is implemented and tested. Existing
dependency deprecation notices and the expected jsdom canvas-negative diagnostic
remain; no skipped security test is presented as passing.

Passing browser artifacts:
`C:\Users\Venuvikaas V\AppData\Local\Temp\opencode\secure-export-browser-zt71byx4`.
API/Next/Playwright owned processes were stopped, teardown errors were empty and
ports 3000/8000 were free. No production keys were generated or persisted.

## Riverside and remaining risks

Before/after inventory digests match exactly:

| Protected root | Files | Inventory SHA-256 |
|---|---:|---|
| `var/local/civictrace.db` | 1 | `f932ac2360da8d7c8cd1d72dfc791c5dcd3c37465b7be788a5f30f9350ca5b03` |
| `var/local/store` | 23 | `76e4689fab3b4a41c02d7dd2936ddf24ddb52c2064706fadd91590dc9b7d2b21` |
| `var/local/investigation-demo/state.json` | 1 | `cca57c9484e569d0336bc3b62a95117161922b43a8370e9491e67ac6920a6c5e` |
| `fixtures/demo/riverside-2024/generated` | 5 | `c32dc997230153e39604579970c71fb593e084f7bf38b1b7dc212560c7a9f4c2` |

These inventory hashes include relative paths/content digests, not plain file
hashes. Riverside retains five native PDFs, six pages, 123 regions, five tables/
97 cells, nine proposed links and five provisional computations. There are no
human challenge approvals or exports, and no P1/disclosure migrations were applied.
No original PDF, processing output, demo state, redaction or signing event was
manufactured for Riverside.

Remaining limits: Windows lacks strong kernel/memory/network confinement; supported
PDF text is ASCII/Latin-1 and other glyphs fail closed; PostgreSQL runtime/RLS and
POSIX resource execution were not performed; least-privilege database/operator,
secret-manager and external trust/revocation distribution remain deployment duties.
Full processing/model payloads and details are excluded by the disclosure profile;
disclosed computation version/run references and original hashes remain. Heuristics
do not discover arbitrary unknown sensitive data/encodings. Offline verification
does not learn later case disputes or package withdrawals. The existing Next.js
advisory and unrelated full-repository lint debt remain unresolved. No ML evaluation
was run because no model/retrieval behavior changed. Broader release certification
is not implied. The supplemental legacy-test typing debt above also remains.

## Exact changed files

```text
apps/api/readiness.py
apps/api/routers_export.py
apps/web/app/cases/[id]/export/page.test.tsx
apps/web/app/cases/[id]/export/page.tsx
apps/web/e2e/secure-export/README.md
apps/web/e2e/secure-export/disclosure.journey.ts
apps/web/playwright.secure-export.config.ts
civictrace/application/disclosure.py
civictrace/application/disclosure_snapshot.py
civictrace/application/export.py
civictrace/domain/export_pkg.py
civictrace/domain/package_contract.py
civictrace/domain/package_integrity.py
civictrace/infrastructure/models_disclosure.py
civictrace/infrastructure/report_renderer.py
civictrace/infrastructure/report_worker.py
docs/adr/024-secure-disclosure-export.md
docs/disclosure-content-inventory-v2.md
docs/secure-disclosure-export-verification.md
docs/threat-model/threat-model.md
docs/traceability.md
migrations/versions/0014_secure_disclosure.py
packages/api-client/openapi.json
packages/schemas/disclosure-v2.schema.json
scripts/demo.py
scripts/export_disclosure_schema.py
scripts/local_dev.py
scripts/migrate_secure_disclosure.py
scripts/secure_export_browser.py
scripts/verify_package.py
tests/test_p1_review_integrity.py
tests/test_phase11_export.py
tests/test_phase12_canonical.py
tests/test_phase12_signed_export.py
tests/test_secure_disclosure_integration.py
tests/test_secure_disclosure_migration.py
tests/test_secure_package_integrity.py
tests/test_secure_report_renderer.py
```
