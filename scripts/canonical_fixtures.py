"""Canonical synthetic corpus builders (EXECUTION.md §11.1).

Deterministic, legally reusable bytes with stable expected values. These
exact numbers make the authoritative comparison 1,260 m invoiced −
1,200 m permitted = 60 m (5 %); demo tolerance 10 m absolute; invoice
arithmetic 1,260 × 2,500 = INR 3,150,000.00. Test data, not rules.
"""

from __future__ import annotations

import struct


def doc_01_original_contract() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog /Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages /Kids [3 0 R] /Count 1>>endobj\n"
        b"3 0 obj<</Type/Page /Parent 2 0 R /MediaBox [0 0 612 792]>>endobj\n"
        b"BT (Contract CT-DEMO-001 original BOQ effective 2024-01-01) Tj ET\n"
        b"BT (Milestone M-04 Drainage channel lining LI-042) Tj ET\n"
        b"TABLE: LI-042 | 1000 m | INR 2500\n"
        b"%%EOF\n"
    )


def doc_02_amendment_2() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog>>endobj\n"
        b"BT (Amendment A2 to CT-DEMO-001 effective 2024-06-01) Tj ET\n"
        b"BT (Replaces LI-042 schedule quantity retaining unit and rate) Tj ET\n"
        b"TABLE: LI-042 | 1200 m | INR 2500\n"
        b"TABLE: LI-099 | 10 m | INR 100\n"
        b"%%EOF\n"
    )


def doc_03_invoice_07_scan() -> bytes:
    # Scan-like: rotation marker, table values, no native text spans, so the
    # pipeline extracts cells but flags regions for visual confirmation.
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog>>endobj\n"
        b"2 0 obj<</Type/Page /Rotate 90>>endobj\n"
        b"TABLE: LI-042 | 1260 m | INR 3150000\n"
        b"%%EOF\n"
    )


def doc_04_measurement_record() -> bytes:
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog>>endobj\n"
        b"BT (Measurement Book MB-11 project CT-DEMO-001 milestone M-04) Tj ET\n"
        b"TABLE: LI-042 | 1210 m | measured\n"
        b"%%EOF\n"
    )


def doc_05_site_photo() -> bytes:
    ihdr = struct.pack(">IIBBBBB", 640, 480, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x00" * 64


def doc_05_distractor_crop() -> bytes:
    ihdr = struct.pack(">IIBBBBB", 320, 240, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + b"\x01" * 64


def doc_07_acceptance_followup() -> bytes:
    # Post-export follow-up fixture: acceptance evidence arrives late.
    return (
        b"%PDF-1.4\n"
        b"1 0 obj<</Type/Catalog>>endobj\n"
        b"BT (Final acceptance certificate M-04 LI-042 effective 2024-09-01) Tj ET\n"
        b"%%EOF\n"
    )


DOCUMENTS: tuple[tuple[str, str, str], ...] = (
    ("01_original_contract", "application/pdf", "contract.pdf"),
    ("02_amendment_2", "application/pdf", "amendment.pdf"),
    ("03_invoice_07_scan", "application/pdf", "invoice.pdf"),
    ("04_measurement_record", "application/pdf", "measurement.pdf"),
    ("05_site_photo", "image/png", "photo.png"),
)

BUILDERS = {
    "01_original_contract": doc_01_original_contract,
    "02_amendment_2": doc_02_amendment_2,
    "03_invoice_07_scan": doc_03_invoice_07_scan,
    "04_measurement_record": doc_04_measurement_record,
    "05_site_photo": doc_05_site_photo,
}

EXPECTED = {
    "contract_id": "CT-DEMO-001",
    "line_item": "LI-042",
    "milestone": "M-04",
    "original_quantity": "1000 m",
    "permitted_quantity": "1200 m",
    "invoiced_quantity": "1260 m",
    "measured_quantity": "1210 m",
    "unit_rate": "INR 2500.00",
    "invoice_amount": "3150000.00",
    "variance_delta": "60",
    "variance_relative": "0.0500",
    "tolerance_absolute": "10",
    "exceeds_tolerance": True,
}
