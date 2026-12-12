"""Check that scan geometry cannot silently drop recognized numeric punctuation."""

from __future__ import annotations

import numpy as np
import pymupdf

from civictrace.infrastructure.scan_grid import Word, grid_cells, ruled_grid
from civictrace.infrastructure.scan_ocr import _needs_pdf_ocr


def test_reconstructed_grid_preserves_separately_recognized_numeric_tokens() -> None:
    ink = np.zeros((64, 100), dtype=np.bool_)
    for y in (5, 31, 57):
        ink[y, 5:95] = True
    for x in (5, 45, 94):
        ink[5:58, x] = True
    rules = ruled_grid(ink)
    assert rules is not None
    words: list[Word] = [
        (8, 10, 32, 20, "Adjustment", 0, 0, 0),
        (52, 10, 54, 20, "-", 0, 0, 1),
        (56, 10, 58, 20, "$", 0, 0, 2),
        (60, 10, 75, 20, "120.50", 0, 0, 3),
        (8, 37, 30, 47, "Completion", 1, 0, 0),
        (52, 37, 62, 47, "75", 1, 0, 1),
        (64, 37, 69, 47, "%", 1, 0, 2),
    ]
    result = grid_cells(ink, words, 100, 64, rules)
    assert result is not None
    cells, _, _ = result
    values = {(row, col): text for row, col, _, text in cells}
    assert values[0, 1] == "- $ 120.50"
    assert values[1, 1] == "75 %"


def test_full_page_scan_stays_assisted_with_a_substantial_hidden_text_layer() -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=180, height=170)
        text = "A substantial OCR overlay can contain many more than eighty characters. " * 2
        spans = [{"normalized": text}]
        assert not _needs_pdf_ocr(page, spans)
        sample = pymupdf.Pixmap(pymupdf.csGRAY, 12, 12, bytes(144), False)
        page.insert_image(page.rect, pixmap=sample)
        assert _needs_pdf_ocr(page, spans)


def test_tiled_scan_and_invisible_overlay_are_each_assisted() -> None:
    with pymupdf.open() as pdf:
        sample = pymupdf.Pixmap(pymupdf.csGRAY, 12, 12, bytes(144), False)
        text = "The long OCR overlay contains text that an automated reviewer must not see. " * 2
        spans = [{"normalized": text}]
        tiled = pdf.new_page(width=180, height=170)
        tiled.insert_image(pymupdf.Rect(0, 0, 90, 170), pixmap=sample, keep_proportion=False)
        tiled.insert_image(pymupdf.Rect(90, 0, 180, 170), pixmap=sample, keep_proportion=False)
        assert _needs_pdf_ocr(tiled, spans)

        invisible = pdf.new_page(width=180, height=170)
        invisible.insert_text((12, 24), "Hidden OCR layer", render_mode=3)
        assert _needs_pdf_ocr(invisible, spans)
