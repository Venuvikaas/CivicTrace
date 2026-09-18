# ADR 007 — Canonical coordinates: PDF points, origin top-left after rotation

**Implementation decision:** store page dimensions + source transform;
canonical bbox in PDF points with origin top-left after normalized rotation.
Viewer overlay must round-trip within documented tolerance (golden PDFs,
Phase 3). Reviewer corrections are annotations on new derivative versions,
never overwrites of extraction.

Alternative: pixel coordinates (rejected: resolution-dependent).
