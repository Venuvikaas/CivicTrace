"""Phase 3 rotation regression: stored bboxes stay in the ADR 007 frame.

ADR 007 fixes canonical region coordinates in PDF points with origin top-left
*after normalized rotation*. PyMuPDF, however, reports ``page.get_text("dict")``
bboxes in the unrotated MediaBox frame while ``page.rect`` — the source of the
stored page dimensions — already reflects ``/Rotate``. Extraction must map text
bboxes through the page rotation transform, or rotated pages end up with
coordinates in a different frame than the stored dimensions (and regions whose
bbox falls outside the rotated page get silently quarantined by ``validate_bbox``).

These tests use real PDFs built with PyMuPDF (the adapters the product ships),
so they only run where PyMuPDF is installed; the default heuristic fixtures in
``test_phase3_processing`` do not exercise this code path.
"""

from __future__ import annotations

import pytest

from civictrace.domain.processing import validate_bbox
from civictrace.infrastructure import extract as X

fitz = pytest.importorskip("fitz")

PAGE_W, PAGE_H = 612.0, 792.0


def _rotated_pdf(rotation: int) -> bytes:
    """A real single-page PDF whose two markers sit on the unrotated page."""
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    page.insert_text((72, 100), "TOPMARK")  # unrotated top-left
    page.insert_text((72, 700), "BOTTOMMARK")  # unrotated bottom-left
    page.set_rotation(rotation)
    content = doc.tobytes()
    doc.close()
    return content


def _spans_by_text(content: bytes) -> tuple[X.ExtractedPage, dict[str, list[float]]]:
    pages = X.render_pages(content, "application/pdf")
    assert len(pages) == 1
    spans = X.native_text_spans(content, pages)
    return pages[0], {s["normalized"]: [float(v) for v in s["bbox"]] for s in spans}


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_rotated_bbox_is_in_post_rotation_frame(rotation: int) -> None:
    content = _rotated_pdf(rotation)
    page, spans = _spans_by_text(content)
    assert {"TOPMARK", "BOTTOMMARK"} <= set(spans)

    # Stored page dimensions follow /Rotate.
    expected_dims = (PAGE_H, PAGE_W) if rotation in (90, 270) else (PAGE_W, PAGE_H)
    assert (page.width_pt, page.height_pt) == expected_dims
    assert page.rotation_deg == rotation

    # Every bbox must fit the stored post-rotation page (ADR 007 contract).
    for bbox in spans.values():
        validate_bbox((bbox[0], bbox[1], bbox[2], bbox[3]), page.width_pt, page.height_pt)

    # Which quadrant each unrotated corner lands in after the quarter turn.
    # This pins the rotation direction/magnitude, not just in-bounds-ness.
    corners = {
        0: {"TOPMARK": ("left", "top"), "BOTTOMMARK": ("left", "bottom")},
        90: {"TOPMARK": ("right", "top"), "BOTTOMMARK": ("left", "top")},
        180: {"TOPMARK": ("right", "bottom"), "BOTTOMMARK": ("right", "top")},
        270: {"TOPMARK": ("left", "bottom"), "BOTTOMMARK": ("right", "bottom")},
    }[rotation]
    for text, (hx, vy) in corners.items():
        x0, y0, x1, y1 = spans[text]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        assert (cx > page.width_pt / 2) == (hx == "right"), (rotation, text, spans[text])
        assert (cy > page.height_pt / 2) == (vy == "bottom"), (rotation, text, spans[text])


def test_zero_rotation_bbox_is_unchanged() -> None:
    """0° must stay byte-identical to the raw PyMuPDF bbox (no transform)."""
    content = _rotated_pdf(0)
    _, spans = _spans_by_text(content)

    doc = fitz.open(stream=content, filetype="pdf")
    raw: dict[str, list[float]] = {}
    for block in doc[0].get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = span["text"].strip()
                if text:
                    raw[text] = [float(v) for v in span["bbox"]]
    doc.close()

    assert raw
    for text, bbox in raw.items():
        assert spans[text] == bbox
