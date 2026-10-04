"""Layered PDF extraction: PyMuPDF preferred, deterministic heuristic fallback.

The canonical demo fixtures are hand-built PDFs that PyMuPDF parses as
zero-page/zero-span documents. Without layered fallback, installing PyMuPDF
(a main dependency) silently empties extraction output and breaks LI-042
retrieval — while environments without PyMuPDF keep working. These tests pin
the invariant: the same canonical bytes produce the same spans/tables with
and without PyMuPDF, and the LI-042 identifier survives both paths.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import types
from pathlib import Path

from civictrace.domain.processing import PROFILE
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


def _extract(content: bytes) -> tuple[list[str], list[list[str]]]:
    pages = X.render_pages(content, "application/pdf")
    spans = X.native_text_spans(content, pages)
    tables, _ = X.extract_tables(content, pages)
    return (
        [s["normalized"] for s in spans],
        [[c["normalized_value"] for c in t["cells"]] for t in tables],
    )


def test_canonical_docs_identical_with_and_without_pymupdf(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    for alias in PDF_ALIASES:
        content = DOC_BUILDERS[alias]()
        with_fitz = _extract(content)
        monkeypatch.setattr(X, "_HAS_PYMUPDF", False)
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


def test_ocr_path_still_uses_paddleocr_when_invoked(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The OCR execution path imports and drives PaddleOCR (faked, no models).

    PaddleOCR instantiation downloads models on first real use, so the test
    injects a recording fake module: proves ocr_spans() still routes PNG
    content through PaddleOCR with the established arguments and shape.
    """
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
    pages = X.render_pages(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")
    spans, _ = X.ocr_spans(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, pages)
    assert calls["kwargs"] == {"use_angle_cls": True, "lang": "en", "show_log": False}
    assert len(spans) == 1
    assert spans[0]["normalized"] == "Scanned 1260 m"
    assert spans[0]["bbox"] == [10.0, 20.0, 110.0, 36.0]
    assert spans[0]["confidence"] == 0.88
    assert spans[0]["ocr_engine"] == PROFILE["parsers"]["ocr_primary"]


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
    pages = X.render_pages(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")
    spans, _ = X.ocr_spans(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, pages)
    assert invoked == []
    assert spans and all(s["normalized"] == "" for s in spans)


def test_auto_ocr_profile_still_uses_real_ocr(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Without the heuristic profile, an installed PaddleOCR is still used.

    Guards the production default: the deterministic evaluation profile
    must not silently disable real OCR everywhere.
    """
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
    monkeypatch.delenv("CIVICTRACE_OCR", raising=False)
    pages = X.render_pages(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")
    spans, _ = X.ocr_spans(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, pages)
    assert len(invoked) == 1
    assert spans[0]["normalized"] == "Scanned"
