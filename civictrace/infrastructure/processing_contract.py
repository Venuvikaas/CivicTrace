"""ADR027 wire contract. Observations are data, never evidence/review authority."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

PROTOCOL: Literal["civictrace-processing-v1"] = "civictrace-processing-v1"
SCAN_ROUTING_REVISION = "native-or-assisted-v1"
MAX_INPUT = 16 * 1024 * 1024
MAX_REQUEST = 24 * 1024 * 1024
MAX_RESULT = 12 * 1024 * 1024
MAX_STDERR = 64 * 1024
MAX_PAGES = 100
MAX_REGIONS = 10_000
MAX_CELLS = 20_000
MAX_TEXT = 1_000_000
MAX_PIXELS = 40_000_000
MAX_RECIPE_RECORDS = 2000
RECIPE_EVIDENCE_REVISION = "recipe-evidence-v1"


class BoundaryError(RuntimeError):
    """Only a stable code crosses the trusted boundary, not parser diagnostics."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, allow_inf_nan=False)


def valid_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except (ValueError, AttributeError):
        return False


class Binding(Closed):
    job_id: str
    run_id: str
    workspace_id: str = ""
    case_id: str = ""
    source_version_id: str = ""
    input_sha256: Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
    profile: Literal["profile-v1/isolation-v1"] = "profile-v1/isolation-v1"
    nonce: str

    @model_validator(mode="after")
    def identities(self) -> Binding:
        if not all(valid_uuid(v) for v in (self.job_id, self.run_id, self.nonce)):
            raise ValueError("identity")
        for value in (self.workspace_id, self.case_id, self.source_version_id):
            if value and not valid_uuid(value):
                raise ValueError("identity")
        if self.case_id and not self.workspace_id:
            raise ValueError("scope")
        return self


