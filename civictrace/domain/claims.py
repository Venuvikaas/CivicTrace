"""Phase 4 domain: claim types, coverage vocabulary, evidence roles, gates.

Product vocabulary (EXECUTION.md §0) used exactly. Corpus absence is
`not_present_in_corpus` — never rendered as nonexistence.
"""

from __future__ import annotations

from typing import Any

CLAIM_TYPES = (
    "quantity_variance",
    "payment_support",
    "milestone_timing",
    "evidence_completeness",
)

# Full claim lifecycle (EXECUTION.md §6.1). Forward transitions through
# reviewed/disputed/unresolved/approved/corrected/retracted run through
# review commands (application/review.py), never generic transitions —
# except draft -> evidence_gathering and evidence_gathering ->
# ready_for_challenge, which the generic transition owns with full gates.
CLAIM_STATES = (
    "draft",
    "evidence_gathering",
    "ready_for_challenge",
    "reviewed",
    "disputed",
    "unresolved",
    "approved_for_export",
    "corrected",
    "retracted",
)
CLAIM_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"evidence_gathering"}),
    "evidence_gathering": frozenset({"ready_for_challenge"}),
    "ready_for_challenge": frozenset(),
    "reviewed": frozenset(),
    "disputed": frozenset(),
    "unresolved": frozenset({"evidence_gathering"}),
    "approved_for_export": frozenset(),
    "corrected": frozenset({"evidence_gathering"}),
    "retracted": frozenset(),
}

# Review-driven edges (applied by review commands with policy checks).
REVIEW_TRANSITIONS: dict[str, frozenset[str]] = {
    "ready_for_challenge": frozenset({"reviewed", "disputed", "evidence_gathering"}),
    "reviewed": frozenset(
        {"disputed", "unresolved", "approved_for_export", "evidence_gathering", "corrected"}
    ),
    "disputed": frozenset({"evidence_gathering", "unresolved", "corrected"}),
    "unresolved": frozenset({"evidence_gathering", "corrected"}),
    "approved_for_export": frozenset({"corrected", "retracted"}),
    "corrected": frozenset({"evidence_gathering", "retracted"}),
    "evidence_gathering": frozenset({"ready_for_challenge"}),
    "draft": frozenset({"evidence_gathering"}),
    "retracted": frozenset(),
}

COVERAGE_STATES = (
    "not_searched",
    "present",
    "ambiguous",
    "pending_request",
    "unavailable",
    "redacted",
    "rejected",
    "superseded",
    "not_present_in_corpus",
)

EVIDENCE_ROLES = (
    "supports",
    "contradicts",
    "contextualizes",
    "defines",
    "supersedes",
    "asserted_to_depict",
)

LINK_STATUSES = ("proposed", "confirmed", "rejected", "superseded")

LINK_TARGETS = ("region", "table_cell", "image_region", "metadata_field")

METADATA_FIELDS = (
    "acquired_at",
    "asserted_publisher_date",
    "asserted_effective_date",
    "publisher_uri",
    "original_filename",
)

# Consequential wording policy: autonomous accusation / unsupported certainty
# is blocked at the gate, never rewritten silently (Phase 10 owns the full
# policy; Phase 4 enforces the floor).
FORBIDDEN_WORDING = (
    "fraud",
    "fraudulent",
    "corrupt",
    "corruption",
    "guilty",
    "criminal",
    "bribe",
    "bribery",
    "embezzle",
)


def check_wording(wording: str) -> str | None:
    lowered = wording.lower()
    for token in FORBIDDEN_WORDING:
        if token in lowered:
            return token
    return None


def check_coverage_transition(
    to_state: str,
    *,
    search_scope: str = "",
    request_id: str = "",
) -> str | None:
    """Return an error string when the transition payload is invalid."""
    if to_state not in COVERAGE_STATES:
        return f"unknown coverage state: {to_state}"
    if to_state == "not_present_in_corpus" and not search_scope.strip():
        return "not_present_in_corpus requires a recorded search scope"
    if to_state == "pending_request" and not request_id.strip():
        return "pending_request requires a records request"
    return None


def readiness_gates(
    *,
    state: str,
    requirements: list[dict[str, Any]],
    links_confirmed: int,
) -> list[str]:
    """Basic unmet-gate list. Review commands extend this with the full
    Phase 10 validator (challenge snapshot, computations, control,
    alternatives, disputes, wording)."""
    gates: list[str] = []
    if state == "draft":
        gates.append("claim is draft: move to evidence_gathering to begin")
    for req in requirements:
        if req.get("required") and req.get("coverage") in (None, "not_searched"):
            gates.append(f"required evidence class unsearched: {req.get('key')}")
    if links_confirmed == 0:
        gates.append("no confirmed evidence links on the current version")
    return gates
