# P1 frontend lint — setup and verification

## Result

ESLint is installed/configured and P1's frontend scope passes with **0 errors and
0 warnings**, including `--max-warnings=0`. Repository-wide `npm run lint` now
executes, but exits 1 with **16 pre-existing errors and 10 warnings** outside P1's
modified frontend files. This is not a claim that full-project lint is green.

Model role: selected GPT-6.1 Sol localized tooling/implementation workflow.
Requirements: close the missing-tooling verification gap for ADR 023 without
changing evidence, review, authorization or PDF geometry contracts.

## Packages and configuration

Only two direct development dependencies were added, pinned exactly:

| Package | Version | Reason |
|---|---|---|
| `eslint` | `9.39.5` | Latest registry-reported ESLint 9 patch; compatible with the existing Next 16 preset's plugin peer ranges |
| `eslint-config-next` | `16.0.0` | Matches installed Next.js exactly; supplies flat Core Web Vitals and TypeScript presets |

Installed from `apps/web` using `npm install --ignore-scripts`. npm reported 306
added packages and one changed package. The lockfile comparison against `HEAD`
found only one existing package version change: shared browser data `caniuse-lite`
`1.0.30001810` → `1.0.30001820`, required by the newly introduced Browserslist
dependency (`^1.0.30001819`). Other lockfile changes add the lint dependency tree
or update shared dependency/peer metadata.

Next.js remains `16.0.0`, React/React DOM `19.0.0`, TypeScript `5.9.2`, Vitest
`2.1.0`. No `--force`, legacy-peer-deps or audit fix was used. npm flags ESLint 9
as out of support; the resolved `eslint-plugin-import` peer range supports through
9, so moving to ESLint 10 is not silently forced into this pinned Next setup.
The existing application security advisory remains a separate task.

`apps/web/eslint.config.mjs` composes the two official flat presets, without
globally weakening rules or excluding application/test source. `npm run lint`
remains `eslint .`.

Global ignores cover dependency/build output, generated Next types, coverage,
Playwright reports/results, fixtures, local runtime/cache/database paths, env
files, secret directories and key files. ESLint's own `isPathIgnored` API was
checked against **24 representative paths**, all ignored; no excluded files had
to be created. Refs, Rules of Hooks and set-state-in-effect remain severity 2 in
the resolved configuration.

## Behavior-preserving P1 adjustments

- `EvidenceValueVerification` updates its latest-callback ref in a committed
  effect, before the fetch/refresh effects, rather than writing it during render.
  Callback identity changes do not refetch or clear a selected verification.
- One regression test checks newly committed selection/availability callbacks,
  no callback-only refetch/reset, and use of the new callbacks on explicit refresh.
- Six line-specific `react-hooks/set-state-in-effect` exceptions explain existing
  intentional resets: queue loading, readiness, source-picker error/choices,
  reconciliation prior-path data, and verification proof/availability. Five
  flagged locations already existed at `HEAD`; one is in the P1 verification
  component. The resets remain synchronous so prior-scope data/authority is not
  retained while an abortable or sequence-guarded async request runs. No dummy
  timeout/microtask or state-flow refactor was added merely to satisfy the rule.

All six exceptions are local comments with reasons, not configuration-wide rule
disables. API paths/DTOs, explicit human verification/selection, current/stale
handling, review quorum/freshness and abort/late-response guards are retained.
PDF viewer/render/coordinate implementation files are untouched by this task.

## Pre-existing violations

Before P1-local fixes, the official presets reported **23 errors / 10 warnings**.
Each finding was compared with the same ESLint rules applied via `lintText` to
`git show HEAD:<path>` at `9dcff5858efc49296db5381ef94c40620993858c`, without
changing checkout files. Rule ID, diagnostic header and corresponding source line
were matched, accounting for duplicate diagnostics and shifted line numbers.
That identified **31 pre-existing findings** and **2 P1-introduced findings**.
After the adjustments, all **26 remaining findings** match `HEAD`; none is new.

Paths below are relative to `apps/web`:

