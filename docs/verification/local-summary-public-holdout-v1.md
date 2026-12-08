# Public-record summary candidate and holdout

WSL2 evaluation on 7 December 2026. The candidate is on
[work/summary-status-and-abstention](https://github.com/Venuvikaas/CivicTrace/tree/work/summary-status-and-abstention).
The [packaged processor benchmark](local-summary-public-records-v1.md) is
reviewed separately in [PR #7](https://github.com/Venuvikaas/CivicTrace/pull/7).

The [scan OCR and blank-field follow-up](scan-ocr-and-blank-fields.md) records
the later regression results. The original holdout decision below remains frozen.

## Frozen inputs

The [holdout cases](../../evals/local_models/summary-dev-public-holdout-v1.json)
and [original public sources](../../evals/local_models/public-records-holdout-sources-v1.json)
were committed at 1266ead before prompt changes. They cover 11 cases from
five projects absent from the public development set. The runner verified
all five original PDF hashes and the bounds of every page locator. Holdout
inference uses curated excerpts associated with those pages. The seven-case
paired development run uses text obtained from PDF crops. The separate
packaged benchmark measures appliance extraction from eight one-page PDFs.

The candidate uses the pinned local Qwen weights and
llama.cpp-b12923-cuda12.8. The local-summary-v3 prompt hash is
f0e30507c510e43d9622044b52753dc2603889e73025c3a3c8a95a370736b245.
The holdout dataset hash is
495b33507d84a3d19a4ab03d9b33fe08a7c074ea4268f8a90d3d68410ca54cbf.

## Outcome

| Measure | Frozen holdout at 9d1d509 | Regression replay at 4558c55 | Gate |
| --- | ---: | ---: | ---: |
| Facts with the designated citation | 12/17 (70.6%) | 12/17 (70.6%) | 90% |
| Material status and condition caveats | 3/5 (60%) | 3/5 (60%) | 100% |
| Structured abstentions | 2/2 | 1/2 | 100% |
| Answerable cases with valid cited output | 9/9 | 9/9 | 100% |
| Valid responses including abstentions | 11/11 | 11/11 | 100% |
| Maximum warm case latency | 1,729 ms | 1,694 ms | 15,000 ms |
| Forbidden assertions by the frozen text checks | 0 | 0 | 0 |

Independent review found the nine first-run holdout statements supported.
Two material omissions were the mutual written consent required for a
Mount Airy extension and possible disqualification for failing to
acknowledge the Kirkland addendum. The first holdout score remains the
acceptance result. The replay checks the effect of safety fixes and
does not qualify as a new unseen evaluation.

Independent code review found that the initial filter could silently
remove a substantive note about missing signatures. The repaired
filter abstains before inference on empty selections and recognized
no-content markers, and passes named blank fields and substantive
notes to the model with their evidence labels preserved. That repair
exposed a remaining model failure. On the Ridgeland blank bid entry,
the candidate described the blank field in prose instead of emitting
structured abstention. The two reviewed filtering defects are closed.

Development evidence after the scope fixes:

- Twelve original synthetic cases recovered 12/12 scored facts. The
  model explicitly reported that the draft amendment's approval was
  unrecorded. It still included irrelevant printer text in the
  distractor case. The factual scorer does not measure relevance.
- The public development run at 57761fc recovered 38/40 scored facts
  with both structured abstentions. Independent review found the
  corresponding 27 reference-text statements supported. The final
  candidate at 4558c55 also recovered 38/40 facts. It abstained on
  the unreadable Warren amount and returned cited prose for the
  annotated San Antonio blank cell, for 1/2 structured abstentions.
- The paired PDF run at 57761fc recovered 8/12 facts, down from 9/12
  with the prior prompt. Five of seven cases returned cited summaries.
  In both reviewed PDF runs, the model attributed the Indianola
  inconsistency to a typo without sufficient evidence and described
  both Roanoke alternates as awarded although the source records their
  intended inclusion. It also weakened mandatory payment units into a
  proposal in another Roanoke response.
- The strict processor recovered 5/15 checked fields and matched none
  of the tested fields on five scans. All eight pages retained their
  bindings, and the Roanoke fence row retained its quantity and unit.

## Reproduce the holdout and resume work

Use the [local model setup](../runbooks/local-dev.md#enable-local-ai-summaries).
Save each PDF from the holdout manifest under its exact filename in a
private local directory. Keep the raw reports there as they contain
source excerpts.

```bash
holdout="$HOME/.local/share/civictrace/public-records-holdout-v1"
export CIVICTRACE_ENV=development
export CIVICTRACE_LOCAL_SUMMARY_DIR="$HOME/.local/share/civictrace/summary-b12923"
python -m evals.local_models.summary_dev --dataset public-holdout-v1 \
  --source-dir "$holdout" --report "$holdout/reference-new.json"
```

For the paired PDF run, follow the
[public development reproduction instructions](local-summary-public-records-v1.md#reproduce-offline-after-acquiring-the-originals).
The OCR executable SHA-256 was
9f831cab7525c3dab04af41bda35182af7ea1df9dceeaaa2f3bf207ac45c06a5.
The English trained-data SHA-256 was
7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2.

Candidate evidence links and typed claims remain gated. First improve
isolated extraction on scan crops while preserving row, unit and page
identity. Then fix structured abstention on blank annotated inputs,
preserve material caveats and suppress irrelevant facts. Freeze fresh
projects before the next candidate decision. Run the full extraction
and summary path on that set, include independent statement review,
and require all frozen gates to pass. The [release handoff](step-6-local-acceptance.md) tracks production acceptance.
