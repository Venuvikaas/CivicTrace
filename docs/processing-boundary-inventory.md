# Untrusted-content entry-point inventory — ADR027

Checkpoint: `031bc40e249df82cacac08b8f33be299a05fedbb`. Focused execution-path review,
not a broad repository audit. A = bounded-byte/data handling; B = complex untrusted
parser; C = rendering trusted structured data with output validation. **All Linux
containment below is implemented/configured, not runtime-verified on Windows.**

| Entry / caller | Class, library | Boundary / privileges / outputs / failure |
|---|---|---|
| HTTP upload streaming; ingest size/hash/MIME prefix | A, Starlette/stdlib SHA-256/struct/UTF-8 | Authenticate and authorize before bounded streaming; 16MiB ceiling; no filename/MIME authority; static typed rejection |
| `safety.check_pdf` header/trailer | A, byte predicates | No qpdf execution in API; envelope screen only, never a full PDF safety verdict; no document bytes in errors |
| `safety.scan_bytes` | A, EICAR signature predicate | Bounded search only, honestly labelled stub; configured external ClamAV is refused pending a confined scanner |
| `safety.inspect_zip` from upload finalize | B, Python zipfile | Bound upload-session/workspace/case/digest request → appliance; no unpacking; reject traversal/backslash/drive/device/symlink/encryption/ratio/count hazards; return closed archive facts |
| PDF page count/metadata/layout inspection | B, PyMuPDF **2.0** | `extract` facade → runner → private `document_engine`; no DB/store credentials; only bounded page/diagnostic observations return (arbitrary PDF metadata is discarded); malformed/large output rejects whole result |
| PDF text/font/image interpretation and table extraction | B, PyMuPDF **2.0** / MuPDF | Same appliance; page/region/cell bounds; no source artifact write/mount; JSON observations only, app-generated persisted identities |
| PDF rasterization/preview server | B if enabled | No binary PDF raster/tile endpoint currently exists; `render_pages` reads geometry inside appliance. No unrestricted server preview path added |
| PNG/JPEG/TIFF decoder/geometry | B, MuPDF **2.0** | Strict appliance decodes and checks pixel bounds; no bitmap/filename output import. Unsafe synthetic header heuristics are not decoder-containment evidence |
| OCR selection | B, legacy optional PaddleOCR adapter | Not imported by API. Supported appliance disables model downloads/network and records OCR unavailable/partial. No real OCR/model-quality guarantee |
| CSV rows/cells | B, Python **3.12.10** csv | Appliance only; 4096-character fields, 1000 rows, 100 columns, 20,000 cells; bounded JSON import |
| XLSX XML/Office/LibreOffice/Docling/Tesseract | B, not installed/supported | No conversion/interpreter execution; archive metadata can be checked, actual document conversion fails `unsupported_type` |
| Reprocess/retry/API run | B | Same full bound bundle, not per-stage in-process callables. Existing ADR025 identity and ADR026 scope precede execution; active generation rechecked before import |
| Legacy `sandbox.execute_stage` | B, removed unsafe callback path | Always `in_process_parser_forbidden`; a separate bubblewrap probe is no longer misrepresented as callable containment |
| Fixed report HTML/text projection | C, bounded stdlib HTMLParser | Fixed escaped passive grammar; no resource/HTML loader, user markup, font paths or network fetch; bounded text/line plan |
| Native report creation / hostile PDF inspection | B/C, PyMuPDF **2.0** | `report_renderer` → same runner → `report_worker`; portable raw child launch removed; existing canonical/hidden-payload checks retained; unavailable strict backend blocks |
| Signed ZIP framing / CRC / manifest / Ed25519 | A, closed six-entry bounded framing, cryptography | Trusted verifier retains signatures, exhaustive digests and external operator trust. No general ZipFile reader in download path; no sandbox boolean establishes signer trust |
| Signed ZIP DEFLATE | B, Python zlib | Explicit isolated decoder port; 8192-byte streaming, 8MiB expanded member ceiling. Parent rechecks declaration/CRC/digests/signature; no backend gives typed `zip_processing_required` |
| Signed ZIP writer | C, stdlib ZIP_STORED | Writes six fixed names from approved bounded projection, no untrusted archive parse or path selection |
| Object store read/write/download | A, filesystem/S3 | Trusted app only; authorized immutable source selection. Entire roots/keys/handles are never sent to appliance; runtime cannot select output paths |
| Browser PDF.js preview | B, installed browser PDF.js worker | Receives authorized bytes, not server credentials. Browser/user-agent boundary, **not** the server OCI boundary; browser engine/worker vulnerabilities and browser confinement are not certified here |
| Fixture generators / retained read-only demo verifier | C, operator synthetic tools | Not arbitrary-upload handlers. This milestone uses inventory hashing only on Riverside; never invokes its parser/reprocessing for coverage |

## Common limits and actual status

`processing_contract.py`: 16MiB decoded input, 24MiB request, 12MiB structured result,
64KiB stderr, 100 pages, 10,000 regions, 100 tables, 20,000 cells total, 128 images,
40 million pixels/image, 4096 characters/text field, one million aggregate extracted
text characters, finite geometry/confidence and closed keys. Arbitrary output files
and paths are not a supported result type; native report output is one bounded PDF.

Archive metadata: 1000 entries, 64MiB declared uncompressed content, ratio 100 for
large archives, fixed supported methods. Signed-package limits remain their v2
contract (six entries, 16MiB package/total, 8MiB member, ratio 200). PDF nested object
depth/embedded decompression expansion has no independent complete parser-proof bound;
the configured process memory/CPU/PID/tmpfs/deadline ceilings limit impact. Real OCR,
arbitrary Office formats, multilingual rendering and every decompression bomb are not
claimed supported or safe.

Strict filesystem/network/resource restrictions are listed in ADR027/runbook. Windows
native unsafe runs enforce protocol/time/pipe bounds only. Actual Linux attack tests
must pass before claiming OS enforcement; a skipped test or mocked CLI is not proof.
