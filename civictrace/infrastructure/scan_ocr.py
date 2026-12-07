"""Bounded English raster OCR used only by the strict processing appliance."""

from __future__ import annotations

from collections import defaultdict
from contextlib import nullcontext
from pathlib import Path
from time import monotonic
from typing import Any

from civictrace.infrastructure import document_engine as engine

TESSDATA = Path("/usr/share/tesseract-ocr/5/tessdata")
OCR_ENGINE = "mupdf-tesseract-eng-300dpi-v1"
# The supervisor retains its separate hard memory and wall-clock limits.
MAX_OCR_PAGES = 4
MAX_RASTER_PIXELS = 10_000_000
MAX_RASTER_SIDE = 8_192
START_PAGE_BUDGET_SECONDS = 10
DPI = 300


def _raster_page(page: Any) -> Any:
    bounds = page.rect
    width = min(
        MAX_RASTER_SIDE, max(2, int((MAX_RASTER_PIXELS * bounds.width / bounds.height) ** 0.5))
    )
    height = min(MAX_RASTER_SIDE, MAX_RASTER_PIXELS // width)
    # Leave one pixel on each axis for MuPDF rounding the raster bounds outward.
    zoom = min(DPI / 72, (width - 1) / bounds.width, (height - 1) / bounds.height)
    return page.get_pixmap(
        matrix=engine.fitz.Matrix(zoom, zoom), colorspace=engine.fitz.csRGB, alpha=False
    )


def _ocr_regions(pixmap: Any, page: engine.ExtractedPage, start_order: int) -> list[dict[str, Any]]:
    while (
        pixmap.width * pixmap.height > MAX_RASTER_PIXELS
        or max(pixmap.width, pixmap.height) > MAX_RASTER_SIDE
    ):
        pixmap.shrink(1)
    if pixmap.colorspace is None:
        return []
    if pixmap.colorspace.n != 3:
        pixmap = engine.fitz.Pixmap(engine.fitz.csRGB, pixmap)
    if pixmap.alpha:
        pixmap = engine.fitz.Pixmap(pixmap, 0)
    text_pdf = pixmap.pdfocr_tobytes(language="eng", tessdata=str(TESSDATA))
    spans: list[dict[str, Any]] = []
    with engine.fitz.open(stream=text_pdf, filetype="pdf") as document:
        layer = document[0]
        x_scale = page.width_pt / layer.rect.width
        y_scale = page.height_pt / layer.rect.height
        text = layer.get_text(
            "dict", flags=engine.fitz.TEXTFLAGS_DICT & ~engine.fitz.TEXT_PRESERVE_IMAGES
        )
        for block in text["blocks"]:
            for line in block.get("lines", []):
                raw = "".join(span["text"] for span in line["spans"]).strip()
                if not raw or len(raw) > 4096 or not any(character.isalnum() for character in raw):
                    continue
                x0, y0, x1, y1 = line["bbox"]
                box = [
                    max(0.0, x0 * x_scale),
                    max(0.0, y0 * y_scale),
                    min(page.width_pt, x1 * x_scale),
                    min(page.height_pt, y1 * y_scale),
                ]
                if box[0] >= box[2] or box[1] >= box[3]:
                    continue
                spans.append(
                    {
                        "page_index": page.index,
                        "raw": raw,
                        "normalized": " ".join(raw.split()),
                        "bbox": box,
                        "reading_order": start_order + len(spans),
                        "confidence": 0.5,  # The OCR PDF text layer contains no confidence scores.
                        "ocr_engine": OCR_ENGINE,
                    }
                )
    return spans


def _needs_pdf_ocr(page: Any, native: list[dict[str, Any]]) -> bool:
    if not native:
        return True
    characters = sum(sum(c.isalnum() for c in span["normalized"]) for span in native)
    if characters >= 80:
        return False
    # Sparse selectable labels on top of a dominant raster are common in scans.
    return any(
        engine.fitz.Rect(image["bbox"]).get_area() >= page.rect.get_area() * 0.35
        for image in page.get_image_info()
    )


def _has_native_match(span: dict[str, Any], native: list[dict[str, Any]]) -> bool:
    words = span["normalized"].casefold()
    box = engine.fitz.Rect(span["bbox"])
    for existing in native:
        if words == existing["normalized"].casefold():
            native_box = engine.fitz.Rect(existing["bbox"])
            overlap = (box & native_box).get_area()
            if overlap >= 0.6 * min(box.get_area(), native_box.get_area()):
                return True
    return False


def extract_scan_text(
    content: bytes,
    mime: str,
    pages: list[engine.ExtractedPage],
    native: list[dict[str, Any]],
    image: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    engine._require_processor()
    available = (TESSDATA / "eng.traineddata").is_file()
    version = OCR_ENGINE if available else "unavailable"
    detected: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    started = monotonic()
    attempts = 0
    native_by_page: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for span in native:
        native_by_page[span["page_index"]].append(span)

    with (
        engine.fitz.open(stream=content, filetype="pdf")
        if mime == "application/pdf"
        else nullcontext(None) as pdf
    ):
        for page in pages:
            native_on_page = native_by_page[page.index]
            pdf_page = pdf[page.index] if pdf is not None else None
            if pdf_page is not None and not _needs_pdf_ocr(pdf_page, native_on_page):
                continue
            diagnostics.append({"code": "ocr_required", "page_index": page.index})
            if not available:
                diagnostics.append({"code": "ocr_unavailable", "page_index": page.index})
                page.readability = "unreadable"
                continue
            if attempts >= MAX_OCR_PAGES or monotonic() - started >= START_PAGE_BUDGET_SECONDS:
                diagnostics.append({"code": "stage_skipped", "page_index": page.index})
                diagnostics.append({"code": "ocr_unavailable", "page_index": page.index})
                page.readability = "unreadable"
                continue
            attempts += 1
            start_order = 1 + max((span["reading_order"] for span in native_on_page), default=-1)
            try:
                pixmap = _raster_page(pdf_page) if pdf_page is not None else image
                ocr = _ocr_regions(pixmap, page, start_order)
            except (RuntimeError, ValueError):
                diagnostics.append({"code": "ocr_unavailable", "page_index": page.index})
                page.readability = "unreadable"
                continue
            ocr = [span for span in ocr if not _has_native_match(span, native_on_page)]
            if not ocr:
                diagnostics.append({"code": "unreadable_page", "page_index": page.index})
                page.readability = "unreadable"
                continue
            diagnostics.append({"code": "low_ocr_confidence", "page_index": page.index})
            detected.extend(ocr)
    return detected, diagnostics, version
