# General scan extraction candidate

The candidate uses generic orientation detection, crop selection from image
ruling, and conservative row and column reconstruction. Filename, project,
expected text and labeled coordinates play no role in the processor. Those
details live in the [benchmark manifest](../../evals/local_models/scan-fields-v2.json).
Document language support remains English.

## 1. Source labeling

The diagnosis labeled six fields on the original David City, Warren and San
Antonio pages using top-left PDF points. The David City change-order digit is
difficult to read. The San Antonio print labels and low-quality handwritten
amounts are distinct evidence. Retain that distinction when counting exact
matches.

The validation split contains independent pages from East Gull Lake, Floodwood
and Rowlett. It was committed before candidate implementation. East Gull Lake
is an original scanned payment application rendered to a bounded raster
derivative because the original one-page PDF derivative exceeds the 16 MiB
input limit. Floodwood and Rowlett are controlled raster versions of digital
public records. The manifest pins the original PDF hashes and page locations.
The validation set has nine positive fields, three explicit grid-binding
checks, and one visibly empty signature area.

## 2. OCR diagnosis and implementation

A development-only experiment compared crop-level Tesseract segmentation modes
6, 7 and 11. It also compared 300 dpi with about 500 dpi, contrast stretching
and clockwise/counterclockwise 1.5-degree deskew trials. With labeled crops
rotated upright where necessary, the padded 300 dpi trial reported the two
printed San Antonio headers and the Warren payment header. Neither higher
resolution, the contrast trial, nor either deskew trial added an exact field
beyond that result. The implementation keeps automatic quarter-turn detection
and geometry-selected crops inside the strict appliance. Diagnostic crop
scores are not appliance scores.

The candidate uses checksum-verified language and orientation data. Its
secondary OCR uses fixed options, bounded grayscale input and timeouts.
Published region coordinates are inverse-mapped into the original page.
OCR remains subject to the existing container ceiling and requires visual
verification.

## 3. Scanned table geometry

Reconstruction requires intersecting horizontal and vertical rules and supported
cell boundaries. Words are assigned by overlap, with recognized signs, currency
and percentage punctuation preserved. Blank-looking cells are left without a
value. Complex or incomplete grids can still produce text regions. Native tables
take precedence. The existing aggregate cell and text limits apply before
optional scan tables are appended.

The strict synthetic grid check verified two numerical rows and a unit, original
coordinates, a blank cell and low-confidence observations. A portable
test covers separately recognized minus, currency and percent tokens.

## 4. Strict results and decision

All runs below used rootless Podman under WSL2. The candidate image ID is
sha256:4a5a6319b1d14e773771eb29327ea35b459f3ef3dcdd7edf2b5a66f2fd679259.

| Measure | Prior strict image | Candidate |
| --- | ---: | ---: |
| Original benchmark field matches | 9/15 | 10/15 |
| Original benchmark page bindings | 8/8 | 8/8 |
| Roanoke quantity and unit in row 11 | Both present | Both present |
| Frozen validation exact values at the labeled location | 5/9 | 5/9 |
| Frozen validation positive row and column checks | 0/3 | 0/3 |
| Frozen validation empty region free of alphanumeric OCR | 1/1 | 1/1 |
| Frozen validation pages with an emitted ruled table | 0/3 | 1/3 |
| Frozen validation page bindings | 3/3 | 3/3 |
| Slowest frozen validation page | 18.12 s | 18.14 s |

The gain on the original benchmark was the San Antonio bidder label. The
candidate returned a ruled table on Floodwood. Dense Rowlett yielded no
reconstructed table, and the checked fields on David City and Warren still
missed. The frozen blank-area check measures extraction only. The portable
suite separately exercised the existing structured abstention and acceptance
rules.

Five normal-path strict tests and 90 targeted portable tests passed. Ruff and
mypy passed. Independent source review closed the findings on preserving
numeric punctuation, retaining reconstructed tables after span deduplication,
and combining native and scanned output within the contract limits.

This stays a research candidate. The validation set does not establish a
general improvement in exact value recovery or successful dense-grid binding.
Use a fresh validation split to assess the next change. Full containment,
final-image qualification and production approval remain separate.

To reproduce, use the [strict processing runbook](../runbooks/processing-isolation.md)
with the intended image, then run evals.local_models.public_records with
--packaged for the eight-page benchmark and evals.local_models.scan_fields with
--split validation for the frozen set. Both runners take --source-dir and
--report. Keep the raw reports and source PDFs in the local evaluation directory.
