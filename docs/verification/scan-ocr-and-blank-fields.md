# Scan OCR and blank-field follow-up

The [generalized scan OCR candidate](general-scan-extraction.md) adds a later
comparison with separately frozen source pages.

The strict appliance now uses PyMuPDF's bundled Tesseract engine with pinned
English language data. It runs OCR on eligible pages, including sparse native
labels over a scan. OCR text is emitted as regions in the original page's
coordinate frame. Matching native text at the same location takes precedence.
Native table extraction remains in use for digital PDFs. Scanned table cells
still need separately validated row and column reconstruction.

The local summary adapter returns structured abstention for empty selections and
selections consisting only of recognized blank value notes. Named signature
and approval caveats and notes accompanying other usable evidence stay in scope.
An API regression confirmed that a scoped empty table cell returns an abstention
and that review cannot turn it into an accepted summary.

## WSL2 results

The [existing public-record benchmark](local-summary-public-records-v1.md) was
replayed on the same eight one-page derivatives through rootless Podman.

| Check | Previous strict image | OCR candidate |
| --- | ---: | ---: |
| Checked fields across the eight pages | 5/15 | 9/15 |
| Checked fields across the five scanned pages | 0/10 | 4/10 |
| Valid page bindings | 8/8 | 8/8 |
| Roanoke fence quantity and unit in the same row | Yes | Yes |

The four additional matches were on the Indianola payment scans. The David City,
Warren, and San Antonio scans still missed all six checked fields. The candidate
image ID was
sha256:6c4688a093288531d0972bd025980e59b022c9fc945397ddf0bc4cda254b0ea2.
The appliance checked the pinned English data at build time. The raw benchmark
report is kept locally as packaged-scan-ocr-v1-reviewed.json.

| Summary regression set | Facts | Material caveats | Structured abstentions |
| --- | ---: | ---: | ---: |
| Public development | 38/40 | — | 2/2 |
| Previously seen public holdout replay | 12/17 | 3/5 | 2/2 |

The final replay used the existing local-summary-v3 prompt. The holdout replay
measures regression behavior following the blank-field change. Future acceptance
still needs fresh projects and materially better caveat recall.

Four strict normal-path tests passed against the candidate image, covering the
digital PDF, image and CSV path, mixed and rotated PDF scans, and large PDF and
PNG rasters. The targeted portable suite passed 89 tests. Ruff and mypy passed.
Independent source review verified the raster sizing and duplicate-region fixes.
Full containment and final-image release qualification are separate gates.
