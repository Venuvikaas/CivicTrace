# Table provenance and cited summaries

## Table extraction

The [three-page table holdout](../../evals/local_models/public-scan-table-provenance-holdout-v2.json)
contains 15 annotated values and six blank probes from public records. The
Anderson bid table contains duplicate quantities, the Marshalltown bid table
has a merged header, and the New Orleans finance table uses shading and
sparse ruling. The manifest was committed before inference. Both engines
processed identical 200 dpi image-only PDFs. Separate row and column anchors
must match the original coordinates and belong to the same grid as the exact
value before it earns table credit.

| Frozen holdout measure | Strict Tesseract | Geometry-first PP-OCRv6 |
| --- | ---: | ---: |
| Exact value at the labeled location | 7/15 | 10/15 |
| Exact value with correct row | 2/15 | 10/15 |
| Exact value with correct column | 3/15 | 10/15 |
| Exact value with correct row and column | 2/15 | 10/15 |
| No localized alphanumeric output on blank probes | 6/6 | 6/6 |
| Observed median page time | 3.80 s | 2.93 s |

The candidate bound all ten checked values across the two ruled bid tables.
Neither engine bound any of the five checked values on the shaded finance
table. The candidate also bound 9/13 table values on the prior benchmark
used during development. A missing OCR value may reflect missing geometry,
an unreadable crop, or a confidence rejection. The six blank probes measure
localized text absence and provide no blank-field verdict.

The runner uses persistent scan ruling and four directional edges before
recognizing text inside a cell. It rejects cells with weak reading scores. Text for a cell comes only from
inside its own boundary. Generic tests cover merged headers,
aligned glyph strokes and uniform shading. The strict Tesseract times include
the sandbox request. The experimental recognition process is initialized
outside the strict appliance and measures raster and cell inference per
page. The runtimes describe the tested configurations. The experimental
path remains in evaluation tooling with local public test inputs.

To reproduce, build or select the immutable Tesseract image listed in the
manifest and configure the [strict runtime](../runbooks/processing-isolation.md).
Use private copies of the manifest originals. The offline candidate uses
RapidOCR 3.10.0 with ONNX Runtime 1.32.0 and the recognition artifacts pinned
by the [runner](../../evals/local_models/ruled_scan.py). Its package environment
can reuse the [previous document-model benchmark setup](document-model-scan-benchmark.md).

```bash
manifest=evals/local_models/public-scan-table-provenance-holdout-v2.json
python -m evals.local_models.ruled_scan --engine strict \
  --manifest "$manifest" --source-dir "$sources" --report "$sources/new-strict.json"
HF_HUB_OFFLINE=1 "$model_python" -m evals.local_models.ruled_scan --engine ruled-ocr \
  --model-dir "$artifacts/RapidOcr" --manifest "$manifest" --source-dir "$sources" \
  --report "$sources/new-ruled-ocr.json"
```

## Summary evaluation

The baseline and v4 candidate used the existing pinned on-device Qwen weights.
The v4 prompt emphasizes covering material conditions, preserving multiple
facts in one selected excerpt and distinguishing requested from recorded
actions. Application validation retains the citation and wording guards.
Rejected output earns no fact credit. The runner preserves raw text matches
as a separate diagnostic.

The first fresh set froze 31 cases across nine public projects, including
61 facts, 37 critical facts and four abstention cases. These inputs are
curated excerpts linked to the original PDF pages.

| First fresh holdout measure | v3 baseline | v4 candidate | Gate |
| --- | ---: | ---: | ---: |
| Application-valid cited facts | 40/61 | 45/61 | 90% |
| Raw diagnostic fact matches | 52/61 | 60/61 | Diagnostic |
| Answerable cases with validated cited summaries | 21/27 | 20/27 | 100% |
| Structured abstentions | 3/4 | 4/4 | 100% |
| Application-valid outputs | 25/31 | 24/31 | 100% |
| Longest warm case | 3.20 s | 2.51 s | 15 s |

The candidate recovered all 17 facts on the earlier 11-case regression, up
from 12 at its original checkpoint. On the new holdout it produced seven
summaries that failed the completion-wording guard. The v5 and v6 prompt
experiments recovered 46/61 and 44/61 validated facts respectively on the
now-seen set, with 3/4 abstentions each. The v4 candidate retained full
abstention on both the earlier regression and the first fresh set.

### Second blind holdout

An independent evaluator froze 24 cases across eight further public projects.
The set contains 51 scored facts, 35 critical facts and three explicit blank
selections. The source inputs include exact native PDF region extracts and
independently checked visual transcriptions. The [public source manifest](../../evals/local_models/public-records-holdout-sources-v3.json)
pins the originals. The runner checks the private case file against SHA-256
`9b343c3c9bfb19cff98d7946cbcfa9d98f4ad25e1c3d2be2787b226697c884eb`.

| Second blind holdout measure | v3 baseline | v4 coverage candidate | Gate |
| --- | ---: | ---: | ---: |
| Application-valid cited facts | 33/51 | 32/51 | 46/51 |
| Critical cited facts | 22/35 | 21/35 | 35/35 |
| Raw diagnostic fact matches | 45/51 | 44/51 | Diagnostic |
| Valid cited summaries | 17/21 | 17/21 | 21/21 |
| Structured abstentions | 2/3 | 2/3 | 3/3 |
| Longest warm case | 2.85 s | 2.47 s | 15 s |

Both prompts missed the fact and critical-caveat gates. Four answerable
cases per prompt failed the wording guard. The application keeps the
existing v3 prompt. Use `--prompt coverage-v4` to reproduce the candidate
experiment from the existing [local model setup](../runbooks/local-dev.md#enable-local-ai-summaries).
Run the evaluator with `--dataset public-holdout-v3 --source-dir` pointing at
the directory containing the pinned private case file and original PDFs.
Use a new private `--report` path for each run.

The application now abstains before inference for isolated short form
labels with an explicit `[blank]` value. Mixed selections preserve the
blank context alongside their substantive excerpts. A targeted replay verified
that all three blind blank cases now abstain before inference. The score table
records the initial blind results.

## Local browser acceptance

The [single-session Playwright journey](../../apps/web/e2e/verified-local/verified-journey.spec.ts)
starts from a seeded synthetic case and amendment, uploads and strictly
processes a new invoice, then creates both evidence links through the browser.
It verifies and highlights the exact **1200 m** and **1260 m** selections.
The saved **60 m** provisional computation records both verification IDs and
replays with the same digest. The browser opens both linked citations in the
real local Qwen proposal and accepts it with a review reason. The test uses API
reads to locate the newly processed regions and an API request to check replay.

The strengthened journey passed in 24.7 seconds in a single Chromium session
on WSL2 with strict Tesseract and local Qwen. The stored proposal verified the
application's pinned v3 prompt hash. The local services stopped after verification.
See the [guided demo and strict preflight](../runbooks/local-dev.md#start-a-populated-demo)
and the [pinned Qwen setup](../runbooks/local-dev.md#enable-local-ai-summaries).
This fixture uses local development identity. Production remains **HOLD**
pending final image qualification, real OIDC, off-host recovery and independent
release approval.
