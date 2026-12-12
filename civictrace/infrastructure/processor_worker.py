"""One-request appliance entry. Never imports DB, storage, identity or signing code."""

from __future__ import annotations

import base64
import csv
import importlib.metadata
import io
import os
import sys
from pathlib import Path
from typing import Any

# -I ignores script/repository directories. Only the fixed reviewed code location
# is restored, never a document-supplied path, plugin, filename or module name.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from civictrace.infrastructure.processing_contract import (  # noqa:E402
    MAX_CELLS,
    MAX_PAGES,
    MAX_PIXELS,
    MAX_REQUEST,
    MAX_RESULT,
    MAX_TEXT,
    SCAN_ROUTING_REVISION,
    BoundaryError,
    Observations,
    Request,
    Response,
    decode,
    encode,
)


def _strict_startup() -> None:
    if sys.platform != "linux" or os.getuid() == 0:
        raise BoundaryError("sandbox_restrictions_missing")
    import resource

    linux_os: Any = os
    linux_resource: Any = resource
    if os.getpid() != 1 or not linux_os.statvfs("/").f_flag & linux_os.ST_RDONLY:
        raise BoundaryError("sandbox_restrictions_missing")
    scratch = linux_os.statvfs("/tmp")  # noqa:S108 -- inspect the fixed private container tmpfs
    if not 0 < scratch.f_blocks * scratch.f_frsize <= 64 * 1024 * 1024:
        raise BoundaryError("sandbox_restrictions_missing")
    for limit_name, maximum in (
        ("RLIMIT_NOFILE", 64),
        ("RLIMIT_CORE", 0),
        ("RLIMIT_FSIZE", 12 * 1024 * 1024),
    ):
        soft, hard = linux_resource.getrlimit(getattr(linux_resource, limit_name))
        if soft < 0 or hard < 0 or soft > maximum or hard > maximum:
            raise BoundaryError("sandbox_restrictions_missing")
    status = dict(
        line.split(":", 1)
        for line in Path("/proc/self/status").read_text().splitlines()
        if ":" in line
    )
    if (
        status.get("NoNewPrivs", "").strip() != "1"
        or status.get("Seccomp", "").strip() != "2"
        or int(status.get("CapEff", "1"), 16) != 0
    ):
        raise BoundaryError("sandbox_restrictions_missing")
    for name, maximum in (("memory.max", 512 * 1024 * 1024), ("pids.max", 32)):
        value = Path("/sys/fs/cgroup", name).read_text().strip()
        if value == "max" or not 0 < int(value) <= maximum:
            raise BoundaryError("sandbox_restrictions_missing")
    quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
    if quota == "max" or int(quota) > int(period):
        raise BoundaryError("sandbox_restrictions_missing")
    if Path("/sys/fs/cgroup/memory.swap.max").read_text().strip() != "0":
        raise BoundaryError("sandbox_restrictions_missing")
    if set(os.environ) - {
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "HOME",
        "container",
        "PATH",
        "HOSTNAME",
        "TERM",
    }:
        raise BoundaryError("sandbox_restrictions_missing")


