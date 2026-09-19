"""Phase 3 domain: versioned processing profiles, coordinates, diagnostics.

Canonical coordinates (ADR 007): PDF points, origin top-left after normalized
rotation. Page dimensions + source transform are stored; every bbox is
validated against its page. Reviewer corrections are annotations that create
a new derived text version — never overwrites of extraction.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

# Versioned processing profile. Parser/model versions are part of the run key
# so retries reuse cached derivatives only for the identical profile.
PROFILE_VERSION = "profile-v1"
PROFILE: dict[str, Any] = {
    "profile_version": PROFILE_VERSION,
    "schema_version": "processing-normalized-v1",
    "raw_schema_version": "processing-raw-v1",
    "parsers": {
        "pymupdf": "heuristic-fake-1.26-compat",
        "docling": "heuristic-fake-2x-compat",
        "ocr_primary": "paddleocr-fake-ppocrv5",
        "ocr_fallback": "tesseract-fake-5.5",
    },
    "coordinate_system": "pdf-points-top-left",
    "ocr_policy": "ocr_only_pages_needing_it",
}

# Stage plan mirrors ingest STAGE_PLAN; required stages block completeness,
# optional stages degrade to partial with explicit diagnostics.
REQUIRED_STAGES = ("inspect", "render", "extract", "normalize")
OPTIONAL_STAGES = ("layout", "tables", "images")

DIAGNOSTIC_CODES = (
    "unreadable_page",
    "rotation_suspicion",
    "blank_page",
    "missing_page",
    "damaged_table",
    "uncertain_language",
    "low_ocr_confidence",
    "unsupported_type",
    "duplicate_suspect",
    "parser_inconsistency",
    "ocr_required",
    "ocr_unavailable",
    "stage_skipped",
)

# Coordinate round-trip tolerance for viewer overlay (PDF points).
COORDINATE_TOLERANCE_PT = 0.5


def run_key(source_sha256: str, profile_version: str = PROFILE_VERSION) -> str:
    """Cache key: source bytes hash + profile versions (retry reuse)."""
    return hashlib.sha256(f"{source_sha256}:{profile_version}".encode()).hexdigest()


def canonical_digest(payload: object) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_bbox(bbox: tuple[float, float, float, float], page_w: float, page_h: float) -> None:
    from civictrace.domain.identity import DomainError

    x0, y0, x1, y1 = bbox
    if not (x0 < x1 and y0 < y1):
        raise DomainError(f"invalid bbox ordering: {bbox}")
    if x0 < -COORDINATE_TOLERANCE_PT or y0 < -COORDINATE_TOLERANCE_PT:
        raise DomainError(f"bbox outside page origin: {bbox}")
    if x1 > page_w + COORDINATE_TOLERANCE_PT or y1 > page_h + COORDINATE_TOLERANCE_PT:
        raise DomainError(f"bbox outside page dimensions: {bbox}")
