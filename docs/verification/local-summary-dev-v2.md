# Expanded local summary development evaluation

The dataset was frozen at `e64d53b` before inference. It contains 32 cases and
34 synthetic documents across schedules, invoices, amendments, measurements,
correspondence and distractors. Nine cases use simulated scan transcriptions.
The PDF materializer creates 25 native-text documents and nine degraded,
raster-only PDFs. The model run used the labeled transcriptions. End-to-end
OCR accuracy on the raster PDFs and usefulness on real records remain unmeasured.

| Local Qwen outcome | Observed |
| --- | ---: |
| Valid responses | 32/32 |
| Answerable cases with validated citation references | 26/26 |
| Labeled facts recovered with the designated citation | 35/38 |
| Expected abstentions | 6/6 |
| Cases reporting a labeled irrelevant detail | 1 |
| First request | 9.58 s |
| Slowest later request | 1.96 s |

The model omitted unrecorded payment status, unrecorded amendment approval,
and an absent signature. The distractor case repeated a supported but
irrelevant instruction about desk lamps. Expansion to candidate evidence links
and typed claims stays on hold. The development set and release evaluation
ledger are separate.

From the repository root, use the pinned model and project Python environment
described in the [local development guide](../runbooks/local-dev.md#enable-local-ai-summaries).

```bash
export CIVICTRACE_ENV=development
export CIVICTRACE_LOCAL_SUMMARY_DIR="$HOME/.local/share/civictrace/summary-b12923"
python -m evals.local_models.summary_dev --dataset v2 --report /tmp/summary-dev-v2-new.json
python -m evals.local_models.summary_documents --output /tmp/summary-dev-v2-pdfs
```

Choose new output paths on each run. Dataset SHA-256 is
`fbc393f98a7ac8b40990ff192cf74f799ee69d805d9911a4912f9108ad0b9ed0`.

## Short citation label follow-up

The `local-summary-v2` prompt was evaluated against the same frozen dataset
using request-local citation labels. All 32 responses validated, 26 of 26
answerable cases returned cited summaries, and all six expected abstentions
were correct. The run recovered 34 of 38 labeled facts (89.5%), down from
35 of 38. The model also omitted the delivery caveat, and still included the
irrelevant desk-lamp instruction. The slowest later request took 2.10 s.
The browser reliability result does not change the AI expansion hold.
