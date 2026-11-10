# Frontend lifecycle and complete lint verification

10 November 2026; parent 1fef7ed; branch p3/frontend-lifecycle-lint.
Implementation and self-review under the Sol handoff, without independent security
certification. The recorded starting full lint result was 17 errors and 7 warnings.

## Behavior

Case/workspace page state is now owned by components keyed to their actual scope.
Switching case or workspace discards the old form/list/viewer state before a new
scope renders. Existing abort signals, sequence guards and async error handling
remain active. Initial network loads subscribe to asynchronous responses; event
refreshes own their loading/error updates. No delayed setter or disabled lint rule
is used to hide synchronous effect resets.

Workspace selection uses a provider-local external browser preference store with
useSyncExternalStore. Server rendering and initial hydration both gate dependent
pages before browser storage is read. Stored preference, explicit initial default,
in-memory fallback when storage fails, explicit clearing and cross-tab notifications
are covered. Clearing cannot resurrect an initial default. Selection is never an
authorization grant. See the primary React documentation for
[external stores and hydration](https://react.dev/reference/react/useSyncExternalStore)
and [state reset lifetimes](https://react.dev/learn/you-might-not-need-an-effect).

The viewer is keyed by workspace/source version; its page-region loader is keyed
by page. Obsolete region fetches abort without exposing old-page overlays. Each
PDF load owns its loading task and cleanup. A lazy import resolving after unmount
cannot create an orphan task; clearing bytes immediately clears busy/error state;
A-to-B-to-A switching cannot revive a destroyed document proxy. Scope reset happens
before commit, and completed async results still check cancellation.

Application navigation uses Next Link. Native API resources open in separate tabs.
Unused test arguments were replaced with typed mock signatures, retaining request
method/body assertions. A browser fixture's Secure CSRF cookie now follows the
configured baseURL host rather than assuming localhost. Production cookie, CSRF
and sign-out requirements are unchanged.

## Executed evidence

- **Full ESLint: zero errors, zero warnings**, with --max-warnings=0; no rule/config
  relaxation. TypeScript --noEmit passed.
- **350 frontend tests passed**, 35 files, 8.76 seconds in the final full run.
  Seven new checks cover PDF task ownership/bytes removal and browser preference
  storage/hydration/cleanup. Existing case/workspace stale-response, review/export,
  identity and viewer assertions remain passing.
- An isolated 1fef7ed checkout with the new PDF tests produced **2 failures and
  2 passes**: the old code created a task after unmount and kept loading=true after
  bytes removal. The application checkout remained on the repaired source.
- Production next build and standalone startup packaging passed. Chromium against
  the packaged start.cjs passed **22 presentation journeys**, with one existing
  explicitly unconfigured local-AI browser-profile skip. SSR/storage-only selection,
  reload and switch passed without hydration/page errors. API presentation fixtures
  are not real authentication, cryptography or backend acceptance.
- The separate live P1 journey passed against the real API and two newly generated,
  hash-pinned synthetic native PDFs: viewer geometry and region selection, explicit
  human input/control proofs, replayable 60 m and blocked incomplete/flagged review.
  The harness used a fresh database/store and stopped its owned process trees;
  ports 3000/8000 were free afterward. Its explicit unsafe synthetic profile does
  not prove Linux containment or production OCR.
- All 30 protected Riverside files remain hash-identical, without SQLite companions.
  Backend source/migrations, model settings, dataset labels/gates, package manifests
  and the lockfile were not changed in this stage. No real data processing, review,
  computation approval, export, remote push, shared merge or deployment occurred.

Evidence: chat work frontend-lint-before.json, frontend-lifecycle-tests-verified.log,
pdf-lifecycle-baseline.log, frontend-lifecycle-build.log,
frontend-lifecycle-production-verified/results.json and hydration-results.json,
frontend-lifecycle-live-p1.log and its retained disposable run directory.
The first production browser attempt's cookie-host fixture failure is superseded
by the complete passing rerun; sign-out was correctly disabled without its CSRF cookie.

## Next local stage and remaining acceptance

The refreshed npm audit records 14 development dependency entries (2 critical,
2 high, 10 moderate). They remain for the next bounded dependency remediation;
the lifecycle checkpoint does not claim a clean development dependency audit.
The production graph's earlier zero-advisory evidence remains separate.

Real IdP/Redis/TLS and deployment acceptance, 27 actual Linux containment passes,
production recovery/key infrastructure and independent review remain unaccepted.
Real retrieval model benchmarks are recorded in the previous checkpoint and remain
unpromoted. No official held-out release split was executed.
