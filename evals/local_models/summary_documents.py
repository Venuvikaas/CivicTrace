"""Materialize the extended synthetic source set as native and raster PDFs."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pymupdf

from evals.local_models.summary_dev import DATASET


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    rows = json.loads(DATASET.with_name("summary-dev-v2.json").read_bytes())
    options.output.mkdir()
    manifest = []
    for case in rows:
        scanned = case.get("input_kind") == "simulated_scan_transcription"
        for index, (source, transcript) in enumerate(case["evidence"]):
            path = options.output / f"{case['id']}-{index + 1}.pdf"
            plain = re.sub(r"\[[^\]]+\]", "", transcript).strip() if scanned else transcript
            with pymupdf.open() as document:
                page = document.new_page(width=612, height=792)
                page.insert_text((45, 53), "CivicTrace synthetic public-works record", fontsize=16)
                page.insert_text((45, 85), source, fontsize=11)
                page.draw_line((45, 98), (565, 98), color=(0.35, 0.35, 0.35))
                page.insert_textbox(pymupdf.Rect(45, 118, 565, 720), plain, fontsize=12)
                if scanned:
                    page.draw_rect(
                        pymupdf.Rect(43, 115, 110 if plain else 560, 132),
                        fill=(0.5, 0.5, 0.5),
                        fill_opacity=0.4,
                    )
                    pixels = page.get_pixmap(dpi=85, colorspace=pymupdf.csGRAY)
                    with pymupdf.open() as raster:
                        raster.new_page(width=612, height=792).insert_image(
                            page.rect, pixmap=pixels
                        )
                        raster.save(path)
                else:
                    document.save(path)
            manifest.append(
                {"case": case["id"], "label": source, "file": path.name, "raster": scanned}
            )
    (options.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