def _extract(content: bytes, mime: str, strict: bool) -> dict[str, Any]:
    from civictrace.domain.corpus import sniff
    from civictrace.infrastructure import document_engine as engine

    detected = sniff(content)
    if detected.detected_mime != mime:
        raise BoundaryError("unsupported_type")
    os.environ["CIVICTRACE_OCR"] = "heuristic"  # Preserve the synthetic extraction profile.
    diagnostics: list[dict[str, Any]] = []
    image_dimensions: tuple[int, int] | None = None
    pixmap = None
    if mime.startswith("image/") and strict:
        pixmap = engine.fitz.Pixmap(content)
        if pixmap.width * pixmap.height > MAX_PIXELS or max(pixmap.width, pixmap.height) > 20_000:
            raise BoundaryError("input_limit")
        image_dimensions = (pixmap.width, pixmap.height)
    inspected = engine.inspect_artifact(content, mime)
    if (
        strict
        and mime == "application/pdf"
        and (inspected["facts"].get("is_encrypted") or not inspected["facts"].get("page_count"))
    ):
        raise BoundaryError("unsupported_type")
    if (
        inspected["facts"].get("page_count", inspected["facts"].get("page_count_guess", 1))
        > MAX_PAGES
    ):
        raise BoundaryError("input_limit")
    pages = engine.render_pages(content, mime)
    if not pages or len(pages) > MAX_PAGES:
        raise BoundaryError("input_limit")
    diagnostics.extend(inspected["diagnostics"])
    if image_dimensions:
        pages[0].width_pt = image_dimensions[0] * 72.0 / 96.0
        pages[0].height_pt = image_dimensions[1] * 72.0 / 96.0
    spans = engine.native_text_spans(content, pages, synthetic_fallback=not strict)
    unavailable: list[str] = []
    ocr_engine = "heuristic-unavailable"
    scan_tables: list[dict[str, Any]] = []
    if strict and (mime == "application/pdf" or pixmap is not None):
        from civictrace.infrastructure.scan_ocr import extract_scan_text

        ocr, diags, scan_tables, ocr_engine = extract_scan_text(content, mime, pages, spans, pixmap)
        spans.extend(ocr)
        diagnostics.extend(diags)
        if any(d["code"] in {"ocr_unavailable", "unreadable_page"} for d in diags):
            unavailable.append("ocr")
    elif mime != "text/csv" and engine.classify_document(spans, mime)["needs_ocr"]:
        diagnostics.append({"code": "ocr_required", "page_index": 0})
        ocr, diags = engine.ocr_spans(content, pages)
        spans.extend(ocr)
        diagnostics.extend(diags)
        if not any(s["normalized"] for s in ocr):
            diagnostics.append({"code": "ocr_unavailable", "page_index": 0})
            unavailable.append("ocr")
    tables, diags = engine.extract_tables(content, pages)
    if scan_tables:
        native_table_pages = {table["page_index"] for table in tables}
        existing_cells = [cell for table in tables for cell in table["cells"]]
        cells_left = MAX_CELLS - len(existing_cells)
        text_left = (
            MAX_TEXT
            - sum(len(span["raw"]) + len(span["normalized"]) for span in spans)
            - sum(len(cell["raw_value"]) + len(cell["normalized_value"]) for cell in existing_cells)
        )
        for table in scan_tables:
            if table["page_index"] in native_table_pages:
                continue
            scan_cells = table["cells"]
            characters = sum(len(c["raw_value"]) + len(c["normalized_value"]) for c in scan_cells)
            if len(tables) >= MAX_PAGES or len(scan_cells) > cells_left or characters > text_left:
                diagnostics.append({"code": "damaged_table", "page_index": table["page_index"]})
                continue
            tables.append(table)
            cells_left -= len(scan_cells)
            text_left -= characters
    diagnostics.extend(diags)
    images, _ = engine.extract_images(content, pages, mime)
    if image_dimensions and images:
        images[0]["width_px"], images[0]["height_px"] = image_dimensions
    for span in spans:
        if not span.get("raw") and not span.get("normalized"):
            page = pages[span["page_index"]]
            span["bbox"] = [0.0, 0.0, min(100.0, page.width_pt), min(14.0, page.height_pt)]
    if mime == "text/csv":
        text = content.decode("utf-8-sig")
        csv.field_size_limit(4096)
        cells: list[dict[str, Any]] = []
        rows = 0
        columns = 0
        for row_index, row in enumerate(csv.reader(io.StringIO(text), strict=True)):
            if row_index >= 1000 or len(row) > 100 or len(cells) + len(row) > 20_000:
                raise BoundaryError("input_limit")
            rows = row_index + 1
            columns = max(columns, len(row))
            for column, value in enumerate(row):
                cells.append(
                    {
                        "row": row_index,
                        "col": column,
                        "raw_value": value,
                        "normalized_value": " ".join(value.split()),
                        "bbox": [0.0, 0.0, 100.0, 16.0],
                        "confidence": 0.8,
                    }
                )
        if rows and columns:
            tables = [
                {
                    "page_index": 0,
                    "n_rows": rows,
                    "n_cols": columns,
                    "confidence": 0.8,
                    "caption": "",
                    "cells": cells,
                }
            ]
    elif "spreadsheetml" in mime:
        raise BoundaryError("unsupported_type")
    return {
        "pages": [vars(p) for p in pages],
        "spans": spans,
        "tables": tables,
        "images": images,
        "diagnostics": [
            {"code": d["code"], "page_index": d.get("page_index")} for d in diagnostics
        ],
        "unavailable": unavailable,
        "processors": {
            "pymupdf": importlib.metadata.version("pymupdf"),
            "pymupdf_layout": "disabled",
            "ocr": ocr_engine,
            "scan_routing": SCAN_ROUTING_REVISION if strict else "synthetic",
            "isolation": "rootless-podman" if strict else "UNCONFINED-SYNTHETIC-ONLY",
        },
    }


