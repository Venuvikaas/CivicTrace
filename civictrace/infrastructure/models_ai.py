"""SQLAlchemy models for Phase 9 AI proposals/summaries/visual (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class AIProposal(Base):
    __tablename__ = "ai_proposals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    operation: Mapped[str] = mapped_column(String(64))
    input_handles: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    input_hashes: Mapped[list[str]] = mapped_column(JSON, default=list)
    candidate_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    routes: Mapped[list[str]] = mapped_column(JSON, default=list)
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    prompt_hash: Mapped[str] = mapped_column(String(128), default="")
    model: Mapped[str] = mapped_column(String(128), default="")
    model_revision: Mapped[str] = mapped_column(String(128), default="")
    runtime: Mapped[str] = mapped_column(String(64), default="")
    schema_version: Mapped[str] = mapped_column(String(32), default="")
    output: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    uncertainty: Mapped[str] = mapped_column(String(16), default="medium")
    abstention_reason: Mapped[str] = mapped_column(Text, default="")
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_estimate: Mapped[str] = mapped_column(String(64), default="0")
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="proposed")
    failure_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    disposition_reason: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EvidenceSummary(Base):
    __tablename__ = "evidence_summaries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_version_id: Mapped[str] = mapped_column(ForeignKey("claim_versions.id"))
    proposal_id: Mapped[str] = mapped_column(ForeignKey("ai_proposals.id"))
    sentences: Mapped[list[object]] = mapped_column(JSON, default=list)
    limitations: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="accepted")
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisualAnnotation(Base):
    __tablename__ = "visual_annotations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    image_region_id: Mapped[str] = mapped_column(ForeignKey("image_regions.id"))
    proposal_id: Mapped[str] = mapped_column(ForeignKey("ai_proposals.id"))
    attributes: Mapped[list[object]] = mapped_column(JSON, default=list)
    uncertainty: Mapped[str] = mapped_column(String(16), default="high")
    status: Mapped[str] = mapped_column(String(32), default="accepted")
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisualEmbedding(Base):
    __tablename__ = "visual_embeddings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    image_region_id: Mapped[str] = mapped_column(ForeignKey("image_regions.id"))
    content_hash: Mapped[str] = mapped_column(String(128))
    model: Mapped[str] = mapped_column(String(128), default="")
    model_revision: Mapped[str] = mapped_column(String(128), default="")
    dimensions: Mapped[int] = mapped_column(Integer, default=64)
    vector: Mapped[list[float]] = mapped_column(JSON, default=list)
    meta: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisualGate(Base):
    __tablename__ = "visual_gates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    gate: Mapped[str] = mapped_column(String(64), default="visual_benchmark")
    passed: Mapped[bool] = mapped_column(default=False)
    report: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
