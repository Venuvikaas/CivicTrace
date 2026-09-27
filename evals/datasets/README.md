# Eval datasets — layout contract (EXECUTION.md §9.1)

Each dataset lives at `evals/datasets/<name>/<version>/` with nine files:

- `dataset.yaml` — purpose, license, provenance, languages, document types,
  limitations, slices, annotators, guideline, `dataset_hash`, test-split lock.
- `corpus.jsonl` — source/version/page/region hashes + artifact pointers.
- `queries.jsonl` — query, allowed routes, case scope, slices.
- `relevance.jsonl` — graded (0-2) labels with annotator, guideline version,
  timestamp, adjudication, rationale, disagreement flag.
- `extraction.jsonl`, `claims.jsonl`, `amendments.jsonl`,
  `computations.jsonl`, `adversarial.jsonl` — task gold rows.
- `splits.json` — immutable group split (hash-pinned, test locked).

Handles: `<doc_alias>#<kind>:<ordinal>` with kind in
`region|cell|image_region|page` (e.g. `02_amendment_2#cell:1` = "1200 m").

Split policy: group key = `source_lineage` (project/source family), never a
page/region, so derivatives/duplicates cannot leak across splits. The split
governs `queries.jsonl`/`relevance.jsonl` only; computations/adversarial/
extraction/claims/amendments rows are split-independent by design.

Labeling guideline `canonical-labeling-v1`: grade 2 = authoritative target
(directly supports the query), 1 = supporting context (same row/record),
0 = judged non-relevant near-miss (explicit hard negative, still scored).

Regeneration: labels are authored as constants in `build_canonical.py`.
Edit labels there and cut a NEW dataset version — never hand-edit a
generated `.jsonl`. Regenerate with `python evals/datasets/build_canonical.py`
and verify byte-stability with `--check` (CI mode: regenerates in memory
and fails on any byte difference, exit 1).

Honest limitations of `canonical@v1`: single project family
(CT-DEMO-001), `train: null`, no multilingual rows, `INV-007` is absent
from extracted text (scan fixture has no text spans), and hand-authored
labels stand in for annotation tooling (no adjudication UI yet).
Site-photo targets exist in corpus/splits but carry zero queries:
the visual gate is closed until its benchmark passes.
