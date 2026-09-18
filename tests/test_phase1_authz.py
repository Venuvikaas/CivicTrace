"""Role matrix + lifecycle unit tests (no DB)."""

from __future__ import annotations

import pytest

from civictrace.domain.identity import (
    CASE_TRANSITIONS,
    MEMBERSHIP_TRANSITIONS,
    ROLE_CAPABILITIES,
    ROLES,
    CaseScope,
    DomainError,
    check_transition,
)


def test_all_roles_defined():
    assert set(ROLES) == set(ROLE_CAPABILITIES)


def test_viewer_is_read_only():
    assert ROLE_CAPABILITIES["viewer"] == frozenset({"source_read"})


def test_separation_of_duties_capabilities():
    # Export approval and redaction approval are never co-held by author roles.
    assert "export_approve" not in ROLE_CAPABILITIES["investigator"]
    assert "export_approve" not in ROLE_CAPABILITIES["reviewer"]
    assert "redact_approve" not in ROLE_CAPABILITIES["reviewer"]
    assert "export_approve" in ROLE_CAPABILITIES["disclosure_reviewer"]
    assert "membership_manage" not in ROLE_CAPABILITIES["viewer"]
    assert "membership_manage" not in ROLE_CAPABILITIES["investigator"]


def test_case_lifecycle():
    check_transition(CASE_TRANSITIONS, "draft", "active", "case")
    check_transition(CASE_TRANSITIONS, "review", "active", "case")
    with pytest.raises(DomainError):
        check_transition(CASE_TRANSITIONS, "draft", "review", "case")
    with pytest.raises(DomainError):
        check_transition(CASE_TRANSITIONS, "closed", "active", "case")


def test_membership_lifecycle():
    check_transition(MEMBERSHIP_TRANSITIONS, "invited", "active", "membership")
    check_transition(MEMBERSHIP_TRANSITIONS, "active", "revoked", "membership")
    with pytest.raises(DomainError):
        check_transition(MEMBERSHIP_TRANSITIONS, "revoked", "active", "membership")


def test_case_scope_requires_title():
    with pytest.raises(DomainError):
        CaseScope(title="  ").validate()
