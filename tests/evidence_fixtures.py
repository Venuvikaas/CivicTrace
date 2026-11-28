"""Small HTTP-command helpers for durable, exact-target integration fixtures."""

from typing import Any

from fastapi.testclient import TestClient


def verify_input(
    client: TestClient,
    workspace_id: str,
    case_id: str,
    headers: dict[str, str],
    citation: dict[str, Any],
    *,
    visually_verified: bool = False,
    correction_annotation_id: str = "",
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/cases/{case_id}/evidence-verifications?workspace_id={workspace_id}",
        json={
            **{key: citation[key] for key in ("source_version_id", "target_type", "target_id")},
            "confirmed_value": citation["raw"],
            "reason": "Checked this exact value against the synthetic rendered source",
            "visually_verified": visually_verified,
            "correction_annotation_id": correction_annotation_id,
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["current"] is True
    return {
        **citation,
        "verification": "corrected" if correction_annotation_id else "extracted_verified",
        "verification_id": record["id"],
        "correction_annotation_id": correction_annotation_id,
    }


def control_input(
    client: TestClient,
    workspace_id: str,
    case_id: str,
    headers: dict[str, str],
    claim_id: str,
    claim_version_id: str,
    role: str,
    citation: dict[str, Any],
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/controlling-decisions?workspace_id={workspace_id}&case_id={case_id}",
        json={
            "claim_id": claim_id,
            "claim_version_id": claim_version_id,
            "input_role": role,
            "scope_label": f"{role} for LI-042",
            "dimensions": {"line_item": "LI-042"},
            "candidate_version_ids": [citation["source_version_id"]],
            "selected_version_id": citation["source_version_id"],
            "selected_target": citation,
            "reason": "Inspected this exact current LI-042 target",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()
