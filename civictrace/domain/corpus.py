"""Phase 2 domain: immutable source ingestion rules.

Allowlisted formats (EXECUTION.md §10.1): PDF, PNG/JPEG/TIFF, CSV/XLSX.
Every rejection carries a stable error code; failures are explicit and the
original bytes never enter the corpus on rejection.
"""

from __future__ import annotations

from dataclasses import dataclass

# Declared MIME -> detection category.
CATEGORY_FOR_MIME = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/jpeg": "jpeg",
    "image/tiff": "tiff",
    "text/csv": "csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
}

SOURCE_TYPES = ("uploaded", "publisher_fetched")

ERROR_CODES = (
    "oversized",
    "mime_mismatch",
    "unsupported_type",
    "malware",
    "archive_unsafe",
    "pdf_unsafe",
    "truncated",
    "upload_incomplete",
    "store_failure",
    "transient",
)


@dataclass(frozen=True)
class IngestLimits:
    max_bytes: int = 200 * 1024 * 1024
    max_archive_entries: int = 1000
    max_archive_uncompressed: int = 1024 * 1024 * 1024
    max_archive_ratio: float = 100.0


@dataclass(frozen=True)
class SniffResult:
    category: str  # pdf|png|jpeg|tiff|zip|xlsx|csv|text|unknown
    detected_mime: str


def sniff(content: bytes) -> SniffResult:
    """Magic-byte detection (declared MIME is never trusted)."""
    if content.startswith(b"%PDF-"):
        return SniffResult("pdf", "application/pdf")
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return SniffResult("png", "image/png")
    if content.startswith(b"\xff\xd8\xff"):
        return SniffResult("jpeg", "image/jpeg")
    if content.startswith((b"II*\x00", b"MM\x00*")):
        return SniffResult("tiff", "image/tiff")
    if content.startswith(b"PK\x03\x04"):
        return SniffResult("zip", "application/zip")
    head = content[:4096]
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError:
        return SniffResult("unknown", "application/octet-stream")
    if "\x00" in text:
        return SniffResult("unknown", "application/octet-stream")
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\n\r\t")
    if len(text) > 0 and printable / len(text) > 0.95 and ("," in text or "\n" in text):
        return SniffResult("csv", "text/csv")
    return SniffResult("text", "text/plain")


def originals_key(sha256: str) -> str:
    return f"originals/sha256/{sha256[:2]}/{sha256[2:4]}/{sha256}"


JOB_STATES = ("queued", "running", "succeeded", "partial", "failed", "canceled")
STAGE_STATES = ("pending", "running", "succeeded", "failed", "skipped")
RETRYABLE_ERRORS = frozenset({"transient", "store_failure"})
