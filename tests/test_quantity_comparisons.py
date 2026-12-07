"""Source-linked comparison through ingestion, review and the claim API."""

from __future__ import annotations

from typing import Any

import pymupdf
from fastapi.testclient import TestClient

from tests.test_phase9_ai import A, B, _bootstrap, _upload


def _pdf(*lines: str) -> bytes:
    with pymupdf.open() as document:  # type: ignore[no-untyped-call]
        page = document.new_page()
        for i, line in enumerate(lines):
            page.insert_text((72, 72 + i * 30), line)
        return bytes(document.tobytes())


def test_quantity_comparison_is_scoped_and_binds_both_values(
    client: TestClient, store_dir: Any
) -> None:
    workspace, case = _bootstrap(client, A)
    foreign_workspace, foreign_case = _bootstrap(client, B)
    schedule = _upload(
        client,
        workspace,
        case,
        A,
        _pdf("Permitted quantity: 500 m"),
        "application/pdf",
        "Schedule.pdf",
        "schedule",
    )
    invoice = _upload(
        client,
        workspace,
        case,
        A,
        _pdf("Invoiced quantity: 560 m"),
        "application/pdf",
        "Invoice.pdf",
        "invoice",
    )
    url = f"/api/v1/cases/{case}/quantity-comparisons"
    query = f"?workspace_id={workspace}"
    selection = {
        "permitted_version_id": schedule["version_id"],
        "invoiced_version_id": invoice["version_id"],
    }
    options = client.get(f"{url}/sources{query}", headers=A)
    assert {item["id"] for item in options.json()["items"]} == set(selection.values())
    denied = client.post(
        f"/api/v1/cases/{foreign_case}/quantity-comparisons/preview?workspace_id={foreign_workspace}",
        json=selection,
        headers=B,
    )
    assert denied.status_code == 409 and "items" not in denied.json()
    assert client.get(f"{url}/sources{query}", headers=B).status_code in {403, 404}
    preview = client.post(f"{url}/preview{query}", json=selection, headers=A)
    assert preview.status_code == 200, preview.text
    assert preview.json()["can_save_draft"] is False
    (candidate,) = preview.json()["items"]
    assert (candidate["delta"], candidate["unit"]) == ("60", "m")
    assert candidate["permitted"]["target_id"] != candidate["invoiced"]["target_id"]
    assert candidate["permitted"]["page_index"] == candidate["invoiced"]["page_index"] == 0
    reviews = f"/api/v1/cases/{case}/evidence-verifications{query}"
    for role in ("permitted", "invoiced"):
        evidence = candidate[role]
        assert evidence["source_version_id"] == selection[role + "_version_id"]
        assert (
            evidence["text"][evidence["span"]["start"] : evidence["span"]["end"]]
            == evidence["value"]
        )
        review = client.post(
            reviews,
            json={
                "source_version_id": evidence["source_version_id"],
                "target_type": "region",
                "target_id": evidence["target_id"],
                "confirmed_value": evidence["value"],
                "text_span": evidence["span"],
                "visually_verified": True,
                "reason": "Checked against the original PDF page",
            },
            headers=A,
        )
        assert review.status_code == 201, review.text
        assert review.json()["current"] and review.json()["confirmed_value"] == evidence["value"]

    assert client.get(f"/api/v1/cases/{case}/claims{query}", headers=A).json()["items"] == []
    create = {**selection, "candidate_id": candidate["id"]}
    assert client.post(f"{url}/draft{query}", json=create, headers=A).status_code == 409
    assert client.post(f"/api/v1/packs/seed{query}", headers=A).status_code in {200, 201}
    created = client.post(f"{url}/draft{query}", json=create, headers=A)
    assert created.status_code == 200, created.text
    claim_id = created.json()["claim_id"]
    assert client.post(f"{url}/draft{query}", json=create, headers=A).json()["claim_id"] == claim_id
    claims = client.get(f"/api/v1/cases/{case}/claims{query}", headers=A).json()["items"]
    (claim,) = claims
    assert claim["id"] == claim_id and claim["state"] == "draft"
    version = claim["versions"][0]["id"]
    links = client.get(
        f"/api/v1/claim-versions/{version}/links{query}&case_id={case}",
        headers=A,
    ).json()["items"]
    assert {(link["target_id"], link["status"]) for link in links} == {
        (candidate[role]["target_id"], "proposed") for role in ("permitted", "invoiced")
    }

    accepted_link = next(
        link for link in links if link["target_id"] == candidate["invoiced"]["target_id"]
    )
    rejected = client.post(
        f"/api/v1/links/{accepted_link['id']}/reject{query}&case_id={case}",
        json={"reason": "Return this evidence to the investigator"},
        headers=A,
    )
    assert rejected.status_code == 200, rejected.text
    stale_draft = client.post(f"{url}/draft{query}", json=create, headers=A)
    assert (
        stale_draft.status_code == 409 and stale_draft.json()["code"] == "comparison_draft_changed"
    )

    correction = client.post(
        f"{url}/correction{query}",
        json={
            **create,
            "role": "invoiced",
            "value": "550 m",
            "reason": "Correct OCR against the PDF",
        },
        headers=A,
    )
    assert correction.status_code == 200, correction.text
    assert client.post(f"{url}/draft{query}", json=create, headers=A).status_code == 409
    (updated,) = client.post(f"{url}/preview{query}", json=selection, headers=A).json()["items"]
    assert updated["id"] != candidate["id"] and updated["delta"] == "50"
    assert updated["invoiced"]["correction_id"] == correction.json()["correction_id"]
    corrected = updated["invoiced"]
    assert corrected["text"] == "Invoiced quantity: 550 m"
    proof = {
        "source_version_id": corrected["source_version_id"],
        "target_type": "region",
        "target_id": corrected["target_id"],
        "confirmed_value": corrected["value"],
        "text_span": corrected["span"],
        "visually_verified": True,
        "reason": "Checked corrected quantity against the original",
    }
    omitted = client.post(reviews, json=proof, headers=A)
    assert omitted.status_code == 422 and omitted.json()["code"] == "correction_reference_required"
    verified = client.post(
        reviews,
        json={**proof, "correction_annotation_id": corrected["correction_id"]},
        headers=A,
    )
    assert verified.status_code == 201, verified.text
    assert verified.json()["current"]
    assert verified.json()["span_source_text"] == "Invoiced quantity: 550 m"
    assert verified.json()["original_value"] == "Invoiced quantity: 560 m"


