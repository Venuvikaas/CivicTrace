"""Unit evidence for synthetic PDFs and resumable state; no live API or database."""

from __future__ import annotations

import copy
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, NoReturn

import httpx
import pymupdf
import pytest

from scripts import investigation_demo

ALIASES = ("contract", "amendment", "invoice", "measurement", "register")
UNIT_API_BASE = "http://127.0.0.1:8000/api/v1"


@pytest.fixture(autouse=True)
def forbid_http(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected_send(*args: Any, **kwargs: Any) -> NoReturn:
        pytest.fail("These unit tests must never send HTTP requests")

    monkeypatch.setattr(httpx.Client, "send", unexpected_send)


@pytest.fixture(scope="module")
def fixture_data() -> dict[str, Any]:
    return investigation_demo.load_fixture()


@pytest.fixture(scope="module")
def documents(fixture_data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {document["alias"]: document for document in fixture_data["documents"]}


@pytest.mark.parametrize(
    ("alias", "expected_pages"),
    [("contract", 2), ("amendment", 1), ("invoice", 1), ("measurement", 1), ("register", 1)],
)
def test_pdfs_are_valid_native_text_and_explicitly_synthetic(
    alias: str,
    expected_pages: int,
    documents: dict[str, dict[str, Any]],
    tmp_path: Path,
) -> None:
    document = documents[alias]
    content = investigation_demo.pdf_bytes(document)
    path = tmp_path / document["filename"]
    path.write_bytes(content)

    assert content.startswith(b"%PDF-")
    with pymupdf.open(path) as pdf:
        assert pdf.is_pdf and not pdf.is_repaired and not pdf.needs_pass
        assert pdf.page_count == expected_pages
        assert pdf.metadata["title"] == document["title"]
        assert "synthetic" in pdf.metadata["author"].lower()
        assert pdf.metadata["subject"] == investigation_demo.LABEL
        assert "synthetic" in pdf.metadata["keywords"].lower()
        assert "CC0-1.0" in pdf.metadata["keywords"]

        texts = []
        for index, page in enumerate(pdf):
            text = page.get_text()
            texts.append(text)
            assert page.rect == pymupdf.Rect(0, 0, 612, 792)
            assert investigation_demo.LABEL in text
            assert f"Scenario date: {document['date']} | CT-DEMO-001 | M-04" in text
            assert f"Page {index + 1} of {expected_pages}" in text
            assert "No real signatures or official certification. CC0-1.0." in text
            assert not page.get_images(), "These fixtures must contain native text, not scans"

        full_text = " ".join(" ".join(texts).split())
        for paragraph in document["paragraphs"]:
            assert paragraph in full_text


def test_corpus_has_exactly_five_pdfs_and_six_pages(fixture_data: dict[str, Any]) -> None:
    documents = fixture_data["documents"]
    assert len(documents) == 5
    assert {document["alias"] for document in documents} == set(ALIASES)
    assert len({document["filename"] for document in documents}) == 5
    total_pages = 0
    for document in documents:
        with pymupdf.open(stream=investigation_demo.pdf_bytes(document), filetype="pdf") as pdf:
            total_pages += pdf.page_count
    assert total_pages == 6


@pytest.mark.parametrize(
    ("alias", "quantity", "cell"),
    [
        ("contract", "1000 m", (280, 190, 356, 220)),
        ("amendment", "1200 m", (280, 380, 356, 410)),
        ("invoice", "1260 m", (280, 380, 356, 410)),
        ("measurement", "1210 m", (280, 380, 356, 410)),
        ("register", "1000 m", (280, 424, 356, 454)),
        ("register", "1200 m", (280, 454, 356, 484)),
        ("register", "1260 m", (280, 484, 356, 514)),
        ("register", "1210 m", (280, 514, 356, 544)),
    ],
)
def test_quantities_have_actual_native_text_rectangles_in_their_table_cells(
    alias: str,
    quantity: str,
    cell: tuple[int, int, int, int],
    documents: dict[str, dict[str, Any]],
) -> None:
    content = investigation_demo.pdf_bytes(documents[alias])
    with pymupdf.open(stream=content, filetype="pdf") as pdf:
        page = pdf[-1]
        spans = [
            span
            for block in page.get_text("dict")["blocks"]
            for line in block.get("lines", [])
            for span in line["spans"]
            if span["text"] == quantity
        ]
        assert len(spans) == 1, "The citation must resolve to one actual native quantity span"
        rectangle = pymupdf.Rect(spans[0]["bbox"])
        assert not rectangle.is_empty and not rectangle.is_infinite
        assert pymupdf.Rect(cell).contains(rectangle)
        assert " ".join(page.get_textbox(rectangle).split()) == quantity
        assert " ".join(page.get_textbox(pymupdf.Rect(cell)).split()) == quantity


def test_fixture_arithmetic_and_derived_register_agree(
    fixture_data: dict[str, Any], documents: dict[str, dict[str, Any]]
) -> None:
    quantities = {
        "contract": ("original_quantity", "1000 m", "2500000.00"),
        "amendment": ("amended_quantity", "1200 m", "3000000.00"),
        "invoice": ("invoice_quantity", "1260 m", "3150000.00"),
        "measurement": ("measured_quantity", "1210 m", None),
    }
    rate = Decimal(fixture_data["unit_rate_inr"])
    assert rate == Decimal("2500.00")
    for index, (alias, (field, quantity, amount)) in enumerate(quantities.items()):
        assert fixture_data[field] == quantity
        row = documents[alias]["rows"][0]
        assert row[0] == fixture_data["line_item"] == "LI-042"
        assert row[2] == quantity
        assert documents["register"]["rows"][index][2:] == row[2:]
        if amount is not None:
            assert Decimal(row[3].removeprefix("INR ")) == rate
            assert Decimal(row[4].removeprefix("INR ")) == Decimal(amount)
            assert Decimal(quantity.split()[0]) * rate == Decimal(amount)
        else:
            assert row[3:] == ["Not priced", "Not acceptance"]

    permitted = Decimal(fixture_data["amended_quantity"].split()[0])
    invoiced = Decimal(fixture_data["invoice_quantity"].split()[0])
    measured = Decimal(fixture_data["measured_quantity"].split()[0])
    assert invoiced - permitted == Decimal("60")
    assert (invoiced - permitted) / permitted * 100 == Decimal("5")
    assert invoiced - measured == Decimal("50")
    assert "60 m (5 percent)" in " ".join(documents["register"]["paragraphs"])


def test_fixture_dates_match_chronology_and_six_day_measurement_gap(
    documents: dict[str, dict[str, Any]],
) -> None:
    dates = {alias: date.fromisoformat(document["date"]) for alias, document in documents.items()}
    assert dates["contract"] == date(2024, 1, 1)
    assert dates["register"] == date(2024, 8, 5)
    assert (
        dates["contract"]
        < dates["amendment"]
        < dates["measurement"]
        < dates["invoice"]
        < dates["register"]
    )
    assert (dates["invoice"] - dates["measurement"]).days == 6
    assert "six days later" in " ".join(documents["measurement"]["paragraphs"])
    assert f"effective {dates['amendment']}" in " ".join(documents["amendment"]["paragraphs"])
    assert f"on {dates['measurement']}" in " ".join(documents["measurement"]["paragraphs"])
    assert f"{dates['contract']} to {dates['register']}" in " ".join(
        documents["contract"]["paragraphs"]
    )


def test_load_fixture_rejects_inconsistent_invoice_arithmetic(
    fixture_data: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inconsistent = copy.deepcopy(fixture_data)
    inconsistent["unit_rate_inr"] = "2501.00"
    (tmp_path / "documents.json").write_text(json.dumps(inconsistent), encoding="utf-8")
    monkeypatch.setattr(investigation_demo, "FIXTURE", tmp_path)
    with pytest.raises(ValueError, match="invoice arithmetic is inconsistent"):
        investigation_demo.load_fixture()


@pytest.mark.parametrize("alias", ALIASES)
def test_repeated_pdf_bytes_are_identical_without_mutating_document(
    alias: str, documents: dict[str, dict[str, Any]]
) -> None:
    document = copy.deepcopy(documents[alias])
    first = investigation_demo.pdf_bytes(document)
    second = investigation_demo.pdf_bytes(document)
    assert first == second, (
        f"Non-deterministic PDF generation for {alias}; retain existing artifacts"
    )
    assert document == documents[alias]


@pytest.mark.parametrize(
    "base",
    [
        "http://example.org/api/v1",
        "http://192.0.2.1:8000/api/v1",
        "http://0.0.0.0:8000/api/v1",
        "http://127.0.0.1.example.org:8000/api/v1",
        "http://127.0.0.1:8000@example.org/api/v1",
        "http://user:secret@127.0.0.1:8000/api/v1",
        "http://[::1]:8000/api/v1",
        "https://127.0.0.1:8000/api/v1",
        "http://127.0.0.1:8000/other",
        "/api/v1",
    ],
)
def test_unsupported_api_urls_are_rejected_before_http_client_creation(
    base: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_client(*args: Any, **kwargs: Any) -> NoReturn:
        pytest.fail("URL validation must happen before constructing any HTTP client")

    monkeypatch.setattr(investigation_demo.httpx, "Client", unexpected_client)
    path = tmp_path / "state.json"
    with pytest.raises(ValueError, match="Only the loopback development API is supported"):
        investigation_demo.Demo(base, path)
    assert not path.exists()


def test_state_reload_preserves_known_ids_and_unverified_region_without_http(
    tmp_path: Path,
) -> None:
    # Deliberate unit-only identifiers, never copied from live investigation state.
    known = {
        "schema": "civictrace-live-investigation-v1",
        "synthetic": True,
        "workspace_id": "unit-workspace-from-response",
        "case_id": "unit-case-from-response",
        "claim_id": "unit-claim-from-response",
        "claim_version_id": "unit-claim-version-from-response",
        "documents": {
            "invoice": {
                "source_id": "unit-source-from-response",
                "version_id": "unit-source-version-from-response",
                "job_id": "unit-job-from-response",
                "run": {"state": "partial"},
                "regions": [{"id": "unit-region-from-response", "normalized_text": "1260 m"}],
            }
        },
        "checks": [{"method": "POST", "path": "unit-only", "status": 201}],
        "blockers": ["No human review"],
    }
    path = tmp_path / "state.json"
    path.write_text(json.dumps(known), encoding="utf-8")
    before = path.read_bytes()
    demo = investigation_demo.Demo(UNIT_API_BASE, path)
    with demo.client:
        assert path.read_bytes() == before
        assert demo.state == known
        assert demo.scope == (
            "workspace_id=unit-workspace-from-response&case_id=unit-case-from-response"
        )
        assert demo.region("invoice", "1260 m") == {
            "source_version_id": "unit-source-version-from-response",
            "target_type": "region",
            "target_id": "unit-region-from-response",
            "raw": "1260 m",
            "verification": "extracted_unverified",
        }
        demo.save()

    reloaded = investigation_demo.Demo(UNIT_API_BASE, path)
    with reloaded.client:
        assert reloaded.state == known
        assert json.loads(path.read_text(encoding="utf-8")) == known


def test_new_state_has_no_fabricated_ids_and_is_not_written_until_saved(tmp_path: Path) -> None:
    path = tmp_path / "new" / "state.json"
    demo = investigation_demo.Demo(UNIT_API_BASE, path)
    with demo.client:
        assert not path.exists()
        assert demo.state == {
            "schema": "civictrace-live-investigation-v1",
            "synthetic": True,
            "documents": {},
            "checks": [],
            "blockers": [],
        }
        with pytest.raises(KeyError, match="workspace_id"):
            _ = demo.scope
        demo.save()

    reloaded = investigation_demo.Demo(UNIT_API_BASE, path)
    with reloaded.client:
        assert reloaded.state == demo.state
        assert (
            not {"workspace_id", "case_id", "claim_id", "claim_version_id"} & reloaded.state.keys()
        )


@pytest.mark.parametrize("matches", [0, 2])
def test_missing_or_ambiguous_regions_cannot_fabricate_citation_ids(
    matches: int, tmp_path: Path
) -> None:
    demo = investigation_demo.Demo(UNIT_API_BASE, tmp_path / "state.json")
    with demo.client:
        demo.state["documents"]["invoice"] = {
            "version_id": "unit-source-version",
            "regions": [
                {"id": f"unit-region-{index}", "normalized_text": "1260 m"}
                for index in range(matches)
            ],
        }
        before = copy.deepcopy(demo.state)
        with pytest.raises(RuntimeError, match=f"Expected exactly one actual extracted.*{matches}"):
            demo.region("invoice", "1260 m")
        assert demo.state == before
        assert not demo.path.exists()
