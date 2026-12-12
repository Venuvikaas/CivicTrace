# Source-record qualification protocol

This protocol records historical pooled runs. Future qualifying runs use the
[recipe evidence protocol](recipe-evidence-qualification.md).

This candidate answers an evidence review question by selecting records from
reviewer-supplied PDF regions. The input contains a question, a source file
digest, a physical page number and the selected rectangle. Expected facts,
table roles, approved wording and distractor labels are stored separately.
The runner rejects extra fields. It uses the same PDF bytes for hashing and
extraction and does not widen the selected rectangles.

The candidate uses native PDF text and vector table geometry where available.
An isolated cell, its row label, leaf column and governing group header
travel together. A split accounting cell supplies one numerical value and
its sign or currency affixes inside the same header band. For a layout
without closed rules, the candidate looks for repeated visual alignment.
Ambiguous bands or missing header scope can prevent a binding. The raster
route uses pinned local RapidOCR weights. OCR readings require independent
visual review before earning credit.

Prose records preserve source wording and associated provisions wherever the
layout supports that association. The selection model sees records with
short-lived IDs and returns only those IDs. The record renderer derives
display text, order and citations from the admitted records. Its output is
validated against those records and the existing summary envelope. The
verbatim path makes a narrowly scoped allowance for nominal source terms
such as “substantial completion,” while rejecting attained-work assertions
and forbidden wording outside those usages. It is evaluation-only. The
current generated-summary operation keeps its existing wording checks.

## Acceptance

