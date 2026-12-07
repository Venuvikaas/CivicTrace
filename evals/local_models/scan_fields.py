"""Score frozen OCR field geometry against a strict processor image."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import pymupdf

from civictrace.infrastructure.processing_contract import BoundaryError, Observations, encode
from civictrace.infrastructure.processing_runner import invoke, make_request

HERE = Path(__file__).parent


def _within(box: Any, area: list[float]) -> bool:
    x = (box[0] + box[2]) / 2
    y = (box[1] + box[3]) / 2
    return area[0] <= x <= area[2] and area[1] <= y <= area[3]


def _matches(pattern: str, text: str) -> bool:
    return bool(re.search(r"(?<!\w)(?:" + pattern + r")(?!\w)", text, re.I))


def _score_field(observed: Observations, field: dict[str, Any]) -> dict[str, Any]:
    area = field["box"]
    regions = [s for s in observed.spans if _within(s.bbox, area)]
    value_text = " ".join(s.normalized for s in regions)
    item: dict[str, Any] = {"id": field["id"]}
    if field.get("blank"):
        item["blank_correct"] = any(s.ocr_engine for s in observed.spans) and not any(
            c.isalnum() for c in value_text
        )
        return item
    pattern = field["pattern"]
    cell_hit = False
    row_hit = False
    pairs: set[tuple[int, int, int]] = set()
    for i, table in enumerate(observed.tables):
        for cell in table.cells:
            if not (_within(area, list(cell.bbox)) and _matches(pattern, cell.normalized_value)):
                continue
            cell_hit = True
            grid = field.get("grid")
            if grid and any(
                label.row == cell.row
                and label.col < cell.col
                and _within(grid["anchor_box"], list(label.bbox))
                and _matches(grid["anchor_pattern"], label.normalized_value)
                for label in table.cells
            ):
                pairs.add((i, cell.row, cell.col))
    if "grid" in field:
        row_hit = len(pairs) == 1
        item["row_and_column_match"] = row_hit
    item["localized_match"] = _matches(pattern, value_text) or cell_hit
    return item


def assess(directory: Path, spec: dict[str, Any], source: dict[str, str]) -> dict[str, Any]:
    path = directory / spec["file"]
    with path.open("rb") as pdf:
        actual = hashlib.file_digest(pdf, "sha256").hexdigest()
    if actual != source["sha256"]:
        raise ValueError(f"Wrong content for {path.name}")
    with pymupdf.open(path) as original, pymupdf.open() as packet:  # type: ignore[no-untyped-call]
        index = spec["page"] - 1
        page = original[index]
        if spec["mode"] in {"raster", "scan-raster"}:
            pixmap = page.get_pixmap(dpi=180, colorspace=pymupdf.csGRAY, alpha=False)
            new_page = packet.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(new_page.rect, pixmap=pixmap)
        else:
            packet.insert_pdf(original, from_page=index, to_page=index)
        content = packet.tobytes(deflate=True, no_new_id=True)
    result = {"file": path.name, "page": spec["page"], "input": spec["mode"]}
    try:
        response, facts = invoke(make_request("extract", content, "application/pdf"))
    except BoundaryError as exc:
        return {**result, "failure": str(exc)}
    if facts.backend != "strict" or facts.image != os.environ["CIVICTRACE_PROCESSING_IMAGE"]:
        raise ValueError("Expected the named strict processor image")
    observed = Observations.model_validate_json(encode(response.payload))
    return {
        **result,
        "fields": [_score_field(observed, field) for field in spec["fields"]],
        "page_bound": len(observed.pages) == 1,
        "ocr_regions": sum(bool(s.ocr_engine) for s in observed.spans),
        "tables": len(observed.tables),
        "diagnostics": [d.code for d in observed.diagnostics],
        "wall_ms": facts.wall_ms,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "validation"), required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists() or os.environ.get("CIVICTRACE_PROCESSING_ISOLATION") != "strict":
        parser.error("Use a new report path and select the strict processor")
    manifest = HERE / "scan-fields-v2.json"
    spec = json.loads(manifest.read_bytes())
    sources = spec["sources"]
    if args.split == "development":
        sources = json.loads((HERE / "public-records-sources-v1.json").read_bytes())
    report = {
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "image": os.environ["CIVICTRACE_PROCESSING_IMAGE"],
        "split": args.split,
        "pages": [
            assess(args.source_dir, page, sources[page["file"]]) for page in spec[args.split]
        ],
    }
    with args.report.open("x") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
