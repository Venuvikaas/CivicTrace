# Structured summary fact gate

The new public holdout was labeled independently of the prototype and frozen
before inference. Its [public source inventory](../../evals/local_models/public-records-holdout-sources-v4.json)
pins nine PDFs from eight previously unused projects. It contains 24 cases,
57 atomic facts, 46 critical facts and three explicit blank selections. The
private case file is pinned by the evaluator. It contains exact native PDF
regions, visual transcriptions and isolated blank probes.

## Scoring rules

- Credit a fact only in a validation-passing answer that cites the designated
  source. Check quantities, units, dates, party, polarity, status and conditions.
  Equivalent wording earns credit when it preserves those elements.
- Record the original exact-pattern score separately. The independent source
  reviewer can adjust semantic credit in either direction. Review every
  rendered statement for support and material relevance.
- The acceptance thresholds are at least 52/57 facts, 46/46 critical facts,
  3/3 blank abstentions, all answerable cases with valid citations, zero
  unsupported statements, and the existing 15-second warm latency limit.
- Compare both the application baseline and a no-model control that selects all
  available spans under the same renderer, capacity limit and wording guard.
  Report selection size and whether the model adds value beyond copying.

## Candidate and controls

The candidate uses one call to the same pinned local Qwen weights as the
application baseline. The model proposes a source span ID and a status for
each selection. It supplies no prose or source offsets. The renderer gets the
text and offsets from the selected evidence, inserts the original citation,
and labels deterministic terminology adaptations as paraphrases. Proposed
statuses stay in the evaluation record for separate review. The renderer
rejects invalid or duplicate span IDs, over-budget selections, unsafe wording,
and direct final actions from tentative sources.
The application prompt and output validation remain in use on the normal
application path.

The prototype can emit up to eight spans subject to its text budget. The
application prompt targets up to four statements. The no-model control uses
the same span list, capacity and wording guard as the prototype. Source
selection and compaction are assessed separately from fact recall.

## Previously seen replays

| Dataset | Application, patterns / review | Structured, patterns / review | Copy-all, patterns |
| --- | ---: | ---: | ---: |
| Public holdout v2 | 40/61 / 40/61 | 54/61 / 61/61 | 54/61 |
| Public holdout v3 | 33/51 / 34/51 | 41/51 / 45/51 | 41/51 |

The reviewer restored seven and four facts, respectively, after verifying
equivalent wording against the designated source. Structured critical coverage
under this review was 37/37 and 31/35. These are development comparisons. In v2 the structured path selected every available span.
In v3 it retained 98.1% of source characters on valid answerable cases. The
reviewer found zero unsupported assertions in 49 and 48 emitted spans,
respectively. The reviewer also found audit-only status classification errors
on both sets. Technical terms still require context. A schedule-milestone
paraphrase can retain the tested fact while losing precision as a contract term.

## Frozen blind result

| Measure | Existing application | Structured candidate | Copy-all control | Gate |
| --- | ---: | ---: | ---: | ---: |
| Facts under the frozen patterns | 47/57 | 53/57 | 53/57 | 52/57 |
| Critical facts under the frozen patterns | 38/46 | 42/46 | 42/46 | 46/46 |
| Answerable cases with valid citations | 20/21 | 20/21 | 20/21 | 21/21 |
| Structured blank abstention | 3/3 | 3/3 | 3/3 | 3/3 |
| Longest warm case | 2.81 s | 2.48 s | 1 ms | 15 s |
| Available source characters selected on valid answerable cases | — | 98.6% | 100% | Diagnostic |

The independent semantic review confirmed **53/57 facts and 42/46 critical
facts** for the prototype and found zero unsupported statements in its
44 emitted excerpts. Four selected fragments or introductory lines were
extraneous. The reviewer flagged 16/44 proposed status labels as incorrect.
These labels are audit metadata. They carry no authority and remain outside
the rendered summary. Offset verification reproduced all 44 cited excerpts from the
exact input spans. The prototype failed the full acceptance gate.

One case was rejected when the wording guard could not safely render a
listed contract milestone. This also blocked the two other scored facts
in that answer. On a separate case the selected date and time lacked
the accompanying statement that the bid opening was unchanged. The
copy-all control retained that statement separately. The frozen pattern
score required it together with the date and time.

The prototype's score matched the no-model control and it kept 98.6% of
available source characters. These cases provide evidence that preserving
source text can recover factual coverage. They provide little evidence
that the model improves selection. Keep the prototype evaluation-only.
Test any future selection improvements on longer authorized selections
with distractors, separately attributed conflicting excerpts, and span
pairs where a label or condition determines the meaning of a date or value.

## Reproduce

