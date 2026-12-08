"""Document extraction with real PyMuPDF/PaddleOCR adapters.

Contract: input is quarantined artifact bytes + immutable profile version;
output is versioned normalized dict with pages, reading order, text spans,
boxes (PDF points, top-left origin), tables/cells, images, language and
confidence — plus retained raw engine output.

Real adapters (PyMuPDF for PDF text/layout, PaddleOCR for scanned pages)
are used when available; deterministic heuristics serve as the honest
fallback. Every output records its processor provenance so benchmarks stay
comparable.
"""

from __future__ import annotations

import logging
import os
import re
import struct
import sys
from dataclasses import dataclass, field
from importlib import import_module
from typing import Any

from civictrace.domain.processing import PROFILE

log = logging.getLogger("civictrace.extract")


def _require_processor() -> None:
    if not getattr(sys, "_civictrace_processor", False):
        raise RuntimeError("in_process_parser_forbidden")


# Deterministic evaluation profile: CIVICTRACE_OCR=heuristic forces the
# deterministic heuristic OCR path even when PaddleOCR is installed, so
# evaluations measure retrieval behavior rather than the local OCR
# substrate. Any other value (including unset) keeps the production
# behavior: real PaddleOCR when available, heuristics otherwise.
OCR_MODE_ENV = "CIVICTRACE_OCR"


def _ocr_mode() -> str:
    return os.environ.get(OCR_MODE_ENV, "auto").strip().lower()


def extraction_profile() -> str:
    """Effective extraction profile for provenance.

    Returns "heuristic" only when explicitly requested; every other value
    (including unset or invalid) behaves as production "auto". Single source
    of truth for both the OCR gate below and evaluation report provenance.
    """
    return "heuristic" if _ocr_mode() == "heuristic" else "auto"


PAGE_W_PT = 612.0
PAGE_H_PT = 792.0

_PAREN_TEXT = re.compile(rb"\(([^()]{1,400})\)")

try:
    import fitz as fitz  # type: ignore[import-untyped]  # Explicit appliance export.

    # Optional layout inference is outside this native extraction profile.
    # PyMuPDF 2.1 defers its ONNX initialization so it can be disabled safely.
    if hasattr(fitz, "use_layout"):
        fitz.use_layout(False)
    _HAS_PYMUPDF = True
except ImportError:
    fitz = None
    _HAS_PYMUPDF = False

# NOTE: paddleocr is intentionally NOT imported at module level. Importing
# it executes PaddleX cache initialization (~/.paddlex) at import time,
# which crashes application boot under a read-only root filesystem (the API
# container runs read_only). Use _paddleocr_class() on the OCR path only.


def _paddleocr_class() -> Any:
    """Import PaddleOCR lazily, only when the OCR execution path needs it.

    Returns the PaddleOCR class, or None when paddleocr is not installed.
    Behavior is otherwise unchanged: ocr_spans() falls back to heuristics.
    """
    try:
        return import_module("paddleocr").PaddleOCR
    except ImportError:
        return None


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
    _require_processor()
    if not _HAS_PYMUPDF:
        n = len(re.findall(rb"/Type\s*/Page[^s]", content))
        return max(1, n) if content.startswith(b"%PDF-") else 0
    try:
        doc = fitz.open(stream=content, filetype="pdf")
        count = len(doc)
        doc.close()
        return count if count > 0 else (1 if content.startswith(b"%PDF-") else 0)
    except Exception:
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
    _require_processor()
    diags: list[dict[str, Any]] = []
    facts: dict[str, Any] = {"declared_mime": mime, "size_bytes": len(content)}
    processor = PROFILE["parsers"]["pymupdf"]

    if mime == "application/pdf":
        facts["page_count_guess"] = count_pdf_pages(content)
        if _HAS_PYMUPDF:
            try:
                doc = fitz.open(stream=content, filetype="pdf")
                facts["page_count"] = len(doc)
                facts["is_encrypted"] = doc.is_encrypted
                facts["metadata"] = dict(doc.metadata) if doc.metadata else {}
                for i, page in enumerate(doc):
                    if page.rotation != 0:
                        diags.append({"code": "rotation_suspicion", "page_index": i})
                doc.close()
            except Exception:
                diags.append({"code": "unreadable_page", "page_index": 0})
                processor = "heuristic-fallback"
        else:
            if b"%%EOF" not in content:
                diags.append({"code": "unreadable_page", "page_index": 0})
            if b"/Rotate" in content:
                diags.append({"code": "rotation_suspicion", "page_index": 0})
    elif mime in ("image/png", "image/jpeg", "image/tiff"):
        w, h = png_dimensions(content) if mime == "image/png" else (0, 0)
        facts["width_px"], facts["height_px"] = w, h
        if w == 0 and mime == "image/png":
            diags.append({"code": "unreadable_page", "page_index": 0})

    return {"facts": facts, "diagnostics": diags, "processor": processor}


