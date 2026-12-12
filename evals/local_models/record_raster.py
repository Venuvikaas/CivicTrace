"""Pinned offline OCR for reviewer-selected raster regions in public benchmarks."""

from __future__ import annotations

import importlib.metadata
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf

from civictrace.evidence.record_layout import (
    _clip_box,
    _printed_value,
    _rect_box,
    _rows,
    aligned_records,
)
from civictrace.evidence.record_summary import BindingError, Box, _inside, normalize, valid_box
from civictrace.evidence.source_records import (
    Clip,
    Grid,
    SourceRecord,
    _intersects,
    _span,
    check_record,
    prose_records,
    table_records,
)
from evals.local_models.compare_scan_engines import file_hash
from evals.local_models.ruled_scan import WEIGHTS, Slot, _closed_slots
from evals.local_models.scanned_table_records import borderless_scan_records, grouped_scan_records

ARTIFACTS = WEIGHTS | {
    "PP-OCRv6_det_small.onnx": "090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f"
}
PACKAGES = {"rapidocr": "3.10.0", "onnxruntime": "1.32.0"}
DPI = 220
_MIN_CONFIDENCE = 0.81
_MAX_PIXELS = 8_000_000
_MAX_NUMERIC_REREADS = 6
_MIN_REREAD_CONFIDENCE = 0.93
_AMBIGUOUS_DIGITS = re.compile(r"(?<!\w)[0-9][0-9.,Oo]*[Oo][0-9.,Oo]*(?!\w)")


def _numeric_reread_target(text: str) -> str:
    return _AMBIGUOUS_DIGITS.sub(
        lambda match: match[0].replace("O", "0").replace("o", "0"), normalize(text)
    )


def _confirmed_reread(text: str, attempts: list[tuple[str, float]]) -> str:
    """Only accept a digit hypothesis when both rereads preserve all other text."""
    target = _numeric_reread_target(text)
    if target == normalize(text) or len(attempts) != 2:
        return text
    if all(
        normalize(value) == target and score >= _MIN_REREAD_CONFIDENCE for value, score in attempts
    ):
        return normalize(attempts[0][0])
    return text


def _trim_white_padding(raster: Any, detector_points: Any) -> Box:
    """Tighten only an axis-aligned OCR box when its border pixels are white."""
    left, top = (float(edge) for edge in detector_points.min(axis=0))
    right, bottom = (float(edge) for edge in detector_points.max(axis=0))
    original = (left, top, right, bottom)
    # Retain the original enclosure on skewed detections. Rectangular trimming
    # cannot reliably distinguish external nearby text from the detected word.
    if any(
        not any(abs(x - cx) <= 1 and abs(y - cy) <= 1 for x, y in detector_points)
        for cx, cy in ((left, top), (right, top), (left, bottom), (right, bottom))
    ):
        return original
    x0, y0 = max(0, int(left)), max(0, int(top))
    crop = raster[y0 : int(bottom) + 1, x0 : int(right) + 1]
    if crop.size == 0:
        return original
    ink = crop.min(axis=2) < 255
    fy, fx = np.nonzero(ink)
    if not len(fx):
        return original
    tight: Box = (
        max(left, x0 + int(fx.min())),
        max(top, y0 + int(fy.min())),
        min(right, x0 + int(fx.max()) + 1),
        min(bottom, y0 + int(fy.max()) + 1),
    )
    return tight if valid_box(tight) else original


def _connected_slots(slots: list[Slot]) -> list[list[Slot]]:
    remaining = {(slot[0], slot[1]): slot for slot in slots}
    grids = []
    while remaining:
        first = next(iter(remaining))
        group = []
        todo = [first]
        while todo:
            index = todo.pop()
            slot = remaining.pop(index, None)
            if slot is None:
                continue
            group.append(slot)
            row, col = index
            todo.extend(((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)))
        grids.append(sorted(group))
    return grids


