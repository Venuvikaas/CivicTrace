# CivicTrace Cases

Claim-centric post-award evidence workbench for small public-interest investigation teams.

> **AI proposes evidence and structure. Deterministic software computes and enforces. Authorized humans judge and approve.**

See `CivicTrace_Revised_Product_Idea.md` (product intent, authoritative for scope)
and `EXECUTION.md` (build order and verification, authoritative for phases).

**Phase 0 status:** repository boots with health endpoints, empty UI shell, CI,
schema/version conventions, threat-model skeleton, and evaluable fixture manifest.
No cloud dependency for `make bootstrap && make dev && make test`.

## Quickstart

```bash
make bootstrap
make dev        # API :8000, web :3000
make check      # lint + typecheck + format check
make test       # unit
make test-integration  # needs compose services
make security   # trivy/semgrep/gitleaks (if installed, else warn)
```

## Repository layout

See `EXECUTION.md §5`. Modular monolith: `apps/api` (FastAPI) + `civictrace/`
(domain/application/infrastructure/modules/workers), `apps/web` (Next.js),
`packages/schemas`, `evals/`, `fixtures/canonical_case/`, `migrations/`,
`deploy/`, `docs/`.

## Product vocabulary

case, claim, evidence requirement, corpus coverage, evidence link, evidence role,
controlling source, superseded source, reconciliation, alternative explanation,
challenge, review decision, correction, retraction, export package, audit event.
Never render “not present in the collected corpus” as “missing”/“does not exist”
in consequential UI or exports.
