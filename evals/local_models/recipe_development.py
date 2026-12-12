"""Run a native development replay in separate preparation and query phases."""

from __future__ import annotations

import argparse
import json
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal

import pymupdf
from pydantic import Field, model_validator

from civictrace.evidence.recipe_review import (
    NativeArtifact,
    RequestedField,
    prepare_native,
    review_fields,
)
from civictrace.evidence.record_summary import Box, _inside, normalize, valid_box
from civictrace.evidence.source_records import Clip
from civictrace.infrastructure.processing_contract import MAX_INPUT
from civictrace.infrastructure.scan_ocr import _needs_pdf_ocr
from evals.local_models.recipe_acceptance import Digest, Form, Identifier, Strict

PROTOCOL: Literal["native-recipe-development-v1"] = "native-recipe-development-v1"


_CODE_PATHS = (
    "evals/local_models/recipe_development.py",
    "civictrace/evidence/recipe_review.py",
    "civictrace/evidence/record_layout.py",
    "civictrace/evidence/record_summary.py",
    "civictrace/evidence/source_records.py",
    "civictrace/infrastructure/processing_contract.py",
    "civictrace/infrastructure/scan_ocr.py",
    "civictrace/domain/ai_ops.py",
    "civictrace/domain/reconcile.py",
)


def code_sha256() -> str:
    root = Path(__file__).resolve().parents[2]
    manifest = [
        (filename, sha256((root / filename).read_bytes()).hexdigest()) for filename in _CODE_PATHS
    ]
    manifest.append(("pymupdf", pymupdf.VersionBind))
    return sha256(json.dumps(manifest, separators=(",", ":")).encode()).hexdigest()


class Source(Strict):
    file: Identifier
    sha256: Digest


class Selection(Strict):
    source: Identifier
    page: Annotated[int, Field(ge=1, strict=True)]
    box: Box
    form: Form


class Case(Strict):
    id: Identifier
    selections: Annotated[list[Selection], Field(min_length=1, max_length=12)]
    fields: Annotated[list[RequestedField], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def valid_fields(self) -> Case:
        if len({field.id for field in self.fields}) != len(self.fields) or any(
            not field.id or not 0 <= field.selection < len(self.selections) for field in self.fields
        ):
            raise ValueError("Field IDs and selection references must be valid")
        return self


class Packet(Strict):
    protocol: Literal["native-recipe-development-v1"]
    sources: dict[str, Source]
    cases: Annotated[list[Case], Field(min_length=1)]

    @model_validator(mode="after")
    def valid_sources(self) -> Packet:
        if len({case.id for case in self.cases}) != len(self.cases) or any(
            item.source not in self.sources for case in self.cases for item in case.selections
        ):
            raise ValueError("Case IDs or source references are invalid")
        return self


class PreparedCase(Strict):
    id: Identifier
    fields: list[RequestedField]
    artifacts: list[NativeArtifact]
    preparation_ms: float
    unavailable_selections: dict[int, str]


class PreparedReplay(Strict):
    protocol: Literal["native-recipe-development-v1"]
    packet_sha256: Digest
    code_sha256: Digest
    cases: list[PreparedCase]


def prepare(packet: Packet, packet_sha: str, source_root: Path) -> PreparedReplay:
    root = source_root.resolve(strict=True)
    revision = code_sha256()
    prepared = []
    with ExitStack() as stack:
        documents = {}
        over_limit = set()
        for name, source in packet.sources.items():
            path = (root / source.file).resolve(strict=True)
            if (
                Path(source.file).is_absolute()
                or not path.is_relative_to(root)
                or path.suffix.lower() != ".pdf"
            ):
                raise ValueError("Use a bounded PDF relative to the development source root")
            with path.open("rb") as stream:
                data = stream.read(MAX_INPUT + 1)
            if len(data) > MAX_INPUT:
                over_limit.add(name)
                continue
            if sha256(data).hexdigest() != source.sha256:
                raise ValueError(f"Source digest mismatch: {name}")
            documents[name] = stack.enter_context(pymupdf.open(stream=data, filetype="pdf"))  # type: ignore[no-untyped-call]

        for case in packet.cases:
            started = perf_counter()
            artifacts = []
            unavailable = {}
            for index, selection in enumerate(case.selections):
                if selection.source in over_limit:
                    unavailable[index] = "ingestion_input_limit"
                    continue
                doc = documents[selection.source]
                if selection.page > len(doc):
                    raise ValueError(f"Page outside source document: {case.id}")
                page = doc[selection.page - 1]
                bounds = tuple(page.rect * page.derotation_matrix)
                if not valid_box(selection.box) or not _inside(selection.box, bounds):
                    raise ValueError(f"Selection outside source page: {case.id}")
                page_text = normalize(page.get_text("text"))
                if _needs_pdf_ocr(page, [{"normalized": page_text}] if page_text else []):
                    unavailable[index] = "scan_requires_assisted_review"
                    continue
                clip = Clip(
                    packet.sources[selection.source].sha256, selection.page, index, selection.box
                )
                artifacts.append(prepare_native(page, clip, selection.form))
            prepared.append(
                PreparedCase(
                    id=case.id,
                    fields=case.fields,
                    artifacts=artifacts,
                    preparation_ms=(perf_counter() - started) * 1000,
                    unavailable_selections=unavailable,
                )
            )
    if code_sha256() != revision:
        raise ValueError("Preparation code changed during the replay")
    return PreparedReplay(
        protocol=PROTOCOL, packet_sha256=packet_sha, code_sha256=revision, cases=prepared
    )


def query(prepared: PreparedReplay, artifact_sha256: str) -> dict[str, Any]:
    actual_code = code_sha256()
    if actual_code != prepared.code_sha256:
        raise ValueError("Preparation and query code differ")
    rows = []
    for case in prepared.cases:
        started = perf_counter()
        diagnostics: dict[str, str] = {}
        response = review_fields(case.fields, case.artifacts, diagnostics=diagnostics)
        json.dumps(response, ensure_ascii=False)
        for field in case.fields:
            if field.id not in diagnostics:
                diagnostics[field.id] = case.unavailable_selections.get(
                    field.selection, "selection_unavailable"
                )
        rows.append(
            {
                "id": case.id,
                "preparation_ms": round(case.preparation_ms, 3),
                "unavailable_selections": case.unavailable_selections,
                "query_ms": round((perf_counter() - started) * 1000, 3),
                "field_diagnostics": diagnostics,
                **response,
            }
        )
    if code_sha256() != actual_code:
        raise ValueError("Query code changed during the replay")
    return {
        "protocol": PROTOCOL,
        "packet_sha256": prepared.packet_sha256,
        "prepared_artifact_sha256": artifact_sha256,
        "code_sha256": actual_code,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="phase", required=True)
    prep = modes.add_parser("prepare")
    prep.add_argument("--source-root", required=True, type=Path)
    replay = modes.add_parser("query")
    for mode in (prep, replay):
        mode.add_argument("--input", required=True, type=Path)
        mode.add_argument("--input-sha256", required=True)
        mode.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    data = args.input.read_bytes()
    actual_sha = sha256(data).hexdigest()
    if actual_sha != args.input_sha256:
        parser.error("Input differs from the supplied digest")
    if args.phase == "prepare":
        result = prepare(Packet.model_validate_json(data), actual_sha, args.source_root)
        payload = result.model_dump_json(indent=2)
    else:
        payload = json.dumps(
            query(PreparedReplay.model_validate_json(data), actual_sha),
            indent=2,
            ensure_ascii=False,
        )
    with args.output.open("x") as output:
        output.write(payload + "\n")
    print(sha256(args.output.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
