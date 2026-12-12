"""Run the source-record candidate from unlabeled reviewer-selected regions."""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from threading import Event
from time import perf_counter
from typing import Annotated, Any, Literal

import pymupdf
from pydantic import BaseModel, ConfigDict, Field

from civictrace.application.ai import validate_output
from civictrace.domain.ai_ops import MAX_OUTPUT_CHARS, SUMMARY_OPERATION
from civictrace.evidence.record_layout import native_records
from civictrace.evidence.record_summary import (
    BindingError,
    Box,
    _inside,
    select_records,
    valid_box,
)
from civictrace.evidence.source_records import (
    Clip,
    SourceRecord,
    check_record,
    rank_records,
)
from civictrace.infrastructure import ai_local
from evals.local_models.grounded_summary import QWEN8B_SHA256, _alternate_artifacts, _infer
from evals.local_models.record_raster import ARTIFACTS, DPI, PACKAGES, RasterRecords
from evals.local_models.record_vision import VISION_REVISION, VISION_WEIGHTS, VisionRecords

VERSION = "source-records-v4-scoped"
HexDigest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
PageReader = Callable[[Any, Clip], list[SourceRecord]]
Completion = Callable[[bytes, str, Event], bytes]
_NARROWING = re.compile(r"\b(?:except|exclude\w*|other than|(?:do|does|did) not)\b", re.I)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Source(Strict):
    file: str
    sha256: HexDigest


class Selection(Strict):
    source: str
    page: Annotated[int, Field(ge=1, strict=True)]
    box: Box
    mode: Literal["native", "raster"]


class ReviewCase(Strict):
    id: Annotated[str, Field(min_length=1)]
    question: Annotated[str, Field(min_length=1, max_length=500)]
    selections: Annotated[list[Selection], Field(min_length=1, max_length=12)]


class Input(Strict):
    sources: dict[str, Source]
    cases: list[ReviewCase]


def render_records(selected: tuple[SourceRecord, ...]) -> dict[str, Any]:
    selected = tuple(record for record in selected if record.kind != "unread")
    if not selected:
        return {"abstain": True}
    return {
        "sentences": [
            {
                "text": record.text,
                "citations": [item.handle for item in record.citations],
                "kind": record.kind,
            }
            for record in selected
        ],
        "limitations": ai_local.LIMITATIONS,
    }


def validate_record_output(output: dict[str, Any], records: list[SourceRecord]) -> None:
    """Validate the renderer separately from any model-authored assertion."""
    if output == {"abstain": True}:
        return
    if (
        len(json.dumps(output)) > MAX_OUTPUT_CHARS
        or set(output) != {"sentences", "limitations"}
        or type(output["sentences"]) is not list
        or not output["sentences"]
    ):
        raise BindingError("invalid_source_record_output")
    by_citations = {tuple(item.handle for item in record.citations): record for record in records}
    validated = []
    shapes = []
    for sentence in output["sentences"]:
        if (
            type(sentence) is not dict
            or type(sentence.get("citations")) is not list
            or any(type(handle) is not str for handle in sentence["citations"])
        ):
            raise BindingError("invalid_source_record_citations")
        key = tuple(sentence["citations"])
        record = by_citations.get(key)
        if record is None or record.kind == "unread":
            raise BindingError("unknown_source_record")
        check_record(record)
        validated.append(record)
        shapes.append({"text": "Source record", "citations": list(key)})
    if len({item.citations for item in validated}) != len(validated) or output != render_records(
        tuple(validated)
    ):
        raise BindingError("source_record_rendering_mismatch")
    failures = validate_output(
        SUMMARY_OPERATION,
        {"sentences": shapes, "limitations": output["limitations"]},
        [{"handle": handle} for key in by_citations for handle in key],
    )
    if failures:
        raise BindingError(failures[0])