| File | Errors | Warnings | Rules |
|---|---:|---:|---|
| `app/cases/page.tsx` | 1 | 0 | set-state-in-effect |
| `app/cases/[id]/ai/page.tsx` | 1 | 1 | set-state-in-effect, exhaustive-deps |
| `app/cases/[id]/claims/page.tsx` | 1 | 0 | set-state-in-effect |
| `app/cases/[id]/export/page.tsx` | 1 | 2 | set-state-in-effect, exhaustive-deps, no-unused-vars |
| `app/cases/[id]/page.tsx` | 2 | 0 | set-state-in-effect, no-unescaped-entities |
| `app/cases/[id]/search/page.test.tsx` | 0 | 4 | no-unused-vars |
| `app/cases/[id]/sources/page.tsx` | 1 | 0 | set-state-in-effect |
| `app/cases/[id]/timeline/page.test.tsx` | 0 | 1 | no-unused-vars |
| `app/cases/[id]/upload/page.test.tsx` | 0 | 1 | no-unused-vars |
| `app/page.tsx` | 2 | 0 | no-html-link-for-pages (preset reports the same anchor twice) |
| `components/viewer/DocumentViewer.tsx` | 2 | 0 | set-state-in-effect |
| `components/viewer/usePdfDocument.ts` | 1 | 0 | set-state-in-effect |
| `e2e/investigation/investigation.spec.ts` | 1 | 0 | no-explicit-any |
| `e2e/live/setup.ts` | 0 | 1 | unused no-console disable directive |
| `lib/ai-availability.tsx` | 1 | 0 | set-state-in-effect |
| `lib/app-shell.tsx` | 1 | 0 | no-html-link-for-pages |
| `lib/workspace-context.tsx` | 1 | 0 | set-state-in-effect |
| **Total** | **16** | **10** | |

These remain visible under the unchanged full-project lint script. Unrelated
components and PDF lifecycle/geometry code were not refactored for a green exit.

## Commands and evidence

From `apps/web`:

```powershell
npm run lint
# Executed, exit 1: 16 pre-existing errors, 10 warnings across 87 linted files.

$p1Files = @(
  "app/cases/[id]/challenge/page.tsx",
  "app/cases/[id]/challenge/page.test.tsx",
  "app/cases/[id]/claims/[claimId]/page.tsx",
  "app/cases/[id]/claims/[claimId]/page.test.tsx",
  "app/cases/[id]/reconcile/page.tsx",
  "app/cases/[id]/reconcile/page.test.tsx",
  "components/EvidenceValueVerification.tsx",
  "components/EvidenceValueVerification.test.tsx",
  "components/ExactControlSelection.tsx",
  "components/ExactControlSelection.test.tsx",
  "components/ReviewMaterialStatus.tsx",
  "e2e/p1/integrity.journey.ts",
  "playwright.p1.config.ts",
  "eslint.config.mjs"
)
npx --no-install eslint @p1Files --max-warnings=0
# Passed, exit 0: all 14 P1/config source files, 0 errors, 0 warnings.

npm run typecheck -- --incremental false
# Passed, exit 0.

npm test -- --pool=forks --poolOptions.forks.singleFork
# Passed: 196 tests in 25 files, including the new callback regression.

npm ls --depth=0
# Passed: exact added tooling and unchanged application framework versions.
```

The unit run includes verification request/response handling, evidence selection,
stale/foreign proof rejection, exact control roles, current review readiness/quorum,
API behavior, late-response isolation and PDF viewer coordinate/zoom/rotation
tests. There were no backend, schema, migration or domain-state changes in this
lint follow-up. Backend/model/evaluation suites were not rerun for tooling edits.

Final checks: `git diff --check` passed; the final changed-file list was inspected
and the index remains empty on `p1/evidence-review-integrity`. No local
database/fixture/runtime data is part of this change. No commit, push, merge or
deployment is included. The outstanding full-project lint debt above is still a
blocker to calling the repository-wide lint gate green.

## Files changed in this follow-up

```text
apps/web/package.json
apps/web/package-lock.json
apps/web/eslint.config.mjs
apps/web/components/EvidenceValueVerification.tsx
apps/web/components/EvidenceValueVerification.test.tsx
apps/web/app/cases/[id]/challenge/page.tsx
apps/web/app/cases/[id]/claims/[claimId]/page.tsx
apps/web/app/cases/[id]/reconcile/page.tsx
docs/p1-evidence-review-integrity.md
docs/p1-frontend-lint-verification.md
```

The branch also retains the pre-existing uncommitted P1 implementation. The list
above describes only this follow-up, not all dirty paths in that implementation.
