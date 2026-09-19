# ADR 019 — Phase 12 canonical E2E, hardening, and release gate

**Implementation decision:** Phase 12 closes the build with local,
deterministic drills instead of new product surface: `scripts/demo.py`
(one-command canonical workflow, core + ai profiles), `scripts/load_test.py`
(throughput/latency probe, p95 gates from `evals/gates.yaml`),
`scripts/chaos_test.py` (worker-kill cancel/rerun, idempotent re-finalize,
model-outage degradation, partial-OCR citability, export fail-closed) and
`scripts/backup_restore_drill.py` (backup, simulated loss, byte-identical
restore, re-verify). Small-N variants run in `tests/test_phase12_ops.py`;
full gates run via `make load-test / chaos-test / backup-restore-drill`.

**Implementation decision:** production PostgreSQL PITR, object
versioning/Object Lock, KMS-backed signing-key backup and Helm rollout are
operator procedures (see `docs/runbooks/operations.md`), not code in this
repo. The drill proves the portable equivalent: package hash stability plus
offline-verifier success across backup and restore.

**Implementation decision:** `make clean-room-demo` runs both demo profiles
sequentially; `make eval` now covers the full task list
(router,exact,lexical,table,ocr,layout,semantic,fusion,rerank,computation).
Release is gated on `make check`, `make test`, both demo profiles,
`make verify-package`, the three drills, `make security` and `make eval`
with zero critical findings and no required benchmark regression.
