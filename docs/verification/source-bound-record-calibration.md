# Source-bound summary record calibration

The [previous blind qualification](grounded-fact-qualification.md) exposed
errors in which a model copied a real number into the wrong payment role,
changed alternative conditions into joint requirements, or inferred approval
from a proposal. This evaluation starts with independently marked source
records. It tests whether the verification and rendering stages preserve
those records before measuring automatic record extraction.

## Method

The runner hashes each original PDF byte snapshot and extracts directly from
that snapshot. A table value must fit completely within the row and column
bands on the same source page and inside the selected table. A grouped
header must cover its child column horizontally and precede it vertically.
The emitted fact preserves the printed labels and value, including accounting
signs and units. Each verified role contributes its own citation.

For prose, the runner replays both PDF coordinates and normalized character
offsets for each marked anchor. Anchor text must identify a unique occurrence
inside the clip. Anchors check source wording and location. The renderer quotes
the whole marked context,
including text between anchors. The supplied context defines the scope of the
proof. Material conditions and headings outside that context still need to
be found and reviewed.

The pinned local Qwen3-4B model received the question, validated record text
and temporary record IDs. Its response can select records by ID. The
renderer retains the verified text and citations. Existing application
output validation runs before a record can reach the model.

## Development results

Development labels came from nine public PDFs from projects already seen in
earlier work. The labels were prepared independently of candidate output.
The test covers native PDF text and geometry with independently marked cells
and clauses.

| Measure | Result |
| --- | ---: |
| Table values contained in the verified row and column bands | 9/9 |
| Table records accepted by the application output validator | 8/9 |
| Wrong-cell controls rejected with the independently expected reason | 19/19 |
| Empty or symbol-only values rejected when transplanted into the target cell for the content check | 5/5 |
| Prose records bound to exact source clips | 7/7 |
| Prose records accepted by the application output validator | 6/7 |
| Prose anchors replayed, including four distractor anchors | 29/29 |
| Exact selections among available validated records | 3/3 |

One date-column header and one prose excerpt triggered the existing
completion-wording guard. The date-column record was therefore absent from
one selection probe, which had two eligible records of three. The other two
probes retained all distractors. The three selections took 3.792, 1.265 and
1.226 seconds on this run, including first-inference setup. The prose
distractor count measures exact source replay. It supplies no credit for
automatically identifying clauses or excluding unrelated text.

Two PDF renders were visually checked against the original pages. The
table showed repeated date values under different headers and a parenthesized
credit. The prose showed different parties in the definition and the
binding-signature requirement.

## Automatic detection diagnostic

A separate local diagnostic ran PyMuPDF's default table detector on each full
native page and read the text inside its returned cells. During scoring,
each original anchor required exact normalized text, at least 95% overlap
with its marked ink box and a unique matching cell in the table. Under
those conditions the detector supplied seven of nine exact values and six
of nine complete bindings. Two signed accounting amounts did not match
their original cells, and one grouped header was missing from its binding.
The diagnostic used the marked roles during scoring. Automatic assignment
of row, column and group roles remains open.

## Reproduction

Use the private calibration labels and originals with the
[local model setup](../runbooks/local-dev.md#enable-local-ai-summaries). Set
`CIVICTRACE_LOCAL_SUMMARY_DIR` to the existing pinned weights and choose a
fresh private report path. The command without `--select` exercises the
source geometry and output validation without inference.

```bash
umask 077
python -m evals.local_models.record_calibration \
  --manifest "$calibration/typed-evidence-development-v1.json" \
  --negative-expectations "$calibration/negative-geometry-controls.json" \
  --report "$calibration/new-report.json" --select
```

| Private artifact | SHA-256 |
| --- | --- |
| Development labels | `f1cf58665cc36ab927363f2f9cdaad61a207296edc3a383ef274080f248cabe8` |
| Independent geometry expectations | `9209fe7ddef589d882f18d16aad79dc625f2d6a748a3d62f8579b8d7777b4558` |
| Local detector diagnostic report | `01153b2dd90cd9b1233a318ca9b2b3068d7181afce8eded59b074ac4461a9259` |
| Local report with selection | `4104655c1aa5dca0b8c88b04f5cc7d28ff3abd78ef98db34cf5a511dbd9b410f` |

## Qualification status

This is an evaluation-only checkpoint. The candidate needs independently
verified cells and clause boundaries. Recovering grouped headers and preserving
amounts across inconsistent cell boundaries are the next detector tasks.
Image-only scans also need independent measurement. Independent qualification requires an end-to-end run
of a frozen candidate on new projects, with scoring of the 90% supported
fact gate, all critical caveats, exact citations, blank abstention,
unsupported statements, distractor leakage and warm latency. This calibration
provides no production release approval.
