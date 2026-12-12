from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pymupdf
import pytest
from pydantic import ValidationError

from evals.local_models import recipe_development as replay


def _packet(path: Path) -> dict:
    return {
        "protocol": replay.PROTOCOL,
        "sources": {
            "document": {"file": path.name, "sha256": sha256(path.read_bytes()).hexdigest()}
        },
        "cases": [
            {
                "id": "case",
                "selections": [
                    {
                        "source": "document",
                        "page": 1,
                        "box": [10, 10, 180, 90],
                        "form": "change_order",
                    }
                ],
                "fields": [
                    {
                        "id": "date",
                        "kind": "date",
                        "selection": 0,
                        "printed_label": "Change order date",
                    }
                ],
            }
        ],
    }


def test_query_keeps_ingestion_refusal_and_needs_no_pdf_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "legacy.pdf"
    source.write_bytes(b"not parsed")
    monkeypatch.setattr(replay, "MAX_INPUT", 3)
    expected = "f" * 64

    def no_open(*_: object, **__: object) -> None:
        pytest.fail("The development query or unadmitted input opened a PDF")

    monkeypatch.setattr(pymupdf, "open", no_open)
    prepared = replay.prepare(replay.Packet.model_validate(_packet(source)), expected, tmp_path)
    result = replay.query(prepared, "a" * 64)
    assert result["packet_sha256"] == expected
    assert result["prepared_artifact_sha256"] == "a" * 64
    assert result["code_sha256"] == prepared.code_sha256
    assert result["rows"][0]["unavailable_selections"] == {0: "ingestion_input_limit"}
    assert result["rows"][0]["fields"] == [{"id": "date", "status": "not_found"}]

    changed = prepared.model_copy(update={"code_sha256": "e" * 64})
    with pytest.raises(ValueError, match="Preparation and query code differ"):
        replay.query(changed, "a" * 64)


def test_replay_requests_cannot_carry_expected_field_values(tmp_path: Path) -> None:
    source = tmp_path / "document.pdf"
    source.write_bytes(b"not parsed")
    packet = _packet(source)
    packet["cases"][0]["fields"][0]["expected_value"] = "a hidden answer"
    with pytest.raises(ValidationError, match="expected_value"):
        replay.Packet.model_validate(packet)
