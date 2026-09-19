"""SQLAlchemy models for Phase 7 source control (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class Contract(Base):
    __tablename__ = "contracts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    identifier: Mapped[str] = mapped_column(String(256))
    title: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContractDocumentAssertion(Base):
    __tablename__ = "contract_document_assertions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    contract_id: Mapped[str] = mapped_column(ForeignKey("contracts.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    role: Mapped[str] = mapped_column(String(32), default="original")
    asserted_effective_date: Mapped[str] = mapped_column(String(32), default="")
    asserted_identifier: Mapped[str] = mapped_column(String(256), default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ClauseAssertion(Base):
    __tablename__ = "clause_assertions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    contract_id: Mapped[str] = mapped_column(ForeignKey("contracts.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    clause_ref: Mapped[str] = mapped_column(String(256), default="")
    line_item_ref: Mapped[str] = mapped_column(String(128), default="")
    asserted_value: Mapped[str] = mapped_column(Text, default="")
    milestone: Mapped[str] = mapped_column(String(128), default="")
    period_start: Mapped[str] = mapped_column(String(32), default="")
    period_end: Mapped[str] = mapped_column(String(32), default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupersessionRelationship(Base):
    __tablename__ = "supersession_relationships"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    earlier_version_id: Mapped[str] = mapped_column(String(36))
    later_version_id: Mapped[str] = mapped_column(String(36))
    applicability: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    basis_earlier: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    basis_later: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    rule_version: Mapped[str] = mapped_column(String(32), default="")
    confidence: Mapped[str] = mapped_column(String(32), default="ambiguous")
    status: Mapped[str] = mapped_column(String(32), default="proposed")
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    review_reason: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ControllingSourceDecision(Base):
    __tablename__ = "controlling_source_decisions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(String(36), default="")
    input_role: Mapped[str] = mapped_column(String(128), default="")
    scope_label: Mapped[str] = mapped_column(Text, default="")
    candidate_version_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    selected_version_id: Mapped[str] = mapped_column(String(36), default="")
    selected_target: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    rejected: Mapped[list[object]] = mapped_column(JSON, default=list)
    rule_version: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(32), default="ambiguous")
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DependencyRecord(Base):
    __tablename__ = "dependency_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    dependent_type: Mapped[str] = mapped_column(String(64))
    dependent_id: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="active")
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
