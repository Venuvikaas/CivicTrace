# Recipe evidence qualification

This protocol supersedes the pooled fact gate for future qualification.
Historical source-record runs keep their original scores. The sealed v12
reserve was left unrun when the protocol changed. Keep it out of the
development corpus. A final benchmark needs a fresh independently sampled
set written for this protocol after candidate, form variants, field rules,
sample size and processing configuration are frozen.

## What qualifies

| Document family | Designated fields |
| --- | --- |
| Bid tabulations | Item and bidder identifiers. Printed quantities, units, unit prices and extended amounts under the applicable bidder and price headings. |
| Pay applications | Application and line identifiers. Period dates, work quantities and units, prices and amounts with the stated current, previous or cumulative column. |
| Change orders | Change and contract identifiers. Printed affected quantities, units, adjustment amounts and dates with their original roles. |

Designated facts must be usable by the existing quantity variance, amount
line recomputation, milestone date or identifier equality recipes. Preserve
the value verbatim and cite the source version, page and exact region.
Table citations also need the printed row, leaf column and any group
heading needed to disambiguate the role. A date printed near a change
identifier does not establish that it is the approval date.

The reviewer sees source wording, including conditions and approval
status, even though ordinary prose facts sit outside the recall
denominator. Adjudicate lost material caveats, unsupported statements,
wrong-field outputs, blank-field claims and distractors independently.
Each is a zero-tolerance error. A missing designated value reduces recall
and is displayed as **Not found, check the source**. Review and
verification still precede controlled reconciliation.

## Native and assisted routes

- Native-text PDF selections within the registered document families
  contribute typed facts to recall. The extractor supplies source spans,
  row and column proof. The model can rank and select existing IDs.
  The renderer copies stored text and citations.
- Scan assistance displays the selected original region and OCR readback
  from ingestion. It reports unavailable OCR explicitly. Scan content
  never enters the recipe selector and earns no native fact credit.
- For a mixed packet, assign modality per selected page or region under
  the frozen routing rule. Keep a native field in the native denominator
  if the candidate misses it or falls back to human reading. Count a
  scan-assisted selection only when independent review confirms its
  modality. A hidden OCR layer is still scan content.

The local selected-evidence operation blocks images and OCR-required PDF
pages before model initialization. Older isolated PDFs need current
scan-routing metadata. The review viewer displays the original selected
PDF crop and raw extracted text, with accepted corrections shown
separately. The local model only returns IDs. A deterministic renderer
copies complete stored excerpts and their citations.

The evaluation-only recipe query in `evals/local_models/recipe_review.py`
has separate native preparation and query entry points. It returns
every unambiguous match for a registered printed field without an
inference call. Missing and ambiguous fields have an explicit not-found
status. Scan readback follows the separate assisted route. The
application still needs worker persistence for
these typed artifacts and a recipe-specific request interface before a
full end-to-end acceptance run.

## Gates and timing

The native floor is a **90% one-sided lower bound at 95% confidence**.
Group related packets, duplicate pages and revisions under the same
independently sampled project. A project contributes its fraction of
supported present fields. Each project has equal weight. This keeps
partial credit and limits the effect of many correlated facts from one
source. Also report ordinary fact recall, field misses, blank probes and
per-family counts. Use the prespecified project sample with no optional
stopping. [Bounded-variable Chernoff–Hoeffding reference](https://emiliekaufmann.github.io/TheseEmilie.pdf#page=44)

Score zero harmful outputs separately from recall. Report scan-assistance
coverage, OCR availability, and use of the model on scans separately
from native recall. Scan qualification requires a usable crop and zero
AI claims or scan inputs to the model.

Record a 15-second maximum from the query boundary through authorization,
retrieval, selection, citation validation and rendering. Record
ingestion availability, latency, artifacts and processor version
separately. OCR, vision recovery and native parsing for this workflow
belong in the existing asynchronous processor. Tesseract already runs
there on the strict path. A Docling-based alternative needs pinned
offline dependencies, bounded output and resource use, and a successful
strict-isolation qualification of its actual worker image before use.

## Execute the independent score

Use the private adjudication ledger produced after verifying the hashes
of the frozen candidate, benchmark and query report. Give every reviewed
field one outcome and tag its form and independent project. Report wrong
assignments as wrong fields even when the printed number itself matches.
Include query completion and elapsed time for every case. A
development ledger can report metrics and help compare changes.

```bash
python -m evals.local_models.recipe_acceptance \
  --ledger "$ledger" --ledger-sha256 "$ledger_sha256" \
  --benchmark "$benchmark_roster" --candidate-freeze "$candidate_freeze" \
  --report "$query_report"
```

The scorer refuses ledger entries that omit or reclassify a frozen case,
field or blank probe. It compares the case mode, project and form with
the frozen roster and verifies each supplied artifact digest.

The private development inventory contains 101 cases across 42 recorded
projects, including 30 bid tabulations, 20 pay applications and 51 change
orders. Ninety-five cases have historical scores and six newly labeled
pay-application cases are ready for development scoring. All crops were
checked against the original PDFs. The manifest identifies five crop
boxes reconstructed from historical page-only references. Its SHA-256
is `4900768bf1eb7ac1546a2c3e9b272048f852c40217b0493a3310a688cd189c2b`.
The recipe protocol still needs a full typed development replay before
the one-time final seal.


## Development smoke checks

On an already-scored native bid tabulation, preparation produced 30
records and the typed query returned all three requested total costs
with their printed rows and bidder headings. Preparation took about
2.17 seconds and the in-memory query took 7 milliseconds. On a single
already-seen pay-application crop, OCR preparation took about 5.46
seconds. Six assisted cases read back 15 requested fields for human
review with zero model calls. The longest in-memory scan query took
about 2.01 milliseconds. These timings exclude application
authorization and serialization. They are development smoke checks
and supply no qualification credit.