def _projected_grid_records(
    clip: Clip,
    header_cells: tuple[Box, ...],
    lines: list[tuple[Box, str, float]],
) -> list[SourceRecord]:
    """Extend observed column bands into contiguous, row-labelled sparse bodies."""
    header = _span(header_cells)
    bottom = header[3]
    lanes = tuple(sorted(box for box in header_cells if box[3] == bottom))
    if len(lanes) < 4 or any(
        left[2] != right[0] for left, right in zip(lanes, lanes[1:], strict=False)
    ):
        return []

    def lane_indexes(box: Box) -> list[int]:
        return [i for i, lane in enumerate(lanes) if box[0] < lane[2] and box[2] > lane[0]]

    leaves: list[list[tuple[Box, str]]] = [[] for _ in lanes]
    parents = []
    upper_cells = [cell for cell in header_cells if cell[3] < bottom]
    leaf_top = min(lane[1] for lane in lanes)
    for box, text, confidence in lines:
        if not _intersects(box, header):
            continue
        if not _inside(box, header) or confidence < _MIN_CONFIDENCE:
            return []
        if box[3] <= leaf_top:
            owners = [cell for cell in upper_cells if _inside(box, cell)]
            if len(owners) != 1:
                return []
            touched = [
                i
                for i, lane in enumerate(lanes)
                if owners[0][0] <= lane[0] and lane[2] <= owners[0][2]
            ]
            if not touched:
                return []
            parents.append((box, text, touched))
            continue
        if box[1] < leaf_top:
            return []
        touched = lane_indexes(box)
        if len(touched) == 1:
            leaves[touched[0]].append((box, text))
        elif touched:
            parents.append((box, text, touched))

    attached: list[list[tuple[Box, str]]] = [[] for _ in lanes]
    for box, text, indices in parents:
        if all(leaves[i] and box[3] <= min(part[0][1] for part in leaves[i]) for i in indices):
            for i in indices:
                attached[i].append((box, text))
        else:
            return []
    if any(not leaves[i] for i in range(2, len(lanes))):
        return []

    seen_rows = 0
    prior = bottom
    continued = []
    for row in _rows(
        [(box, text) for box, text, score in lines if box[1] >= bottom and score >= _MIN_CONFIDENCE]
    ):
        row_bounds = _span(box for box, _ in row)
        if row_bounds[1] - prior > 30:
            break
        occupied: dict[int, list[tuple[Box, str]]] = {}
        for box, text in row:
            indices = lane_indexes(box)
            if len(indices) == 1:
                occupied.setdefault(indices[0], []).append((box, text))
        key = occupied.get(0, [])
        description = occupied.get(1, [])
        if (
            len(key) != 1
            or not key[0][1].replace(".", "").isalnum()
            or len(description) != 1
            or not any(ch.isalpha() for ch in description[0][1])
        ):
            break

        def ambiguous(index: int, bounds: Box = row_bounds) -> bool:
            lane = lanes[index]
            footprint = (lane[0], bounds[1], lane[2], bounds[3])
            return any(
                _intersects(box, footprint)
                and (score < _MIN_CONFIDENCE or lane_indexes(box) != [index])
                for box, _, score in lines
            )

        if ambiguous(0) or ambiguous(1):
            break
        seen_rows += 1
        prior = row_bounds[3]
        for index, values in occupied.items():
            if (
                index <= 1
                or len(values) != 1
                or not _printed_value(values[0][1])
                or ambiguous(index)
            ):
                continue
            parts = [*key, *description, *attached[index], *leaves[index], *values]
            try:
                item = SourceRecord("cell", tuple(clip.fragment(box, text) for box, text in parts))
                check_record(item)
            except BindingError:
                continue
            continued.append(item)
    return continued if seen_rows >= 2 else []


@dataclass(frozen=True)
class RasterObservation:
    image: bytes
    lines: list[tuple[Box, str, float]]
    grids: tuple[tuple[Box, ...], ...] = ()


