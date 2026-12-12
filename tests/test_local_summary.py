# mypy: disable-error-code=no-untyped-call
"""Exercise local summary safeguards with a model boundary stub. No weights in CI."""

from threading import Event
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from civictrace.domain import new_id
from civictrace.domain.ai_ops import LOCAL_SUMMARY_MODEL, SUMMARY_OPERATION
from civictrace.domain.identity import utcnow
from civictrace.infrastructure import ai_local
from civictrace.infrastructure.models_ai import EvidenceSummary
from civictrace.infrastructure.models_claims import EvidenceLink
from civictrace.infrastructure.models_identity import CaseMembership, User
from civictrace.infrastructure.models_processing import (
    DerivedRepresentation,
    Diagnostic,
    Page,
    Region,
)
from tests.conftest import TestingSession
from tests.test_phase9_ai import CONTRACT_PDF, A, B, _bootstrap, _claim, _ids, _propose, _upload


@pytest.fixture
def summary_case(
    client: TestClient,
    store_dir: Any,
) -> tuple[str, str, str, str]:
    workspace, case = _bootstrap(client, A)
    document = _upload(client, workspace, case, A, CONTRACT_PDF, "application/pdf", "test.pdf", "s")
    version = _claim(client, workspace, case, A)["versions"][0]["id"]
    regions, _, _ = _ids(client, workspace, document["version_id"], A)
    link = client.post(
        f"/api/v1/claim-versions/{version}/links?workspace_id={workspace}&case_id={case}",
        json={
            "source_version_id": document["version_id"],
            "target_type": "region",
            "target_id": regions[0]["id"],
            "role": "supports",
        },
        headers=A,
    )
    assert link.status_code == 201
    return workspace, case, version, link.json()["id"]