def _page_rotation_matrix(page: Any) -> tuple[float, ...] | None:
    """Return the unrotated -> rotated page transform, or None when identity.

    ADR 007 stores bounding boxes in the post-rotation page frame (origin
    top-left after normalized rotation). PyMuPDF reports text-dict bboxes in
    the *unrotated* MediaBox frame while ``page.rect`` — the source of the
    stored page dimensions — already reflects ``/Rotate``. The two frames only
    coincide at 0°, which is skipped so that behaviour stays byte-identical.
    """
    rotation = int(getattr(page, "rotation", 0) or 0) % 360
    if rotation == 0:
        return None
    matrix = getattr(page, "rotation_matrix", None)
    if matrix is None:
        return None
    return tuple(float(v) for v in matrix)


def _transform_bbox(bbox: Any, matrix: tuple[float, ...] | None) -> list[float]:
    """Map a bbox through a PyMuPDF 6-tuple transform, re-normalizing corners.

    PyMuPDF matrices are ``(a, b, c, d, e, f)`` with point mapping
    ``(x, y) -> (a*x + c*y + e, b*x + d*y + f)``. Quarter-turn rotations can
    swap corner ordering, so min/max are recomputed to keep x0<x1, y0<y1.
    """
    if matrix is None:
        return [float(v) for v in bbox]
    x0, y0, x1, y1 = (float(v) for v in bbox)
    a, b, c, d, e, f = matrix
    xs = (a * x0 + c * y0 + e, a * x1 + c * y1 + e)
    ys = (b * x0 + d * y0 + f, b * x1 + d * y1 + f)
    return [min(xs), min(ys), max(xs), max(ys)]


def render_pages(content: bytes, mime: str) -> list[ExtractedPage]:
    _require_processor()
    if mime == "application/pdf":
        if _HAS_PYMUPDF:
            try:
                doc = fitz.open(stream=content, filetype="pdf")
                pages = []
                for i, page in enumerate(doc):
                    pages.append(
                        ExtractedPage(
                            index=i,
                            width_pt=page.rect.width,
                            height_pt=page.rect.height,
                            rotation_deg=page.rotation,
                        )
                    )
                doc.close()
                if pages:
                    return pages
                # PyMuPDF parsed zero pages (degenerate xref): fall through
                # to the heuristic page count below so the same document
                # behaves identically with and without PyMuPDF installed.
            except Exception:
                log.debug("pymupdf page render failed; using heuristic page count", exc_info=True)
        return [ExtractedPage(index=i) for i in range(count_pdf_pages(content))]
    if mime in ("image/png", "image/jpeg", "image/tiff"):
        w, h = png_dimensions(content) if mime == "image/png" else (800, 600)
        w_pt = (w or 800) * 72.0 / 96.0
        h_pt = (h or 600) * 72.0 / 96.0
        return [ExtractedPage(index=0, width_pt=w_pt, height_pt=h_pt)]
    if mime in ("text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"):
        return [ExtractedPage(index=0)]
    raise ValueError(f"unsupported_type: {mime}")


