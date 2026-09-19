"""SQLAlchemy models for Phase 10 review/disputes/corrections (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class AlternativeExplanation(Base):
    __tablename__ = "alternative_explanations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    text: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(64), default="")
    supporting_links: Mapped[list[object]] = mapped_column(JSON, default=list)
    contradicting_links: Mapped[list[object]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(32), default="proposed")
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    decision_reason: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChallengeSnapshot(Base):
    __tablename__ = "challenge_snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    claim_version_id: Mapped[str] = mapped_column(ForeignKey("claim_versions.id"))
    version_no: Mapped[int] = mapped_column(default=1)
    link_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    coverage: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    corpus_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    computation_digests: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReviewDecision(Base):
    __tablename__ = "review_decisions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    snapshot_id: Mapped[str] = mapped_column(String(36), default="")
    review_type: Mapped[str] = mapped_column(String(32))
    target_version_id: Mapped[str] = mapped_column(String(36), default="")
    decision: Mapped[str] = mapped_column(String(64))
    reasons: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    conflict_declared: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Dispute(Base):
    __tablename__ = "disputes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    statement: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="open")
    raised_by: Mapped[str] = mapped_column(String(200), default="")
    resolution: Mapped[str] = mapped_column(Text, default="")
    resolved_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Correction(Base):
    __tablename__ = "corrections"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    prior_version_id: Mapped[str] = mapped_column(String(36))
    new_version_id: Mapped[str] = mapped_column(String(36))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Retraction(Base):
    __tablename__ = "retractions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id"))
    target_type: Mapped[str] = mapped_column(String(32), default="claim")
    target_id: Mapped[str] = mapped_column(String(36), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    authority: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApprovalPolicy(Base):
    __tablename__ = "approval_policies"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"), unique=True)
    policy: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    updated_by: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


DEFAULT_POLICY: dict[str, object] = {
    "min_reviewers": 1,
    "independent_challenge": True,
    "require_wording_approval": True,
    "require_alternative_review": True,
}
