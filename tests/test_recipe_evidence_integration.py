"""Recipe readback follows the normal upload, worker and scoped API path."""

from __future__ import annotations

from typing import Any

import pymupdf
from fastapi.testclient import TestClient

from tests.test_phase9_ai import A, B, _bootstrap, _upload


def _bid_pdf() -> bytes:
    with pymupdf.open() as doc:
        page = doc.new_page(width=320, height=150)
        edges = (20, 140, 200, 300)
        for y in (25, 53, 81, 109):
            page.draw_line((20, y), (300, y))
        for x in edges:
            page.draw_line((x, 25), (x, 109))
        for y, cells in (
            (42, ("Description", "Units", "Total cost")),
            (70, ("Road base", "CY", "$812.50")),
            (98, ("Drainage", "LF", "$400.00")),
        ):
            for x, value in zip(edges, cells, strict=False):
                page.insert_text((x + 4, y), value, fontsize=9)
        return doc.tobytes()


def test_recipe_endpoint_reads_worker_derivative_and_keeps_scope(
    client: TestClient, store_dir: Any
) -> None:
    workspace, case = _bootstrap(client, A)
    _bootstrap(client, B)
    doc = _upload(client, workspace, case, A, _bid_pdf(), "application/pdf", "bid.pdf", "recipe")
    endpoint = (
        f"/api/v1/sources/versions/{doc['version_id']}/recipe-evidence"
        f"?workspace_id={workspace}&case_id={case}"
    )
    body = {
        "form": "bid_tabulation",
        "selections": [{"page": 1, "box": [0, 0, 320, 150]}],
        "fields": [
            {
                "id": "amount",
                "kind": "amount",
                "selection": 0,
                "printed_label": "Total cost",
                "context_labels": ["Road base"],
            },
            {
                "id": "missing",
                "kind": "date",
                "selection": 0,
                "printed_label": "Bid date",
            },
        ],
    }
    denied = client.post(endpoint, json=body, headers=B)
    assert denied.status_code == 404, denied.text
    response = client.post(endpoint, json=body, headers=A)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["review_required"] is True
    assert data["assisted"] == []
    found, missing = data["fields"]
    assert found["status"] == "found"
    assert [citation["text"].strip() for citation in found["citations"]] == [
        "Road base",
        "Total cost",
        "$812.50",
    ]
    assert missing == {"id": "missing", "status": "not_found"}
    body["selections"][0].pop("box")
    response = client.post(endpoint, json=body, headers=A)
    assert response.status_code == 200, response.text
    assert response.json()["fields"][0] == found

    body["selections"][0]["box"] = [0, 0, 190, 150]
    response = client.post(endpoint, json=body, headers=A)
    assert response.status_code == 200, response.text
    assert response.json()["fields"][0] == {"id": "amount", "status": "not_found"}


def test_worker_routes_invisible_text_to_scan_assistance(
    client: TestClient, store_dir: Any
) -> None:
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=250, height=120)
        page.insert_text((10, 45), "Total cost USD 50.00", render_mode=3)
        source = pdf.tobytes()
    workspace, case = _bootstrap(client, A)
    doc = _upload(client, workspace, case, A, source, "application/pdf", "scan.pdf", "scan")
    response = client.post(
        f"/api/v1/sources/versions/{doc['version_id']}/recipe-evidence"
        f"?workspace_id={workspace}&case_id={case}",
        headers=A,
        json={
            "form": "bid_tabulation",
            "selections": [{"page": 1, "box": [0, 0, 250, 120]}],
            "fields": [
                {"id": "amount", "kind": "amount", "selection": 0, "printed_label": "Total cost"}
            ],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["fields"] == [{"id": "amount", "status": "assisted"}]
    assert data["assisted"][0]["ocr"] == []
