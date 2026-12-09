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
