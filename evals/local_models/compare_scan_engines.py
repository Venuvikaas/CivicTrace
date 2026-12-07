"""Compare the strict CivicTrace OCR appliance with an offline Docling candidate."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

import pymupdf

from civictrace.infrastructure.processing_contract import BoundaryError, Observations, encode
from civictrace.infrastructure.processing_runner import invoke, make_request

MANIFEST = Path(__file__).with_name("public-scan-model-comparison-v1.json")
Box = tuple[float, float, float, float]
NUMBER = re.compile(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?")


@dataclass(frozen=True)
class Reading:
    text: str
    box: Box


@dataclass(frozen=True)
class Cell(Reading):
    rows: tuple[int, int]
    columns: tuple[int, int]


@dataclass(frozen=True)
class PageOutput:
    page_bound: bool
    regions: list[Reading]
    tables: list[list[Cell]]


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def page_bytes(directory: Path, spec: dict[str, Any], dpi: int) -> tuple[bytes, Box]:
    path = directory / spec["file"]
    if file_hash(path) != spec["sha256"]:
        raise ValueError(f"Source hash mismatch for {path.name}")
    with pymupdf.open(path) as source, pymupdf.open() as scan:  # type: ignore[no-untyped-call]
        page = source[spec["page"] - 1]
        raster = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
        image_page = scan.new_page(width=page.rect.width, height=page.rect.height)
        image_page.insert_image(image_page.rect, pixmap=raster)
        contents: bytes = scan.tobytes(deflate=True, no_new_id=True)
        return contents, (0.0, 0.0, float(page.rect.width), float(page.rect.height))


def _center_in(box: Box, area: Box) -> bool:
    return (
        area[0] <= (box[0] + box[2]) / 2 <= area[2] and area[1] <= (box[1] + box[3]) / 2 <= area[3]
    )


def _box_match(box: Box, area: Box) -> bool:
    # A value in another column or an entire row covering this slot is insufficient.
    width = min(box[2], area[2]) - max(box[0], area[0])
    height = min(box[3], area[3]) - max(box[1], area[1])
    return (
        width > 0
        and height > 0
        and _center_in(box, area)
        and width * height >= 0.45 * (box[2] - box[0]) * (box[3] - box[1])
    )


def _exact(observed: str, expected: str) -> bool:
    observed = " ".join(observed.upper().split()).replace("−", "-")
    expected = " ".join(expected.upper().split())
    if NUMBER.fullmatch(expected):
        amount = observed.removeprefix("$").strip()
        return bool(
            NUMBER.fullmatch(amount)
            and Decimal(amount.replace(",", "")) == Decimal(expected.replace(",", ""))
        )
    return observed == expected


def _intersects(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return max(a[0], b[0]) < min(a[1], b[1])


def score(page: PageOutput, field: dict[str, Any]) -> dict[str, Any]:
    area = tuple(field["box"])
    regions = [region for region in page.regions if _box_match(region.box, area)]
    cells = [cell for table in page.tables for cell in table if _box_match(cell.box, area)]
    result: dict[str, Any] = {"id": field["id"]}
    if field.get("blank"):
        result["no_localized_alphanumeric"] = (
            page.page_bound
            and bool(page.regions or page.tables)
            and not any(c.isalnum() for item in (*regions, *cells) for c in item.text)
        )
        return result
    expected = field["expected"]
    local_text = " ".join(r.text for r in sorted(regions, key=lambda r: (r.box[1], r.box[0])))
    # When the engine splits a sign or a currency mark into its own region,
    # check the complete content in the slot before awarding the match.
    located = page.page_bound and (
        _exact(local_text, expected) or any(_exact(cell.text, expected) for cell in cells)
    )
    result["exact_at_location"] = located
    if "row" not in field:
        result["credited"] = located
        return result

    row_sign = field["row"]
    column_sign = field["column"]
    row_match = column_match = bound = False
    for table in page.tables:
        for value in table:
            if not (
                value.rows[1] - value.rows[0] == value.columns[1] - value.columns[0] == 1
                and _box_match(value.box, area)
                and _exact(value.text, expected)
            ):
                continue
            row_ok = any(
                cell.columns[1] <= value.columns[0]
                and _intersects(cell.rows, value.rows)
                and _box_match(cell.box, tuple(row_sign["box"]))
                and _exact(cell.text, row_sign["expected"])
                for cell in table
            )
            col_ok = any(
                cell.rows[1] <= value.rows[0]
                and _intersects(cell.columns, value.columns)
                and _box_match(cell.box, tuple(column_sign["box"]))
                and _exact(cell.text, column_sign["expected"])
                for cell in table
            )
            row_match |= row_ok
            column_match |= col_ok
            bound |= row_ok and col_ok
    result.update(
        correct_row=page.page_bound and row_match,
        correct_column=page.page_bound and column_match,
        row_and_column=page.page_bound and bound,
        credited=page.page_bound and bound,
    )
    return result


def tesseract(content: bytes, bounds: Box, image: str) -> tuple[PageOutput, int]:
    response, runtime = invoke(make_request("extract", content, "application/pdf"))
    if runtime.backend != "strict" or runtime.image != image:
        raise ValueError("Unexpected baseline runtime or image")
    observations = Observations.model_validate_json(encode(response.payload))
    bound = len(observations.pages) == 1 and _valid_page_size(
        bounds, observations.pages[0].width_pt, observations.pages[0].height_pt
    )
    tables = [
        [Cell(c.normalized_value, c.bbox, (c.row, c.row + 1), (c.col, c.col + 1)) for c in t.cells]
        for t in observations.tables
    ]
    return (
        PageOutput(bound, [Reading(s.normalized, s.bbox) for s in observations.spans], tables),
        runtime.wall_ms,
    )


def _valid_page_size(bounds: Box, width: float, height: float) -> bool:
    return abs(width - bounds[2]) <= 0.5 and abs(height - bounds[3]) <= 0.5


class Docling:
    """Evaluation-only adapter. It does not write anything into CivicTrace."""

    def __init__(self, artifacts: Path, spec: dict[str, Any]) -> None:
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
        from docling.datamodel.base_models import DocumentStream, InputFormat
        from docling.datamodel.pipeline_options import (
            OcrMode,
            PdfPipelineOptions,
            RapidOcrOptions,
            TableFormerMode,
            TableStructureOptions,
        )
        from docling.document_converter import DocumentConverter, PdfFormatOption

        for package in ("docling", "rapidocr", "onnxruntime"):
            if importlib.metadata.version(package) != spec[package]:
                raise ValueError(f"Candidate package version mismatch for {package}")
        self.artifact_hashes = {
            str(path.relative_to(artifacts)): file_hash(path)
            for path in sorted(artifacts.rglob("*"))
            if path.is_file()
            and ".cache" not in path.parts
            and path.suffix in {".json", ".onnx", ".safetensors", ".txt"}
        }
        options = PdfPipelineOptions(
            artifacts_path=artifacts.resolve(),
            enable_remote_services=False,
            document_timeout=240,
            do_ocr=True,
            generate_parsed_pages=True,
            do_table_structure=True,
            ocr_options=RapidOcrOptions(mode=OcrMode.FULL_PAGE, lang=["en"], backend="onnxruntime"),
            table_structure_options=TableStructureOptions(
                mode=TableFormerMode.ACCURATE, do_cell_matching=True
            ),
            accelerator_options=AcceleratorOptions(
                device=AcceleratorDevice.CPU, num_threads=spec["cpu_threads"]
            ),
        )
        self.stream_type = DocumentStream
        self.converter = DocumentConverter(
            format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
        )
        started = perf_counter()
        self.converter.initialize_pipeline(InputFormat.PDF)
        self.init_ms = round((perf_counter() - started) * 1000)

    @staticmethod
    def _box(value: Any, height: float) -> Box:
        bbox = value.to_top_left_origin(page_height=height)
        return float(bbox.l), float(bbox.t), float(bbox.r), float(bbox.b)

    def run(self, content: bytes, bounds: Box) -> tuple[PageOutput, int, str]:
        stream = self.stream_type(name="page.pdf", stream=io.BytesIO(content))
        started = perf_counter()
        result = self.converter.convert(stream, raises_on_error=False)
        elapsed = round((perf_counter() - started) * 1000)
        state = result.status.value
        if (
            state not in {"success", "partial_success"}
            or len(result.pages) != 1
            or result.pages[0].size is None
        ):
            return PageOutput(False, [], []), elapsed, state
        page = result.pages[0]
        if page.parsed_page is None:
            raise RuntimeError("Docling did not retain the OCR geometry")
        height = float(page.size.height)
        bound = page.page_no == 1 and _valid_page_size(bounds, float(page.size.width), height)
        regions = [Reading(c.text, self._box(c.rect.to_bounding_box(), height)) for c in page.cells]
        tables = [
            [
                Cell(
                    c.text,
                    self._box(c.bbox, height),
                    (c.start_row_offset_idx, c.end_row_offset_idx),
                    (c.start_col_offset_idx, c.end_col_offset_idx),
                )
                for c in table.data.table_cells
                if c.bbox is not None
            ]
            for table in result.document.tables
            if table.prov and all(prov.page_no == 1 for prov in table.prov)
        ]
        return PageOutput(bound, regions, tables), elapsed, state


def compare_reports(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Check the common inputs before computing paired accuracy and latency metrics."""
    if baseline["engine"] != "tesseract" or candidate["engine"] != "docling":
        raise ValueError("Expected the strict baseline and the offline candidate")
    if baseline["manifest_sha256"] != candidate["manifest_sha256"]:
        raise ValueError("Evaluation manifest differs between engines")
    coordinates = ("file", "source_page", "input_sha256")
    for first, second in zip(baseline["pages"], candidate["pages"], strict=True):
        if any(first[key] != second[key] for key in coordinates):
            raise ValueError("Page identity or raster bytes differ between engines")
        if [field["id"] for field in first["fields"]] != [
            field["id"] for field in second["fields"]
        ]:
            raise ValueError("Evaluation field order differs between engines")

    totals = {}
    metrics = (
        "exact_at_location",
        "correct_row",
        "correct_column",
        "row_and_column",
        "credited",
        "no_localized_alphanumeric",
    )
    for report in (baseline, candidate):
        pages = report["pages"]
        fields = [field for page in pages for field in page["fields"]]
        timed = [page["wall_ms"] for page in pages if "failure" not in page]
        totals[report["engine"]] = {
            **{
                metric: [
                    sum(field.get(metric) is True for field in fields),
                    sum(metric in field for field in fields),
                ]
                for metric in metrics
            },
            "payment_form_exact": [
                sum(
                    field.get("exact_at_location") is True and "row_and_column" not in field
                    for field in fields
                ),
                sum(
                    "exact_at_location" in field and "row_and_column" not in field
                    for field in fields
                ),
            ],
            "pages_bound": [sum(page["page_bound"] for page in pages), len(pages)],
            "reported_tables": sum(page["tables"] for page in pages),
            "failed_pages": sum("failure" in page for page in pages),
            "partial_pages": sum(page["state"] == "partial_success" for page in pages),
            "median_wall_ms": median(timed) if timed else None,
            "slowest_wall_ms": max(timed, default=None),
        }
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("tesseract", "docling"), required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("Use a new report path")
    manifest = json.loads(MANIFEST.read_bytes())
    model = None
    image = manifest["baseline_image"]
    if args.engine == "tesseract":
        if (
            os.environ.get("CIVICTRACE_PROCESSING_ISOLATION") != "strict"
            or os.environ.get("CIVICTRACE_PROCESSING_IMAGE") != image
        ):
            parser.error("Select the frozen strict baseline image")
    else:
        if not args.artifacts or not args.artifacts.is_dir():
            parser.error("Provide the local Docling model artifact directory")
        if os.environ.get("HF_HUB_OFFLINE") != "1":
            parser.error("Run the model evaluation with HF_HUB_OFFLINE=1")
        model = Docling(args.artifacts, manifest["candidate"])
    rows = []
    for spec in manifest["pages"]:
        content, bounds = page_bytes(args.source_dir, spec, manifest["raster_dpi"])
        fields = spec["fields"]
        row: dict[str, Any] = {
            "file": spec["file"],
            "source_page": spec["page"],
            "input_sha256": hashlib.sha256(content).hexdigest(),
        }
        started = perf_counter()
        try:
            if model:
                page, elapsed, state = model.run(content, bounds)
            else:
                page, elapsed = tesseract(content, bounds, image)
                state = "success"
            row["state"] = state
            if state not in {"success", "partial_success"} or not page.page_bound:
                row["failure"] = "page_not_bound" if state == "success" else state
        except (BoundaryError, RuntimeError, ValueError, OSError) as exc:
            page = PageOutput(False, [], [])
            elapsed = round((perf_counter() - started) * 1000)
            row["state"] = "failure"
            row["failure"] = str(exc) if isinstance(exc, BoundaryError) else type(exc).__name__
        rows.append(
            {
                **row,
                "wall_ms": elapsed,
                "page_bound": page.page_bound,
                "recognized_regions": len(page.regions),
                "tables": len(page.tables),
                "fields": [score(page, field) for field in fields],
            }
        )
        print(spec["file"], elapsed, page.page_bound, flush=True)
    report = {
        "manifest_sha256": file_hash(MANIFEST),
        "engine": args.engine,
        "pages": rows,
        **(
            {
                "model_packages": manifest["candidate"],
                "initialization_ms": model.init_ms,
                "artifacts_sha256": model.artifact_hashes,
            }
            if model
            else {"image": image}
        ),
    }
    if model:
        import resource

        report["process_peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with args.report.open("x") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
