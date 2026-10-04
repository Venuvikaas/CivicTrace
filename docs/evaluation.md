# Evaluation Guide (EXECUTION.md §9)

## Quick start

```bash
make eval              # canonical@v1 dev split, all tasks, CI mode
make eval-data         # verify dataset reproducibility (--check)
make eval-release      # locked test split (one run per release)
```

Direct invocation:

```bash
python evals/runner.py --dataset canonical@v1 --split dev --mode ci \
    --tasks exact,lexical,semantic,fusion,rerank,router,computation,adversarial
```

## Dataset layout

Each dataset lives at `evals/datasets/<name>/<version>/` with nine files:

| File | Purpose |
|---|---|
| `dataset.yaml` | Purpose, license, provenance, `dataset_hash`, test-split lock |
| `corpus.jsonl` | Source/version/page/region hashes + artifact pointers |
| `queries.jsonl` | Query, allowed routes, case scope, slices |
| `relevance.jsonl` | Graded (0-2) labels with annotator, guideline, timestamps |
| `extraction.jsonl` | Gold extracted values per region/cell |
| `claims.jsonl` | Gold claim rows |
| `amendments.jsonl` | Gold amendment candidates |
| `computations.jsonl` | Gold computation rows |
| `adversarial.jsonl` | Adversarial test cases |
| `splits.json` | Immutable group split (hash-pinned, test locked) |

See `evals/datasets/README.md` for the full contract.

## Split policy

- Group key = `source_lineage` (project/source family), never page/region.
- Ratios 20/40/40 (train/dev/test) at group level.
- `canonical@v1` ships dev+test only; `train: null` is recorded honestly.
- Test split is locked: `--split test` requires `--mode release`.
- New labels require a new dataset `<version>`; never hand-edit generated `.jsonl`.

## Deterministic evaluation profile

`evals/runner.py` defaults to `CIVICTRACE_OCR=heuristic` (like `AUTH_MODE=fake`):
the canonical corpus extracts identically whether or not PaddleOCR is
installed, so gate floors measure retrieval behavior rather than the local
OCR substrate. Production and demo runs leave the default (`auto`) and use
real PaddleOCR when available. Set `CIVICTRACE_OCR=auto` explicitly to
evaluate against the real OCR substrate instead. Every report summary
records the effective profile as `extraction_profile` (`heuristic` or
`auto`), derived from runtime configuration — never hardcoded — so an
artifact independently proves which substrate produced it. These results
measure deterministic corpus reproducibility, not production OCR quality.

## Locked test-split accounting (one run per release, §9.1)

Enforced by `evals/dataset.py`, not by convention:

- The ledger `evals/datasets/canonical/v1/test_split_runs.json` records one
  entry per release tag. `make eval-release` (or `--release-tag vX.Y`)
  checks the allowance before executing anything and refuses repeats.
- The runner **claims** the allowance (`status: "started"`) immediately
  before the first locked query executes and **completes** it with the
  outcome afterwards. A crash between claim and completion leaves a
  started-only entry that still consumes the allowance — the split may
  already have been observed, and there is no override.
- `dataset.yaml`'s `test_split.runs` is generated from the ledger entry
  count (the single source of truth is the ledger; the YAML is its
  committed witness). After a locked run, regenerate the dataset
  (`make eval-data` without `--check` writes, `--check` verifies) and
  commit both the ledger and `dataset.yaml`. Deleting the ledger is then
  detectable: `make eval-data` (`--check`) fails because the regenerated
  count no longer matches the committed witness.
- Corrupt ledgers fail closed (refuse the run); a missing ledger means
  zero runs, which is the correct bootstrap state.
- Do not run the locked test split casually: every execution, pass or
  fail, consumes the release tag permanently.

## Gate ratchet policy

1. Run the harness on the dev split to measure baseline metrics.
2. Set floors in `evals/gates.yaml` at or below measured values (with margin for small samples).
3. Floors must be set before the first `--split test` run on a new dataset version.
4. A 0.0 floor is an illegal Phase-0 placeholder and is rejected by `validate_gate_config`.

## Metrics

All metrics are computed by `evals/metrics.py` (pure functions, no I/O):

- `recall_at_k`, `mrr`, `ndcg` — retrieval quality
- `route_set_prf`, `route_set_exact` — router accuracy
- `exact_target_success` — exact-target rank-1 hit
- `bootstrap_ci` — 95% percentile bootstrap CI (n=10000, seed from dataset hash)
- `aggregate_by_slice` — per-slice breakdown

Sample counts (n) are always published alongside point estimates (§9.1).

## Report format

Reports are written to `evals/reports/<task>_<dataset>_<split>_<githash>.json`
and validate against `evals/schema/report.schema.json`. Each report contains:

- Git SHA, dataset hash, environment versions
- Per-task metrics with CIs and sample counts
- Per-example rows
- Per-slice aggregates
- Gate verdicts

## Adding a dataset

1. Create `evals/datasets/<name>/<v1>/` with the nine files.
2. Write a builder script (see `evals/datasets/build_canonical.py`).
3. Run `python evals/datasets/<name>/build_<name>.py` to generate.
4. Verify reproducibility: `python evals/datasets/<name>/build_<name>.py --check`.
5. Run the harness and set gates before the first test-split run.

## DVC / MLflow

`evals/dvc.yaml` is an honest stub until Phase 5 infra wiring. The harness
currently writes reports to the local filesystem; DVC tracking is a
separate infrastructure task.
