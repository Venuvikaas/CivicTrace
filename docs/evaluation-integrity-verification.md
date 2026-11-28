# P3 evaluation integrity — verified deterministic baseline

Date: 10 November 2026. Parent 63f2a5f; branch p3/evaluation-integrity.
Implementation and self-review under the Sol handoff; no independent certification.

## Result and evidence

The older computation-gate and auto-OCR failures were reproduced in an isolated
59ef249 checkout before repair. The harness now resolves exact gold handles,
checks value/unit/currency equivalence, records current public visual/control
proofs and requires complete typed outputs. It actually calls computation replay
and compares all three digests plus the match/code-drift facts. Gold data is never
mutated. The former digest-presence shortcut is removed.

The former hardcoded cross-case zero is replaced by a measured same-target positive
control and an unauthorized foreign-case request. An incomplete observation is
unmeasured and fails the gate; an accepted foreign reference counts as a failed
negative probe. The existing baseline thresholds are unchanged.

Explicit, digest-pinned unsafe synthetic mode is limited to the frozen dev corpus.
It cannot execute the locked test split. The in-memory/filesystem test/fake harness
does not consume runtime identity/store/database configuration. Requested OCR is
distinct from the effective heuristic processor profile; no unsupported auto OCR,
model inference or OS isolation is implied by a configuration label.

Executed results:

- Focused real-command and injected replay/proof/scope faults plus CLI end-to-end:
  **8 passed**, zero failures/errors/skips, 52.00 seconds (before the final strict
  boolean/integer output check was added).
- Final affected retrieval, provider, semantic, evaluation/gate and fault suite:
  **157 passed**, zero failures/errors/skips, **267.91 seconds**. This includes all
  previously failing evaluation tests and eight integrity checks. A nonempty digest
  with a wrong replay value scores equality zero; missing review proof scores zero;
  a wrong gold target/value is rejected; an accepted foreign target reports one
  failed negative probe; integer 1 cannot satisfy a gold boolean true. The unsafe
  held-out refusal preserves the before/after dataset file inventory.
- Ruff over application/API/scripts/tests/migrations and evals/runner.py, strict
  mypy (103 application/API/evaluator files), OpenAPI and whitespace checks passed.
  All **30 Riverside files** remain hash-identical with no SQLite companions.
  Gold datasets, gate thresholds, release ledger and frozen migrations were not
  changed. No official held-out test split was executed.

Evidence: chat work evaluation-integrity-focused.xml, evaluation-regression-final.xml,
the earlier reproduction reports and the final clean-checkpoint dev CLI reports.
Selections overlap. A final CLI run after committing records the actual checkpoint
SHA; user-facing outputs receive its summary and a concise progress report.

## Next stage / limits

The deterministic baseline is ready for actual model comparison. Local read-only
inventory found 15.7 GiB system memory, an NVIDIA RTX 5060 Laptop GPU with 8151 MiB
reported VRAM, driver 610.60 and about 463 GiB free disk. Torch, Transformers and
Sentence Transformers are absent from the project environment. The next stage
will use an isolated runtime/cache and pinned public embedding/reranker artifacts,
then run offline dev benchmarks under the existing promotion policy. No model has
been downloaded, activated or promoted by this checkpoint.

This is local synthetic baseline evidence, not real-model quality, production
latency, Linux containment, live IdP/Redis/TLS, deployment/PITR/S3/KMS or independent
security acceptance. The earlier 516-check PostgreSQL gate remains the executed
database acceptance record; this evaluator-only stage does not claim a fresh SQL
gate. Riverside was not migrated, processed, reviewed or exported. No remote push,
shared merge or deployment occurred.
