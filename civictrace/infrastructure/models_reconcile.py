"""SQLAlchemy models for Phase 8 reconciliation (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class Recipe(Base):
    __tablename__ = "recipes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    recipe_key: Mapped[str] = mapped_column(String(128))
    version: Mapped[str] = mapped_column(String(32))
    schema: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    code_version: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UnitConversion(Base):
    __tablename__ = "unit_conversions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    from_unit: Mapped[str] = mapped_column(String(32))
    to_unit: Mapped[str] = mapped_column(String(32))
    factor: Mapped[str] = mapped_column(String(64))
    dimension: Mapped[str] = mapped_column(String(32), default="")
    authority: Mapped[str] = mapped_column(Text, default="")
    rule_version: Mapped[str] = mapped_column(String(32), default="unit-registry-v1")
    reviewer: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(32), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Computation(Base):
    __tablename__ = "computations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    claim_id: Mapped[str] = mapped_column(String(36), default="")
    claim_version_id: Mapped[str] = mapped_column(String(36), default="")
    recipe_id: Mapped[str] = mapped_column(ForeignKey("recipes.id"))
    state: Mapped[str] = mapped_column(String(32), default="draft")
    inputs: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    assumptions: Mapped[list[object]] = mapped_column(JSON, default=list)
    tolerance: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    outputs: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    warnings: Mapped[list[object]] = mapped_column(JSON, default=list)
    provisional_reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    result_digest: Mapped[str] = mapped_column(String(128), default="")
    code_version: Mapped[str] = mapped_column(String(32), default="")
    supersedes_id: Mapped[str] = mapped_column(String(36), default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
