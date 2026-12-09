"""Conservative source layout binding when a document has no closed grid."""

from __future__ import annotations

import re
from typing import Any, Literal

import pymupdf

from evals.local_models.record_summary import BindingError, Box, _inside, normalize, valid_box
from evals.local_models.source_records import (
    _LIST_ITEM,
    Clip,
    Grid,
    SourceRecord,
    _intersects,
    _span,
    _value_like,
    check_record,
    prose_records,
    table_records,
)

type Line = tuple[Box, str]
_MONTH_DATE = re.compile(
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December) "
    r"\d{1,2},? \d{4}",
    re.I,
)
_AMOUNT_ACTION = re.compile(r"(?:ADD|DEDUCT|LESS|PLUS|MINUS) (.+)", re.I)
_FIELD_UNIT = re.compile(r"(?:\d+ ?)?(?:calendar|business|working) days?", re.I)


def _printed_value(text: str) -> bool:
    action = _AMOUNT_ACTION.fullmatch(text)
    raw = action[1] if action else text
    return (
        _value_like(raw)
        or bool(_MONTH_DATE.fullmatch(raw))
        or bool(_FIELD_UNIT.fullmatch(raw))
        or raw.casefold() in {"unchanged", "no change", "not applicable", "n/a"}
    )


def _rows(regions: list[Line]) -> list[list[Line]]:
    rows: list[list[Line]] = []
    for region in sorted(regions, key=lambda item: (item[0][1], item[0][0])):
        box, _ = region
        if rows:
            top = max(item[0][1] for item in rows[-1])
            bottom = min(item[0][3] for item in rows[-1])
            overlap = min(bottom, box[3]) - max(top, box[1])
            if overlap >= min(bottom - top, box[3] - box[1]) * 0.45 and overlap > 0:
                rows[-1].append(region)
                continue
        rows.append([region])
    return [sorted(row, key=lambda item: item[0][0]) for row in rows]


def _form_records(clip: Clip, rows: list[list[Line]]) -> list[SourceRecord]:
    candidates: list[tuple[int, list[Line]]] = []
    for index, row in enumerate(rows):
        if len(row) != 2:
            continue
        (label, label_text), (value, text) = row
        if not (
            _printed_value(text)
            and not _printed_value(label_text)
            and any(char.isalpha() for char in label_text)
            and value[0] - label[2] >= 8
        ):
            continue
        labels = [row[0]]
        if index > 0 and len(rows[index - 1]) == 1:
            prev_box, prev_text = rows[index - 1][0]
            if (
                not _printed_value(prev_text)
                and not prev_text.endswith((".", "?", "!", ":"))
                and label[1] - prev_box[3] <= 8
                and (abs(prev_box[0] - label[0]) <= 5 or abs(prev_box[2] - label[2]) <= 5)
                and prev_box[2] < value[0]
            ):
                labels.insert(0, rows[index - 1][0])
        candidates.append((index, [*labels, row[-1]]))
    results = []
    for index, lines in candidates:
        value = lines[-1][0]
        # Require repeated visual alignment of the value column. A number at
        # the end of a nearby prose sentence cannot establish a field by itself.
        if any(
            0 < abs(index - other_index) <= 4
            and lines[0][0][0] < other[-1][0][0]
            and min(abs(value[0] - other[-1][0][0]), abs(value[2] - other[-1][0][2])) <= 8
            for other_index, other in candidates
        ):
            record = _make(clip, "field", lines)
            if record is not None:
                results.append(record)
    return results


def _make(clip: Clip, kind: Literal["cell", "field"], lines: list[Line]) -> SourceRecord | None:
    try:
        fragments = tuple(clip.fragment(box, text) for box, text in lines)
        record = SourceRecord(kind, fragments)
        check_record(record)
    except BindingError:
        return None
    return record


def _data_row(row: list[Line]) -> bool:
    return (
        len(row) >= 3
        and not _printed_value(row[0][1])
        and any(character.isalpha() for character in row[0][1])
        and all(_printed_value(text) for _, text in row[1:])
        and all(left[0][2] + 4 < right[0][0] for left, right in zip(row, row[1:], strict=False))
    )


def _table_records(clip: Clip, rows: list[list[Line]]) -> list[SourceRecord]:
    records = []
    first = 0
    while first < len(rows):
        lead = rows[first]
        if not _data_row(lead):
            first += 1
            continue
        stop = first + 1
        while stop < len(rows) and _compatible_row(lead, rows[stop]):
            stop += 1
        if stop - first >= 2:
            records.extend(_table_run(clip, rows, first, stop))
        first = stop
    return records


def _compatible_row(first: list[Line], other: list[Line]) -> bool:
    return (
        len(first) == len(other)
        and _data_row(other)
        and all(
            min(abs(left[0][0] - right[0][0]), abs(left[0][2] - right[0][2])) <= 12
            for left, right in zip(first, other, strict=True)
        )
    )


