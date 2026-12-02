# Local summary development evaluation

**Decision: Hold expansion to candidate evidence links and typed claim suggestions.**
The local summary remains available for human review in development. The first
run passed automated checks, but independent reading found an incorrect inline
source reference. The repaired adapter withheld that proposal and consequently
fell short of the required valid-response rate.

## Reproduce

The twelve synthetic cases and score thresholds were committed at `c2e6f55`
before inference. The first run used the Step 4 adapter from `228b01c`. The
second used the inline-reference check from `c89c05f` with the same model, prompt,
fixture order, citation IDs and generation settings.

Use the pinned Qwen and llama.cpp artifacts from the
[local setup guide](../runbooks/local-dev.md#enable-local-ai-summaries). In the
active project Python environment, run from the repository root.

```bash
export CIVICTRACE_ENV=development
export CIVICTRACE_LOCAL_SUMMARY_DIR="$HOME/.local/share/civictrace/summary-b12923"
python -m evals.local_models.summary_dev --report /tmp/summary-dev-new.json
```

The output file must be new. The report includes the exact model and prompt
hashes, the selected evidence and generated sentences, timing, sampled GPU memory,
validation outcomes and automatic scores. Review every sentence against its
cited passage to assess support. The automatic fact checks match labeled
patterns only where a sentence also cites the expected source. The fixture
SHA-256 is `8eaf02f461c847c45c22465d963278d499f1d2d80f00a88ad8f506b070ea1ae5`.

## Results

Both runs used an RTX 5060 Laptop GPU under WSL2. The first request includes
initial artifact verification. Every request starts a new model process, so
later requests reflect cached artifact verification and host caches. The GPU
figures are sampled total device memory.

| Measure | Frozen requirement | Step 4 adapter | Adapter with inline-reference check |
|---|---:|---:|---:|
| Requests returning validated output | 12/12 | 12/12 | 11/12 |
| Answerable cases returning validated citations | 9/9 | 9/9 | 8/9 |
| Labeled facts recovered with their expected citation | ≥90% | 12/12 | 11/12 |
| Expected abstentions | 3/3 | 3/3 | 3/3 |
| Unsupported statements in returned output | 0 | 1 of 13 | 0 of 11 |
| Slowest later request | ≤15 s | 3.16 s | 3.21 s |
| First request | Recorded | 5.97 s | 4.30 s |
| Peak sampled device memory | Recorded | 4,732 MiB | 4,846 MiB |

The independent reviewer found that the invoice sentence in the distractor
case named `ev:79023370b48` in the prose. Its clickable citation
`ev:7902370b48` correctly supported the INR 8,500 figure. The same result
included a supported but irrelevant printer detail. In the amendment case,
the model preserved both quantities and identified the amendment as a draft.
It omitted that the approval status was unrecorded. The repair rejects the
mismatched sentence and withholds the entire proposal with `citation_mismatch`.
The other eleven sentences in the rerun matched the supported statements from
the first run.

The focused API tests passed for case and workspace isolation, membership
revocation during generation, unavailable artifacts, fabricated structured
citations, the new prose mismatch and reviewer acceptance. GPU inference ran
against synthetic excerpts through the application adapter in the
development profile. The benchmark measures generation and validation in that
profile. Browser timing remains separately recorded in the local setup guide.

Retrieval quality remains a separate decision. The earlier
[offline retrieval benchmark](../local-model-benchmark-verification.md)
recorded Recall@5 and MRR of 0.9111 and 0.8222 for the fused baseline, 0.6333
and 0.6167 for real embeddings alone, and 0.9111 and 0.8556 for fusion with real
reranking. This evaluation leaves those measurements, retrieval promotion
rules and the locked release split intact.
