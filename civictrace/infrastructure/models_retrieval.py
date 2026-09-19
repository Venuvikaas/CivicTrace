"""SQLAlchemy models for Phase 5 retrieval runs (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class RetrievalRun(Base):
    __tablename__ = "retrieval_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    query_hash: Mapped[str] = mapped_column(String(128))
    query_text: Mapped[str] = mapped_column(Text, default="")
    filters: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    routes: Mapped[list[str]] = mapped_column(JSON, default=list)
    parsed_intent: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    router_version: Mapped[str] = mapped_column(String(32), default="")
    index_version: Mapped[str] = mapped_column(String(64), default="")
    auth_scope_hash: Mapped[str] = mapped_column(String(128), default="")
    corpus_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    timings_ms: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    errors: Mapped[list[object]] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RetrievalCandidate(Base):
    __tablename__ = "retrieval_candidates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("retrieval_runs.id"))
    route: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[str] = mapped_column(String(36), default="")
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    target_type: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str] = mapped_column(String(128))
    processing_run_id: Mapped[str] = mapped_column(String(36), default="")
    route_rank: Mapped[int] = mapped_column(Integer)
    route_score: Mapped[float] = mapped_column(Float)
    fused_rank: Mapped[int] = mapped_column(Integer, default=0)
    fused_score: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    matched_text: Mapped[str] = mapped_column(Text, default="")
    superseded_warning: Mapped[bool] = mapped_column(Boolean, default=False)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SavedFilter(Base):
    __tablename__ = "saved_filters"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    name: Mapped[str] = mapped_column(String(200))
    filters: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GoldQuery(Base):
    __tablename__ = "gold_queries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    query_text: Mapped[str] = mapped_column(Text)
    filters: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    required_route: Mapped[str] = mapped_column(String(32), default="")
    predicates: Mapped[list[object]] = mapped_column(JSON, default=list)
    top_k: Mapped[int] = mapped_column(Integer, default=5)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