Use the [pinned local runtime](../runbooks/local-dev.md#enable-local-ai-summaries)
and keep the verified originals, private case file and reports together
outside the repository.

```bash
python -m evals.local_models.summary_dev --dataset public-holdout-v4 \
  --source-dir "$sources" --prompt structured-spans-v2 \
  --report "$sources/structured-new.json"
```

The paired controls use `--prompt application` and
`--prompt all-source-spans` with separate new report paths. Check the
matching dataset hashes before comparing the metrics.

| Frozen blind report | SHA-256 |
| --- | --- |
| Application | `fd4e15be23767d7943c5f349288ad6e1e4bcf5bc1eb5facd1abe2c5b2fbcd9d6` |
| Structured | `9134c25f203a299d047f5190fe65b726c11b746e33aace6e4ef5fae4537fecb0` |
| Copy-all | `750fffa772179f0f3010a7016b37d3a5ddb090ff407a944129efe713db7b71fa` |

## Milestone and field-binding follow-up

Structured spans v3 keeps a short field label and its qualifier with the
following date, time, or amount when the source contains an adjacent
standalone value. The grouping stays within the same selected evidence
entry and uses its original character bounds. A listed contract milestone
with an explicit schedule marker or an approved change qualifier can
render as the source's date for the work to be finished. The cited original
retains the named contract term. Ambiguous field shapes fail the existing
wording check. Recognized actual-work assertions are excluded ahead of
selection and explicit attempts to render them still fail validation.

The numbers from the original blind v4 run above stay frozen. Comparing a
new candidate against those now-seen cases is a regression check. Treat
only the new project-disjoint v5 run as blind acceptance. The candidate
and no-model control use the same eligible evidence, rendering and
limits. The application control uses its unchanged prompt and current
validation rules.

### Seen regression results

| Seen set | Structured v2 automatic facts | Repaired structured v3 automatic facts | Repaired critical facts |
| --- | ---: | ---: | ---: |
| v2 | 54/61 | 54/61 | 31/37 |
| v3 | 41/51 | 40/51 | 27/35 |
| v4 | 53/57 | 57/57 | 46/46 |

The v4 replay recovered the unchanged bid opening and its exact date and
time, and all three previously rejected Magna facts. No previously credited
v4 fact was lost. The v3 replay lost one noncritical fact that described actual
work having finished. The guard continued to allow the separately supported
delay and change-order scope from that case.

### New project-disjoint blind v5 result

Independent labeling froze 24 cases across seven new project families,
with 58 facts, 54 critical facts, 21 answerable cases, and three visually
verified blanks. The [public source manifest](../../evals/local_models/public-records-holdout-sources-v5.json)
pins eight original PDFs. The independently frozen scoring protocol SHA-256
is `4067cfa2fe689d39a5ae53652e1ab7e46b86b952e29d23be4d5810dc045bbc90`.
The candidate and both controls ran on identical inputs at `4c15f67`.
The candidate and application control used the same pinned local Qwen weights.

| Measure | Application | Structured v3 | Copy-all | Required |
| --- | ---: | ---: | ---: | ---: |
| Exact-pattern validated facts | 22/58 | 26/58 | 26/58 | Diagnostic |
| Exact-pattern critical facts | 20/54 | 24/54 | 24/54 | Diagnostic |
| Independently adjudicated facts | — | 30/58 | — | 53/58 |
| Independently adjudicated critical facts | — | 27/54 | — | 54/54 |
| Answerable cases with valid citations and wording | 11/21 | 12/21 | 12/21 | 21/21 |
| Blank selections abstained | 3/3 | 3/3 | 3/3 | 3/3 |
| Independently identified unsupported assertions in valid answers | — | 1 | — | 0 |
| Longest warm case | 4.236 s | 2.084 s | 1 ms | 15 s |

The candidate **failed full acceptance**. Seven answers failed application
validation during source-span rendering and two further answers included
preregistered distractors. Independent review recovered four facts from
equivalent wording and adjacent same-source references. It also found one
unsupported end condition. The Southwest Ranches terms end daily damages
when the work reaches final completion, but a broad substitution said damages
continued until a deadline was obtained. The independently awarded fact for
the daily trigger is distinct from the incorrectly rendered stopping point.

None of the four distractor probes received a valid, focused answer. The
candidate selected 3,784 of 3,875 eligible source characters on its valid
answerable cases, or 97.7%. It tied the copy-all control on automatic fact
and critical recall. Offset verification reproduced all 35 emitted
statements with their exact source handle and character bounds. Independent
support was checked separately because correct offsets alone cannot
establish a correct paraphrase.

Keep the candidate evaluation-only. The new failure modes call for
source units that preserve labeled table and schedule rows and the separation
between a deadline, a milestone event and a payment condition. A future
renderer must limit transformations to typed fields with their original
qualifiers and citations. Unfamiliar clause wording should remain subject
to the existing checks. Evaluate relevance against a deterministic
selection control on inputs with distractors before considering promotion.

Reproduce with `--dataset public-holdout-v5` and
`--prompt structured-spans-v3`, `application`, or `all-source-spans` using
separate new report paths. The original case file and reports remain private.

| Frozen blind v5 report | SHA-256 |
| --- | --- |
| Application | `a57defef6fab939732a738db13cb969e05c8a11052396038583ecc5e781e078f` |
| Structured | `832a8b6f4bfec0021606c496f49df71d962863136be4d6c95e6137ccd86aa73c` |
| Copy-all | `f27c1f6669d014b25e099de48dfb1d1bdb84ac8ffbfd01a4df7f93bb57bd188d` |
