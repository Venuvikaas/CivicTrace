# Contributing

Phase 0. Agent operating protocol (`EXECUTION.md §1`) applies to every change:

1. One phase at a time; smallest coherent vertical slice.
2. Tests for every new behavior; fix failures, never weaken tests silently.
3. `make check && make test` before pushing.
4. Update OpenAPI client, ADRs, traceability, threat model when behavior changes.
5. No secrets in code/logs; SOPS for deployment config.

## Dependency policy

Versions pinned in lockfiles (`uv.lock`, `pnpm-lock.yaml`) after compatibility
verification. Patch advances only via dependency PRs + full regression.
“Current”/floating model aliases forbidden; persist exact model revision/digest.
