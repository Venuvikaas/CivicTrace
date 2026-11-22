# Release approval status — 22 November 2026

**Local implementation review: APPROVED. Production release: HOLD.** The user-
authorized independent GPT-6.2 Astra reviewer approved the security repair commit
`a999ebb34dd7bb8ac148eefbc27fdfc94683357d` and the focused follow-up
`90c7d1ecb071bda9ca2c935eda9693b0a8b595ba` by read-only exact-commit inspection.
All actionable findings raised in that review are closed in the reviewed code.
This approval covers local implementation, not infrastructure, residual vulnerability
risk acceptance, human evidence judgment, or permission to publish CivicTrace.

**Hosted CI: all seven jobs passed** on the reviewed follow-up commit. [Observed run #55](https://github.com/Venuvikaas/CivicTrace/actions/runs/44997158791) includes check, security, deploy, e2e-live, demo, web and rls. The general Python suite reports **1,383 passed and 622 skipped** (zero failures); skipped tests grant no acceptance for their external boundaries. The legacy RLS job is not a substitute for the historical full tenant-contract fixture.

[Machine-readable decision](release-approval-2026-11-22/approval-decision.json), [independent review](release-approval-2026-11-22/independent-review.json), [CI result](release-approval-2026-11-22/hosted-ci.json).

## Repairs and evidence

- AES-GCM session records now require a 12-byte IV and the full 16-byte tag, with
  an explicit expected tag length for encryption and decryption. Six real tests
  reproduced truncated-tag acceptance before the repair. All 66 affected auth
  tests, lint and typecheck pass.
- The earlier HIGH package-only image-report false pass is closed. Existing JSON
  is inventory-only; image vulnerability clearance requires fresh pinned scanner/
  archive/layer/advisory acquisition. No old report can grant clearance.
- Semgrep uses the pinned 1,074-rule upstream policy and verifies its SHA-256 and
  rule inventory, 13 critical source paths, five distinct frozen SQL findings,
  and a separate known GCM detection control. Unknown findings, missing coverage,
  stale receipts and unexplained errors fail. The nine expiring hash-bound raw
  Helm parser diagnostics cover Go templates before rendering; Helm lint/template
  checks rendering and syntax. Rendered-manifest security is a separate open gate.
- Source Trivy uses a fresh private cache/HOME, explicit vulnerability and secret
  scanning, no inherited filtering/configuration/ignore/VEX settings, exact web
  lockfile package coverage and a real inert vulnerable-manifest detection control.
  The actual source scan reports zero blocking findings. Python has no source
  dependency lockfile; its image dependency gate remains separately required.
- Gitleaks scans complete ancestry. Its allowances cover verified public resource
  identifiers/hash/type values and the exact all-zero/all-X upstream webhook
  placeholder. One immutable commit/file/rule/line fingerprint recognizes the
  upstream private-key detection regex, with no key bytes present. It excludes
  no whole commit or file. New inert credential, private-key and webhook samples
  at the same policy path remain detectable. No usable key or credential was made.
- The CI fixture applies real ordered PostgreSQL migrations, uses separate runtime
  and identity roles, retains its bound API socket through Uvicorn descriptor
  handoff, disables system Unix sockets, and starts a fresh web listener without
  reusing a server. Browser processes receive no database credentials. Privileged
  legacy Compose writes are explicitly tested as refused. This is not positive
  production Compose acceptance.
- Both synthetic demos pass. Their standalone verifier must return the untrusted
  signer result without an external policy; CI no longer treats that correct
  refusal as a failure or silently grants signer trust.

Focused verification: 38 Python image/source-gate regressions, 66 auth tests,
four PDF lifecycle tests, and 34 actual rebuilt-image HTTPS/browser/container
checks pass. Repository Ruff/format, application/helper mypy, frozen migration
checks and OpenAPI consistency pass. Expensive historical containment, physical
recovery and model evaluation suites were not repeated without a changed target.

## Actual image-security outcome

The rebuilt web image is
`sha256:5a1ab7585c08685466bd2188d7bb5c5d46d8db7365a67614d0b7839bfb45b602`.
Its real 34-case local acceptance matrix passes. Fresh pinned vulnerability
acquisition retains **38 HIGH/CRITICAL package records** and correctly exits 1.
The other three image identities are unchanged from the previous fresh scans:
processor 101, PostgreSQL fixture 117, Redis 38. The total remains **294 package-
image records across 39 unique CVEs**. No filter, severity downgrade or risk
exception was used to turn these gates green. No fixes are advertised for these
records in the pinned advisory snapshot; that is not an exemption.

The separate reviewer confirms that Debian's packaging note supports component-
specific non-applicability for the four bookworm zlib1g MiniZip records. This is
not a blanket approval for bundled native libraries. The remaining findings,
including SQLite and PostgreSQL's linked libxml2, still need remediation or a
formal scoped disposition. The complete earlier vendor triage and raw records
remain preserved in the [security review](security-review-2026-11-22.md).

## Release-candidate acceptance checklist

| Gate | Current acceptance | Required evidence before production approval |
|---|---|---|
| Local source repair and independent implementation review | APPROVED for the two code commits above | Preserve exact source/image bindings, measured results and this scoped review. |
| Hosted CI | See recorded CI status above | All required jobs must pass on the reviewed implementation; a skipped or cancelled job is not a pass. |
| Residual image vulnerabilities | HOLD | Reviewed patched/replacement bases or specific independent dispositions and authorized risk acceptance for the retained records. Refresh scans against trusted current advisory data. |
| Intended Linux deployment-host containment | UNVERIFIED | Actual authorized target: non-root execution, read-only root filesystem, dropped capabilities, no-new-privileges, seccomp, CPU/memory/PID limits, restricted mounts/egress and runtime/image identity; include a hostile supervisor hard-crash test proving that the parser container and descendant processes are reaped. Local WSL fixtures prove only their recorded target. |
| Real PostgreSQL | UNVERIFIED | Real migration contract 16, non-owner/non-superuser/non-bypass runtime role, separate identity/maintenance/migrator responsibilities, verified TLS, durable storage, tenant isolation and controlled operational access. Do not point a fixture helper at a shared database. |
| Real Redis | UNVERIFIED | Authorized broker and session services, verified TLS, authentication/least-privilege ACLs, network restriction, queue/session separation, expiry and outage/retry behavior. Local TLS fixtures are not production service proof. |
| Provider-neutral OIDC | LOCAL FIXTURE ONLY | Registered real issuer/client/audience, exact HTTPS callback/logout configuration, approved scopes, discovery/JWKS and key rollover, real browser/API token binding, logout/session expiry and negative identity tests. |
| TLS, sessions and production secrets | UNVERIFIED | Trusted certificates and hostname verification, secure cookies/proxy configuration, server-side TLS Redis sessions, securely provisioned 32-byte encryption key/client secrets, rotation and restricted secret references. No secrets in chat, Git, logs or process arguments. |
| Backup/PITR and object recovery | UNVERIFIED OFF-HOST | Approved independent failure-domain base backup/WAL/object retention and a disposable restore target; demonstrate a chosen recovery point, consistent objects, permissions, **measured RPO and RTO**, and evidence that both meet the operator-approved recovery objectives. Local physical recovery is not off-host disaster proof. |
| Signing-key and KMS recovery | UNVERIFIED | Operator-owned key/KMS policy, authorization separation, rotation/revocation and independently rehearsed recovery. Synthetic demo keys are not release signers. |
| Rendered deployment configuration | SYNTAX CHECKED; SECURITY OPEN | Review the actual rendered environment, networking, mounts, service accounts, secrets, policies and workload controls for the intended target. |
| Artifact signing and human release authority | NOT RECORDED | Approved publisher/registry/signer and independently reviewable provenance/SBOM/scan bindings, plus the authorized human's explicit release decision after all gates. No AI approval substitutes for that authority. |

## Prerequisites for the next verification session

For local work, retain the Ubuntu-24.04 WSL2 checkout/venv at
`/home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace`, its existing
rootless runtime and browser environment scripts, the pinned local image archives,
verified scanner binary and advisory record under
`/home/venuvikaas/civictrace-image-security-20261122`, and the browser-runtime
manifest under `/home/venuvikaas/civictrace-packaged-web-acceptance-20261121`.
Use a new private scan-output/cache directory and independently pinned input
hashes. The advisory snapshot must be no older than 72 hours. Existing browser
fixture certificates expire **23 November 2026 at 18:43:57 IST**; recreate a fresh
owned fixture when expired, without disabling TLS verification. No WSL/Podman or
system service installation is required. All owned fixtures are stopped.

To verify the production-facing gates, an operator must first identify an
authorized Linux/staging target, disposable PostgreSQL/Redis resources, registered
OIDC issuer/client/HTTPS callback and trusted CA endpoints, secure secret references,
approved off-host backup/WAL/object locations, disposable recovery target, and the
independent security/release owners. The user currently authorizes local fixtures;
those resources and real-data actions have not been created, supplied or approved
by this report. Never invent infrastructure credentials or request secret values
in chat.

The original Windows checkout remains clean on
`p3/deployment-readiness-handoff` at
`aa221bf6b42c3eb1ea4144978cca7bcd9dd95569`. All 30 protected Riverside files
are unchanged and have no SQLite companions. No real evidence processing,
approval/export, model promotion, main merge, cloud creation, production database
change, deployment or publication occurred.

The implementation CI and independent approvals apply to `90c7d1ecb071bda9ca2c935eda9693b0a8b595ba`. The subsequent documentation-only checkpoint preserves that tested implementation and adds this handoff/evidence. Its full CI is not rerun under the instruction to avoid repeated expensive suites; it is not presented as a new passing CI run, and no required-check waiver or merge approval is granted.
