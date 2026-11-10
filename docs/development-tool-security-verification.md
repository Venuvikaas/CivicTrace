# Development dependency security verification

10 November 2026; parent 3f9966c; branch p3/development-tool-security.
Implementation and self-review under the Sol handoff, without independent security
certification. This stage changes only frontend development dependency selection
and the corresponding lockfile, plus verification documentation.

## Problem and resulting dependency graph

The refreshed starting full npm audit reported 14 vulnerable dependency entries:
2 critical, 2 high and 10 moderate. These included the old Vitest 2.1.0 worker/mock
stack, Vite/esbuild, lint-parser minimatch and jsdom's Undici. They are development
dependencies; that distinction does not make the findings accepted.

The selected fixed profile is:

| Dependency | Verified selection | Reason |
|---|---|---|
| Vitest | 4.1.12 | First 4.x patch covering the current mock-registration advisory |
| Vite | 6.4.6 | Compatible patched 6.x test stack; no Vite 7/8 migration |
| @vitest/mocker | 4.1.12 | Matching patched runner dependency |
| minimatch under @typescript-eslint/typescript-estree | 11.0.5 | Scoped override for the glob-amplification finding |
| Undici | 8.12.4 | Compatible patched jsdom dependency |

The old tinypool and vite-node packages leave the installed graph. Vitest 4 requires
Vite >=6/Node >=20; the verified runtime is Node 24.20.0. Vitest 5 was not needed.
Primary sources: [Vitest mock-registration fix](https://github.com/advisories/GHSA-qxg6-89mg-rqv8),
[earlier redirect mock fix](https://github.com/advisories/GHSA-82fw-gwwq-j7x9),
[Vitest 4 migration requirements](https://v4.vitest.dev/guide/migration.html),
[minimatch finding](https://github.com/advisories/GHSA-g3hv-75wg-m249).

The initial Vite 6.4.4 candidate was rejected when a fresh audit exposed its own
query-deny bypass; 6.4.6 supersedes it. See the
[Vite advisory](https://github.com/advisories/GHSA-8g5g-mxqh-grgj). An old audit or
npm's partial 2.1.9 fix suggestion was not used as evidence of a fully fixed graph.

The minimatch override applies only below the lint parser, whose currently
published compatible family still selects minimatch 10. It does not replace older
CommonJS minimatch 3 consumers globally. The installed parser actually resolves
11.0.5, and complete lint/type checking verifies this compatibility on the recorded
runtime. Revisit the override when the upstream parser declares a patched range;
do not remove it without an audit and full lint check.

## Executed results

- Clean npm ci --ignore-scripts passed against the exact new lockfile. The managed
  node_modules target was verified before reinstalling. No dependency lifecycle
  script or npm audit fix --force was used.
- **Full npm audit: zero vulnerabilities**, all severities zero. The separate
  **production-only audit is also zero**, against the live registry catalog at
  this checkpoint. All 79 production package path/version/resolution/integrity
  lock entries match the recorded before inventory. Production dependency
  declarations, Next 16.4.6, React, browser authentication and PDF viewer code did
  not change in this stage.
- npm ls --all completed without dependency-resolution problems. The retired
  tinypool/vite-node entries are absent. Current registry metadata and actual
  installed versions were both inspected; advisory absence is scoped to npm's
  current catalog, not an independent security certification.
- **Strict full frontend lint: zero errors/warnings** with --max-warnings=0;
  TypeScript --noEmit passed. **350 tests passed**, 35 files, **8.58 seconds**
  after the clean install; no assertion, test selection or configuration was
  weakened for the new runner. Production build/standalone packaging passed.
- Chromium against the rebuilt packaged start.cjs passed **22 presentation browser
  journeys**, with one existing explicit unconfigured local-AI profile skip.
  SSR/storage-only workspace selection, reload and switch passed with zero
  hydration/page errors. Owned server/browser processes stopped; ports were free.
- Protected Riverside inventory: all 30 files remain unchanged, with no SQLite
  companions. No backend/migration/dataset/gate/default-model changes, real data
  processing, review, export, remote push, shared merge or deployment occurred.

Evidence: chat work frontend-audit-current.json (before), frontend-audit-verified.json,
frontend-audit-production-verified.json, dev-security-graph-verification.json,
dev-security-clean-install.log, dev-security-installed-tree.json,
dev-security-tests-final.log, dev-security-build.log,
dev-security-production-verified/results.json and hydration-results.json.
The earlier 14-entry and intermediate one-entry findings are superseded for the
current installed graph. The preceding frontend lifecycle and real native-PDF
acceptance records remain separate; backend/SQL gates were not unnecessarily rerun
for a development-only package change.

## Remaining acceptance

The next stage is the deployment-readiness handoff. Real OIDC/session Redis/TLS,
broker outage/worker recovery against actual Redis, Linux's 27 executed containment
passes, production recovery/key infrastructure and independent review are still
open. Local GPU retrieval models remain measured and unpromoted. A clean npm graph,
presentation browser suite or fake identity is not production sign-in/deployment
acceptance; no official held-out split was executed.
