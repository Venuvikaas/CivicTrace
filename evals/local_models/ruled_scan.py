"""Compare strict Tesseract with an offline rule-first cell recognizer."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from collections import defaultdict
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
import pymupdf

from civictrace.infrastructure.scan_grid import _line_centers
from civictrace.infrastructure.scan_ocr import _raster_page, _samples
from evals.local_models.compare_scan_engines import (
    MANIFEST,
    Box,
    Cell,
    PageOutput,
    file_hash,
    page_bytes,
    score,
    tesseract,
)

WEIGHTS = {
    "PP-OCRv6_rec_small.onnx": "6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884",
    "ppocrv6_dict.txt": "b5f2bfe2bdd9448429e3e82b51c789775d9b42f2403d082b00662eb77e401c5d",
}
MAX_LINES = 2_500
Slot = tuple[int, int, int, int, int, int]


def _contrast(levels: Any, offset: int) -> tuple[Any, Any]:
    horizontal = np.zeros_like(levels, dtype=np.bool_)
    vertical = np.zeros_like(horizontal)
    horizontal[offset:-offset] = (
        np.minimum(levels[: -2 * offset], levels[2 * offset :]) - levels[offset:-offset] >= 14
    )
    vertical[:, offset:-offset] = (
        np.minimum(levels[:, : -2 * offset], levels[:, 2 * offset :]) - levels[:, offset:-offset]
        >= 14
    )
    return horizontal, vertical


def _closed_slots(coarse: Any) -> list[Slot]:
    """Require long rules on both axes and verify the direction of all four edges."""
    height, width = coarse.shape
    if min(height, width) < 20:
        return []
    levels = coarse.astype(np.int16)
    horizontal, vertical = _contrast(levels, 2)
    rows = _line_centers(horizontal.mean(axis=1), 0.38)
    if not 3 <= len(rows) <= 102 or min(np.diff(rows)) < 5:
        return []

    # A vertical divider must persist across row gaps. Aligned glyphs do not
    # qualify merely because they appear at the same x-coordinate.
    continuous = vertical.copy()
    continuous[1:-1] |= vertical[:-2] & vertical[2:]
    continuous[2:-2] |= (vertical[:-4] | vertical[1:-3]) & (vertical[3:-1] | vertical[4:])
    lengths = np.zeros(width, dtype=int)
    for col in np.flatnonzero(vertical.mean(axis=0) > 0.21):
        edges = np.flatnonzero(np.diff(continuous[:, col], prepend=False, append=False))
        lengths[col] = max(edges[1::2] - edges[::2], default=0)
    cols = _line_centers(lengths, max(24, height // 20))
    if not 3 <= len(cols) <= 41 or min(np.diff(cols)) < 5:
        return []

    thick_h, thick_v = _contrast(levels, 4)
    horizontal |= thick_h
    vertical |= thick_v
    slots = []
    for row, (top, bottom) in enumerate(zip(rows, rows[1:], strict=False)):
        for col, (left, right) in enumerate(zip(cols, cols[1:], strict=False)):
            if all(
                edge.mean() >= 0.82
                for edge in (
                    horizontal[max(0, top - 2) : top + 3, left:right].any(axis=0),
                    horizontal[bottom - 2 : bottom + 3, left:right].any(axis=0),
                    vertical[top:bottom, max(0, left - 2) : left + 3].any(axis=1),
                    vertical[top:bottom, right - 2 : right + 3].any(axis=1),
                )
            ):
                slots.append((row, col, left, top, right, bottom))
    return slots


def _ink_lines(crop: Any) -> list[Any]:
    """Keep the foreground inside a single closed rectangle. An empty crop emits nothing."""
    if min(crop.shape) < 6 or crop.size > 120_000:
        return []
    foreground = crop < min(167, np.percentile(crop, 75) - 30)
    rows = np.flatnonzero(foreground.sum(axis=1) >= 2)
    lines = []
    for line in np.split(rows, np.flatnonzero(np.diff(rows) > 2) + 1):
        if len(line) < 3:
            continue
        top = max(0, line[0] - 2)
        bottom = line[-1] + 3
        cols = np.flatnonzero(np.any(foreground[top:bottom], axis=0))
        if len(cols):
            view = crop[top:bottom, max(0, cols[0] - 2) : cols[-1] + 3]
            if min(view.shape) >= 4 and view.shape[1] <= 35 * view.shape[0]:
                lines.append(np.repeat(view[:, :, None], 3, axis=2))
    return lines


class RuledOCR:
    def __init__(self, model_dir: Path) -> None:
        from rapidocr import OCRVersion, RapidOCR

        for package, version in (("rapidocr", "3.10.0"), ("onnxruntime", "1.32.0")):
            if importlib.metadata.version(package) != version:
                raise ValueError(f"Expected {package} {version}")
        for name, checksum in WEIGHTS.items():
            if file_hash(model_dir / name) != checksum:
                raise ValueError(f"Model artifact mismatch for {name}")
        self.reader = RapidOCR(
            params={
                "Rec.model_path": str(model_dir / "PP-OCRv6_rec_small.onnx"),
                "Rec.rec_keys_path": str(model_dir / "ppocrv6_dict.txt"),
                "Rec.ocr_version": OCRVersion.PPOCRV6,
                "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                "Global.use_det": False,
                "Global.use_cls": False,
                "Global.log_level": "warning",
            }
        )

    def run(self, raster_pdf: bytes, bounds: Box) -> tuple[PageOutput, str]:
        with pymupdf.open(stream=raster_pdf, filetype="pdf") as pdf:
            pixmap = pymupdf.Pixmap(pymupdf.csGRAY, _raster_page(pdf[0]))
            gray = _samples(pixmap)
            height, width = gray.shape
            step = (max(width, height) + 1699) // 1700
            h, w = height // step, width // step
            coarse = gray[: h * step, : w * step].reshape(h, step, w, step).min(axis=(1, 3))
            crops = []
            owners = []
            slots = _closed_slots(coarse)
            if not slots:
                return PageOutput(True, [], []), "no_closed_slots"
            for slot in slots:
                _, _, left, top, right, bottom = slot
                crop = gray[
                    (top + 1) * step : (bottom - 1) * step, (left + 1) * step : (right - 1) * step
                ]
                lines = _ink_lines(crop)
                crops.extend(lines)
                owners.extend([slot] * len(lines))
                if len(crops) > MAX_LINES:
                    return PageOutput(True, [], []), "line_budget_exceeded"

        if not crops:
            return PageOutput(True, [], []), "no_eligible_crops"
        recognized: dict[Slot, list[str]] = defaultdict(list)
        rejected: set[Slot] = set()
        result = self.reader.recognize_txt(crops)
        for slot, text, confidence in zip(owners, result.txts, result.scores, strict=True):
            if confidence < 0.84 or not any(character.isalnum() for character in text):
                rejected.add(slot)
            else:
                recognized[slot].append(text)
        sx, sy = step * bounds[2] / width, step * bounds[3] / height
        cells = [
            Cell(
                " ".join(lines),
                (left * sx, top * sy, right * sx, bottom * sy),
                (row, row + 1),
                (col, col + 1),
            )
            for (row, col, left, top, right, bottom), lines in recognized.items()
            if (row, col, left, top, right, bottom) not in rejected
        ]
        return (
            PageOutput(True, [], [cells] if cells else []),
            "tables" if cells else "no_recognized_cells",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("strict", "ruled-ocr"), required=True)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("--report must be new")
    manifest = json.loads(args.manifest.read_bytes())
    image = manifest["baseline_image"]
    reader = None
    if args.engine == "ruled-ocr":
        if args.model_dir is None or os.environ.get("HF_HUB_OFFLINE") != "1":
            parser.error("Provide the pinned local recognition weights and set HF_HUB_OFFLINE=1")
        reader = RuledOCR(args.model_dir)
    elif (
        os.environ.get("CIVICTRACE_PROCESSING_ISOLATION") != "strict"
        or os.environ.get("CIVICTRACE_PROCESSING_IMAGE") != image
    ):
        parser.error("Use the manifest's immutable image in strict mode")

    rows = []
    for spec in manifest["pages"]:
        raster, bounds = page_bytes(args.source_dir, spec, manifest["raster_dpi"])
        if reader is None:
            page, wall_ms = tesseract(raster, bounds, image)
            status = "tables" if page.tables else "no_tables"
        else:
            started = perf_counter()
            page, status = reader.run(raster, bounds)
            wall_ms = round((perf_counter() - started) * 1000)
        record = {
            "file": spec["file"],
            "source_page": spec["page"],
            "input_sha256": hashlib.sha256(raster).hexdigest(),
            "status": status,
            "page_bound": page.page_bound,
            "wall_ms": wall_ms,
            "fields": [score(page, field) for field in spec["fields"]],
        }
        rows.append(record)
        print(record["file"], record["wall_ms"], record["status"], flush=True)
    report = {
        "engine": args.engine,
        "manifest_sha256": file_hash(args.manifest),
        "image": image if reader is None else None,
        "artifact_sha256": WEIGHTS if reader else {},
        "pages": rows,
    }
    with args.report.open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")


if __name__ == "__main__":
    main()