class Request(Closed):
    protocol: Literal["civictrace-processing-v1"] = PROTOCOL
    operation: Literal["extract", "archive", "report", "probe", "inflate"]
    binding: Binding
    mime: Annotated[str, Field(max_length=100)]
    content: Annotated[str, Field(max_length=((MAX_INPUT + 2) // 3) * 4)]

    def input_bytes(self) -> bytes:
        try:
            value = base64.b64decode(self.content, validate=True)
        except (binascii.Error, ValueError):
            raise BoundaryError("sandbox_request_invalid") from None
        if len(value) > MAX_INPUT or hashlib.sha256(value).hexdigest() != self.binding.input_sha256:
            raise BoundaryError("sandbox_input_mismatch")
        return value


Number = Annotated[float, Field(ge=-0.5, le=20_000)]
Text = Annotated[str, Field(max_length=4096)]
Confidence = Annotated[float, Field(ge=0, le=1)]
Box = tuple[Number, Number, Number, Number]


class Page(Closed):
    index: Annotated[int, Field(ge=0, lt=MAX_PAGES)]
    width_pt: Annotated[float, Field(gt=0, le=20_000)] = 612.0
    height_pt: Annotated[float, Field(gt=0, le=20_000)] = 792.0
    rotation_deg: Literal[0, 90, 180, 270] = 0
    readability: Literal["readable", "unreadable", "blank"] = "readable"


class Span(Closed):
    page_index: Annotated[int, Field(ge=0, lt=MAX_PAGES)]
    raw: Text
    normalized: Text
    bbox: Box
    reading_order: Annotated[int, Field(ge=0, le=1_000_000)]
    confidence: Confidence
    ocr_engine: Annotated[str, Field(max_length=100)] = ""


class Cell(Closed):
    row: Annotated[int, Field(ge=0, lt=1000)]
    col: Annotated[int, Field(ge=0, lt=100)]
    raw_value: Text
    normalized_value: Text
    bbox: Box
    confidence: Confidence


class Table(Closed):
    page_index: Annotated[int, Field(ge=0, lt=MAX_PAGES)]
    n_rows: Annotated[int, Field(ge=1, le=1000)]
    n_cols: Annotated[int, Field(ge=1, le=100)]
    confidence: Confidence
    caption: Text = ""
    cells: Annotated[list[Cell], Field(max_length=MAX_CELLS)]


class Image(Closed):
    page_index: Annotated[int, Field(ge=0, lt=MAX_PAGES)]
    bbox: Box
    perceptual_hash: Annotated[str, Field(pattern="^[a-f0-9]{16}$")]
    width_px: Annotated[int, Field(gt=0, le=20_000)]
    height_px: Annotated[int, Field(gt=0, le=20_000)]


class Diagnostic(Closed):
    code: Literal[
        "unreadable_page",
        "rotation_suspicion",
        "blank_page",
        "missing_page",
        "damaged_table",
        "uncertain_language",
        "low_ocr_confidence",
        "unsupported_type",
        "duplicate_suspect",
        "parser_inconsistency",
        "ocr_required",
        "ocr_unavailable",
        "stage_skipped",
    ]
    page_index: Annotated[int | None, Field(ge=0, lt=MAX_PAGES)] = None


class RecipeQuote(Closed):
    box: Box
    text: Text


class RecipeRecord(Closed):
    kind: Literal["cell", "field"]
    citations: Annotated[list[RecipeQuote], Field(min_length=2, max_length=12)]
    value_parts: Annotated[int, Field(ge=1, le=4)]

    @model_validator(mode="after")
    def complete(self) -> RecipeRecord:
        if self.value_parts >= len(self.citations):
            raise ValueError("recipe record lacks a label")
        if len({part.box for part in self.citations}) != len(self.citations):
            raise ValueError("recipe record contains a repeated citation")
        return self


class RecipePage(Closed):
    page_index: Annotated[int, Field(ge=0, lt=MAX_PAGES)]
    mode: Literal["native", "assisted", "unavailable"]
    records: Annotated[list[RecipeRecord], Field(max_length=MAX_RECIPE_RECORDS)] = Field(
        default_factory=list
    )
    ocr: Annotated[list[RecipeQuote], Field(max_length=MAX_REGIONS)] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_mode(self) -> RecipePage:
        if (self.records and self.mode != "native") or (self.ocr and self.mode != "assisted"):
            raise ValueError("recipe mode contradicts evidence")
        return self


class Observations(Closed):
    pages: Annotated[list[Page], Field(min_length=1, max_length=MAX_PAGES)]
    spans: Annotated[list[Span], Field(max_length=MAX_REGIONS)]
    tables: Annotated[list[Table], Field(max_length=100)]
    images: Annotated[list[Image], Field(max_length=128)]
    diagnostics: Annotated[list[Diagnostic], Field(max_length=1000)]
    unavailable: Annotated[list[Literal["layout", "tables", "images", "ocr"]], Field(max_length=4)]
    processors: Annotated[dict[str, str], Field(max_length=8)]
    recipe_pages: Annotated[list[RecipePage], Field(max_length=MAX_PAGES)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def relationships(self) -> Observations:
        if [p.index for p in self.pages] != list(range(len(self.pages))):
            raise ValueError("page identity")
        total = sum(len(s.raw) + len(s.normalized) for s in self.spans)
        count = 0
        for table in self.tables:
            identities: set[tuple[int, int]] = set()
            for cell in table.cells:
                if cell.row >= table.n_rows or cell.col >= table.n_cols:
                    raise ValueError("cell identity")
                if (cell.row, cell.col) in identities:
                    raise ValueError("duplicate cell")
                identities.add((cell.row, cell.col))
                total += len(cell.raw_value) + len(cell.normalized_value)
                self._box(table.page_index, cell.bbox)
            count += len(table.cells)
        for item in self.spans:
            self._box(item.page_index, item.bbox)
        for image in self.images:
            self._box(image.page_index, image.bbox)
        if any(i.width_px * i.height_px > MAX_PIXELS for i in self.images):
            raise ValueError("pixel limit")
        if any(
            d.page_index is not None and d.page_index >= len(self.pages) for d in self.diagnostics
        ):
            raise ValueError("diagnostic page")
        if total > MAX_TEXT or count > MAX_CELLS:
            raise ValueError("aggregate limit")
        if any(len(k) > 100 or len(v) > 200 for k, v in self.processors.items()):
            raise ValueError("processor length")
        recipe_records = sum(len(page.records) for page in self.recipe_pages)
        if recipe_records > MAX_RECIPE_RECORDS or len(
            {p.page_index for p in self.recipe_pages}
        ) != len(self.recipe_pages):
            raise ValueError("recipe page identity or capacity")
        assisted = {d.page_index for d in self.diagnostics if d.code == "ocr_required"}
        for recipe in self.recipe_pages:
            if recipe.page_index >= len(self.pages):
                raise ValueError("foreign recipe page")
            if recipe.mode == "native" and recipe.page_index in assisted:
                raise ValueError("OCR page cannot supply native evidence")
            for quote in (*recipe.ocr, *(q for r in recipe.records for q in r.citations)):
                self._box(recipe.page_index, quote.box)
                page = self.pages[recipe.page_index]
                if not (
                    0 <= quote.box[0] < quote.box[2] <= page.width_pt
                    and 0 <= quote.box[1] < quote.box[3] <= page.height_pt
                ):
                    raise ValueError("recipe box outside page")
                total += len(quote.text)
        if total > MAX_TEXT:
            raise ValueError("aggregate limit")
        return self

    def _box(self, index: int, box: Box) -> None:
        if index >= len(self.pages):
            raise ValueError("foreign page")
        x0, y0, x1, y1 = box
        page = self.pages[index]
        if not (x0 < x1 <= page.width_pt + 0.5 and y0 < y1 <= page.height_pt + 0.5):
            raise ValueError("box")


class Response(Closed):
    protocol: Literal["civictrace-processing-v1"] = PROTOCOL
    operation: Literal["extract", "archive", "report", "probe", "inflate"]
    binding: Binding
    status: Literal["ok", "error"]
    code: Literal[
        "",
        "parser_failed",
        "unsupported_type",
        "archive_unsafe",
        "input_limit",
        "zip_compression_tail",
        "zip_compression_stream",
        "zip_stream_limit",
    ] = ""
    payload: dict[str, Any]


class ArchiveObservation(Closed):
    safe: bool
    code: Literal["", "archive_unsafe", "unsupported_type"]
    is_xlsx: bool
    entries: Annotated[int, Field(ge=0, le=1000)]

    @model_validator(mode="after")
    def consistent(self) -> ArchiveObservation:
        if (self.safe and (self.code or not self.is_xlsx)) or (not self.safe and not self.code):
            raise ValueError("contradictory archive result")
        return self


class InflatedObservation(Closed):
    data: Annotated[str, Field(max_length=((8 * 1024 * 1024 + 2) // 3) * 4)]


def encode(value: object) -> bytes:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def decode(data: bytes, limit: int = MAX_RESULT) -> dict[str, Any]:
    if not isinstance(data, bytes) or not data or len(data) > limit:
        raise BoundaryError("sandbox_output_limit")
    depth, quoted, escaped = 0, False, False
    for byte in data:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > 32:
                raise BoundaryError("sandbox_output_invalid")
        elif byte in (93, 125):
            depth -= 1

    def pairs(values: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in values:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    def constant(value: str) -> None:
        raise ValueError

    try:
        result = json.loads(data, object_pairs_hook=pairs, parse_constant=constant)
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (ValueError, RecursionError, UnicodeError):
        raise BoundaryError("sandbox_output_invalid") from None


def validate_response(data: bytes, request: Request) -> Response:
    try:
        response = Response.model_validate(decode(data))
        if response.binding != request.binding or response.operation != request.operation:
            raise BoundaryError("sandbox_result_mismatch")
        if response.status == "error":
            if not response.code or response.payload:
                raise BoundaryError("sandbox_output_invalid")
            raise BoundaryError(response.code)
        if response.code:
            raise BoundaryError("sandbox_output_invalid")
        if request.operation == "extract":
            # JSON arrays become tuples only at this well-defined JSON boundary.
            Observations.model_validate_json(encode(response.payload))
        elif request.operation == "archive":
            ArchiveObservation.model_validate(response.payload)
        elif request.operation == "inflate":
            InflatedObservation.model_validate(response.payload)
        return response
    except (ValidationError, ValueError, TypeError, OverflowError):
        raise BoundaryError("sandbox_output_invalid") from None
