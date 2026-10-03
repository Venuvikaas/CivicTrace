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
