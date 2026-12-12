"""Read prepared recipe evidence under the document's current authorization."""

from __future__ import annotations

from hashlib import sha256
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError, model_validator
from sqlalchemy.orm import Session

from civictrace.application.authz import ActorContext
from civictrace.application.cases import get_case_for_read
from civictrace.domain.identity import DomainError
from civictrace.evidence.recipe_review import (
    EvidenceRecord,
    FieldKind,
    Form,
    NativeArtifact,
    RequestedField,
    ScanArtifact,
    review_fields,
)
from civictrace.evidence.record_summary import BindingError, _inside, normalize, valid_box
from civictrace.evidence.source_records import Clip, SourceRecord
from civictrace.infrastructure.models_corpus import OriginalArtifact, SourceVersion
from civictrace.infrastructure.models_processing import DerivedRepresentation, Page, ProcessingRun
from civictrace.infrastructure.processing_contract import (
    MAX_PAGES,
    MAX_RESULT,
    RECIPE_EVIDENCE_REVISION,
    Box,
    Closed,
    RecipePage,
)
from civictrace.infrastructure.storage import ObjectStore, StoreError


class Selection(Closed):
    page: Annotated[int, Field(ge=1, le=MAX_PAGES)]
    box: Annotated[Box, Field(strict=False)] | None = None


class RecipeField(Closed):
    id: Annotated[str, Field(min_length=1, max_length=100)]
    kind: FieldKind
    selection: Annotated[int, Field(ge=0, le=11)]
    printed_label: Annotated[str, Field(min_length=1, max_length=200)]
    context_labels: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=200)]], Field(max_length=8)
    ] = Field(default_factory=list)


class RecipeRequest(Closed):
    form: Form
    selections: Annotated[list[Selection], Field(min_length=1, max_length=12)]
    fields: Annotated[list[RecipeField], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def field_scope(self) -> RecipeRequest:
        if len({field.id for field in self.fields}) != len(self.fields) or any(
            field.selection >= len(self.selections) for field in self.fields
        ):
            raise ValueError("Invalid recipe field scope")
        return self


class RecipeDerivative(Closed):
    revision: Literal["recipe-evidence-v1"]
    pages: Annotated[list[RecipePage], Field(min_length=1, max_length=MAX_PAGES)]


class RecipeEvidenceError(DomainError):
    pass


def _latest_run(session: Session, ctx: ActorContext, version_id: str) -> ProcessingRun | None:
    return (
        session.query(ProcessingRun)
        .filter_by(workspace_id=ctx.workspace_id, case_id=ctx.case_id, source_version_id=version_id)
        .order_by(ProcessingRun.created_at.desc(), ProcessingRun.id.desc())
        .populate_existing()
        .first()
    )


def query_evidence(
    session: Session, ctx: ActorContext, version_id: str, request: RecipeRequest, store: ObjectStore
) -> dict[str, Any]:
    get_case_for_read(session, ctx, ctx.case_id or "")
    version = (
        session.query(SourceVersion)
        .filter_by(id=version_id, workspace_id=ctx.workspace_id, case_id=ctx.case_id)
        .one_or_none()
    )
    artifact = session.get(OriginalArtifact, version.artifact_id) if version else None
    if version is None or artifact is None:
        raise DomainError("source version not found")
    if version.status != "accepted" or artifact.scan_status != "clean":
        raise RecipeEvidenceError("Source is unavailable for recipe review")
    run = _latest_run(session, ctx, version.id)
    if run is None or run.state not in {"succeeded", "partial"}:
        raise RecipeEvidenceError("Processing is incomplete")
    derivative = (
        session.query(DerivedRepresentation)
        .filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            source_version_id=version.id,
            run_id=run.id,
            kind="recipe_evidence",
            status="ready",
        )
        .one_or_none()
    )
    if derivative is None or derivative.source_hash != artifact.sha256:
        raise RecipeEvidenceError("Recipe evidence is unavailable. Reprocess the source.")
    run_id, digest = run.id, artifact.sha256
    try:
        raw = store.get(derivative.object_key)
        if len(raw) > MAX_RESULT or sha256(raw).hexdigest() != derivative.object_hash:
            raise RecipeEvidenceError("Recipe evidence integrity check failed")
        data = RecipeDerivative.model_validate_json(raw)
    except (StoreError, ValidationError) as exc:
        raise RecipeEvidenceError("Recipe evidence is unavailable") from exc
    if data.revision != RECIPE_EVIDENCE_REVISION or len(data.pages) != len(
        {page.page_index for page in data.pages}
    ):
        raise RecipeEvidenceError("Recipe evidence integrity check failed")

    get_case_for_read(session, ctx, ctx.case_id or "")
    session.refresh(version)
    session.refresh(artifact)
    latest = _latest_run(session, ctx, version.id)
    if (
        latest is None
        or latest.id != run_id
        or latest.state not in {"succeeded", "partial"}
        or version.artifact_id != artifact.id
        or version.status != "accepted"
        or artifact.scan_status != "clean"
        or artifact.sha256 != digest
    ):
        raise RecipeEvidenceError("The source changed during recipe review")

    pages = {
        page.page_index: page
        for page in session.query(Page).filter_by(
            workspace_id=ctx.workspace_id,
            case_id=ctx.case_id,
            source_version_id=version.id,
            run_id=run_id,
        )
    }
    ingested = {page.page_index: page for page in data.pages}
    artifacts: list[NativeArtifact | ScanArtifact] = []
    unavailable = []
    for index, selection in enumerate(request.selections):
        page = pages.get(selection.page - 1)
        if page is None:
            raise RecipeEvidenceError("Selection is outside the processed page")
        bounds = (0.0, 0.0, page.width_pt, page.height_pt)
        selected_box = selection.box if selection.box is not None else bounds
        if not valid_box(selected_box) or not _inside(selected_box, bounds):
            raise RecipeEvidenceError("Selection is outside the processed page")
        clip = Clip(digest, selection.page, index, selected_box)
        observed = ingested.get(page.page_index)
        if observed is None or observed.mode == "unavailable":
            unavailable.append(index)
        elif observed.mode == "assisted":
            ocr = tuple(
                clip.fragment(quote.box, quote.text)
                for quote in observed.ocr
                if _inside(quote.box, clip.box) and normalize(quote.text)
            )
            artifacts.append(ScanArtifact(clip, ocr, "available" if ocr else "unreadable"))
        else:
            records = tuple(
                EvidenceRecord(
                    SourceRecord(
                        row.kind,
                        tuple(
                            clip.fragment(quote.box, normalize(quote.text))
                            for quote in row.citations
                        ),
                        row.value_parts,
                    ),
                    tuple(quote.text for quote in row.citations),
                )
                for row in observed.records
                if all(_inside(quote.box, clip.box) for quote in row.citations)
            )
            artifacts.append(NativeArtifact(clip, request.form, records))
    try:
        fields = [
            RequestedField(
                field.id,
                field.kind,
                field.selection,
                field.printed_label,
                tuple(field.context_labels),
            )
            for field in request.fields
        ]
        result = review_fields(fields, artifacts)
    except BindingError as exc:
        raise RecipeEvidenceError("Recipe evidence integrity check failed") from exc
    return {
        **result,
        "source_version_id": version.id,
        "processing_run_id": run_id,
        "coordinate_frame": "page-top-left-post-rotation-points",
        "unavailable_selections": unavailable,
        "review_required": True,
        "evidence_origin": "original_extraction",
    }