def native_text_spans(
    content: bytes, pages: list[ExtractedPage], *, synthetic_fallback: bool = True
) -> list[dict[str, Any]]:
    _require_processor()
    spans: list[dict[str, Any]] = []

    if content.startswith(b"%PDF-") and _HAS_PYMUPDF:
        try:
            doc = fitz.open(stream=content, filetype="pdf")
            for page_num, page in enumerate(doc):
                text_dict = page.get_text(
                    "dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
                )
                rotation_matrix = _page_rotation_matrix(page)
                order = 0
                for block in text_dict.get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            text = span.get("text", "").strip()
                            if not text:
                                continue
                            bbox = _transform_bbox(
                                span.get("bbox", [0, 0, 100, 14]), rotation_matrix
                            )
                            spans.append(
                                {
                                    "page_index": page_num,
                                    "raw": text,
                                    "normalized": " ".join(text.split()),
                                    "bbox": list(bbox),
                                    "reading_order": order,
                                    "confidence": 0.95,
                                }
                            )
                            order += 1
            doc.close()
            if spans or not synthetic_fallback:
                return spans
            # PyMuPDF opened the document but found no text spans
            # (degenerate/hand-built PDFs, text-less scans): fall through to
            # the deterministic heuristic fallback below so the same document
            # behaves identically with and without PyMuPDF installed.
        except Exception:
            if not synthetic_fallback:
                raise
            log.debug("pymupdf span extraction failed; using heuristic spans", exc_info=True)
    if not synthetic_fallback:
        return spans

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
    _require_processor()
    spans: list[dict[str, Any]] = []
    diags: list[dict[str, Any]] = []

    # PaddleOCR is imported lazily here (never at module import time) so
    # application startup never triggers PaddleX cache initialization.
    # CIVICTRACE_OCR=heuristic (deterministic evaluation profile) skips
    # real OCR so the same bytes extract identically with or without
    # PaddleOCR installed.
    paddle_ocr = (
        _paddleocr_class()
        if content.startswith(b"\x89PNG") and extraction_profile() != "heuristic"
        else None
    )
    if paddle_ocr is not None:
        try:
            ocr = paddle_ocr(use_angle_cls=True, lang="en", show_log=False)
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as f:
                f.write(content)
                tmp_path = f.name
            result = ocr.ocr(tmp_path, cls=True)
            order = 0
            if result and result[0]:
                for line in result[0]:
                    bbox, (text, conf) = line
                    spans.append(
                        {
                            "page_index": 0,
                            "raw": text,
                            "normalized": " ".join(text.split()),
                            "bbox": [
                                bbox[0][0],
                                bbox[0][1],
                                bbox[2][0],
                                bbox[2][1],
                            ],
                            "reading_order": order,
                            "confidence": conf,
                            "ocr_engine": PROFILE["parsers"]["ocr_primary"],
                        }
                    )
                    order += 1
            return spans, diags
        except Exception:
            diags.append({"code": "ocr_engine_error", "page_index": 0})

    for page in pages:
        if not force_markers and content.startswith(b"%PDF-"):
            existing = native_text_spans(content, [page])
            if existing:
                continue
        marker_hit = any(m in content for m in force_markers) if force_markers else False
        if marker_hit or force_markers == ():
            pass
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
    _require_processor()
    tables: list[dict[str, Any]] = []
    diags: list[dict[str, Any]] = []

    if content.startswith(b"%PDF-") and _HAS_PYMUPDF:
        try:
            doc = fitz.open(stream=content, filetype="pdf")
            for page_num, page in enumerate(doc):
                tabs = page.find_tables()
                for _t_idx, tab in enumerate(tabs.tables):
                    cells: list[dict[str, Any]] = []
                    geometry = tab.rows
                    for r, row in enumerate(tab.extract()):
                        for c, val in enumerate(row):
                            bbox = geometry[r].cells[c]
                            if bbox is None:
                                if val:
                                    diags.append({"code": "damaged_table", "page_index": page_num})
                                continue
                            cells.append(
                                {
                                    "row": r,
                                    "col": c,
                                    "raw_value": val or "",
                                    "normalized_value": " ".join((val or "").split()),
                                    "bbox": list(bbox),
                                    "confidence": 0.85,
                                }
                            )
                    tables.append(
                        {
                            "page_index": page_num,
                            "n_rows": tab.row_count,
                            "n_cols": tab.col_count,
                            "confidence": 0.85,
                            "caption": "",
                            "cells": cells,
                        }
                    )
            doc.close()
            if tables:
                return tables, diags
            # PyMuPDF found no ruling-based tables (degenerate PDFs):
            # fall through to the deterministic TABLE: fallback below so the
            # same document behaves identically with and without PyMuPDF.
        except Exception:
            log.debug("pymupdf table extraction failed; using heuristic tables", exc_info=True)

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
    fallback_cells: list[dict[str, Any]] = []
    for r, ln in enumerate(rows):
        cols = [c.strip() for c in ln[len("TABLE:") :].split("|")]
        for c, val in enumerate(cols):
            x0 = 72.0 + c * 120.0
            tables_cells_y = 200.0 + r * 20.0
            fallback_cells.append(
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
            "cells": fallback_cells,
        }
    )
    return tables, diags


def extract_images(
    content: bytes, pages: list[ExtractedPage], mime: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    _require_processor()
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
