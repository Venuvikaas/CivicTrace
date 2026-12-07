# Public-records local summary evaluation

Verified on 7 December 2026 with the pinned local Qwen model under WSL2.
The [source manifest](../../evals/local_models/public-records-sources-v1.json)
lists nine official PDFs and an official HTML packet whose downloaded bytes
were checked against SHA-256. The [24 development cases](../../evals/local_models/summary-dev-public-v1.json)
cover seven project groups. PDF locators are one-based PDF page numbers. HTML
locators are the named sections in the agency transcription. Fort Worth's
online record remains a candidate. A stable local copy was unavailable.

## Model results

The reference run used short, human-curated descriptions of the selected
records. The PDF run used native text or Tesseract OCR from
[preregistered page regions](../../evals/local_models/public-records-clips-v1.json)
for seven of the same cases. Cases and scoring were frozen at `1ea5d59`. The
PDF regions were frozen at `cfd9e8b` before their inference run.

| Measure | Curated references | Same seven references | Seven original PDF regions |
| --- | ---: | ---: | ---: |
| Fact matches with the designated citation | 35/40 | 12/12 | 9/12 |
| Responses that passed schema and citation validation | 24/24 | 7/7 | 7/7 |
| Answerable cases that returned cited prose | 22/22 | 7/7 | 5/7 |
| Required structured abstentions | 0/2 | No negative cases | No negative cases |

Independent review found all 32 reference-run statements supported by their
curated excerpts. David City's hyphenated “to-date” triggered one scorer
false negative. The frozen score remains 35/40 and the manually adjudicated
recall is 36/40. The four genuine omissions were the Indianola payment
period, the county's discretion to direct flowable fill, the original bid's
separate signature requirement, and the signatures already recorded on the
Cedar Lake change order. The Warren and San Antonio responses described
unreadable or blank material without fabricating amounts. They returned
cited prose instead of the required abstention flag.

On the PDF inputs, Indianola's amount and retainage fields survived OCR.
The model reported both conflicting application numbers in the other
Indianola case, but also wrote a clause as if approval were established.
The excerpt is from a **proposed** resolution. The two David City crops
returned abstentions after OCR, although their references were answerable.
The CAG summary included both reported quantities, but the comparison
sentence lacked explicit attribution to the audit. Numeric presence,
citation validity, and preservation of status caveats are separate checks.

## PDF extraction probes

[Eight original pages](../../evals/local_models/public-records-extraction-v1.json)
were probed with PyMuPDF 2.1 native text and Tesseract 5.3.4 at 300 dpi with
the English model and PSM 11. The San Antonio page was rotated to read its
landscape table. Native extraction matched four of 15 labeled fields and
OCR matched nine of 15. Both Indianola scan pages yielded their selected
fields with OCR. Neither method matched the two labeled fields on each of
the David City, Warren, and San Antonio scans. These are page-level field
spot checks. They do not score cell alignment, handwriting accuracy, or
CivicTrace's packaged processor.

## Reproduce offline after acquiring the originals

Save each hashed entry from the source manifest under its exact filename in
a private directory, such as `$HOME/.local/share/civictrace/public-records-v1`.
Use the [local model setup](../runbooks/local-dev.md#enable-local-ai-summaries)
and a Tesseract installation with English data. The runners require matching
original hashes, and report files must be new. The generated reports can
contain text from the source pages, so keep them with the local originals.

```bash
records="$HOME/.local/share/civictrace/public-records-v1"
export CIVICTRACE_ENV=development
export CIVICTRACE_LOCAL_SUMMARY_DIR="$HOME/.local/share/civictrace/summary-b12923"

python -m evals.local_models.summary_dev --dataset public-v1 \
  --source-dir "$records" --report "$records/reference-new.json"
python -m evals.local_models.public_records --source-dir "$records" \
  --tesseract "$(command -v tesseract)" --report "$records/extraction-new.json"
python -m evals.local_models.summary_dev --dataset public-v1 \
  --source-dir "$records" --tesseract "$(command -v tesseract)" \
  --report "$records/pdf-summary-new.json"
```

Only links, hashes, authored annotations, test definitions and results are
tracked. Keep all pages of a project in one split. This is an exploratory
development set. AI expansion stays on hold pending reliable abstention,
faithful status caveats, and broader extraction coverage. Production
release gates are outside this run.

## Packaged processor comparison

All eight one-page PDF derivatives ran through the review appliance
`sha256:a25991b3a6df253ae6e641e4880c4cf6b043e52aabcbc37a090306b8661dac66` on
rootless Podman. Each returned the correct derivative page binding. The
report records each original page number and its derivative hash separately.
One-page derivatives keep long agenda packets within the processor limits.

| Page group | Packaged processor | Standalone OCR |
| --- | ---: | ---: |
| Indianola memo, two fields | 2/2 | 2/2 |
| Indianola July and August payment scans, four fields | 0/4 | 4/4 |
| Roanoke revised bid form, one field | 1/1 | 1/1 |
| David City, Warren, and San Antonio scans, six fields | 0/6 | 0/6 |
| CAG audit narrative, two fields | 2/2 | 2/2 |
| **Total** | **5/15** | **9/15** |

The Roanoke table output placed the fence description, `164` and `LF` in the
same extracted row. The five scan pages returned a few text spans but no
matched fields and no OCR-unavailable flag. The appliance reports heuristic
OCR capability, so page text presence or successful processing is insufficient
evidence that the scanned table was read. The Indianola payment miss is an
extraction issue. The proposed-resolution wording failure was observed on
readable native text and belongs to summarization.

To reproduce, configure the named local processor image and strict runtime
using the [processing isolation runbook](../runbooks/processing-isolation.md),
then run:

```bash
CIVICTRACE_PROCESSING_ISOLATION=strict python -m evals.local_models.public_records \
  --source-dir "$records" --packaged --report "$records/packaged-new.json"
```

This comparison uses the cached test appliance. Final-image qualification
requires its own acceptance run.
