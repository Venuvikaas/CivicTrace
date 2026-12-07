"""Verify the public-record packet and measure extraction on selected PDF pages."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pymupdf

HERE = Path(__file__).parent
SOURCES = HERE / "public-records-sources-v1.json"
CASES = HERE / "summary-dev-public-v1.json"
CLIPS = HERE / "public-records-clips-v1.json"
PROBES = HERE / "public-records-extraction-v1.json"


def verify_sources(directory: Path) -> dict[str, dict[str, Any]]:
    manifest = json.loads(SOURCES.read_bytes())
    verified: dict[str, dict[str, Any]] = {}
    for name, source in manifest.items():
        wanted = source.get("sha256")
        if not wanted:
            continue
        path = directory / name
        with path.open("rb") as document:
            actual = hashlib.file_digest(document, "sha256").hexdigest()
        if actual != wanted:
            raise ValueError(f"{name}: SHA-256 differs from the frozen source")
        if path.suffix == ".pdf":
            with pymupdf.open(path) as pdf:  # type: ignore[no-untyped-call]
                verified[name] = {"sha256": actual, "pages": len(pdf)}
        else:
            verified[name] = {"sha256": actual}
    for case in json.loads(CASES.read_bytes()):
        if len(case["source_refs"]) != len(case["evidence"]):
            raise ValueError(f"{case['id']}: each excerpt must have a source locator")
        for reference in case["source_refs"]:
            file = reference["file"]
            locator = reference["locator"]
            source = verified[file]
            if "pages" in source and not (type(locator) is int and 1 <= locator <= source["pages"]):
                raise ValueError(f"{case['id']}: invalid PDF page {locator}")
            if "pages" not in source and (not isinstance(locator, str) or not locator.strip()):
                raise ValueError(f"{case['id']}: missing HTML section locator")
    return verified


def ocr_page(
    page: pymupdf.Page, binary: Path, rotation: int = 0, clip: pymupdf.Rect | None = None
) -> str:
    zoom = 300 / 72
    png: bytes = page.get_pixmap(  # type: ignore[no-untyped-call]
        matrix=pymupdf.Matrix(zoom, zoom).prerotate(rotation),  # type: ignore[no-untyped-call]
        colorspace=pymupdf.csGRAY,
        alpha=False,
        clip=clip,
    ).tobytes("png")
    return subprocess.run(  # noqa: S603 -- explicit local binary, no shell or remote service
        [str(binary), "stdin", "stdout", "--psm", "11", "-l", "eng"],
        check=True,
        input=png,
        capture_output=True,
        timeout=45,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    ).stdout.decode()


def extracted_cases(directory: Path, binary: Path) -> list[dict[str, Any]]:
    """Replace reference notes with text read from the same PDF regions."""
    clips = json.loads(CLIPS.read_bytes())
    cases = []
    for case in json.loads(CASES.read_bytes()):
        selection = clips.get(case["id"])
        if selection is None:
            continue
        evidence = []
        for source, clip_spec in zip(case["source_refs"], selection, strict=True):
            with pymupdf.open(directory / source["file"]) as pdf:  # type: ignore[no-untyped-call]
                page = pdf[source["locator"] - 1]
                clip = pymupdf.Rect(*clip_spec["clip"])  # type: ignore[no-untyped-call]
                if clip.is_empty or not page.rect.contains(clip):
                    raise ValueError(f"{case['id']}: invalid PDF crop")
                if clip_spec.get("ocr"):
                    excerpt = ocr_page(page, binary, clip=clip)
                else:
                    excerpt = page.get_text(clip=clip, sort=True)
            evidence.append([source["label"], " ".join(excerpt.split())])
        cases.append({**case, "evidence": evidence})
    if len(cases) != len(clips):
        raise ValueError("PDF crop inventory contains an unknown case")
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--tesseract", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    binary = args.tesseract.resolve(strict=True)
    if args.report.exists():
        parser.error("--report must be a new file")
    verified = verify_sources(args.source_dir)
    probes = []
    for spec in json.loads(PROBES.read_bytes()):
        with pymupdf.open(args.source_dir / spec["file"]) as pdf:  # type: ignore[no-untyped-call]
            page = pdf[spec["page"] - 1]
            native = " ".join(page.get_text(sort=True).split())
            ocr = " ".join(ocr_page(page, binary, spec.get("rotation", 0)).split())
        probes.append(
            {
                "file": spec["file"],
                "page": spec["page"],
                "rotation": spec.get("rotation", 0),
                "native_characters": len(native),
                "ocr_characters": len(ocr),
                "fields": [
                    {
                        "id": name,
                        "native": bool(re.search(pattern, native, re.I)),
                        "ocr": bool(re.search(pattern, ocr, re.I)),
                    }
                    for name, pattern in spec["fields"]
                ],
            }
        )
    version = subprocess.run(  # noqa: S603 -- explicit local binary
        [str(binary), "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    ).stdout.splitlines()[0]
    report = {
        "sources": verified,
        "ocr": version,
        "pymupdf": pymupdf.VersionBind,
        "ocr_dpi": 300,
        "ocr_psm": 11,
        "ocr_language": "eng",
        "probes": probes,
    }
    with args.report.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")


if __name__ == "__main__":
    main()