def _archive(content: bytes) -> dict[str, Any]:
    from civictrace.infrastructure.safety import _inspect_zip_engine

    report = _inspect_zip_engine(content, 1000, 64 * 1024 * 1024, 100.0)
    return {
        "safe": report.safe,
        "code": report.code,
        "is_xlsx": report.is_xlsx,
        "entries": report.entries,
    }


def _report(content: bytes) -> dict[str, Any]:
    from civictrace.infrastructure import report_worker as worker

    contract = worker._contract()
    try:
        native = worker._native()
    except (ImportError, OSError):
        return {"ok": False, "code": "renderer_unavailable"}
    native.TOOLS.mupdf_display_errors(False)
    native.TOOLS.mupdf_display_warnings(False)
    try:
        return dict(worker._dispatch(contract._json_object(content), contract, native))
    except contract.ReportRenderError as error:
        return {"ok": False, "code": error.code}


def main() -> None:
    strict = sys.argv[1:] == ["--strict"]
    if not strict and sys.argv[1:] != ["--unsafe-synthetic"]:
        raise SystemExit(2)
    try:
        if strict:
            _strict_startup()
            os.environ["OMP_THREAD_LIMIT"] = "1"
        processor_sys: Any = sys
        processor_sys._civictrace_processor = True
        request = Request.model_validate(
            decode(sys.stdin.buffer.read(MAX_REQUEST + 1), MAX_REQUEST)
        )
        content = request.input_bytes()
        if request.operation == "extract":
            payload = _extract(content, request.mime, strict)
            Observations.model_validate_json(encode(payload))
        elif request.operation == "archive":
            payload = _archive(content)
        elif request.operation == "report":
            payload = _report(content)
        elif request.operation == "inflate":
            import zlib

            decoder = zlib.decompressobj(-15)
            inflated = bytearray()
            for offset in range(0, len(content), 8192):
                pending = content[offset : offset + 8192]
                while pending:
                    chunk = decoder.decompress(pending, 8192)
                    if len(inflated) + len(chunk) > 8 * 1024 * 1024:
                        raise BoundaryError("zip_stream_limit")
                    inflated.extend(chunk)
                    if decoder.unused_data:
                        raise BoundaryError("zip_compression_tail")
                    pending = decoder.unconsumed_tail
            if not decoder.eof:
                raise BoundaryError("zip_compression_stream")
            payload = {"data": base64.b64encode(inflated).decode("ascii")}
        elif request.operation == "probe" and strict:
            from civictrace.infrastructure.sandbox_probe import probe

            payload = probe(decode(content))
        else:
            raise BoundaryError("unsupported_type")
        response = Response(
            operation=request.operation, binding=request.binding, status="ok", payload=payload
        )
    except Exception as error:
        if "request" not in locals():
            raise SystemExit(2) from None
        code = (
            error.code
            if isinstance(error, BoundaryError)
            and error.code
            in {
                "unsupported_type",
                "archive_unsafe",
                "input_limit",
                "zip_compression_tail",
                "zip_compression_stream",
                "zip_stream_limit",
            }
            else "parser_failed"
        )
        response = Response.model_validate(
            {
                "operation": request.operation,
                "binding": request.binding,
                "status": "error",
                "code": code,
                "payload": {},
            }
        )
    output = encode(response)
    if len(output) > MAX_RESULT:
        raise SystemExit(2)
    sys.stdout.buffer.write(output)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
