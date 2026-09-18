"""SQLAlchemy models for Phase 2 immutable ingestion (SQLite-compatible)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from civictrace.domain.identity import utcnow
from civictrace.infrastructure.models_identity import Base


class UploadSession(Base):
    __tablename__ = "upload_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    created_by: Mapped[str] = mapped_column(String(200), default="")
    filename: Mapped[str] = mapped_column(String(512), default="")
    declared_mime: Mapped[str] = mapped_column(String(128), default="")
    declared_size: Mapped[int] = mapped_column(Integer, default=0)
    source_type: Mapped[str] = mapped_column(String(32), default="uploaded")
    access_basis: Mapped[str] = mapped_column(String(256), default="")
    idempotency_key: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(32), default="open")
    staging_key: Mapped[str] = mapped_column(String(512), default="")
    error_code: Mapped[str] = mapped_column(String(64), default="")
    result_source_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    result_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OriginalArtifact(Base):
    __tablename__ = "original_artifacts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), unique=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    detected_mime: Mapped[str] = mapped_column(String(128))
    declared_mime: Mapped[str] = mapped_column(String(128), default="")
    object_key: Mapped[str] = mapped_column(String(512))
    scan_status: Mapped[str] = mapped_column(String(32), default="clean")
    scan_provenance: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_type: Mapped[str] = mapped_column(String(32), default="uploaded")
    access_basis: Mapped[str] = mapped_column(String(256), default="")
    original_filename: Mapped[str] = mapped_column(String(512), default="")
    publisher_uri: Mapped[str] = mapped_column(String(1024), default="")
    duplicate_of_artifact_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourceVersion(Base):
    __tablename__ = "source_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    artifact_id: Mapped[str] = mapped_column(ForeignKey("original_artifacts.id"))
    version_no: Mapped[int] = mapped_column(default=1)
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    asserted_publisher_date: Mapped[str] = mapped_column(String(32), default="")
    asserted_effective_date: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(32), default="accepted")
    processing_status: Mapped[str] = mapped_column(String(32), default="pending")


class AcquisitionAssertion(Base):
    """Duplicate-acquisition provenance: same bytes re-acquired in a case."""

    __tablename__ = "acquisition_assertions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_id: Mapped[str] = mapped_column(ForeignKey("sources.id"))
    artifact_id: Mapped[str] = mapped_column(ForeignKey("original_artifacts.id"))
    kind: Mapped[str] = mapped_column(String(32), default="duplicate_bytes")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SourceVersionLink(Base):
    """possible_successor links: a newer version discovered; never auto-controls."""

    __tablename__ = "source_version_links"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    earlier_version_id: Mapped[str] = mapped_column(String(36))
    later_version_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(32), default="possible_successor")
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("source_versions.id"))
    state: Mapped[str] = mapped_column(String(32), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    error_code: Mapped[str] = mapped_column(String(64), default="")
    error_detail: Mapped[str] = mapped_column(Text, default="")
    progress: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    lease_owner: Mapped[str] = mapped_column(String(128), default="")
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProcessingStage(Base):
    __tablename__ = "processing_stages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("processing_jobs.id"))
    name: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(32), default="pending")
    error_code: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class QuarantineRecord(Base):
    __tablename__ = "quarantine_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id"))
    session_id: Mapped[str] = mapped_column(String(36))
    reason_code: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    staging_key: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