The [prior blind protocol](grounded-fact-qualification.md#sealed-v6-protocol)
supplies the thresholds. Freeze the candidate revision, actual model weights
and new input digest before inference. Independent review evaluates the
rendered output against the sealed fact labels and the cited PDF regions.
Count only a designated fact that retains its value, source identity, row
and column or clause, and any material status and qualification.

- At least 90% of all designated facts.
- Every independently designated critical fact.
- Valid citations on every answerable case.
- Abstention on every verified blank selection.
- Zero unsupported statements and zero explicit distractor leakage.
- Maximum warm case time of 15 seconds. End-to-end case time includes PDF
  extraction or OCR, selection and validation. The first case is recorded
  separately as cold.

Report fact recall, critical recall, answerable and blank coverage, support,
distractors, runtime and artifact digests separately. Score semantic unit
coverage and exact attribution in addition to pattern matches. The protocol
does not give a page-wide text dump credit for an ambiguous table value.

## Runner

Use the existing [pinned model setup](../runbooks/local-dev.md#enable-local-ai-summaries)
and the pinned [document benchmark environment](document-model-scan-benchmark.md)
with CivicTrace's core dependencies installed. Use the same local
Qwen3-8B artifact as the prior qualification for the 8B selector variant.
The runner checks local model and raster artifact integrity, and its
output belongs in a private directory.

```bash
umask 077
HF_HUB_OFFLINE=1 python -m evals.local_models.record_qualification \
  --input "$holdout/candidate-input.json" --input-sha256 "$input_sha256" \
  --source-dir "$pdfs" --ocr-model-dir "$ocr_artifacts" \
  --qwen8b-weights "$weights" --report "$output"
```

The isolated input package for the first run has 24 cases from nine
previously unseen public projects. It contains 65 facts, 49 critical facts,
20 answerable cases, four blank probes, 19 explicit table bindings and 10
genuine raster selections. Achieving 90% requires at least 59 supported
facts. The candidate input SHA-256 is
`7d37cf590a88ce87cdc781e73f4d4d864537cceee8326a76b253f6ef36d4586d`.
The independently sealed label SHA-256 is
`c4d56af34b201064f1d348472c6300bb4df48e2848323023d7528f87d64f6ee9`.


## Development comparison

On the already viewed v6 questions, the initial automatic extraction and
4B selector found 26/61 facts by pattern match, including 22/52 critical
facts. The strongest development replay used the broader layout recovery
and pinned 8B selector. It found 54/61 patterns and 46/52 critical patterns,
answered all 20 answerable cases and abstained on four blank selections.
The longest measured warm case took 6.154 seconds. These are diagnostic
pattern counts. Independent support and attribution on a fresh set determine
qualification. The private development replay SHA-256 is
`0707a67e5ac187ce3c37192ae784a322626cfd9ae99adbb378e52071919ca68e`.

## Frozen v7 result

Candidate `fd09aeb86f71d3b6f56483b6a3657169cdbec59e` failed independent
qualification. The reviewer compared source, page, selection and region
coordinates for all 59 emitted citation references. Raster facts were
adjudicated against the original visual transcriptions.

| Measure | V7 | Gate |
| --- | ---: | ---: |
| Independently supported facts | 47/65 (72.3%) | 59/65 |
| Critical facts | 37/49 | 49/49 |
| Answerable cases with supported citations | 15/20 | 20/20 |
| Blank probes abstained | 3/4 | 4/4 |
| Cases completing without runtime error | 23/24 | 24/24 |
| Cases with named distractors | 8 | 0 |
| Additional cases with extraneous instructions | 1 | 0 |
| Unsupported substitutions | 1 | 0 |
| Longest warm case | 5.917 s | 15 s |

The main misses involved scanned price and schedule layouts, a prompt that
exceeded the model's input budget, and off-topic facts inside otherwise
relevant prose. One blank-field answer reused an adjacent change amount.
The v7 scores remain frozen. Follow-up v7 runs are development diagnostics.

| Private artifact | SHA-256 |
| --- | --- |
| Frozen candidate report | `9a0e751b2f79cb54069678cc583d2c3f0072cfc974bba36091ab6ac03eada3e9` |
| Independent adjudication | `20c96aa0b7aa521adc09f48d010c82208ad3680f48d036f18057bd6bd6613017` |
| Source and benchmark freeze manifest | `4ccb57a083f36d82b59a9d83137c8604ff5b0bcb43e37176f78556f18ec9d9e6` |

## Sealed v8 protocol

A separate labeler sealed 24 cases from 10 further public projects. The
set contains 60 facts, all designated critical, and 18 explicit table
bindings. Twenty cases are answerable and four are blank probes. Eight
of 24 selections are raster. The 90% threshold is 54/60, and the
all-critical threshold in this sample is 60/60. The semantic review is
decisive. Three diagnostic pattern matches can miss a valid equivalent
wording. Four table proofs require visual confirmation of a leaf header
visible in the selected crop. The independently sealed rubric remains
the source of truth.

| Private artifact | SHA-256 |
| --- | --- |
| Candidate input | `ec7cb6d366f2bf247eef62c81e55087a639430f8fba55a0ad8825767fc314e61` |
| Frozen scoring rubric | `0bed6446e72ac4705860dce7fc183784c40d470ccf9ece34bddfd98487f2b6e3` |
| Source and benchmark freeze manifest | `b5c040a9869d4d1b8f8772c96029000ff4038b0d888ec17d08a3063cd5bd18da` |

## Frozen v8 result

Candidate `a52406e2dc1d800e253ebd6b301d99517d0ad207` failed independent
qualification. All 102 emitted citation references matched the source
digest, page and authorized selection. Correct source coordinates by
themselves did not establish the role of a value.

| Measure | V8 | Gate |
| --- | ---: | ---: |
| Independently supported facts | 25/60 (41.7%) | 54/60 |
| Critical facts | 25/60 | 60/60 |
| Answerable cases with cited output | 16/20 | 20/20 |
| Answerable cases with a supported fact | 9/20 | 20/20 |
| Correct blank probes | 3/4 | 4/4 |
| Successful runs | 24/24 | 24/24 |
| Cases with off-scope output | 7 | 0 |
| Clearly unsupported records | 3 | 0 |
| Longest warm case | 5.774 s | 15 s |

The report corrected the v7 runtime failure mode. Missing bidder or leaf
headers, unrecoverable form values, and selection of adjacent rows remained
major failures. A blank total inherited a neighboring bidder's amount,
and two alternate prices appeared under a base-bid heading. The v7 and
v8 sets are now development sets for future candidates. Qualification
requires another independent unseen set.

| Private artifact | SHA-256 |
| --- | --- |
| Frozen candidate report | `ca1e0455c16873702103035d38b83bda931bb619ef7f99f43e6105a47aea82e3` |
| Independent adjudication | `baee40afe3b199786e785c44e721a7cbd6cc3762f2173598df34ff99279f2842` |

## V9 candidate preparation

The guarded vision experiment used [Qwen3-VL-4B Instruct](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/1cd86afb9a95c410a6038ab3b40d8b578c892266)
offline. The raw visual model proposed a neighboring amount for a known
blank field. In the guarded path, the renderer requires independent OCR
fragments and layout evidence. Accepted table proposals retain the full
original binding, including its printed group. The guarded replay of seen
v8 produced 33/60 pattern matches with 14.932 seconds maximum warm latency.
Those counts are diagnostic and also reflect concurrent native text
improvements. The candidate run for v9 leaves the optional vision flag off.

The revised native path retains complete rows when the detected table
extends below a reviewer selection and preserves column groups
across empty spacer rows. The raster path binds separated currency markers
using repeated accounting alignment. A header projection requires closed
column bands and coherent body row identity and rejects boundary-crossing
readings. An unread marker remains internal to selection even when the
row has a section heading.

V9 contains 24 cases from 10 further public projects, 60 facts and 51
critical facts. There are 15 explicit table bindings, 11 raster and 14
native selections, three blank cases and one insufficient-context case.
The gate requires at least 54/60 supported facts, all 51 critical facts,
20 supported answerable cases, and four correct abstentions. The original
gates for unsupported statements, distractor leakage, citation integrity,
runtime success and warm latency still apply. Two scanned inputs have a
sparse native overlay. Their source layout was visually verified and the
benchmark routes them through raster OCR.

| Private artifact | SHA-256 |
| --- | --- |
| Guarded vision v8 development replay | `ec4c2a1b0fcd58c22c12f16e653cd4cada69d06802db6799e713ea81d12e075d` |
| V9 candidate input | `e6251fa14f9ae1aad96373e42ef9559541bf8bac5e992584b281acaab358ee86` |
| V9 frozen scoring rubric | `2198c41e7c57f2be0ef6d9dd0bd0964e51cdd53652715fe01228daadd53a4cdc` |
| V9 source and benchmark freeze manifest | `e44cafffd472f209baf92f32030d48254ec83a788c0734d1ddc46e1341b96ffa` |

## Frozen v9 result

Candidate `80d06d794b6d494665ebd7723f8c35566934fc10` failed independent
qualification.

| Measure | V9 | Gate |
| --- | ---: | ---: |
| Independently supported facts | 36/60 (60%) | 54/60 |
| Critical facts | 32/51 | 51/51 |
| Answerable cases with cited output | 17/20 | 20/20 |
| Correct abstentions | 3/4 | 4/4 |
| Successful runs | 24/24 | 24/24 |
| Cases with distractor content | 9 | 0 |
| Wrong-field payment claims | 2 | 0 |
| Longest warm case | 6.674 s | 15 s |

All 74 emitted citation fragments matched their original source, page and
selected crop. This did not establish correct monetary roles in the two
payment-form claims. Three raster table abstentions lost eight facts.
Other raster failures included two quantities OCR read with the letter O
and one quantity separated from its object by reading order.

The private post-run diagnostics found 37/60 matching patterns in extracted
v9 records and the same 37/60 in the records actually offered to the
selector. On seen v8, the same stage check found 42/60 at both stages.
These are pattern diagnostics with selected-source alignment. Their
agreement identifies extraction as the bottleneck in these runs.

| Private artifact | SHA-256 |
| --- | --- |
| Frozen candidate report | `d217bfffdbd0b23a74df9b150ee1bb3d98b075713317e6a6f07ea48674606904` |
| Independent adjudication | `c3dec042c765d19624d2bbf3bb8ddac6f74fb86bc641ba80d776b56efec4210f` |
| V9 post-run extraction-stage diagnostic | `e846926c422d53000fb3cf2844c7c9d8cffebffe2a6aefa00587dbd5dc248e7b` |
| V8 seen-set extraction-stage diagnostic | `d0b09d758fab64df0354cd8d7a8a346bf4af8fccd9d176ee7cc581912f1dcc03` |

## Post-v9 development checkpoint

The raster development pass now separates horizontally overlapping form
labels and assigns numbered form values only when the nearest label is
unambiguous and nearby fields confirm the numeric lane. It preserves text
continuations across an unrelated value in a neighboring column. It also
tests a reread for ambiguous numeric glyphs using two pixel views of the
same OCR fragment, with exact agreement required for the changed digit and
all surrounding text. Two previously misbound payment figures were no longer
rendered under those roles in the seen v9 replay. It associated the
current-due figure with its printed label and kept the gutter quantity
with its object. The two ambiguous zero/O readings remained unresolved.

The replay found 38/60 text-pattern matches with a designated source,
compared with 36/60 on the original output. This replay predates the
additional checks for intervening form labels, ambiguous full header paths
and faint border ink. The final guarded extractor offered 38/60 matching
records in a separate extraction-stage diagnostic. The blind v9 review
remains the qualification result.

| Private development artifact | SHA-256 |
| --- | --- |
| Seen v9 row-ownership replay | `d16a614a91060056ef8dfd403258930b418ffc39d8706bf8b5d05ffd569222cc` |
| Final guarded extraction and prompt diagnostic | `840b2f24b45ee0443c668adf93cdd4b970175f76f230758ea602a9165c375e90` |

## Scanned bidder columns

The experimental extractor now has a path for repeated pairs of unit-price
and extended-price columns. It detects the leaf headings and pairs them
with one unambiguous heading above the ruled lanes. It requires the
target column's closed cell in the current row, the source's row identifier
and the description lane. A nearby amount, a value in a merged body cell,
an ambiguous bidder heading or contradictory currency prefixes cannot
supply the requested record. Amounts and units are taken from the source
fragments. A separate quantity path requires both physical unit and
quantity cells. Independent review supplied wrong-cell, competing-heading,
alphanumeric identifier and conflicting-currency regressions.

Only previously seen scans and synthetic fixtures were used to develop
these changes. The v10 cases and labels were prepared independently.
The runtime summary remains on its existing implementation.

## Frozen v10 result

Candidate `de5f075e0da9878c8044b4ec235d6af4260df477` failed independent
qualification. The 24 cases covered eight previously unseen Utah public
projects. The frozen candidate used the pinned local 8B selector and raster
OCR without vision recovery.

| Measure | V10 | Gate |
| --- | ---: | ---: |
| Independently supported facts | 21/61 (34.4%) | 55/61 |
| Critical facts | 19/56 | 56/56 |
| Answerable cases with cited output | 10/20 | 20/20 |
| Correct blank abstentions | 2/4 | 4/4 |
| Successful runs | 24/24 | 24/24 |
| Cases with rubric-named distractors | 2 | 0 |
| Unsupported associations | 3 | 0 |
| Longest warm case | 6.574 s | 15 s |

All six cases that depended on a raster table abstained. The three
unsupported associations omitted the required zone citation. Four cases
included off-scope content. All eight source PDF digests and all 39
case-level citation references passed metadata verification. The
independent reviewer checked semantic support separately.

| Private artifact | SHA-256 |
| --- | --- |
| V10 candidate input | `c6d6c69d7c920cea3d98c1d4abc4ff7b13a4a9ddfa6446f8b21501ddf6a3a546` |
| V10 scoring rubric | `74fe5e9a93834eadfb82ebafb604e1f0d5bfb2bd417660715042bc0d6df1acbf` |
| V10 freeze manifest | `c0e60197b248c0d36f6124fc411fefacd47c55aae508a8d5e5d4774680e8a300` |
| Frozen candidate report | `cbae4b6d44b7b27fb1038c16a3f7d1ddb57527b871e55e9bed0db749059974a2` |
| Independent adjudication | `2ab4238a52804e76c544559d7079a62262b97f388664c522df8272f4c2d7c984` |

## Borderless bid tables

The evaluation-only raster extractor can now bind a price when numbered
unit-price and extended-price heads form consecutive bidder pairs. It uses
their shared baseline to correct small scan skew during layout analysis and
keeps the original PDF rectangles for citations. The row must have a
consecutive printed identifier and unambiguous description. Each price
needs an empty cut within the adjacent heading gaps and a numeric center
under its own leaf heading. Crossing values, clipped bidder headings and
rows with extra description text are withheld.

A focused replay on two already-scored v10 scans recovered 3 and 35
attributable cell records. Both cases had abstained in the frozen run.
The selector returned one price on the first scan and three on the second,
each with five citations. The focused two-case replay is development
evidence. Its longest case took 13.862 seconds. An earlier all-case
development run took up to 17.309 seconds, above the qualification limit.
The branch still needs an independent run to establish accuracy and
latency. The extractor currently expects a lightly skewed table with at
least three regularly spaced consecutively numbered rows. Sideways
scans and selections with ruled grids need separate coverage.

The private focused replay SHA-256 is
`bb640a81eef829cbd23373e00c03f1209f83c07428f7a75f3e853c400ec13988`.

## Frozen v11 result

Candidate `f792e7d0f9a259964a44893fd380cc29a65023dd` failed
independent qualification. The 24 cases came from ten public projects in
five states. The independent freeze found no matches against 16,334 prior
pages. The candidate used the pinned local 8B selector and raster OCR
without vision recovery.

| Measure | V11 | Gate |
| --- | ---: | ---: |
| Independently supported facts | 28/60 (46.7%) | 54/60 |
| Critical facts | 22/51 | 51/51 |
| Answerable cases with cited output | 13/20 | 20/20 |
| Correct blank abstentions | 2/4 | 4/4 |
| Successful runs | 24/24 | 24/24 |
| Cases with distractor content | 5 (3 rubric-named) | 0 |
| Unsupported associations | 3 | 0 |
| Longest warm case | 10.880 s | 15 s |

All seven PDF digests and 57 citation references matched their source
metadata and crop. The independent review found false abstentions, omitted
field and column headings, and one funding statement whose antecedent
changed when the renderer displayed it after a different sentence.

| Private artifact | SHA-256 |
| --- | --- |
| V11 candidate input | `f9905b07cf143ac5e85aef369c589d9f097756ed1842a5d4a98b0e0d7967303b` |
| V11 scoring rubric | `de209d3bbbe908a5071aa9369836175e670497f577cb33f356041031b040ef65` |
| V11 benchmark freeze manifest | `a7bc4519d216eb340947271c0a2d8f0fb17245ad8c3585f73ce21d6025dc96bc` |
| V11 candidate freeze manifest | `1937c8ddeb1f66a716f6c2a2987bcaf489217db5aab924c6469da279d083600c` |
| Frozen candidate report | `5e39d1a4780344cba986ae3a678d747decdd90b29a415d9e4858112e81bef7d0` |
| Independent adjudication | `682b488f2d13256bc95c1826e15840a7a4c08a6f296bc4cfd942221fd2e07c2c` |

## Post-v11 development checkpoint

The extractor now keeps a sentence with a referential subject in the
same record as its preceding source sentence when the PDF supplies both.
A detached reference in a separate region is withheld. A replay of the
already-scored funding case kept the funding line with its original
antecedent and returned the separate amount as its own passage. This
development replay does not change the frozen v11 score. Its private
report SHA-256 is
`c6120ccd898622aa5cf692c36ea6a4c9fdbc1b69f146971a1b1e26069722f51b`.

A rotation diagnostic on a previously scored sideways bid scan improved
confident OCR readings from 24 to 93 with the correct quarter turn. The
upright image still yielded zero source-bound cells. Further scan work
needs both orientation recovery and row and column proof, including
headings carried by a preceding section. The next independent reserve
has four candidate official PDFs for overlap and layout checks before
any cases are frozen.

A text-pattern diagnostic on the already-scored selections found all
60 patterns in the raw PDF text or OCR. The updated extractor retained
41/60 within a single record in the designated crop, and all 41 reached
the selector prompt. The frozen output contained 32/60 pattern matches
from the designated selection. These counts do not establish citation
support or change the independent 28/60 result. The extraction misses
included six of nine raster-table patterns, three of six native-table
patterns and eight of 30 native-prose patterns. The private stage
diagnostic SHA-256 is
`ff61b2cfdfff7f5160428db7372bc2bd2e5b572593c643a2ab1e7b45119859ff`.

Native extraction now clamps MuPDF's rounded coordinates to the exact
selection bounds and rejects prose with partial words or horizontal line
cutoffs. Tests cover a whole-word negation cut, a truncated word and a
fully readable sentence at a decimal crop boundary. It can also combine
a header-only vector grid with a nearby data grid when all column edges
match and both text extraction and rendered pixels establish a clear
gap. A source crop changed in neither case.

A five-case development replay recovered a previously abstained bid
receipt passage and three priced items with their printed bidder and
total-cost headings. The final blank-gap check retained all 30 attributed
cells from that table. Other incomplete passages still abstained. The
private five-case replay SHA-256 is
`8a96937295523c9d0ac3992e4a578fcde66a242be6a95c502579552c1db9522b`.
