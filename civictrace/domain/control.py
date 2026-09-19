"""Phase 7 domain: deterministic amendment rules, applicability overlap,
controlling-source decisions.

Rules produce proposals with a confidence type — never legal effect. Only an
authorized reviewer confirmation gives a relationship effect, and only a
confirmed, unambiguous, non-stale decision lets a source control a
computation (enforced in Phase 8).
"""

from __future__ import annotations

from typing import Any

RULE_VERSION = "amendment-rules-v1"

REL_STATUSES = ("proposed", "confirmed", "rejected", "ambiguous", "conflicted")

DECISION_STATUSES = ("confirmed", "ambiguous", "stale", "cleared")

CONFIDENCE_TYPES = ("exact", "inferred", "ambiguous")


def parse_date(value: str) -> tuple[int, int, int] | None:
    import re

    match = re.fullmatch(r"\s*(\d{4})-(\d{2})-(\d{2})\s*", value or "")
    if not match:
        return None
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return (year, month, day)


def periods_overlap(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Applicability overlap across scope dimensions. Empty dimension on
    either side means unbounded in that dimension (overlaps)."""
    for dim in ("project", "milestone", "line_item", "clause"):
        first_value, second_value = first.get(dim, ""), second.get(dim, "")
        if first_value and second_value and first_value != second_value:
            return False
    first_start, first_end = first.get("period_start", ""), first.get("period_end", "")
    second_start, second_end = second.get("period_start", ""), second.get("period_end", "")
    if first_start and second_end and first_start > second_end:
        return False
    if second_start and first_end and second_start > first_end:
        return False
    return True


def evaluate_pair(earlier: dict[str, Any], later: dict[str, Any]) -> dict[str, Any]:
    """Deterministic proposal rules over explicit structured facts.

    Facts shape: {contract_ids: [...], line_items: {ref: [values]},
    milestones: {ref: [...]}, effective_date: "YYYY-MM-DD" | "",
    amendment_marker: bool, readable: bool}.
    """
    earlier_contracts = set(earlier.get("contract_ids", []))
    later_contracts = set(later.get("contract_ids", []))
    if not earlier.get("readable", True) or not later.get("readable", True):
        return {
            "outcome": "no_auto_proposal",
            "reason": "scan_error",
            "rules": [],
            "confidence": "ambiguous",
        }
    if not (earlier_contracts & later_contracts):
        return {
            "outcome": "no_auto_proposal",
            "reason": "unrelated_contract",
            "rules": [],
            "confidence": "ambiguous",
        }
    rules: list[str] = []
    if later.get("amendment_marker"):
        rules.append("explicit_reference")
    earlier_items = earlier.get("line_items", {})
    later_items = later.get("line_items", {})
    shared_refs = [r for r in earlier_items if r in later_items]
    changed = [r for r in shared_refs if set(earlier_items[r]) != set(later_items[r])]
    if changed:
        rules.append("row_replacement")
        if len(changed) == len(earlier_items):
            rules.append("full_replacement")
    earlier_date = parse_date(str(earlier.get("effective_date", "")))
    later_date = parse_date(str(later.get("effective_date", "")))
    if earlier_date and later_date:
        if later_date > earlier_date:
            rules.append("chronology_ok")
        elif later_date < earlier_date:
            return {
                "outcome": "conflicted",
                "reason": "conflicting_dates",
                "rules": rules,
                "confidence": "ambiguous",
            }
        else:
            rules.append("same_date")
    elif not later_date or not earlier_date:
        return {
            "outcome": "ambiguous",
            "reason": "missing_effective_date",
            "rules": rules,
            "confidence": "ambiguous",
        }
    earlier_milestones = earlier.get("milestones", {})
    ambiguous_scope = any(
        len(set(earlier_milestones.get(r, []) + later.get("milestones", {}).get(r, []))) > 1
        for r in shared_refs
    )
    if ambiguous_scope:
        return {
            "outcome": "ambiguous",
            "reason": "two_plausible_scopes",
            "rules": rules,
            "confidence": "ambiguous",
        }
    if "explicit_reference" in rules and "chronology_ok" in rules:
        return {
            "outcome": "proposed",
            "reason": "explicit_amendment",
            "rules": rules,
            "confidence": "exact",
        }
    if "row_replacement" in rules and "chronology_ok" in rules:
        return {
            "outcome": "proposed",
            "reason": "explicit_row_replacement",
            "rules": rules,
            "confidence": "exact",
        }
    return {
        "outcome": "proposed",
        "reason": "inferred_chronology",
        "rules": rules,
        "confidence": "inferred",
    }
