# CivicTrace — Next.js security upgrade

Verified on 10 November 2026 in `C:\Users\Venuvikaas V\Desktop\Projects\CivicTrace`.

## Result

Next.js and `eslint-config-next` are pinned to **16.4.6**, upgraded from 16.0.0.
The production build, transport checks, unit tests, current P1 integration journey,
and repaired browser regressions pass. Production dependency auditing reports
**zero known vulnerabilities**. This is a framework-upgrade checkpoint, not full
production/security acceptance.

The work resumes the next milestone from the ChatGPT conversation **Research UI
Vibecoding**. The two pending Linux-acceptance documents were preserved in local
commit `c04dfd4` on `p1/processing-isolation-linux-acceptance`. Upgrade work is on
`p1/nextjs-security-upgrade`, based on that checkpoint and the existing isolation
implementation `a39719aad010a38cf2dc69f43d9127744d2a6ca8`.

Model role: Codex implementation and self-review under the existing Sol milestone
handoff. No independent Kimi/Gemini review or security certification is claimed.

## Version choice and changes

The [3 November response-forwarding advisory](https://github.com/vercel/next.js/security/advisories/GHSA-pc58-hwjq-p385)
and [Edge-cookie advisory](https://github.com/vercel/next.js/security/advisories/GHSA-f3mh-rxg3-f5g2)
identify 16.4.5 as patched. The final choice is the subsequent
[16.4.6 release](https://github.com/vercel/next.js/releases/tag/v16.4.6), which also
resolves the audited PostCSS dependency to 8.5.23. The earlier
[October security update](https://nextjs.org/blog/nextjs-security-update-october-14-2026)
also explains the upstream image-processing fixes.

The lockfile updates the matching Next environment/compiler/plugin packages,
PostCSS to 8.5.23, Sharp to 0.35.5 and SWC helpers to 0.5.23, including platform
variants. React/React DOM remain 19.0.0; TypeScript remains 5.9.2. `npm ls --depth=0`
passes without peer/dependency errors. Installation used exact versions and
`--ignore-scripts`; no forced audit fixes or dependency overrides were used.

The production transport verifier now checks gzip-decoded binary downloads,
safe response headers, and binary upload integrity in addition to authentication
header filtering and upstream denials. Application transport code is unchanged.

Six failing legacy browser tests were repaired by refreshing their synthetic
fixtures: current material/snapshot metadata, explicit durable-proof selection
and submitted IDs, empty provisional control/proof lists, required redaction
reasons, and v2 disclosure/signature/verifier responses. They now assert the
explicitly **untrusted signer** result. Shared fixtures are marked presentation-only;
they do not verify cryptography or authorize real commands. No application gate
was weakened, assertion removed, or new skip added.

`next dev` generated `apps/web/AGENTS.md`. Its origin was checked against the
installed Next generator, and its version-matched documentation pointer is kept
with this upgrade so later dev runs do not recreate an untracked file.

## Executed verification

| Check | Actual result |
|---|---|
| Frontend Vitest suite | **273 passed**, 26 files, zero failures/skips |
| Final TypeScript check | Passed, `tsc --noEmit --incremental false` |
| Production build | Passed with Next 16.4.6/Turbopack; static and dynamic routes generated |
| Production Chromium suite | **18 passed, 1 existing skip**, zero failures |
| SSR/hydration smoke | Passed; workspace selection, persistence, reload and switch; zero page/hydration errors |
| Current live P1 Chromium journey | **1 passed** against a new disposable SQLite/API/store |
| Production transport verifier | All five checks passed; owned services stopped |
| Strict scoped ESLint | Existing 19-file P1/transport scope and six updated browser files: zero findings |
| Full-project ESLint | **19 errors, 7 warnings**; findings exactly match the pre-upgrade baseline |
| Python transport verifier | Ruff check/format and mypy passed |
| Git whitespace check | Passed |
| Riverside preservation | All **30 files** matched before/after SHA-256 inventory; no SQLite companions |

The production browser suite covers the Case Ledger, source/PDF rendering and
overlay geometry, claim linking, challenge workflow, AI-unavailable behavior,
evidence tools, redaction/export presentation and access-denied behavior. Its
existing skipped test requires pinned local-AI weights. Stubbed journeys do not
establish real backend authorization or cryptographic correctness.

The live P1 journey uses actual generated native PDFs and HTTP/application
commands. It verifies explicit durable proofs, exact controls, replayable **60 m**
arithmetic, and rejected forged/provisional/incomplete-review actions. On Windows,
only its two newly generated PDF hashes were explicitly allowed through the
existing `unsafe-synthetic` compatibility profile. That process-local setting was
not written to application configuration. It provides no OS containment, OIDC,
PostgreSQL/RLS or production-deployment acceptance.

The initial production browser run recorded 12 passes, six failures and one skip.
The six failures exposed obsolete fixture contracts. After the fixture repairs,
the complete suite was rerun successfully as reported above. The initial hydration
smoke used an incorrectly capitalized locator; its corrected rerun passed.

## Dependency audit and remaining gates

| Audit | Critical | High | Moderate | Total |
|---|---:|---:|---:|---:|
| Full tree before | 3 | 4 | 11 | 18 |
| Full tree after | 2 | 2 | 11 | 15 |
| Production tree after | 0 | 0 | 0 | **0** |

The remaining 15 findings belong to the existing development-tool dependency tree,
including Vitest/Tinypool, Vite, Undici and the TypeScript-ESLint/Minimatch chain.
No newly affected package was introduced. These findings and the unchanged global
lint debt remain explicit follow-up work; the full release security gate is not green.

Linux containment acceptance remains deferred as requested in the referenced chat.
Its prior **27 skipped probes** have not been relabeled as passes or rerun here.
Production identity/deployment integration, transaction/concurrency/revocation
hardening and independent review remain outstanding. No model evaluation or broad
backend regression suite was rerun for this dependency/verification change.

## Scope and evidence

No database migration, API/schema change, domain-state change, Riverside processing,
human approval, real-case export, merge, push or deployment was performed. Existing
authorization, review, provenance and strict processing defaults are preserved.

Implementation paths: `apps/web/package.json`, `apps/web/package-lock.json`,
`apps/web/AGENTS.md`, `apps/web/e2e/current-contract.ts`, the five existing browser
specs, `scripts/verify_auth_transport.py`, this verification record and traceability.

Retained local evidence:

- Chat workspace `work/`: before/after audits, lockfile baseline, lint comparisons,
  protected inventories, and `production-browser-verified/results.json` plus
  `hydration-results.json`. The initial failing run is retained separately.
- Production transport: `%LOCALAPPDATA%\Temp\opencode\auth-transport-_dgqoh49`.
- Disposable live P1: `%LOCALAPPDATA%\Temp\opencode\p1-browser-8xx_o0no`.

The next development milestone is transaction, concurrency, revocation and audit
hardening. Development-tool vulnerabilities and global lint debt should also be
closed before accepting a production release.
