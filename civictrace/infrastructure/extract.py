"""Public parser adapters: always cross the ADR027 processing boundary.

Application processing uses one bound bundle per job rather than these compatibility
helpers. Native PDF/OCR imports occur only in the processor appliance.
"""

from __future__ import annotations

from typing import Any

from civictrace.infrastructure.processing_contract import Observations
from civictrace.infrastructure.processing_contract import Page as ExtractedPage
from civictrace.infrastructure.processing_runner import invoke, make_request


def extraction_profile() -> str:
    # No model downloads/network or silently selected native OCR in this appliance.
    return "heuristic"


def bundle(content: bytes, mime: str = "application/pdf") -> Observations:
    from civictrace.infrastructure.processing_contract import encode

    response, _ = invoke(make_request("extract", content, mime))
    return Observations.model_validate_json(encode(response.payload))


def count_pdf_pages(content: bytes) -> int:
    return len(bundle(content).pages)


def inspect_artifact(content: bytes, mime: str) -> dict[str, Any]:
    result = bundle(content, mime)
    return {
        "facts": {"page_count": len(result.pages)},
        "diagnostics": [d.model_dump() for d in result.diagnostics],
        "processor": result.processors,
    }


def render_pages(content: bytes, mime: str) -> list[ExtractedPage]:
    return bundle(content, mime).pages


def native_text_spans(content: bytes, pages: list[ExtractedPage]) -> list[dict[str, Any]]:
    return [s.model_dump() for s in bundle(content).spans]


def ocr_spans(
    content: bytes,
    pages: list[ExtractedPage],
    *,
    force_markers: tuple[bytes, ...] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    result = bundle(content, "image/png" if content.startswith(b"\x89PNG") else "application/pdf")
    return [s.model_dump() for s in result.spans], [d.model_dump() for d in result.diagnostics]


def extract_tables(
    content: bytes,
    pages: list[ExtractedPage],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    result = bundle(content)
    return [t.model_dump() for t in result.tables], [d.model_dump() for d in result.diagnostics]


def extract_images(
    content: bytes,
    pages: list[ExtractedPage],
    mime: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    result = bundle(content, mime)
    return [i.model_dump() for i in result.images], []


def classify_document(spans: list[dict[str, Any]], mime: str) -> dict[str, Any]:
    # Pure bounded normalized observations, no binary parser.
    has_text = any(bool(s.get("normalized")) for s in spans)
    return {
        "document_type": "spreadsheet"
        if mime.endswith("sheet") or mime == "text/csv"
        else ("text_document" if has_text else "scanned_image"),
        "language": "en" if all(str(s.get("normalized", "")).isascii() for s in spans) else "und",
        "language_confidence": 0.55 if has_text else 0.2,
        "layout": "single_column",
        "scan_quality": "clean" if has_text else "scan_like",
        "needs_ocr": not has_text,
        "provenance": {"classifier": "deterministic-heuristic-v1", "model": "none"},
    }
