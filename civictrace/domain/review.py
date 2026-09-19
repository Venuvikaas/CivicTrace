"""Phase 10 domain: review vocabulary, certainty policy, gate helpers."""

from __future__ import annotations

REVIEW_TYPES = (
    "challenge",
    "wording_approval",
    "source_control_request",
    "evidence_request",
    "citation_rejection",
    "role_change",
    "alternative",
    "dispute",
    "unresolved",
    "export_approval",
    "correction",
    "retraction",
)

CHALLENGE_DECISIONS = ("challenge_approved", "request_evidence")

ALTERNATIVE_STATUSES = ("proposed", "under_review", "rejected", "plausible", "unresolved")

DISPUTE_STATUSES = ("open", "resolved", "withdrawn")

SNAPSHOT_STATUSES = ("active", "superseded", "decided")

# Unsupported-certainty floor (extends the accusation list enforced since
# Phase 4). Reviewers approve wording; the policy never rewrites silently.
CERTAINTY_WORDING = (
    "definitely",
    "definitively",
    "proven",
    "proves",
    "undeniable",
    "undeniably",
    "beyond doubt",
    "incontrovertible",
)


def check_certainty(wording: str) -> str | None:
    lowered = wording.lower()
    for token in CERTAINTY_WORDING:
        if token in lowered:
            return token
    return None
