# Question-scoped fact qualification

The prior blind v5 results stayed frozen. Development used v5 replays and
generic synthetic regressions for duplicate source identities, cross-source
ranges, signs, formatting, actual work claims, and unsupported propositions.
The independently labeled v6 cases were sealed before candidate inference.
No case ID, expected fact, answer pattern, or government project name enters
the candidate. The evaluator passes the same neutral review question to the
candidate and existing application prompt.

## Method

The candidate drafts up to six concise facts against addressable ranges in
the source excerpts. Ranges must have known endpoints, remain inside one
source entry, and retain exact original character offsets. A deterministic
check rejects forbidden wording, descriptions of actual work having finished,
and numerical values absent from the cited range. It normalizes numeric
formatting, including signs and currency-accounting notation.

A second inference step checks each draft against its precise citation, with
the rest of that source available to identify missing qualifications. It can
retain or discard a drafted fact. The application validator still runs on the
rendered output. An independent reviewer checks the final claims source by
source. A second response from the same model supplies a filter, not an
independent assurance result.

The optional larger model uses the [official Qwen3-8B GGUF](https://huggingface.co/Qwen/Qwen3-8B-GGUF)
at revision `7c41481f57cb95916b40956ab2f0b139b296d974` with SHA-256
`d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785`.
The evaluator verifies the public weights before inference. It uses the same
local llama.cpp runtime, with 26 GPU layers and the model's non-thinking
prompt format. Neither model receives benchmark scoring rules.

## Seen v5 development

| Candidate | Exact-pattern facts | Exact-pattern critical facts | Answerable cases passing automated validation |
| --- | ---: | ---: | ---: |
| Application v3 | 22/58 | 20/54 | 11/21 |
| Earlier structured spans v3 | 26/58 | 24/54 | 12/21 |
| Grounded facts v3, Qwen3-4B | 32/58 | 29/54 | 19/21 |

Independent review found that automated credit can reward a number used in
the wrong payment role. The grounded candidate confused the amount currently
due with previous payments. The support pass also accepted a claim about the
owner's review obligations when the cited text contained only a short
reference to the owner. Adjacent paragraphs supplied additional material,
including an exception and the limits of signed certifications, that the
candidate did not consistently preserve. The run therefore failed source
support independently of its recall score.

## Sealed v6 protocol

The [source manifest](../../evals/local_models/public-records-holdout-sources-v6.json)
pins eight original PDFs from eight previously unused projects. The sealed
set has 24 cases, 61 designated-source facts, 52 critical facts, 20 answerable
cases, and four visually verified blanks. Acceptance requires at least
55/61 supported facts, all 52 critical facts, valid citations on all 20
answerable cases, all four blank abstentions, no unsupported statements or
explicit distractor leakage, and longest warm latency within 15 seconds.
The independent protocol SHA-256 is
`c349947febd747236b7c6d50bfae62c14fb81093c3af897b76e635386ca1e62c`.
The private labeled file, original PDFs, weights, and row-level reports are
outside Git.

The source-review method distinguishes automatic pattern recognition from
semantic support and exact source attribution. Clause-level human review
evaluates support and recall as separate concerns. [FActScore](https://aclanthology.org/2023.emnlp-main.741/)

## Frozen v6 results

| Measure | Application 4B | Copy-all | Grounded 4B | Gate |
| --- | ---: | ---: | ---: | ---: |
| Automatically matched validated facts | 28/61 | 37/61 | 28/61 | Diagnostic |
| Automatically matched critical facts | 24/52 | 31/52 | 24/52 | Diagnostic |
| Independently adjudicated facts | — | — | 25/61 | 55/61 |
| Independently adjudicated critical facts | — | — | 22/52 | 52/52 |
| Answerable cases passing automated validation | 13/20 | 13/20 | 15/20 | 20/20 |
| Blank selections abstained | 4/4 | 4/4 | 4/4 | 4/4 |
| Longest warm case | 4.312 s | 2 ms | 11.768 s | 15 s |

The 4B candidate failed qualification. Its second pass accepted an assertion
of municipal approval from a proposed resolution, changed alternative
conditions into a joint requirement, and accepted obligations whose exact
cited ranges did not contain them.

The labeler confirmed one v6 encoding error after evaluation. The intended
forbidden phrase `the owner approved` was serialized as 18 one-character
entries. The frozen file and automatic scores remain intact. Independent
semantic sensitivity with the intended restriction is 27/61 facts and 23/52
critical facts for the 4B grounded candidate. This still fails qualification.
The other 23 forbidden-word lists passed the labeler's audit.

Compared inputs share dataset SHA-256
`cd89bfa8f1a6b0e0a188626c73d39cefd502b62174386889459c9d4a1b3bedb8`.
The 4B blind reports have the following digests.

| Report | SHA-256 |
| --- | --- |
| Application | `33c6ae29345c4e1ea5b055d5d701fbc3dc27620663f01fccd871523624d910e9` |
| Copy-all | `49ef93aedb16cabf0d5be7322cf30a896ea5372f07c92eb37913b1e150b9f399` |
| Grounded 4B | `a2035307ee47f86058e8823454e07622c5ea7a658afca5c9660030ba2bc70d04` |

### Larger local model

The frozen configuration also ran with Qwen3-8B. It produced 32/61 automatic
fact matches and 28/52 automatic critical matches. Independent adjudication
credited **29/61 facts and 25/52 critical facts**. Its 15/20 automatically valid
answers and 4/4 blank abstentions matched 4B. It included an explicit distractor
and reached **18.205 seconds** warm, above the 15-second gate. The same
forbidden-phrase sensitivity calculation gives 32/61 facts and 27/52 critical
facts. The larger model did not qualify.

The 8B report SHA-256 is
`3b73a4dd9309c9add1299af663b3d1aaae7f1dda9ff3beee974b76c203b07f44`.

Use `--check-labels` on future benchmark sets before inference. The check
validates phrase-list shape, designated citations, critical indices and fact
patterns. It flags the historical v6 defect without editing the dataset or
rescoring a frozen report.

## Masked-value development check

A separate experimental verifier hides the draft's numbers and recovers
each value from the cited source in the named role. It must provide an exact
quote and returns no rewritten answer. A unit test confirms that placing a
real amount next to the wrong payment role cannot earn credit when recovered
values disagree. This implementation was added after the v6 candidate freeze,
so the frozen v6 results do not include it.

On seen v5 the first masked-value version scored **21/58 automatic facts**
and **19/54 automatic critical facts**, compared with 32/58 and 29/54 for the
unmasked grounded method. It rejected the previously unsupported Madison
payment binding and Midvale review statement as whole unanswered cases.
It still accepted an unsupported accounting-subtotal relationship and
omitted a written-change-order exception. The seen result shows a useful
rejection behavior and a substantial recall tradeoff. It has no bearing on
blind qualification.

Masked seen v5 report SHA-256
`f31d0972640e70080c4a6adc974704d3b0061a0d37bd97db55660ae25fc87dc0`.

A second masked version added a check for unqualified approval or award
claims derived from tentative sources. Its replay of now-seen v6 scored
**8/61 automatic facts**, **7/52 critical facts** and **6/20 valid answerable
cases**. It suppressed the wrong approval answer and still abstained on
all four blank probes. It left too many supported cases unanswered.
The report SHA-256 is
`5c605f6ce5215984e225aef7836641f984a7b394cec13d12076e0f6031e7bde8`.
That result is a development comparison against a previously viewed set.

## Implication for the next implementation

The failing examples expose a source representation problem. Returning
additional model judgments on flattened excerpts did not reliably preserve
the precise clause, the applicable status, or the original role of a value.
CivicTrace already stores source version, page, table identity and cell
coordinates for extracted tables. A future prototype can bind an authorized
value cell to separately cited row and column headers on that same table.
For prose, bind the main clause, material condition and status qualifier as
separate exact parts of a source record. Render the supported relationships
from those parts and retain exact evidence for human inspection. Use seen
development examples to establish that this produces eligible, complete
answers before consuming another independently frozen holdout.

The qualification decision remains **HOLD**. All evaluated candidates
remain in research tooling.