def _table_run(clip: Clip, rows: list[list[Line]], first: int, stop: int) -> list[SourceRecord]:
    data = rows[first:stop]
    count = len(data[0])
    bands = [_span(row[col][0] for row in data) for col in range(count)]
    if any(before[2] >= after[0] for before, after in zip(bands, bands[1:], strict=False)):
        return []
    headers: list[list[Line]] = []
    top = min(box[1] for box, _ in data[0])
    for prev in reversed(rows[max(0, first - 4) : first]):
        if (
            _data_row(prev)
            or top - max(box[3] for box, _ in prev) > 20
            or any(_printed_value(text) for _, text in prev)
        ):
            break
        headers.insert(0, prev)
        top = min(box[1] for box, _ in prev)
    header_lines = [line for header in headers for line in header]
    gaps = list(zip(bands, bands[1:], strict=False))
    hypotheses = []
    for bias in (0.0, 0.2, 0.5, 0.8, 1.0):
        left = [clip.box[0]] + [
            before[2] + (after[0] - before[2]) * (0.5 if col == 0 else bias)
            for col, (before, after) in enumerate(gaps)
        ]
        right = [*left[1:], clip.box[2]]
        mapped = [
            [line for line in header_lines if lo <= line[0][0] < line[0][2] <= hi]
            for lo, hi in zip(left, right, strict=True)
        ]
        score = (sum(bool(column) for column in mapped[1:]), sum(map(len, mapped[1:])))
        hypotheses.append((score, mapped, right))
    quality = max(score for score, _, _ in hypotheses)
    winners = [(mapped, right) for score, mapped, right in hypotheses if score == quality]
    mapped, right = winners[0]
    if quality[0] < 2 or any(other != mapped for other, _ in winners[1:]):
        return []
    # A spanning higher-level heading must travel with its children. A
    # crossing line at the leaf level may instead mean the inferred lanes are wrong.
    mapped_boxes = {box for column in mapped for box, _ in column}
    for line in header_lines:
        box, _ = line
        if box in mapped_boxes:
            continue
        affected = [
            index
            for index, (lo, hi) in enumerate(zip([clip.box[0], *right[:-1]], right, strict=True))
            if index and box[0] < hi and box[2] > lo and mapped[index]
        ]
        if not affected:
            continue
        children = [_span(child for child, _ in mapped[index]) for index in affected]
        if len(children) < 2 or any(
            box[3] > child[1] + 1 or box[0] > child[0] or box[2] < child[2] for child in children
        ):
            return []
        for index in affected:
            mapped[index].insert(0, line)
    results = []
    for index, row in enumerate(data, first):
        label = [row[0]]
        if index + 1 == stop and stop < len(rows) and len(rows[stop]) == 1:
            following = rows[stop][0]
            if (
                following[0][2] < right[0]
                and following[0][1] - row[0][0][3] <= 8
                and following[1].startswith("(")
            ):
                label.append(following)
        for col, value in enumerate(row[1:], 1):
            if mapped[col]:
                record = _make(clip, "cell", [*label, *mapped[col], value])
                if record is not None:
                    results.append(record)
    return results


def aligned_records(clip: Clip, regions: list[Line]) -> list[SourceRecord]:
    rows = _rows(regions)
    return [*_table_records(clip, rows), *_form_records(clip, rows)]


def _rect_box(rect: Any) -> Box:
    return float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])


def native_records(page: Any, clip: Clip) -> list[SourceRecord]:
    crop = pymupdf.Rect(clip.box)  # type: ignore[no-untyped-call]

    def read(box: Box) -> str:
        return normalize(page.get_text("text", clip=pymupdf.Rect(box), sort=True))  # type: ignore[no-untyped-call]

    tables = []
    grids = []
    for table in page.find_tables(clip=crop).tables:
        box = _rect_box(table.bbox)
        if not valid_box(box) or not _inside(box, clip.box):
            continue
        rows = tuple(
            tuple(sorted({_rect_box(cell) for cell in row.cells if cell})) for row in table.rows
        )
        tables.append(box)
        grids.append(Grid(box, rows, read))
    text_regions = []
    lines = []
    for block in page.get_text("dict", clip=crop, flags=pymupdf.TEXTFLAGS_TEXT, sort=True)[
        "blocks"
    ]:
        parts: list[list[Box]] = []
        current: list[Box] = []
        for line in block.get("lines", []):
            box = _rect_box(pymupdf.Rect(line["bbox"]) & crop)  # type: ignore[no-untyped-call]
            if not valid_box(box):
                continue
            line_text = read(box)
            if _LIST_ITEM.match(line_text) and current:
                parts.append(current)
                current = []
            current.append(box)
            for span in line["spans"]:
                span_box = _rect_box(pymupdf.Rect(span["bbox"]) & crop)  # type: ignore[no-untyped-call]
                if valid_box(span_box) and not any(
                    _intersects(span_box, table) for table in tables
                ):
                    text = read(span_box)
                    if text:
                        lines.append((span_box, text))
        if current:
            parts.append(current)
        for part in parts:
            box = _span(part)
            text_regions.append((box, read(box)))
    aligned = aligned_records(clip, lines)
    return [
        *(fact for grid in grids for fact in table_records(clip, grid)),
        *aligned,
        *(
            record
            for record in prose_records(clip, text_regions, tables)
            if not _printed_value(record.text)
        ),
    ]
