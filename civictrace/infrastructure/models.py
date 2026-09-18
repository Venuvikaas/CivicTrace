"""Model adapters: fake adapter contract only in Phase 0 (real adapters Phase 6+).

Implementation decision: every adapter declares modality, model revision,
dimensions, egress class and health; outputs never mutate domain state.
See docs/adr/006-model-adapters.md.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class FakeProposal(BaseModel):
    operation: str
    model_revision: str = "fake-0.0.1"
    output: dict[str, Any] = {}
    abstained: bool = True
    abstention_reason: str = "Phase 0: no model operations enabled"


def fake_propose(operation: str) -> FakeProposal:
    return FakeProposal(operation=operation)
