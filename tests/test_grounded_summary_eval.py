"""Validate boundaries and policy before an experimental summary earns credit."""

import json
from decimal import Decimal
from threading import Event

import pytest

from civictrace.infrastructure import ai_local
from evals.local_models import grounded_summary as summary


def _evidence(text: str, handle: str = "e1") -> dict[str, str]:
    return {"handle": handle, "source_label": "source.pdf", "text": text}


def test_normalizes_formatting_without_losing_signs() -> None:
    assert summary._numerals("The amount is $4,535,980.00.") == {Decimal("4535980")}
    assert summary._numerals("ten (10) days, −.25 m and ($23.00)") == {
        Decimal("10"),
        Decimal("-0.25"),
        Decimal("-23"),
    }


def test_rejects_duplicate_handles_and_cross_source_ranges() -> None:
    with pytest.raises(ai_local.LocalSummaryError, match="citation_mismatch"):
        summary._units([_evidence("One."), _evidence("Two.")])
    units = summary._units([_evidence("One."), _evidence("Two.", "e2")])
    draft = summary.DraftFacts(facts=[summary.DraftFact(first="u01", last="u02", text="One.")])
    with pytest.raises(ai_local.LocalSummaryError, match="citation_mismatch"):
        summary._materialize(draft, units)


def test_exact_numeric_range_and_actual_work_claims_are_enforced() -> None:
    units = summary._units([_evidence("The revised amount is $23. Construction finished.")])
    draft = summary.DraftFacts(
        facts=[
            summary.DraftFact(first="u01", last="u01", text="The amount is $24."),
            summary.DraftFact(first="u02", last="u02", text="Construction finished."),
        ]
    )
    assert summary._materialize(draft, units) == (
        [],
        [
            {"index": 1, "reason": "numeral_missing_from_range"},
            {"index": 2, "reason": "wording_guard"},
        ],
    )


def test_verifier_can_drop_but_cannot_rewrite_a_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    evidence = "The amount is $23. The rate does not apply unless the fee is approved."
    seen = []

    def complete(_model: object, prompt: bytes, schema: str, _cancel: Event) -> bytes:
        seen.append(prompt)
        assert isinstance(json.loads(schema), dict)
        if len(seen) == 1:
            return (
                b'{"facts":[{"first":"u01","last":"u01","text":"The amount is $23."},'
                b'{"first":"u02","last":"u02","text":"The rate always applies."}]}'
            )
        assert b"fee is approved" in prompt
        return b'{"keep":[1]}'

    monkeypatch.setattr(ai_local, "artifacts", lambda: object())
    monkeypatch.setattr(ai_local, "_complete", complete)
    output, audit = summary.generate([_evidence(evidence)], "What is the amount?", Event())
    assert output["sentences"] == [{"text": "The amount is $23.", "citations": ["e1"]}]
    span = audit["facts"][0]
    assert evidence[span["start"] : span["end"]] == "The amount is $23."
    assert audit["rejected"] == [{"index": 2, "reason": "support_check"}]


def test_masked_checker_can_reject_swapped_roles_within_one_citation() -> None:
    cited = "Previous payments: $110. Current request: $42."
    proposals = [
        {"index": 1, "text": "The current request is $110.", "support": cited},
        {"index": 2, "text": "Previous payments were $110.", "support": cited},
        {"index": 3, "text": "The balance was approved.", "support": cited},
    ]
    checks = summary.MaskedChecks(
        checks=[
            summary.MaskedCheck(index=1, values=["$42"], quote="Current request: $42."),
            summary.MaskedCheck(index=2, values=["$110"], quote="Previous payments: $110."),
            summary.MaskedCheck(index=3, values=[], quote="Balance approval confirmed."),
        ]
    )
    assert summary._mask(proposals[0]["text"])[0] == "The current request is [VALUE 1]."
    assert summary._masked_keep(checks, proposals) == {2}


def test_masked_checker_requires_every_value_and_cited_quote() -> None:
    proposals = [{"index": 1, "text": "The rate is $8 per 2 hours.", "support": "$8 per 2 hours."}]
    checks = summary.MaskedChecks(
        checks=[summary.MaskedCheck(index=1, values=["$8"], quote="$8 per 2 hours.")]
    )
    assert not summary._masked_keep(checks, proposals)


def test_holdout_preflight_flags_split_forbidden_phrase_without_repair() -> None:
    from evals.local_models.summary_dev import check_labels

    data = {
        "id": "synthetic",
        "evidence": [["example", "A signature is required."]],
        "facts": [[0, "signature"]],
        "forbid": list("signature was supplied"),
    }
    assert check_labels([data]) == ["synthetic: malformed forbidden phrase list"]
    assert data["forbid"] == list("signature was supplied")
    data["forbid"] = ["signature was supplied"]
    assert not check_labels([data])


def test_proposed_source_cannot_support_unqualified_award() -> None:
    item = _evidence("The city hereby awards the contract.")
    item["source_label"] = "proposed resolution"
    units = summary._units([item])
    draft = summary.DraftFacts(
        facts=[
            summary.DraftFact(first="u01", last="u01", text="The city awarded the contract."),
            summary.DraftFact(
                first="u01", last="u01", text="The proposed resolution would award the contract."
            ),
        ]
    )
    proposals, dropped = summary._materialize(draft, units, bind_status=True)
    assert [item["index"] for item in proposals] == [2]
    assert dropped == [{"index": 1, "reason": "status_overstated"}]
