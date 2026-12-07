# Paired public-scan OCR benchmark

Run on 8 December 2026 in WSL2. The [frozen sources and score windows](../../evals/local_models/public-scan-model-comparison-v1.json)
cover four new projects. Arlington, Canby, and Oxnard are controlled raster
copies of digital bid tables. Ledyard is an original scanned payment form.
Every page was rendered to the same 200 dpi image-only PDF bytes for both
engines. Both reports agree on the manifest and all four input SHA-256 values.
Source PDFs, OCR text, and downloaded model artifacts remain local.

The baseline is the latest tested strict Tesseract research appliance from
[the general scan evaluation](general-scan-extraction.md), image
`sha256:4a5a6319b1d14e773771eb29327ea35b459f3ef3dcdd7edf2b5a66f2fd679259`.
The candidate is Docling 2.156.0 with RapidOCR 3.10.0 using ONNX Runtime 1.32.0, Heron layout, and TableFormer V1 Accurate with
cell matching. It used local CPU weights and one thread. It ran outside
the strict appliance on public inputs only. Neither engine saw evaluation
labels during processing. The WSL2 host used an Intel Core 7 240H.

## Accuracy

| Measure | Strict Tesseract | Docling candidate |
| --- | ---: | ---: |
| Exact values at the labeled location | 8/19 | 16/19 |
| Exact payment-form values | 3/6 | 5/6 |
| Table values with correct row | 0/13 | 0/13 |
| Table values with correct column | 0/13 | 4/13 |
| Table values with both correct row and column | 0/13 | 0/13 |
| Credited fields after the binding requirement | 3/19 | 5/19 |
| Blank probes with no localized alphanumeric output | 3/4 | 4/4 |
| Page bindings | 4/4 | 4/4 |

An exact amount on the correct part of the page is a diagnostic match.
For table credit the value and both labeled anchors must belong to
the appropriate row and column in the same reconstructed table.
The six payment-form values use their pre-labeled field positions.
The four blank probes measure absence of localized alphanumeric output.
That measurement cannot distinguish a blank field, an unread handwriting
mark, or a region the engine missed. It establishes no signature verdict.

Docling kept all eight baseline exact matches and added eight. On the scanned
Ledyard form it recovered the certified amount of $117,811.80 and total
retainage. On Oxnard it recovered all four labeled values at their locations,
including sewer-line quantity 150. None of the 13 tabular fields passed the
full binding check in either engine. Docling reported six tables across four
pages. Its Canby conversion reported success after TableFormer hit its
1,024-step structure limit and kept that table's text in a single cell.

## Runtime

| Page | Strict request wall time | Initialized candidate conversion time | Status |
| --- | ---: | ---: | --- |
| arlington.pdf p. 1 | 5.66 s | 51.01 s | success / success |
| canby.pdf p. 18 | 7.53 s | 106.20 s | success / success |
| oxnard.pdf p. 1 | 9.62 s | 83.25 s | success / success |
| ledyard.pdf p. 1 | 4.68 s | 11.50 s | success / success |

Median measured wall time was 6.59 s for the strict
requests and 67.13 s for the initialized model
conversions. Model pipeline initialization added 2.71 s
before the first page. The candidate process peaked at
2945 MiB RSS. These single observations
cover different runtime work. Tesseract includes the strict appliance
path and Docling ran in an initialized process.

Keep the current CivicTrace processing path. Docling improved OCR value
recognition on this set, and table provenance remains the limiting result.
The candidate's latency, memory use, and eligibility for strict isolation
remain outside deployment qualification. Three controlled rasters and one
original scan give limited coverage of actual scan conditions.

## Reproduce

Use the [strict processing runbook](../runbooks/processing-isolation.md),
the baseline image above, and the source manifest. Download the originals
to a private directory using their exact filenames. The runner checks each
original hash and derives the benchmark raster PDF. The model toolchain
used Docling Core 2.110.0, Docling IBM Models 4.0.5, PyTorch 2.12.0+cpu,
TorchVision 0.27.0+cpu, and PyMuPDF 2.1.

- Baseline command module is evals.local_models.compare_scan_engines with
  --engine tesseract, --source-dir, and a new --report path.
- Candidate model download uses docling-tools models download layout
  tableformer rapidocr --output-dir ARTIFACTS. Run the same module using
  the isolated model environment, --engine docling and --artifacts ARTIFACTS.
  Set HF_HUB_OFFLINE=1 for inference. Remote model services are disabled.
- The compare_reports function checks exact input identity and returns the
  paired totals. Report files from the measured run are tesseract-final.json
  and docling-final.json in the private evaluation directory.

| Candidate artifact | SHA-256 |
| --- | --- |
| docling-project--docling-layout-heron/model.safetensors | 00333a43451945aaf89db8ca9c0a17e75d1537c17db60fdb91aa95f4c7929e0c |
| docling-project--docling-models/model_artifacts/tableformer/accurate/tableformer_accurate.safetensors | 2a7d6c924b3cd12fb99a09280ca9c33a89c5d60b93253617d2e088c1a40374d9 |
| RapidOcr/PP-OCRv6_det_small.onnx | 090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f |
| RapidOcr/PP-OCRv6_rec_small.onnx | 6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884 |
| RapidOcr/ch_ppocr_mobile_v2.0_cls_mobile.onnx | e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c |
| RapidOcr/ppocrv6_dict.txt | b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d |
