"""Bounded English raster OCR used only by the strict processing appliance."""

from __future__ import annotations

import re
import subprocess
from collections import defaultdict
from contextlib import nullcontext
from math import ceil, floor
from pathlib import Path
from time import monotonic
from typing import Any

import numpy as np

from civictrace.infrastructure import document_engine as engine
from civictrace.infrastructure.processing_contract import MAX_CELLS
from civictrace.infrastructure.scan_grid import Box, Word, grid_cells, ruled_grid, ruled_tiles

TESSDATA = Path("/usr/share/tesseract-ocr/5/tessdata")
OCR_ENGINE = "mupdf-tesseract-eng-layout-v2"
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


def _samples(pixmap: Any) -> Any:
    # View the native grayscale buffer without copying the full raster.
    return np.frombuffer(pixmap.samples_mv, dtype=np.uint8).reshape(pixmap.height, pixmap.width)


def _orientation(gray: Any, deadline: float) -> int:
    step = max(1, (max(gray.shape) + 1799) // 1800)
    preview = gray[::step, ::step]
    height, width = preview.shape
    timeout = min(1.5, deadline - monotonic())
    if min(width, height) < 80 or timeout <= 0:
        return 0
    try:
        result = subprocess.run(  # noqa: S603 -- fixed image-owned executable and in-memory raster.
            ["/usr/bin/tesseract", "stdin", "stdout", "--dpi", "150", "--psm", "0", "-l", "osd"],
            input=f"P5\n{width} {height}\n255\n".encode() + preview.tobytes(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    rotation = re.search(rb"^Rotate: (0|90|180|270)$", result.stdout, re.M)
    confidence = re.search(rb"^Orientation confidence: ([0-9.]+)$", result.stdout, re.M)
    if result.returncode or rotation is None or confidence is None:
        return 0
    return int(rotation[1]) if float(confidence[1]) >= 0.5 else 0


def _page_box(
    box: Box, raster_width: int, raster_height: int, rotation: int, page: engine.ExtractedPage
) -> list[float]:
    x0, y0, x1, y1 = box
    left, right = x0 / raster_width, x1 / raster_width
    top, bottom = y0 / raster_height, y1 / raster_height
    if rotation == 90:
        left, top, right, bottom = top, 1 - right, bottom, 1 - left
    elif rotation == 180:
        left, top, right, bottom = 1 - right, 1 - bottom, 1 - left, 1 - top
    elif rotation == 270:
        left, top, right, bottom = 1 - bottom, left, 1 - top, right
    return [
        max(0.0, left * page.width_pt),
        max(0.0, top * page.height_pt),
        min(page.width_pt, right * page.width_pt),
        min(page.height_pt, bottom * page.height_pt),
    ]


def _ocr_layer(gray: Any) -> tuple[list[tuple[Box, str]], list[Word]]:
    height, width = gray.shape
    pixmap = engine.fitz.Pixmap(engine.fitz.csGRAY, width, height, gray.tobytes(), 0)
    rgb = engine.fitz.Pixmap(engine.fitz.csRGB, pixmap)
    text_pdf = rgb.pdfocr_tobytes(language="eng", tessdata=str(TESSDATA))
    lines: list[tuple[Box, str]] = []
    words: list[Word] = []
    with engine.fitz.open(stream=text_pdf, filetype="pdf") as document:
        layer = document[0]
        sx, sy = width / layer.rect.width, height / layer.rect.height
        text = layer.get_text(
            "dict", flags=engine.fitz.TEXTFLAGS_DICT & ~engine.fitz.TEXT_PRESERVE_IMAGES
        )
        for block in text["blocks"]:
            for line in block.get("lines", []):
                raw = "".join(span["text"] for span in line["spans"]).strip()
                if raw and len(raw) <= 4096 and any(character.isalnum() for character in raw):
                    x0, y0, x1, y1 = line["bbox"]
                    lines.append(((x0 * sx, y0 * sy, x1 * sx, y1 * sy), raw))
        for x0, y0, x1, y1, word, block_num, line_num, word_num in layer.get_text("words"):
            words.append((x0 * sx, y0 * sy, x1 * sx, y1 * sy, word, block_num, line_num, word_num))
    return lines, words


def _reading_score(lines: list[tuple[Box, str]]) -> int:
    return sum(len(word) for _, line in lines for word in re.findall(r"\b[A-Za-z]{4,}\b", line))


def _ink_mask(gray: Any) -> tuple[Any, int]:
    height, width = gray.shape
    step = max(1, (max(width, height) + 1699) // 1700)
    h2, w2 = height // step, width // step
    pixels = gray[: h2 * step, : w2 * step]
    mask = pixels.reshape(h2, step, w2, step).min(axis=(1, 3)) < 145
    return mask, step


def _table_crop_words(
    gray: Any, step: int, deadline: float, rules: tuple[list[int], list[int]]
) -> list[Word]:
    cols, rows = rules
    x0, x1 = cols[0] * step, cols[-1] * step
    y0, y1 = rows[0] * step, rows[-1] * step
    if (x1 - x0) * (y1 - y0) > 4_500_000 or monotonic() >= deadline:
        return []
    crop = gray[y0:y1, x0:x1].copy()
    # Clear only the confirmed ruling inside this crop. The original raster
    # still backs page coordinates and provides the ordinary text pass.
    for y in rows:
        center = (y - rows[0]) * step
        crop[max(0, center - step) : center + step + 1, :] = 255
    for x in cols:
        center = (x - cols[0]) * step
        crop[:, max(0, center - step) : center + step + 1] = 255
    return [
        (x0 + left, y0 + top, x0 + right, y0 + bottom, text, block, row, word)
        for left, top, right, bottom, text, block, row, word in _sparse_words(crop, deadline)
    ]


def _sparse_words(gray: Any, deadline: float) -> list[Word]:
    height, width = gray.shape
    timeout = min(3.0, deadline - monotonic())
    if gray.size > 4_500_000 or timeout <= 0.1:
        return []
    try:
        result = subprocess.run(  # noqa: S603 -- fixed executable, arguments and raster input.
            [
                "/usr/bin/tesseract",
                "stdin",
                "stdout",
                "--dpi",
                "300",
                "--psm",
                "11",
                "-l",
                "eng",
                "tsv",
            ],
            input=f"P5\n{width} {height}\n255\n".encode() + gray.tobytes(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if result.returncode or len(result.stdout) > 1_000_000:
        return []
    words: list[Word] = []
    for line in result.stdout.decode(errors="replace").splitlines()[1:]:
        fields = line.split("\t", 11)
        if len(fields) != 12 or fields[0] != "5":
            continue
        try:
            _, _, block, _, row, word, left, top, w, h = map(int, fields[:10])
            confidence = float(fields[10])
        except ValueError:
            continue
        text = fields[11].strip()
        if (
            not text
            or not 0 <= confidence <= 100
            or not (0 <= left < left + w <= width and 0 <= top < top + h <= height)
        ):
            continue
        words.append((left, top, left + w, top + h, text, block, row, word))
    return words


def _tile_lines(gray: Any, mask: Any, step: int, deadline: float) -> list[tuple[Box, str]]:
    """Batch geometry-selected crops in one OCR pass and restore their original boxes."""
    tiles = ruled_tiles(mask)[:24]
    if not tiles or monotonic() >= deadline:
        return []
    gutter = 16
    width = max(x1 - x0 for x0, _, x1, _ in tiles) * step + 2 * gutter
    height = sum((y1 - y0) * step + gutter for _, y0, _, y1 in tiles) + gutter
    if width * height > 4_500_000:
        return []
    sheet = np.full((height, width), 255, dtype=np.uint8)
    mapping: list[tuple[int, int, int, int, int]] = []
    offset = gutter
    for x0, y0, x1, y1 in tiles:
        x0, y0, x1, y1 = (value * step for value in (x0, y0, x1, y1))
        tile = gray[y0:y1, x0:x1]
        end = offset + y1 - y0
        sheet[offset:end, gutter : gutter + x1 - x0] = tile
        mapping.append((offset, end, x0 - gutter, y0 - offset, gutter + x1 - x0))
        offset = end + gutter
    grouped: dict[int, list[Word]] = defaultdict(list)
    for left, top, right, bottom, text, block, line, word in _sparse_words(sheet, deadline):
        for index, (offset, end, dx, dy, edge) in enumerate(mapping):
            if offset <= top < bottom <= end and gutter <= left < right <= edge:
                grouped[index].append(
                    (left + dx, top + dy, right + dx, bottom + dy, text, block, line, word)
                )
                break
    return [
        (
            (
                min(w[0] for w in words),
                min(w[1] for w in words),
                max(w[2] for w in words),
                max(w[3] for w in words),
            ),
            " ".join(w[4] for w in sorted(words, key=lambda word: (word[5], word[6], word[7]))),
        )
        for words in grouped.values()
    ]


def _ocr_regions(
    pixmap: Any, page: engine.ExtractedPage, start_order: int, deadline: float
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    while (
        pixmap.width * pixmap.height > MAX_RASTER_PIXELS
        or max(pixmap.width, pixmap.height) > MAX_RASTER_SIDE
    ):
        pixmap.shrink(1)
    if pixmap.colorspace is None:
        return [], None
    if pixmap.alpha:
        pixmap = engine.fitz.Pixmap(pixmap, 0)
    if pixmap.colorspace.n != 1:
        pixmap = engine.fitz.Pixmap(engine.fitz.csGRAY, pixmap)
    gray = _samples(pixmap)
    rotation = _orientation(gray, deadline)
    if rotation:
        upright = np.rot90(gray, -(rotation // 90))
        lines, words = _ocr_layer(upright)
        if monotonic() < deadline:
            original_lines, original_words = _ocr_layer(gray)
            if _reading_score(lines) < 1.2 * _reading_score(original_lines):
                rotation, upright, lines, words = 0, gray, original_lines, original_words
    else:
        upright = gray
        lines, words = _ocr_layer(upright)

    height, width = upright.shape
    mask, step = _ink_mask(upright)
    rules = ruled_grid(mask) if min(mask.shape) >= 20 else None
    crop_words = _table_crop_words(upright, step, deadline, rules) if rules else []
    additions = _tile_lines(upright, mask, step, deadline) if rules is None else []
    spans: list[dict[str, Any]] = []
    for index, (box, text) in enumerate([*lines, *additions]):
        bbox = _page_box(box, width, height, rotation, page)
        if bbox[0] < bbox[2] and bbox[1] < bbox[3]:
            span = {
                "page_index": page.index,
                "raw": text,
                "normalized": " ".join(text.split()),
                "bbox": bbox,
                "reading_order": start_order + len(spans),
                "confidence": 0.5,
                "ocr_engine": OCR_ENGINE,
            }
            if index < len(lines) or not _has_native_match(span, spans):
                spans.append(span)
    if rules is None:
        return spans, None
    w2, h2 = mask.shape[1] * step, mask.shape[0] * step
    grid = grid_cells(mask, crop_words, w2, h2, rules) if crop_words else None
    if grid is None:
        grid = grid_cells(mask, words, w2, h2, rules)
    if grid is None:
        return spans, None
    cells, cols, rows = grid
    table = {
        "page_index": page.index,
        "n_rows": len(rows) - 1,
        "n_cols": len(cols) - 1,
        "confidence": 0.5,
        "caption": "",
        "cells": [
            {
                "row": row,
                "col": col,
                "raw_value": text,
                "normalized_value": " ".join(text.split()),
                "bbox": _page_box(box, width, height, rotation, page),
                "confidence": 0.5,
            }
            for row, col, box, text in cells
            if len(text) <= 4096
        ],
    }
    return spans, table


def _needs_pdf_ocr(page: Any, native: list[dict[str, Any]]) -> bool:
    if not native:
        return True
    # Invisible text can be an OCR overlay, even when the underlying scan
    # was split into several images.
    if any(
        span["chars"] and (span["type"] == 3 or span.get("opacity") == 0)
        for span in page.get_texttrace()
    ):
        return True
    characters = sum(sum(c.isalnum() for c in span["normalized"]) for span in native)
    image_share = 0.80 if characters >= 80 else 0.35
    bounds = page.rect
    if bounds.is_empty:
        return True
    # Mark the union of image tiles in a bounded page mask. Round outward so
    # a page near the threshold is routed to assisted review.
    size = 128
    covered = np.zeros((size, size), dtype=np.bool_)
    for image in page.get_image_info():
        box = (engine.fitz.Rect(image["bbox"]) * page.rotation_matrix) & bounds
        if box.is_empty:
            continue
        left = floor((box.x0 - bounds.x0) * size / bounds.width)
        right = ceil((box.x1 - bounds.x0) * size / bounds.width)
        top = floor((box.y0 - bounds.y0) * size / bounds.height)
        bottom = ceil((box.y1 - bounds.y0) * size / bounds.height)
        covered[top:bottom, left:right] = True
    return bool(covered.mean() >= image_share)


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
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], str]:
    engine._require_processor()
    available = (TESSDATA / "eng.traineddata").is_file()
    version = OCR_ENGINE if available else "unavailable"
    detected: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    deadline = monotonic() + START_PAGE_BUDGET_SECONDS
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
            if attempts >= MAX_OCR_PAGES or monotonic() >= deadline:
                diagnostics.append({"code": "stage_skipped", "page_index": page.index})
                diagnostics.append({"code": "ocr_unavailable", "page_index": page.index})
                page.readability = "unreadable"
                continue
            attempts += 1
            start_order = 1 + max((span["reading_order"] for span in native_on_page), default=-1)
            try:
                pixmap = _raster_page(pdf_page) if pdf_page is not None else image
                ocr, table = _ocr_regions(pixmap, page, start_order, deadline)
            except (RuntimeError, ValueError):
                diagnostics.append({"code": "ocr_unavailable", "page_index": page.index})
                page.readability = "unreadable"
                continue
            ocr = [span for span in ocr if not _has_native_match(span, native_on_page)]
            if not ocr and table is None:
                diagnostics.append({"code": "unreadable_page", "page_index": page.index})
                page.readability = "unreadable"
                continue
            diagnostics.append({"code": "low_ocr_confidence", "page_index": page.index})
            detected.extend(ocr)
            if (
                table is not None
                and sum(len(t["cells"]) for t in tables) + len(table["cells"]) <= MAX_CELLS
            ):
                tables.append(table)
    return detected, diagnostics, tables, version
