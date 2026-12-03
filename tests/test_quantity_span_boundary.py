"""Exact numeric spans must carry the complete unit."""

import pytest

from civictrace.application.evidence_verification import _quantity_span
from civictrace.domain.integrity import IntegrityError


@pytest.mark.parametrize("suffix", [" per hour", "·s⁻¹", " * s", "⁄hour", "∕s", "⁴"])
def test_refuses_prefix_of_compound_unit(suffix: str) -> None:
    with pytest.raises(IntegrityError, match="complete quantity"):
        _quantity_span(
            {"digest": "target", "original_value": f"Measured 500 m{suffix}"},
            {"start": 9, "end": 14, "expected_target_digest": "target"},
            "500 m",
        )


def test_accepts_standalone_quantity_in_prose() -> None:
    result = _quantity_span(
        {
            "digest": "target",
            "original_value": "Measured 500 m of conduit.",
            "identity": {
                "page": {"id": "page", "page_index": 0},
                "target": {"x0": 1, "y0": 1, "x1": 2, "y1": 2},
            },
        },
        {"start": 9, "end": 14, "expected_target_digest": "target"},
        "500 m",
    )
    assert (result["start"], result["end"]) == (9, 14)
