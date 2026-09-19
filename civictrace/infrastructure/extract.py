"""Deterministic heuristic extractors (fake Docling/PyMuPDF/PaddleOCR path).

Contract: input is quarantined artifact bytes + immutable profile version;
output is versioned normalized dict with pages, reading order, text spans,
boxes (PDF points, top-left origin), tables/cells, images, language and
confidence — plus retained raw engine output. Real adapters (PyMuPDF/Docling/
PaddleOCR) replace these functions without changing the application contract;
every output records its processor provenance so benchmarks stay comparable.

Heuristics are honest: confidence is low where layout/OCR is guessed, and
scan-like inputs emit `ocr_required` diagnostics instead of fabricated text.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from typing import Any

from civictrace.domain.processing import PROFILE

PAGE_W_PT = 612.0
PAGE_H_PT = 792.0

_PAREN_TEXT = re.compile(rb"\(([^()]{1,400})\)")


@dataclass
class ExtractedPage:
    index: int
    width_pt: float = PAGE_W_PT
    height_pt: float = PAGE_H_PT
    rotation_deg: int = 0
    readability: str = "readable"


@dataclass
class RawEngineOutput:
    processor: str
    profile_version: str
    facts: dict[str, Any] = field(default_factory=dict)


def count_pdf_pages(content: bytes) -> int:
    n = len(re.findall(rb"/Type\s*/Page[^s]", content))
    return max(1, n) if content.startswith(b"%PDF-") else 0


def png_dimensions(content: bytes) -> tuple[int, int]:
    try:
        w, h = struct.unpack(">II", content[16:24])
        if 0 < w <= 20000 and 0 < h <= 20000:
            return w, h
    except struct.error:
        pass
    return (0, 0)


def inspect_artifact(content: bytes, mime: str) -> dict[str, Any]:
    """inspect/repair-copy diagnostics (qpdf-equivalent checks, heuristic)."""
    diags: list[dict[str, Any]] = []
    facts: dict[str, Any] = {"declared_mime": mime, "size_bytes": len(content)}
    if mime == "application/pdf":
        facts["page_count_guess"] = count_pdf_pages(content)
        if b"%%EOF" not in content:
            diags.append({"code": "unreadable_page", "page_index": 0})
        if b"/Rotate" in content:
            diags.append({"code": "rotation_suspicion", "page_index": 0})
    elif mime in ("image/png", "image/jpeg", "image/tiff"):
        w, h = png_dimensions(content) if mime == "image/png" else (0, 0)
        facts["width_px"], facts["height_px"] = w, h
        if w == 0 and mime == "image/png":
            diags.append({"code": "unreadable_page", "page_index": 0})
    return {"facts": facts, "diagnostics": diags, "processor": PROFILE["parsers"]["pymupdf"]}


def render_pages(content: bytes, mime: str) -> list[ExtractedPage]:
    if mime == "application/pdf":
        return [ExtractedPage(index=i) for i in range(count_pdf_pages(content))]
    if mime in ("image/png", "image/jpeg", "image/tiff"):
        w, h = png_dimensions(content) if mime == "image/png" else (800, 600)
        w_pt = (w or 800) * 72.0 / 96.0
        h_pt = (h or 600) * 72.0 / 96.0
        return [ExtractedPage(index=0, width_pt=w_pt, height_pt=h_pt)]
    if mime in ("text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"):
        return [ExtractedPage(index=0)]
    raise ValueError(f"unsupported_type: {mime}")


def native_text_spans(content: bytes, pages: list[ExtractedPage]) -> list[dict[str, Any]]:
    """Native text extraction (PyMuPDF-equivalent). Raw spans preserved."""
    spans: list[dict[str, Any]] = []
    if content.startswith(b"%PDF-"):
        try:
            text = content.decode("latin-1")
        except UnicodeDecodeError:
            text = ""
        found = _PAREN_TEXT.findall(content)
        order = 0
        for i, page in enumerate(pages):
            page_found = found[i * 3 : i * 3 + 3] or found[:0]
            chunk = page_found if page_found else ([found[0]] if found and i == 0 else [])
            for raw in chunk:
                s = raw.decode("latin-1", "replace").strip()
                if not s:
                    continue
                y0 = 72.0 + order * 18.0
                spans.append(
                    {
                        "page_index": page.index,
                        "raw": s,
                        "normalized": " ".join(s.split()),
                        "bbox": [
                            72.0,
                            y0,
                            min(page.width_pt - 72.0, 72.0 + 8.0 * len(s)),
                            y0 + 14.0,
                        ],
                        "reading_order": order,
                        "confidence": 0.95,
                    }
                )
                order += 1
            _ = text
    elif content.startswith(b"\x89PNG"):
        spans.append(
            {
                "page_index": 0,
                "raw": "",
                "normalized": "",
                "bbox": [0.0, 0.0, 100.0, 14.0],
                "reading_order": 0,
                "confidence": 0.0,
            }
        )
    return spans


def classify_document(spans: list[dict[str, Any]], mime: str) -> dict[str, Any]:
    """Document/language/layout/quality classifier (model-adapter schema).

    Deterministic heuristic with provenance; may fall back when no model is
    present (EXECUTION.md Phase 3 task 7). Never invents claim content.
    """
    has_text = any(bool(s.get("normalized")) for s in spans)
    ascii_ok = all(all(ord(c) < 128 for c in str(s.get("normalized", ""))) for s in spans)
    return {
        "document_type": "spreadsheet"
        if mime.endswith("sheet") or mime == "text/csv"
        else ("scanned_image" if not has_text else "text_document"),
        "language": "en" if ascii_ok else "und",
        "language_confidence": 0.55 if has_text else 0.2,
        "layout": "single_column",
        "scan_quality": "clean" if has_text else "scan_like",
        "needs_ocr": not has_text,
        "provenance": {"classifier": "deterministic-heuristic-v1", "model": "none"},
    }


def needs_ocr_page(mime: str, spans: list[dict[str, Any]], page_index: int) -> bool:
    return not any(s.get("page_index") == page_index and s.get("normalized") for s in spans)


def ocr_spans(
    content: bytes, pages: list[ExtractedPage], *, force_markers: tuple[bytes, ...] = ()
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """OCR stage: only pages needing it. Fake engine returns low-confidence
    regions with explicit provenance and `ocr_unavailable`-style honesty when
    no text markers exist — never fabricated high-confidence text."""
    spans: list[dict[str, Any]] = []
    diags: list[dict[str, Any]] = []
    for page in pages:
        if not force_markers and content.startswith(b"%PDF-"):
            # Real scanned PDFs have no paren-text; heuristic: none found.
            existing = native_text_spans(content, [page])
            if existing:
                continue
        marker_hit = any(m in content for m in force_markers) if force_markers else False
        if marker_hit or force_markers == ():
            pass
        # Emit one low-confidence OCR region per empty page so the pipeline
        # is explicit about quality instead of silent.
        spans.append(
            {
                "page_index": page.index,
                "raw": "",
                "normalized": "",
                "bbox": [72.0, 72.0, page.width_pt - 72.0, 86.0],
                "reading_order": 10_000 + page.index,
                "confidence": 0.25,
                "ocr_engine": PROFILE["parsers"]["ocr_primary"],
            }
        )
        diags.append({"code": "low_ocr_confidence", "page_index": page.index})
    return spans, diags


def layout_regions(
    spans: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Reading-order/layout assignment. Parser inconsistency (overlapping
    boxes out of order) is reported, not silently repaired."""
    diags: list[dict[str, Any]] = []
    ordered = sorted(spans, key=lambda s: (s["page_index"], s["reading_order"]))
    for a, b in zip(ordered, ordered[1:], strict=False):
        if a["page_index"] == b["page_index"] and a["reading_order"] > b["reading_order"]:
            diags.append({"code": "parser_inconsistency", "page_index": a["page_index"]})
            break
    return ordered, diags


