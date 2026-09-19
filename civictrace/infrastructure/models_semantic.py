"""SQLAlchemy models for Phase 6 semantic/rerank governance (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class EmbeddingModel(Base):
    __tablename__ = "embedding_models"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(128))
    revision: Mapped[str] = mapped_column(String(128), default="")
    dimensions: Mapped[int] = mapped_column(Integer)
    instruction: Mapped[str] = mapped_column(Text, default="")
    modality: Mapped[str] = mapped_column(String(32), default="text")
    provider: Mapped[str] = mapped_column(String(32), default="fake")
    egress_class: Mapped[str] = mapped_column(String(32), default="local")
    status: Mapped[str] = mapped_column(String(32), default="active")
    max_query_tokens: Mapped[int] = mapped_column(Integer, default=512)
    max_targets_per_build: Mapped[int] = mapped_column(Integer, default=10000)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RerankerModel(Base):
    __tablename__ = "reranker_models"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(128))
    revision: Mapped[str] = mapped_column(String(128), default="")
    provider: Mapped[str] = mapped_column(String(32), default="fake")
    egress_class: Mapped[str] = mapped_column(String(32), default="local")
    status: Mapped[str] = mapped_column(String(32), default="active")
    max_query_tokens: Mapped[int] = mapped_column(Integer, default=512)
    max_candidates_per_call: Mapped[int] = mapped_column(Integer, default=50)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Embedding(Base):
    __tablename__ = "embeddings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    target_type: Mapped[str] = mapped_column(String(32), default="region")
    target_id: Mapped[str] = mapped_column(String(128))
    content_hash: Mapped[str] = mapped_column(String(128))
    embedding_key: Mapped[str] = mapped_column(String(128))
    model_id: Mapped[str] = mapped_column(ForeignKey("embedding_models.id"))
    instruction: Mapped[str] = mapped_column(Text, default="")
    normalization: Mapped[str] = mapped_column(String(32), default="")
    dimensions: Mapped[int] = mapped_column(Integer)
    vector: Mapped[list[float]] = mapped_column(JSON, default=list)
    context: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmbeddingIndex(Base):
    __tablename__ = "embedding_indexes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    model_id: Mapped[str] = mapped_column(ForeignKey("embedding_models.id"))
    strategy: Mapped[str] = mapped_column(String(32), default="exact_scan")
    params: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    corpus_snapshot: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmbeddingBuild(Base):
    __tablename__ = "embedding_builds"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    model_id: Mapped[str] = mapped_column(ForeignKey("embedding_models.id"))
    status: Mapped[str] = mapped_column(String(32), default="queued")
    targets_total: Mapped[int] = mapped_column(Integer, default=0)
    targets_embedded: Mapped[int] = mapped_column(Integer, default=0)
    targets_quarantined: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str] = mapped_column(String(64), default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RerankRecord(Base):
    __tablename__ = "rerank_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("retrieval_runs.id"))
    model_id: Mapped[str] = mapped_column(ForeignKey("reranker_models.id"))
    model_revision: Mapped[str] = mapped_column(String(128), default="")
    input_candidate_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    scores: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    truncation: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="applied")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ModelEvent(Base):
    __tablename__ = "model_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    model_kind: Mapped[str] = mapped_column(String(32))
    model_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(64))
    actor: Mapped[str] = mapped_column(String(200), default="")
    detail: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SemanticEval(Base):
    __tablename__ = "semantic_evals"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    report: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    gates: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