def _review(
    case: ReviewCase,
    documents: dict[str, tuple[Any, str]],
    raster: PageReader | None,
    complete: Completion | None,
    vision: VisionRecords | None,
) -> dict[str, Any]:
    started = perf_counter()
    facts = []
    provenance: dict[str, dict[str, Any]] = {}
    try:
        for index, item in enumerate(case.selections):
            document, digest = documents[item.source]
            if item.page > len(document):
                raise ValueError(f"Invalid PDF page in {case.id}")
            page = document[item.page - 1]
            bounds = tuple(page.rect * page.derotation_matrix)
            if not valid_box(item.box) or not _inside(item.box, bounds):
                raise ValueError(f"Selection out of source bounds in {case.id}")
            clip = Clip(digest, item.page, index, item.box)
            reader = raster if item.mode == "raster" else native_records
            if reader is None:
                raise ValueError("A raster selection requires --ocr-model-dir")
            if vision and item.mode == "raster" and isinstance(raster, RasterRecords):
                ordinary, observed = raster.observe(page, clip)
                recovered = vision(case.question, clip, observed, ordinary)
                candidates = [*recovered, *(fact for fact in ordinary if fact not in recovered)]
            else:
                candidates = reader(page, clip)
            for fact in candidates:
                facts.append(fact)
                for proof in fact.citations:
                    entry = asdict(proof) | {
                        "selection": index,
                        "source": item.source,
                        "mode": item.mode,
                    }
                    if provenance.setdefault(proof.handle, entry) != entry:
                        raise BindingError("conflicting_citation_readback")
        eligible = rank_records(case.question, facts)
        records = {f"candidate-{index}": fact for index, fact in enumerate(eligible)}
        selected = select_records(
            case.question,
            {key: fact.text for key, fact in records.items()},
            Event(),
            complete=complete,
        )
        if len(selected) >= 2 and _NARROWING.search(case.question):
            selected = select_records(
                case.question,
                {key: records[key].text for key in selected},
                Event(),
                complete=complete,
                review=True,
            )
        output = render_records(tuple(records[key] for key in selected))
        validate_record_output(output, list(records.values()))
        references = {
            handle: provenance[handle]
            for sentence in output.get("sentences", [])
            for handle in sentence["citations"]
        }
        return {
            "id": case.id,
            "output": output,
            "citations": references,
            "extracted_records": len(facts),
            "offered_records": len(eligible),
            "wall_ms": round((perf_counter() - started) * 1_000),
        }
    except (BindingError, ai_local.LocalSummaryError) as exc:
        return {
            "id": case.id,
            "error": str(exc),
            "wall_ms": round((perf_counter() - started) * 1_000),
        }


def run(
    cases: Input,
    source_dir: Path,
    raster: PageReader | None,
    complete: Completion | None = None,
    vision: VisionRecords | None = None,
) -> list[dict[str, Any]]:
    if not cases.cases or len({case.id for case in cases.cases}) != len(cases.cases):
        raise ValueError("Empty or duplicate review case IDs")
    with ExitStack() as stack:
        documents = {}
        root = source_dir.resolve(strict=True)
        for name, source in cases.sources.items():
            specified = Path(source.file)
            path = (root / specified).resolve(strict=True)
            if path.parent != root or path.suffix.lower() != ".pdf":
                raise ValueError("Each PDF must resolve directly under --source-dir")
            data = path.read_bytes()
            digest = sha256(data).hexdigest()
            if digest != source.sha256:
                raise ValueError(f"PDF checksum mismatch for {path.name}")
            doc = pymupdf.open(stream=data, filetype="pdf")  # type: ignore[no-untyped-call]
            documents[name] = stack.enter_context(doc), digest
        rows = []
        for case in cases.cases:
            row = _review(case, documents, raster, complete, vision)
            rows.append(row)
            print(f"{len(rows)}/{len(cases.cases)} cases evaluated", flush=True)
        return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--input-sha256", required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--ocr-model-dir", type=Path)
    parser.add_argument("--vision-model-dir", type=Path)
    parser.add_argument("--qwen8b-weights", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("--report must be a new file")
    if args.vision_model_dir and not args.ocr_model_dir:
        parser.error("--vision-model-dir requires --ocr-model-dir for independent readback")
    data = args.input.read_bytes()
    digest = sha256(data).hexdigest()
    if digest != args.input_sha256:
        parser.error("Input manifest differs from the frozen digest")
    cases = Input.model_validate_json(data)
    raster = RasterRecords(args.ocr_model_dir) if args.ocr_model_dir else None
    alternate = args.qwen8b_weights is not None
    model = ai_local.artifacts()
    vision = VisionRecords(args.vision_model_dir, model) if args.vision_model_dir else None
    if alternate:
        model = _alternate_artifacts(model, args.qwen8b_weights)

    def complete(prompt: bytes, schema: str, event: Event) -> bytes:
        return _infer(model, prompt, schema, event, alternate)

    rows = run(cases, args.source_dir, raster, complete, vision)
    report = {
        "version": VERSION,
        "input_sha256": digest,
        "selector_weights_sha256": QWEN8B_SHA256 if alternate else ai_local.WEIGHTS_SHA256,
        "pdf_parser_version": pymupdf.VersionBind,
        "raster": {"dpi": DPI, "artifacts": ARTIFACTS, "packages": PACKAGES} if raster else None,
        "vision": {"revision": VISION_REVISION, "artifacts": VISION_WEIGHTS} if vision else None,
        "rows": rows,
    }
    with args.report.open("x") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
        output.write("\n")


if __name__ == "__main__":
    main()