class RasterRecords:
    def __init__(self, model_dir: Path) -> None:
        if os.environ.get("HF_HUB_OFFLINE") != "1":
            raise ValueError("Set HF_HUB_OFFLINE=1 for the raster evaluation")
        for package, version in PACKAGES.items():
            if importlib.metadata.version(package) != version:
                raise ValueError(f"Expected {package} {version}")
        for filename, digest in ARTIFACTS.items():
            if file_hash(model_dir / filename) != digest:
                raise ValueError(f"Unexpected OCR artifact {filename}")
        from rapidocr import OCRVersion, RapidOCR  # type: ignore[import-not-found]

        self.reader = RapidOCR(
            params={
                "Det.model_path": str(model_dir / "PP-OCRv6_det_small.onnx"),
                "Det.ocr_version": OCRVersion.PPOCRV6,
                "Rec.model_path": str(model_dir / "PP-OCRv6_rec_small.onnx"),
                "Rec.rec_keys_path": str(model_dir / "ppocrv6_dict.txt"),
                "Rec.ocr_version": OCRVersion.PPOCRV6,
                "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "Global.use_cls": False,
                "Global.log_level": "warning",
            }
        )

    def _reread(self, raster: Any, detector_points: Any, text: str) -> str:
        x0, y0 = detector_points.min(axis=0)
        x1, y1 = detector_points.max(axis=0)
        crop = raster[max(0, int(y0)) : int(y1) + 1, max(0, int(x0)) : int(x1) + 1]
        if min(crop.shape[:2]) < 6 or crop.size > 480_000:
            return text
        zoomed = crop.repeat(2, axis=0).repeat(2, axis=1)
        gray = crop.min(axis=2).astype(np.float32)
        low, high = np.percentile(gray, [4, 90])
        if high - low < 10:
            return text
        adjusted = np.clip((gray - low) * (255 / (high - low)), 0, 255).astype(np.uint8)
        enhanced = np.repeat(adjusted[:, :, None], 3, axis=2)
        proof = self.reader.recognize_txt([zoomed, enhanced])
        return _confirmed_reread(text, list(zip(proof.txts, proof.scores, strict=True)))

    def __call__(self, page: Any, clip: Clip) -> list[SourceRecord]:
        return self._extract(page, clip)[0]

    def observe(self, page: Any, clip: Clip) -> tuple[list[SourceRecord], RasterObservation]:
        return self._extract(page, clip, preserve_image=True)

    def _extract(
        self, page: Any, clip: Clip, *, preserve_image: bool = False
    ) -> tuple[list[SourceRecord], RasterObservation]:
        screen = pymupdf.Rect(clip.box) * page.rotation_matrix  # type: ignore[no-untyped-call]
        zoom = DPI / 72
        if (screen.width * zoom + 2) * (screen.height * zoom + 2) > _MAX_PIXELS:
            raise ValueError("Raster selection exceeds the pixel budget")
        pix = page.get_pixmap(dpi=DPI, clip=screen, colorspace=pymupdf.csRGB, alpha=False)
        raster = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)

        def to_source(x0: float, y0: float, x1: float, y1: float) -> Box:
            bounds = (
                pymupdf.Rect(  # type: ignore[no-untyped-call]
                    (pix.x + x0) / zoom,
                    (pix.y + y0) / zoom,
                    (pix.x + x1) / zoom,
                    (pix.y + y1) / zoom,
                )
                * page.derotation_matrix
            )
            return _clip_box(_rect_box(bounds), clip.box)

        recognition = self.reader(raster, use_cls=False, text_score=0.0)
        if recognition.boxes is None:
            return [], RasterObservation(b"", [])
        lines = []
        rereads = 0
        for points, text, score in zip(
            recognition.boxes, recognition.txts, recognition.scores, strict=True
        ):
            box = to_source(*_trim_white_padding(raster, points))
            if valid_box(box):
                if rereads < _MAX_NUMERIC_REREADS and _AMBIGUOUS_DIGITS.search(text):
                    text = self._reread(raster, points, text)
                    rereads += 1
                lines.append((box, text, score))
        lines.sort(key=lambda item: (item[0][1], item[0][0]))
        gray = raster.min(axis=2)
        step = max(1, (max(gray.shape) + 1699) // 1700)
        h, w = gray.shape[0] // step, gray.shape[1] // step
        coarse = gray[: h * step, : w * step].reshape(h, step, w, step).min(axis=(1, 3))
        slots = _closed_slots(coarse) if page.rotation == 0 else []
        tables = []
        records = []
        observed_grids: list[tuple[Box, ...]] = []

        def read(box: Box) -> str:
            words = []
            for bounds, value, score in lines:
                if _intersects(bounds, box):
                    if not _inside(bounds, box) or score < _MIN_CONFIDENCE:
                        return ""
                    words.append(value)
            return " ".join(words)

        groups = _connected_slots(slots)
        for group in groups:
            grid_rows: dict[int, list[Box]] = {}
            for row, _, x0, y0, x1, y1 in group:
                box = to_source(x0 * step, y0 * step, x1 * step, y1 * step)
                if valid_box(box):
                    grid_rows.setdefault(row, []).append(box)
            if len(grid_rows) < 2:
                continue
            rows = tuple(tuple(sorted(boxes)) for boxes in grid_rows.values())
            cells = tuple(box for row in rows for box in row)
            table = _span(cells)
            tables.append(table)
            observed_grids.append(cells)
            group_bounds = [
                to_source(
                    min(slot[2] for slot in candidate) * step,
                    min(slot[3] for slot in candidate) * step,
                    max(slot[4] for slot in candidate) * step,
                    max(slot[5] for slot in candidate) * step,
                )
                for candidate in groups
                if candidate is not group
            ]
            # An earlier table in the same x range closes the available
            # heading band. Never inherit the bidder name from its body.
            header_floor = max(
                (
                    other[3]
                    for other in group_bounds
                    if other[3] <= table[1] and min(other[2], table[2]) > max(other[0], table[0])
                ),
                default=clip.box[1],
            )
            external = grouped_scan_records(
                clip,
                rows,
                [item for item in lines if item[0][1] >= header_floor],
                _MIN_CONFIDENCE,
            )
            if external is not None:
                records.extend(external)
                continue
            bound = table_records(clip, Grid(table, rows, read))
            if bound:
                records.extend(bound)
                continue
            projected = _projected_grid_records(clip, cells, lines)
            if projected:
                records.extend(projected)
                continue
            grid_lines = [
                (box, text, score) for box, text, score in lines if _intersects(box, table)
            ]
            if all(
                score >= _MIN_CONFIDENCE
                and sum(_inside(box, cell) for row in rows for cell in row) == 1
                for box, _, score in grid_lines
            ):
                records.extend(aligned_records(clip, [(box, text) for box, text, _ in grid_lines]))
        if not groups:
            borderless = borderless_scan_records(clip, lines, _MIN_CONFIDENCE)
            if borderless is not None:
                bounds, borderless_cells = borderless
                tables.append(bounds)
                records.extend(borderless_cells)
        # If there is uncertain text in a prose crop, its missing words may
        # qualify a nearby assertion. Do not stitch around low-confidence lines.
        aligned = aligned_records(
            clip,
            [
                (box, text)
                for box, text, score in lines
                if score >= _MIN_CONFIDENCE and not any(_intersects(box, table) for table in tables)
            ],
            unreadable=[box for box, _, score in lines if score < _MIN_CONFIDENCE],
        )
        records.extend(
            record
            for record in aligned
            if not any(
                score < _MIN_CONFIDENCE
                and _intersects(bounds, _span(item.box for item in record.citations))
                for bounds, _, score in lines
            )
        )
        bound_fragments = {
            (part.box, part.text)
            for record in records
            if record.kind in {"cell", "field"}
            for part in record.citations
        }
        prose = [
            item
            for row in _rows([(box, text) for box, text, _ in lines])
            for item in row
            if len(row) == 1 or not _printed_value(item[1])
        ]
        if all(
            score >= _MIN_CONFIDENCE
            for box, _, score in lines
            if not any(_inside(box, table) for table in tables)
        ):
            records.extend(
                record
                for record in prose_records(clip, prose, tables)
                if not _printed_value(record.text)
                and not all((part.box, part.text) in bound_fragments for part in record.citations)
            )
        return records, RasterObservation(
            pix.tobytes("png") if preserve_image else b"", lines, tuple(observed_grids)
        )
