# Traceability (Phase 0)

One row per Product Specification requirement. No phase closes with an
unmapped in-scope requirement. Source: `CivicTrace_Revised_Product_Idea.md`.

| Req ID | Source § | Requirement | Phase/Task | Tests | Status |
|---|---|---|---|---|---|
| FND-01 | Exec §8 Ph0 | Reproducible repo boots, health endpoints, UI shell, CI | Phase 0 / tasks 1-4 | tests/test_api_health.py, test_phase0_contracts.py | done |
| FND-02 | Exec §8 Ph0 | Schema/version conventions, OpenAPI client, Problem Details | Phase 0 / task 3 | test_api_health.py (problem details), export_openapi --check | done |
| FND-03 | Exec §9 | Eval schema, gates, slice vocabulary, empty-dataset baseline | Phase 0 / task 5 | test_phase0_contracts.py, evals/runner.py | done |
| FND-04 | Exec §11 | Canonical fixture manifest, six placeholder docs, synthetic rights | Phase 0 / task 6 | test_phase0_contracts.py | done |
| FND-05 | Exec §4-10 | ADRs + threat-model skeleton + no-secret logging | Phase 0 / task 7 | test_logging_redaction.py | done |
| CASE-01 | Spec §7.1 | Case/claim/review model | Phase 1 (case shell), 4, 10 | tests/test_phase1_authz.py, test_phase1_cases_api.py, test_audit_chain.py, test_rls_postgres.py | done (case shell; claim states Phase 4/10) |
| CORP-01 | Spec §7.4 | Immutable source provenance | Phase 2 | tests/test_phase2_ingest.py | done |
| PROC-01 | Spec §7/S.1 | Sandboxed processing + diagnostics | Phase 3 | tests/test_phase3_processing.py | done |
| CLM-01 | Spec §7.2 | Typed claims, versions, templates, wording policy | Phase 4 | tests/test_phase4_claims.py | done |
| CLM-02 | Spec §7.3 | Coverage ledger + records requests + vocabulary | Phase 4 | tests/test_phase4_claims.py | done |
| CLM-03 | Spec §7.5 | Manual exact citations + confirm gates | Phase 4 | tests/test_phase4_claims.py | done |
| RET-01 | Spec §7.8 | Hybrid retrieval with diagnostics | Phase 5,6,12 | tests/test_phase5_retrieval.py, tests/test_phase6_semantic.py, evals/runner.py, evals/reports/fusion_canonical@v1_dev_*.json | done |
| CTRL-01 | Spec §7.6 | Amendment precedence / source control | Phase 7 | tests/test_phase7_control.py | done |
| REC-01 | Spec §7.7 | Deterministic reconciliation | Phase 8 | tests/test_phase8_reconcile.py | done |
| AI-01 | Spec §9 | Structured, cited, abstaining AI proposals + human accept | Phase 9,12 | tests/test_phase9_ai.py, evals/runner.py, evals/reports/adversarial_canonical@v1_dev_*.json | done |
| REV-01 | Spec §7.9 | Challenge/approval/corrections | Phase 10 | tests/test_phase10_review.py | done |
| EXP-01 | Spec §7.10 | Redacted reproducible export + offline verifier | Phase 11 | tests/test_phase11_export.py | done |
| E2E-01 | Exec §11-12 | Canonical E2E + hardening + release gate | Phase 12 | tests/test_phase12_canonical.py, tests/test_phase12_ops.py, scripts/demo.py, scripts/load_test.py, scripts/chaos_test.py, scripts/backup_restore_drill.py, docs/adr/019-phase12-release.md, docs/runbooks/operations.md | done |