def test_comparison_skips_ambiguous_or_incommensurate_items(
    client: TestClient, store_dir: Any
) -> None:
    workspace, case = _bootstrap(client, A)
    schedule = _upload(
        client,
        workspace,
        case,
        A,
        _pdf(
            "Item 7: 500 m",
            "Item 7: 400 m",
            "Item 11: 5 kg",
            "Item 12: 50 m",
            "Item 13: 20 m",
            "Item 14: 40 m",
            "Item 14: 39 m or 40 m",
            "Item 15 m summary missing quantity",
        ),
        "application/pdf",
        "Schedule.pdf",
        "schedule",
    )
    invoice = _upload(
        client,
        workspace,
        case,
        A,
        _pdf(
            "Item 7: 560 m",
            "Item 11: 8 m",
            "Item 12: 50 m",
            "Item 13: 22 m",
            "Item 14: 30 m",
            "Item 15: 40 m",
        ),
        "application/pdf",
        "Invoice.pdf",
        "invoice",
    )
    url = f"/api/v1/cases/{case}/quantity-comparisons/preview?workspace_id={workspace}"
    result = client.post(
        url,
        json={
            "permitted_version_id": schedule["version_id"],
            "invoiced_version_id": invoice["version_id"],
        },
        headers=A,
    )
    assert result.status_code == 200, result.text
    assert [(row["item_ref"], row["delta"]) for row in result.json()["items"]] == [("13", "2")]
