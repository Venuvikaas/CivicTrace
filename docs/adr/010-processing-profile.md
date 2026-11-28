# ADR 010 — Processing profile, sandbox contract, heuristic extractors

**Current status:** ADR027 supersedes the execution boundary. The historical
in-process helper below was not OS isolation; it now refuses parser callbacks.
Native work requires the strict appliance or an explicitly pinned unsafe synthetic
profile. Actual Linux containment remains blocked on the Windows verification host.

**Implementation decision:** Phase 3 ships a versioned `ProcessingProfile`
(`profile-v1`, schema `processing-normalized-v1`) and a deterministic
heuristic extraction path (native-text spans, pipe-marker tables, PNG image
regions, rule-based classification) standing in for the pinned
PyMuPDF/Docling/PaddleOCR adapters. Every run persists raw engine output and
normalized JSON as hash-addressed derivatives with processor versions, plus a
canonical result digest, so future adapter swaps stay benchmark-comparable.

**Historical implementation:** `sandbox.execute_stage` checked outputs after
executing a callable in the worker. It did not restrict the callable's filesystem,
network, memory or elapsed execution. These were unfulfilled security claims,
replaced by ADR027's fail-closed supervisor and bounded observation contract.

Required stages (`inspect`, `render`, `extract`, `normalize`) block
completeness; optional stages (`layout`, `tables`, `images`) degrade to
`partial` with explicit diagnostics. OCR runs only for pages needing it and
marks output low-confidence with `needs_visual_verification`. Corrections are
annotations (propose with `source_write`, accept/reject with `review`); raw
extraction is never overwritten.

Alternative: vendor real PDF/OCR engines now (rejected: keeps Phase 3
reproducible without GPU/model weights; adapters plug in behind the same
contracts in Phase 8/9 benchmarking).

Consequences: benchmark gates must re-run when real adapters replace
heuristics; run keys (`source_hash + profile_version`) invalidate cached
derivatives automatically. Reversal: add adapter behind `EmbeddingProvider`-
style port without touching application commands.
