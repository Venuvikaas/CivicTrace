"""SQLAlchemy models for Phase 3 processing (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class ProcessingProfile(Base):
    __tablename__ = "processing_profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    profile_version: Mapped[str] = mapped_column(String(64), unique=True)
    schema_version: Mapped[str] = mapped_column(String(64), default="")
    spec: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProcessingRun(Base):
    __tablename__ = "processing_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    profile_id: Mapped[str] = mapped_column(ForeignKey("processing_profiles.id"))
    run_key: Mapped[str] = mapped_column(String(128))
    state: Mapped[str] = mapped_column(String(32), default="running")
    unavailable_capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    result_digest: Mapped[str] = mapped_column(String(128), default="")
    error_code: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DerivedRepresentation(Base):
    __tablename__ = "derived_representations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    kind: Mapped[str] = mapped_column(String(64))
    source_hash: Mapped[str] = mapped_column(String(128))
    processor_versions: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    object_hash: Mapped[str] = mapped_column(String(128))
    object_key: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(32), default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    page_index: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(64), default="")
    width_pt: Mapped[float] = mapped_column(Float)
    height_pt: Mapped[float] = mapped_column(Float)
    rotation_deg: Mapped[int] = mapped_column(Integer, default=0)
    readability: Mapped[str] = mapped_column(String(32), default="readable")
    render_derivative_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Region(Base):
    __tablename__ = "regions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    page_id: Mapped[str] = mapped_column(ForeignKey("pages.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    kind: Mapped[str] = mapped_column(String(32), default="text")
    x0: Mapped[float] = mapped_column(Float)
    y0: Mapped[float] = mapped_column(Float)
    x1: Mapped[float] = mapped_column(Float)
    y1: Mapped[float] = mapped_column(Float)
    reading_order: Mapped[int] = mapped_column(Integer, default=0)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    normalized_text: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    derivative_id: Mapped[str] = mapped_column(String(36), default="")
    needs_visual_verification: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExtractedTable(Base):
    __tablename__ = "extracted_tables"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    page_id: Mapped[str] = mapped_column(ForeignKey("pages.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    n_rows: Mapped[int] = mapped_column(Integer, default=0)
    n_cols: Mapped[int] = mapped_column(Integer, default=0)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    caption: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TableCell(Base):
    __tablename__ = "table_cells"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    table_id: Mapped[str] = mapped_column(ForeignKey("extracted_tables.id"))
    page_id: Mapped[str] = mapped_column(ForeignKey("pages.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    row: Mapped[int] = mapped_column(Integer)
    col: Mapped[int] = mapped_column(Integer)
    row_span: Mapped[int] = mapped_column(Integer, default=1)
    col_span: Mapped[int] = mapped_column(Integer, default=1)
    raw_value: Mapped[str] = mapped_column(Text, default="")
    normalized_value: Mapped[str] = mapped_column(Text, default="")
    x0: Mapped[float] = mapped_column(Float, default=0.0)
    y0: Mapped[float] = mapped_column(Float, default=0.0)
    x1: Mapped[float] = mapped_column(Float, default=0.0)
    y1: Mapped[float] = mapped_column(Float, default=0.0)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ImageRegion(Base):
    __tablename__ = "image_regions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    page_id: Mapped[str] = mapped_column(ForeignKey("pages.id"), nullable=True)
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    x0: Mapped[float] = mapped_column(Float, default=0.0)
    y0: Mapped[float] = mapped_column(Float, default=0.0)
    x1: Mapped[float] = mapped_column(Float, default=0.0)
    y1: Mapped[float] = mapped_column(Float, default=0.0)
    perceptual_hash: Mapped[str] = mapped_column(String(128), default="")
    width_px: Mapped[int] = mapped_column(Integer, default=0)
    height_px: Mapped[int] = mapped_column(Integer, default=0)
    derivative_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Diagnostic(Base):
    __tablename__ = "diagnostics"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("processing_runs.id"))
    page_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    code: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    acknowledged_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CorrectionAnnotation(Base):
    __tablename__ = "correction_annotations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    region_id: Mapped[str] = mapped_column(ForeignKey("regions.id"))
    proposed_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="proposed")
    proposed_by: Mapped[str] = mapped_column(String(200), default="")
    reviewed_by: Mapped[str] = mapped_column(String(200), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
