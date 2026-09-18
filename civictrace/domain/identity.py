"""Phase 1 domain: identity, tenant/case boundary, roles, workflow states.

Framework-independent. Persistence lives in infrastructure; enforcement in
application. Product vocabulary (EXECUTION.md §0) used exactly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

# --- Roles and capabilities (EXECUTION.md Phase 1 task 3) ---

ROLES = (
    "workspace_admin",
    "case_lead",
    "investigator",
    "reviewer",
    "disclosure_reviewer",
    "viewer",
)

# Capability sets per role. Grants are never inferred across scopes:
# a workspace role alone grants no case capability (enforced in authz service).
ROLE_CAPABILITIES: dict[str, frozenset[str]] = {
    "workspace_admin": frozenset(
        {
            "case_create",
            "membership_manage",
            "source_read",
            "source_write",
            "review",
            "controlling_source_confirm",
            "redact_approve",
            "export_request",
            "export_approve",
            "export_download",
            "case_close",
        }
    ),
    "case_lead": frozenset(
        {
            "case_create",
            "membership_manage",
            "source_read",
            "source_write",
            "review",
            "controlling_source_confirm",
            "export_request",
            "export_download",
            "case_close",
        }
    ),
    "investigator": frozenset({"source_read", "source_write", "export_request"}),
    "reviewer": frozenset(
        {"source_read", "review", "controlling_source_confirm", "export_download"}
    ),
    "disclosure_reviewer": frozenset(
        {"source_read", "redact_approve", "export_approve", "export_download"}
    ),
    "viewer": frozenset({"source_read"}),
}

# --- Case lifecycle (bounded case shell; claim states land Phase 4/10) ---

CASE_STATUSES = ("draft", "active", "review", "closed")

CASE_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"active"}),
    "active": frozenset({"review", "closed"}),
    "review": frozenset({"active", "closed"}),
    "closed": frozenset(),
}

# --- Membership lifecycle ---

MEMBERSHIP_STATUSES = ("invited", "active", "revoked")

MEMBERSHIP_TRANSITIONS: dict[str, frozenset[str]] = {
    "invited": frozenset({"active", "revoked"}),
    "active": frozenset({"revoked"}),
    "revoked": frozenset(),
}


class DomainError(ValueError):
    """Deterministic domain-rule violation (mapped to 4xx Problem Details)."""


def utcnow() -> datetime:
    return datetime.now(UTC)


def check_transition(table: dict[str, frozenset[str]], frm: str, to: str, what: str) -> None:
    if to not in table.get(frm, frozenset()):
        raise DomainError(f"forbidden {what} transition: {frm} -> {to}")


@dataclass
class CaseScope:
    """Bounded investigation scope declared at case creation (Phase 1 task 5)."""

    title: str
    purpose: str = ""
    period_start: str = ""
    period_end: str = ""
    jurisdiction_pack: str = ""
    jurisdiction_pack_version: str = ""
    access_basis: str = ""
    disclosure_status: str = "internal"

    def validate(self) -> None:
        if not self.title.strip():
            raise DomainError("case title is required")
        if len(self.title) > 200:
            raise DomainError("case title exceeds 200 characters")


@dataclass
class AuditRecord:
    """In-memory audit fact; hash-chained per workspace partition at write time."""

    workspace_id: str
    actor: str
    action: str
    object_type: str
    object_id: str
    reason: str = ""
    before: dict[str, object] = field(default_factory=dict)
    after: dict[str, object] = field(default_factory=dict)
    request_id: str = ""
    trace_id: str = ""
    case_id: str | None = None