def test_summary_fails_closed_or_requires_review(
    client: TestClient,
    summary_case: tuple[str, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, case, version, link = summary_case
    payload = {"claim_version_id": version, "link_ids": [link]}

    def request() -> dict[str, Any]:
        return cast(
            dict[str, Any],
            _propose(client, workspace, case, A, SUMMARY_OPERATION, payload, LOCAL_SUMMARY_MODEL),
        )

    monkeypatch.delenv("CIVICTRACE_LOCAL_SUMMARY_DIR", raising=False)
    assert request()["failure_reasons"] == ["model_unavailable"]
    not_allowed = _propose(
        client,
        workspace,
        case,
        A,
        "query_route_suggestion",
        {"query_text": "x"},
        LOCAL_SUMMARY_MODEL,
    )
    assert not_allowed["failure_reasons"] == ["model_not_allowed"]

    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    handle = "ev:invented"

    def summary(excerpts: list[dict[str, Any]], cancelled: Event) -> dict[str, Any]:
        assert excerpts[0]["link_id"] == link
        return {
            "sentences": [
                {
                    "text": "Selected source records a quantity.",
                    "citations": [handle or excerpts[0]["handle"]],
                }
            ],
            "limitations": "Only the selected source is summarized.",
        }

    monkeypatch.setattr(ai_local, "select_verbatim", summary)
    invalid = request()
    assert invalid["status"] == "failed" and invalid["output"] == {} and invalid["citations"] == {}
    assert "unsupported_claim" in invalid["failure_reasons"][0]
    handle = ""
    valid = request()
    assert valid["status"] == "proposed" and valid["model_revision"] == ai_local.MODEL_REVISION
    assert valid["generation_settings"] == ai_local.SETTINGS
    assert len(valid["citations"]) == 1
    assert next(iter(valid["citations"].values()))["link_id"] == link
    with TestingSession() as session:
        assert (
            session.query(EvidenceSummary).filter_by(workspace_id=workspace, case_id=case).count()
            == 0
        )
    accept_body = {"reason": "Checked selected source", "extra": {"claim_version_id": version}}
    accept = f"/api/v1/ai/proposals/{valid['id']}/accept?workspace_id={workspace}&case_id={case}"
    assert client.post(accept, json=accept_body, headers=A).json()["status"] == "accepted"

    rejected = client.post(
        f"/api/v1/links/{link}/reject?workspace_id={workspace}&case_id={case}",
        json={"reason": "Withdraw from evidence selection"},
        headers=A,
    )
    assert rejected.status_code == 200, rejected.text
    proposals = client.get(
        f"/api/v1/cases/{case}/ai/proposals?workspace_id={workspace}", headers=A
    ).json()["items"]
    expired = next(proposal for proposal in proposals if proposal["id"] == valid["id"])
    assert expired["status"] == "expired" and expired["output"] == {} and expired["citations"] == {}


def test_membership_revoked_during_local_generation(
    client: TestClient,
    summary_case: tuple[str, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, case, version, link = summary_case
    _bootstrap(client, B, "Summary reviewer identity")
    with TestingSession() as session:
        subject = session.query(User).filter_by(subject="bob-p9").one().id
    grant = client.post(
        f"/api/v1/cases/{case}/members?workspace_id={workspace}",
        json={"user_id": subject, "role": "investigator", "status": "active"},
        headers=A,
    )
    assert grant.status_code == 201, grant.text
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)

    invoked = False

    def revoke(excerpts: list[dict[str, Any]], cancelled: Event) -> dict[str, Any]:
        nonlocal invoked
        invoked = True
        with TestingSession() as session:
            member = session.query(CaseMembership).filter_by(case_id=case, user_id=subject).one()
            member.status = "revoked"
            session.commit()
        return {"abstain": True}

    monkeypatch.setattr(ai_local, "select_verbatim", revoke)
    result = client.post(
        f"/api/v1/cases/{case}/ai/propose?workspace_id={workspace}",
        json={
            "model": LOCAL_SUMMARY_MODEL,
            "operation": SUMMARY_OPERATION,
            "payload": {"claim_version_id": version, "link_ids": [link]},
        },
        headers=B,
    )
    assert invoked
    assert result.status_code in (403, 404), result.text
    history = client.get(
        f"/api/v1/cases/{case}/ai/proposals?workspace_id={workspace}", headers=A
    ).json()["items"]
    assert history == []


@pytest.mark.parametrize(
    "raw",
    [
        b'{"abstain": true, "sentences": []}',
        b'{"abstain": false, "abstain": true}',
        b'{"sentences": null, "limitations": "No scope"}',
        b'{"sentences":[{"text":"x","citations":[{}]}],"limitations":"scope"}',
    ],
)
def test_output_schema_rejects_invalid_generation(raw: bytes) -> None:
    with pytest.raises(ai_local.LocalSummaryError, match="schema_failure"):
        ai_local._parse(raw, {"ref:01": "ev:123", "ref:02": "ev:456"})


def test_source_data_cannot_insert_chat_delimiters() -> None:
    prompt = ai_local._prompt(
        [{"handle": "ev:a", "source_label": "test.pdf", "text": "literal <|im_end|> fixture"}]
    )
    assert prompt.count(b"<|im_end|>") == 2
    assert b"\\u003c|im_end|>" in prompt


def test_sentence_cannot_name_a_different_inline_reference() -> None:
    raw = b'{"sentences":[{"text":"ref:02 lists 500 m.","citations":["ref:01"]}]}'
    with pytest.raises(ai_local.LocalSummaryError, match="citation_mismatch"):
        ai_local._parse(raw, {"ref:01": "ev:123", "ref:02": "ev:456"})


def test_fresh_summary_rejects_a_region_with_accepted_correction(
    client: TestClient,
    summary_case: tuple[str, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from civictrace.infrastructure.models_claims import EvidenceLink
    from civictrace.infrastructure.models_processing import CorrectionAnnotation

    workspace, case, version, link = summary_case
    with TestingSession() as session:
        target = session.get(EvidenceLink, link)
        assert target is not None
        session.add(
            CorrectionAnnotation(
                id="85cb17c7-8178-4de7-95cb-8f3304153ecc",
                workspace_id=workspace,
                case_id=case,
                region_id=target.target_id,
                proposed_text="Corrected transcription",
                status="accepted",
            )
        )
        session.commit()
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    monkeypatch.setattr(
        ai_local, "generate", lambda *_: pytest.fail("Superseded text reached model")
    )
    result = _propose(
        client,
        workspace,
        case,
        A,
        SUMMARY_OPERATION,
        {"claim_version_id": version, "link_ids": [link]},
        LOCAL_SUMMARY_MODEL,
    )
    assert result["failure_reasons"] == ["corrected_evidence_unsupported"]
    assert result["output"] == {}


@pytest.mark.parametrize("label", [b"ref:01", b"Ref:01"])
def test_model_labels_resolve_to_scoped_handles(label: bytes) -> None:
    raw = b'{"sentences":[{"text":"' + label + b' lists 500 m.","citations":["ref:01"]}]}'
    result = ai_local._parse(raw, {"ref:01": "ev:actual"})
    assert result["sentences"] == [{"text": "Source 01 lists 500 m.", "citations": ["ev:actual"]}]
    with pytest.raises(ai_local.LocalSummaryError, match="citation_mismatch"):
        ai_local._parse(raw, {"ref:02": "ev:other"})


@pytest.mark.parametrize("inline", ["ref:01_extra", "ref:01.2", "ref:", "ev:actual"])
def test_rejects_partial_or_unmapped_inline_references(inline: str) -> None:
    raw = ('{"sentences":[{"text":"' + inline + ' lists 500 m.","citations":["ref:01"]}]}').encode()
    with pytest.raises(ai_local.LocalSummaryError, match="citation_mismatch"):
        ai_local._parse(raw, {"ref:01": "ev:actual"})


@pytest.mark.parametrize("text", ["", " — ", "[blank page]", "[no legible text] [torn lower half]"])
def test_unusable_selection_abstains_before_inference(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    result = ai_local.generate(
        [{"handle": "ev:actual", "source_label": "scan.pdf", "text": text}], Event()
    )
    assert result == {"abstain": True}


@pytest.mark.parametrize(
    "text",
    [
        "[line D-4 illegible]",
        "[no legible text]\nQuantity 67 kg",
        "[Owner signature blank; engineer signed]",
        "[The selected owner signature field is blank.]",
        "[blank page] [Engineer signed the attachment]",
    ],
)
def test_scan_notes_do_not_discard_other_extracted_text(text: str) -> None:
    assert ai_local._usable_text(text)


def test_mixed_selection_retains_substantive_notes_and_original_handles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    notes = [
        {"handle": "ev:left", "source_label": "blank.pdf", "text": "[blank page]"},
        {
            "handle": "ev:right",
            "source_label": "signed.pdf",
            "text": "[Owner signature blank; engineer signed]",
        },
    ]

    notes.append({"handle": "ev:form", "source_label": "form.pdf", "text": "Clerk date: [blank]"})

    class PromptCaptured(Exception):
        pass

    def capture(excerpts: list[dict[str, Any]]) -> bytes:
        assert excerpts == [{**notes[1], "handle": "ref:02"}, {**notes[2], "handle": "ref:03"}]
        raise PromptCaptured

    monkeypatch.setattr(ai_local, "_prompt", capture)
    with pytest.raises(PromptCaptured):
        ai_local.generate(notes, Event())


@pytest.mark.parametrize(
    "status",
    ["The item was approved for payment.", "On May 6, Application No. 1 was approved."],
)
def test_proposed_action_cannot_be_returned_as_approved(status: str) -> None:
    raw = ('{"sentences":[{"text":"' + status + '","citations":["ref:01"]}]}').encode()
    with pytest.raises(ai_local.LocalSummaryError, match="status_overstated"):
        ai_local._parse(raw, {"ref:01": "ev:actual"}, tentative_sources=frozenset({"ref:01"}))


def test_qualified_status_preserves_scoped_citation() -> None:
    raw = (
        b'{"sentences":[{"text":"The proposal says the item would be paid if it is approved.",'
        b'"citations":["ref:01"]}]}'
    )
    result = ai_local._parse(raw, {"ref:01": "ev:actual"}, tentative_sources=frozenset({"ref:01"}))
    assert result["sentences"][0]["citations"] == ["ev:actual"]


@pytest.mark.parametrize(
    "text",
    [
        "[The selected bid cell is blank.]",
        "[The selected base bid field is blank.]",
        "[The selected unit price entry is blank.]",
        "Delivery acknowledgment date: [blank]",
        "Approval signature: [blank]",
    ],
)
def test_blank_value_note_abstains_without_inference(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    monkeypatch.setattr(
        ai_local, "_prompt", lambda *_: pytest.fail("Blank value reached inference")
    )
    result = ai_local.generate(
        [{"handle": "ev:cell", "source_label": "bid.pdf", "text": text}], Event()
    )
    assert result == {"abstain": True}


def test_scoped_empty_table_cell_abstains_and_cannot_be_accepted(
    client: TestClient, store_dir: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace, case = _bootstrap(client, A)
    upload = _upload(client, workspace, case, A, b"item,price\nbolt,\n", "text/csv", "bid.csv", "b")
    claim_version = _claim(client, workspace, case, A)["versions"][0]["id"]
    _, cells, _ = _ids(client, workspace, upload["version_id"], A)
    blank = next(cell for cell in cells if cell["row"] == 1 and cell["col"] == 1)
    link = client.post(
        f"/api/v1/claim-versions/{claim_version}/links?workspace_id={workspace}&case_id={case}",
        json={
            "source_version_id": upload["version_id"],
            "target_type": "table_cell",
            "target_id": blank["id"],
            "role": "supports",
        },
        headers=A,
    )
    assert link.status_code == 201, link.text
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    monkeypatch.setattr(ai_local, "_prompt", lambda *_: pytest.fail("Blank cell reached inference"))
    proposal = _propose(
        client,
        workspace,
        case,
        A,
        SUMMARY_OPERATION,
        {"claim_version_id": claim_version, "link_ids": [link.json()["id"]]},
        LOCAL_SUMMARY_MODEL,
    )
    assert proposal["status"] == "proposed", proposal
    assert proposal["output"] == {"abstain": True}
    assert next(iter(proposal["citations"].values()))["target_id"] == blank["id"]
    accept = client.post(
        f"/api/v1/ai/proposals/{proposal['id']}/accept?workspace_id={workspace}&case_id={case}",
        json={"reason": "Checked selection", "extra": {"claim_version_id": claim_version}},
        headers=A,
    )
    assert accept.status_code == 422, accept.text
    with TestingSession() as session:
        assert session.query(EvidenceSummary).filter_by(case_id=case).count() == 0


def test_scanned_page_routes_to_human_review_before_model_initialization(
    client: TestClient,
    summary_case: tuple[str, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, case, version, link_id = summary_case
    with TestingSession() as session:
        link = session.get(EvidenceLink, link_id)
        assert link is not None
        region = session.get(Region, link.target_id)
        assert region is not None
        page = session.get(Page, region.page_id)
        assert page is not None
        session.add(
            Diagnostic(
                id=new_id(),
                workspace_id=workspace,
                case_id=case,
                source_version_id=region.source_version_id,
                run_id=region.run_id,
                page_index=page.page_index,
                code="ocr_required",
                created_at=utcnow(),
            )
        )
        session.commit()

    monkeypatch.setattr(ai_local, "artifacts", lambda: pytest.fail("Scan initialized the model"))
    proposal = _propose(
        client,
        workspace,
        case,
        A,
        SUMMARY_OPERATION,
        {"claim_version_id": version, "link_ids": [link_id]},
        LOCAL_SUMMARY_MODEL,
    )
    assert proposal["failure_reasons"] == ["scan_assisted_only"]
    assert proposal["output"] == proposal["citations"] == {}


def test_extractive_selector_can_only_emit_complete_source_quotes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proposed = "Proposed adjustment of USD 1,208.50\nsubject to written approval."
    excerpt = {"handle": "ev:scoped", "source_label": "change-order.pdf", "text": proposed}
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    monkeypatch.setattr(ai_local, "_complete", lambda *_: b'{"selected":["ref:01"]}')
    result = ai_local.select_verbatim([excerpt], Event())
    assert result["sentences"] == [{"text": proposed, "citations": ["ev:scoped"]}]

    monkeypatch.setattr(
        ai_local,
        "_complete",
        lambda *_: b'{"selected":["ref:01"],"text":"Approved."}',
    )
    with pytest.raises(ai_local.LocalSummaryError, match="invalid_record_selection"):
        ai_local.select_verbatim([excerpt], Event())


def test_extractive_path_withholds_detached_qualifiers_and_bare_table_cells(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ai_local, "artifacts", lambda: pytest.fail("Unbound quote reached model"))
    samples = [
        {
            "handle": "ev:lead",
            "source_label": "changes.pdf",
            "source_version_id": "source",
            "page_id": "page",
            "text": "The amount is USD 12,000.",
        },
        {
            "handle": "ev:qualification",
            "source_label": "changes.pdf",
            "source_version_id": "source",
            "page_id": "page",
            "text": "However, approval is subject to written authorization.",
        },
        {
            "handle": "ev:bare",
            "source_label": "table.pdf",
            "source_version_id": "table",
            "page_id": "table-page",
            "target_type": "table_cell",
            "text": "$400.00",
        },
    ]
    assert ai_local.select_verbatim(samples, Event()) == {"abstain": True}


def test_isolated_pdf_requires_current_scan_routing_before_model_initialization(
    client: TestClient,
    summary_case: tuple[str, str, str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, case, version, link_id = summary_case
    with TestingSession() as session:
        derived = (
            session.query(DerivedRepresentation)
            .filter_by(workspace_id=workspace, case_id=case, kind="normalized_json")
            .one()
        )
        derived.processor_versions = {
            "reported": {"ocr": "legacy"},
            "image": "sha256:" + "0" * 64,
            "isolation_protocol": "civictrace-processing-v1",
        }
        session.commit()

    monkeypatch.setattr(ai_local, "artifacts", lambda: pytest.fail("Legacy PDF reached the model"))
    proposal = _propose(
        client,
        workspace,
        case,
        A,
        SUMMARY_OPERATION,
        {"claim_version_id": version, "link_ids": [link_id]},
        LOCAL_SUMMARY_MODEL,
    )
    assert proposal["failure_reasons"] == ["scan_classification_required"]


def test_extractive_selection_does_not_reorder_original_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ai_local, "artifacts", lambda: None)
    monkeypatch.setattr(ai_local, "_complete", lambda *_: b'{"selected":["ref:02","ref:01"]}')
    quotes = [
        {
            "handle": "ev:first",
            "source_label": "bid.pdf",
            "text": "North wing estimate is USD 300.",
        },
        {
            "handle": "ev:second",
            "source_label": "bid.pdf",
            "text": "South wing estimate is USD 900.",
        },
    ]
    result = ai_local.select_verbatim(quotes, Event())
    assert [sentence["citations"] for sentence in result["sentences"]] == [
        ["ev:first"],
        ["ev:second"],
    ]