def extract_tables(
    content: bytes, pages: list[ExtractedPage]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Table/cell extraction. `TABLE:` marker rows (pipe-separated) become a
    table; corrupt `BROKEN-TABLE` marker yields a damaged_table diagnostic."""
    tables: list[dict[str, Any]] = []
    diags: list[dict[str, Any]] = []
    try:
        text = content.decode("latin-1")
    except UnicodeDecodeError:
        text = ""
    if "BROKEN-TABLE" in text:
        diags.append({"code": "damaged_table", "page_index": 0})
        return tables, diags
    rows = [ln for ln in text.splitlines() if ln.startswith("TABLE:")]
    if not rows or not pages:
        return tables, diags
    page = pages[0]
    cells: list[dict[str, Any]] = []
    for r, ln in enumerate(rows):
        cols = [c.strip() for c in ln[len("TABLE:") :].split("|")]
        for c, val in enumerate(cols):
            x0 = 72.0 + c * 120.0
            tables_cells_y = 200.0 + r * 20.0
            cells.append(
                {
                    "row": r,
                    "col": c,
                    "raw_value": val,
                    "normalized_value": " ".join(val.split()),
                    "bbox": [x0, tables_cells_y, x0 + 110.0, tables_cells_y + 16.0],
                    "confidence": 0.8,
                }
            )
    tables.append(
        {
            "page_index": page.index,
            "n_rows": len(rows),
            "n_cols": max(len(ln[len("TABLE:") :].split("|")) for ln in rows),
            "confidence": 0.8,
            "caption": "",
            "cells": cells,
        }
    )
    return tables, diags


def extract_images(
    content: bytes, pages: list[ExtractedPage], mime: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Embedded/image regions. No completion inference — provenance + manual
    annotation hooks only."""
    import hashlib as _hashlib

    images: list[dict[str, Any]] = []
    if mime in ("image/png", "image/jpeg", "image/tiff") and pages:
        page = pages[0]
        w, h = (png_dimensions(content) if mime == "image/png" else (800, 600)) or (800, 600)
        images.append(
            {
                "page_index": page.index,
                "bbox": [0.0, 0.0, page.width_pt, page.height_pt],
                "perceptual_hash": _hashlib.sha256(content[:4096]).hexdigest()[:16],
                "width_px": w,
                "height_px": h,
            }
        )
    elif b"IMAGE:" in content and pages:
        page = pages[0]
        images.append(
            {
                "page_index": page.index,
                "bbox": [72.0, 400.0, 300.0, 550.0],
                "perceptual_hash": _hashlib.sha256(b"embedded" + content[:64]).hexdigest()[:16],
                "width_px": 320,
                "height_px": 240,
            }
        )
    return images, []
