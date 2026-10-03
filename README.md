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

## Release

A release candidate binds one mint point:

```bash
make release-manifest  # needs build/canonical.zip from make demo
```

`build/release-manifest.json` records the git SHA, the demo package hash
(plus its verify verdict), the canonical fixture manifest hash, eval report
hashes, the Helm chart version, and any explicitly passed container tags.
Anything absent is recorded as absent, never fabricated; the manifest is
unsigned (a signer appends a signature out of band). Generation refuses a
dirty working tree, so the SHA binding is only ever minted from a clean
checkout. `generated_at` timestamps the mint, so two manifests minted from
the same tree differ in bytes; reproducibility lives in the bound artifact
hashes, not in the manifest bytes.

What a release may truthfully claim is listed under "Release claims
(demo-validated only)" in `docs/traceability.md`. In particular: no
production deployment, no real model inference, no measured production
load, and no passed held-out evaluation may be claimed from this
repository's automated evidence alone. CI defines demo, deploy
(helm lint/template + compose boot + DB-aware probe), live-E2E, and nightly
drill jobs, but none has executed in Actions yet; executed evidence to date
is local only.
