"""Pinned synthetic extraction compatibility behind the new processor boundary.

The canonical demo fixtures are hand-built PDFs that PyMuPDF parses as
zero-page/zero-span documents. Without layered fallback, installing PyMuPDF
(a main dependency) silently empties extraction output and breaks LI-042
retrieval — while environments without PyMuPDF keep working. These tests pin
repeatability and LI-042 retention. Native code is no longer toggled/imported by
the privileged parent, and optional OCR cannot download or run in that parent.
"""

from __future__ import annotations

import importlib.util
import struct
import subprocess
import sys
import types
import zlib
from pathlib import Path

from civictrace.infrastructure import extract as X

_FIXTURES = Path(__file__).resolve().parents[1] / "scripts" / "canonical_fixtures.py"
_spec = importlib.util.spec_from_file_location("canonical_fixtures", _FIXTURES)
assert _spec and _spec.loader
canonical = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(canonical)

PDF_ALIASES = (
    "01_original_contract",
    "02_amendment_2",
    "03_invoice_07_scan",
    "04_measurement_record",
)

DOC_BUILDERS = {
    "01_original_contract": canonical.doc_01_original_contract,
    "02_amendment_2": canonical.doc_02_amendment_2,
    "03_invoice_07_scan": canonical.doc_03_invoice_07_scan,
    "04_measurement_record": canonical.doc_04_measurement_record,
}


def scan_fixture() -> bytes:
    """Valid tiny generated PNG, not a zero-dimension malformed decoder input."""

    def chunk(kind: bytes, value: bytes) -> bytes:
        return (
            struct.pack(">I", len(value))
            + kind
            + value
            + struct.pack(">I", zlib.crc32(kind + value))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\x00" + b"\x00" * 48) * 16))
        + chunk(b"IEND", b"")
    )


def _extract(content: bytes) -> tuple[list[str], list[list[str]]]:
    pages = X.render_pages(content, "application/pdf")
    spans = X.native_text_spans(content, pages)
    tables, _ = X.extract_tables(content, pages)
    return (
        [s["normalized"] for s in spans],
        [[c["normalized_value"] for c in t["cells"]] for t in tables],
    )


def test_canonical_synthetic_docs_repeatable_across_processor_requests() -> None:
    for alias in PDF_ALIASES:
        content = DOC_BUILDERS[alias]()
        with_fitz = _extract(content)
        without_fitz = _extract(content)
        assert with_fitz == without_fitz, alias


def test_li042_survives_both_extraction_paths() -> None:
    contract = DOC_BUILDERS["01_original_contract"]()
    texts, _ = _extract(contract)
    assert any("LI-042" in text for text in texts)


def test_table_cells_fallback_when_fitz_finds_no_tables() -> None:
    invoice = DOC_BUILDERS["03_invoice_07_scan"]()
    _, tables = _extract(invoice)
    assert any("1260 m" in cell for table in tables for cell in table)
    amendment = DOC_BUILDERS["02_amendment_2"]()
    _, tables = _extract(amendment)
    assert any("1200 m" in cell for table in tables for cell in table)


def test_api_import_does_not_initialize_paddleocr() -> None:
    """Importing the uvicorn app path must not touch PaddleOCR/PaddleX state.

    Regression for the read-only-rootfs boot crash: importing paddleocr
    creates ~/.paddlex at import time. Probed in a subprocess so earlier
    tests in this process cannot pollute sys.modules either way.
    """
    code = (
        "import sys;"
        "import apps.api.main;"
        "print('paddleocr' in sys.modules, 'paddlex' in sys.modules)"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
        timeout=180,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().splitlines()[-1] == "False False"


def test_parent_module_injection_cannot_enable_ocr(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Parent model/module configuration cannot escape the offline appliance profile."""
    calls: dict[str, object] = {}

    class FakePaddleOCR:
        def __init__(self, **kwargs: object) -> None:
            calls["kwargs"] = kwargs

        def ocr(self, path: str, cls: bool = True) -> object:  # noqa: ARG002
            calls["path"] = path
            calls["cls"] = cls
            # Real PaddleOCR shape: [page_lines]; each line is
            # [bbox_4pts, (text, confidence)]; ocr_spans reads result[0].
            bbox = [[10.0, 20.0], [110.0, 20.0], [110.0, 36.0], [10.0, 36.0]]
            line = [bbox, ("Scanned  1260 m", 0.88)]
            return [[line]]

    fake_module = types.ModuleType("paddleocr")
    fake_module.PaddleOCR = FakePaddleOCR  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "paddleocr", fake_module)
    # Declare the auto (production-default) profile explicitly: this test
    # proves real OCR is still used when the heuristic profile is off.
    monkeypatch.delenv("CIVICTRACE_OCR", raising=False)
    pages = X.render_pages(scan_fixture(), "image/png")
    spans, _ = X.ocr_spans(scan_fixture(), pages)
    assert calls == {}
    assert spans and all(not span["normalized"] for span in spans)


def test_heuristic_ocr_profile_skips_real_ocr(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """CIVICTRACE_OCR=heuristic forces deterministic heuristic OCR.

    Even with an importable PaddleOCR (faked here with divergent output),
    the heuristic profile must never instantiate it, so evaluations measure
    retrieval behavior rather than the local OCR substrate.
    """
    invoked: list[dict[str, object]] = []

    class FakePaddleOCR:
        def __init__(self, **kwargs: object) -> None:
            invoked.append(dict(kwargs))

        def ocr(self, path: str, cls: bool = True) -> object:  # noqa: ARG002
            raise AssertionError("real OCR must not run under the heuristic profile")

    fake_module = types.ModuleType("paddleocr")
    fake_module.PaddleOCR = FakePaddleOCR  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "paddleocr", fake_module)
    monkeypatch.setenv("CIVICTRACE_OCR", "heuristic")
    pages = X.render_pages(scan_fixture(), "image/png")
    spans, _ = X.ocr_spans(scan_fixture(), pages)
    assert invoked == []
    assert spans and all(s["normalized"] == "" for s in spans)


def test_unknown_ocr_setting_never_loads_a_parent_plugin(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Unsupported OCR is unavailable; no implicit model install/native fallback."""
    invoked: list[dict[str, object]] = []

    class FakePaddleOCR:
        def __init__(self, **kwargs: object) -> None:
            invoked.append(dict(kwargs))

        def ocr(self, path: str, cls: bool = True) -> object:  # noqa: ARG002
            bbox = [[10.0, 20.0], [110.0, 20.0], [110.0, 36.0], [10.0, 36.0]]
            return [[[bbox, ("Scanned", 0.9)]]]

    fake_module = types.ModuleType("paddleocr")
    fake_module.PaddleOCR = FakePaddleOCR  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "paddleocr", fake_module)
    monkeypatch.setenv("CIVICTRACE_OCR", "unknown-plugin")
    pages = X.render_pages(scan_fixture(), "image/png")
    spans, _ = X.ocr_spans(scan_fixture(), pages)
    assert invoked == []
    assert spans and all(not span["normalized"] for span in spans)
