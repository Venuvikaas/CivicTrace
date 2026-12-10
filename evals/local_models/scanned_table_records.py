"""Bind repeated scanned price columns to their independently located headings."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from statistics import median

from evals.local_models.record_summary import BindingError, Box, _inside, normalize
from evals.local_models.source_records import (
    Clip,
    SourceRecord,
    _intersects,
    _span,
    _value_like,
    check_record,
)

type Reading = tuple[Box, str, float]
type Lane = tuple[float, float]
_MONEY_LEAF = re.compile(
    r"^(?:unit (?:price|cost|rate)|amount|(?:total|extended)(?: (?:bid|price|cost|amount))?)$",
    re.I,
)
_RATE_LEAF = re.compile(r"^unit (?:price|cost|rate)$", re.I)
_QUANTITY = re.compile(r"\b(?:qty|quantit(?:y|ies))\b", re.I)
_METADATA = re.compile(
    r"\b(?:bid bond|bid tab(?:ulation)?|page \d|license|telephone|tax id|project no|"
    r"proposal number|mailing address|bid security)\b",
    re.I,
)
_ADDRESS = re.compile(
    r"^(?:\d+\s+.*\b(?:ave(?:nue)?|st(?:reet)?|rd|road|dr(?:ive)?|blvd|boulevard|"
    r"way|lane|ln|court|ct|parkway|pkwy)\.?|.*\b[A-Z]{2}\.?\s+\d{5}(?:-\d{4})?)$",
    re.I,
)
_UNIT = re.compile(r"^(?:[A-Z]{1,5}(?: [A-Z]{1,5})?|m[²³]?|ft[²³]?)$", re.I)
_CURRENCY = {"$", "€", "£"}


def _x_inside(box: Box, lane: Lane) -> bool:
    return lane[0] <= box[0] < box[2] <= lane[1]


def _canonical(text: str) -> str:
    return normalize(text).casefold().strip(".: ")


def _mid(box: Box, axis: int) -> float:
    return (box[axis] + box[axis + 2]) / 2


def _group_head(
    lines: Sequence[Reading],
    bounds: Lane,
    leaf_y: float,
    row_height: float,
    minimum: float,
) -> Reading | None:
    center = sum(bounds) / 2
    width = bounds[1] - bounds[0]
    candidates = []
    for box, text, score in lines:
        if (
            0 <= leaf_y - box[3] <= 7 * row_height
            and abs(_mid(box, 0) - center) <= width / 4
            and sum(char.isalpha() for char in text) >= 4
            and not _ADDRESS.fullmatch(text)
            and not _METADATA.search(text)
            and not _MONEY_LEAF.fullmatch(_canonical(text))
        ):
            if score < minimum or not _x_inside(box, bounds):
                return None
            candidates.append((box, text, score))
    if len(candidates) != 1:
        return None
    return candidates[0]


def _leaf_paths(
    lanes: list[Lane],
    lines: Sequence[Reading],
    minimum: float,
    height: float,
    body_top: float,
) -> dict[int, Reading]:
    monetary = [
        reading
        for reading in lines
        if reading[2] >= minimum
        and _MONEY_LEAF.fullmatch(_canonical(reading[1]))
        and 0 <= body_top - _mid(reading[0], 1) <= 3 * height
    ]
    if not monetary:
        return {}
    baseline = median(_mid(box, 1) for box, _, _ in monetary)
    result = {}
    for index, lane in enumerate(lanes):
        eligible = [
            item
            for item in monetary
            if _x_inside(item[0], lane) and abs(_mid(item[0], 1) - baseline) <= height * 0.35
        ]
        if len(eligible) == 1:
            result[index] = eligible[0]
    return result


def _slot_parts(lines: Sequence[Reading], box: Box, minimum: float) -> list[Reading] | None:
    found = []
    for reading in lines:
        bounds, _, score = reading
        if _intersects(bounds, box):
            if not _inside(bounds, box) or score < minimum:
                return None
            found.append(reading)
    return sorted(found, key=lambda reading: reading[0][0])


def _money(parts: list[Reading]) -> list[Reading]:
    values = [item for item in parts if _value_like(item[1])]
    if len(values) != 1:
        return []
    if len(parts) == 1:
        return values
    if (
        len(parts) == 2
        and parts[0][1] in _CURRENCY
        and parts[1] == values[0]
        and not any(symbol in parts[1][1] for symbol in _CURRENCY)
    ):
        return parts
    return []


def _render(
    clip: Clip, labels: Sequence[Reading], values: Sequence[Reading]
) -> SourceRecord | None:
    try:
        fragments = [clip.fragment(box, text) for box, text, _ in labels]
        if len(values) == 2 and values[0][1] in _CURRENCY:
            box = _span(item[0] for item in values)
            fragments.append(clip.fragment(box, " ".join(text for _, text, _ in values)))
            value_parts = 1
        else:
            fragments.extend(clip.fragment(box, text) for box, text, _ in values)
            value_parts = len(values)
        record = SourceRecord("cell", tuple(fragments), value_parts)
        check_record(record)
    except BindingError:
        return None
    return record


def grouped_scan_records(
    clip: Clip,
    rows: tuple[tuple[Box, ...], ...],
    lines: Sequence[Reading],
    minimum: float,
) -> list[SourceRecord] | None:
    """Return None for a different layout, or owned records for grouped price columns."""
    nonempty = [row for row in rows if row]
    counts = [len(row) for row in nonempty]
    if not counts:
        return None
    occurrences = Counter((box[0], box[2]) for row in nonempty for box in row)
    lanes = sorted(lane for lane, count in occurrences.items() if count >= 2)
    if len(lanes) < 6 or any(a[1] > b[0] for a, b in zip(lanes, lanes[1:], strict=False)):
        return None
    height = median(row[0][3] - row[0][1] for row in nonempty)
    start = next((i for i, count in enumerate(counts) if count >= max(6, median(counts) - 1)), None)
    if start is None or len(nonempty) - start < 2:
        return None
    body_top = nonempty[start][0][1]
    leaves = _leaf_paths(lanes, lines, minimum, height, body_top)
    pairs = [
        (index, index + 1)
        for index, (_, text, _) in leaves.items()
        if _RATE_LEAF.fullmatch(_canonical(text))
        and index + 1 in leaves
        and not _RATE_LEAF.fullmatch(_canonical(leaves[index + 1][1]))
        and lanes[index][1] == lanes[index + 1][0]
    ]
    if len(pairs) < 2:
        return (
            []
            if len(leaves) >= 3
            and any(
                count > 1
                for count in Counter(_canonical(text) for _, text, _ in leaves.values()).values()
            )
            else None
        )
    first_price = pairs[0][0]
    if any(left[1] + 1 != right[0] for left, right in zip(pairs, pairs[1:], strict=False)):
        return []
    leaf_top = min(reading[0][1] for reading in leaves.values())
    groups = [
        _group_head(lines, (lanes[left][0], lanes[right][1]), leaf_top, height, minimum)
        for left, right in pairs
    ]
    names = Counter(_canonical(item[1]) for item in groups if item)
    paths = {
        col: (group, leaves[col])
        for pair, group in zip(pairs, groups, strict=True)
        if group is not None and names[_canonical(group[1])] == 1
        for col in pair
    }
    quantities = [
        item
        for item in lines
        if item[2] >= minimum
        and _QUANTITY.search(item[1])
        and 0 <= body_top - _mid(item[0], 1) <= 2 * height
    ]
    quantity = quantities[0] if len(quantities) == 1 and first_price >= 3 else None
    if quantity and not _x_inside(
        quantity[0], (lanes[first_price - 2][0], lanes[first_price - 1][1])
    ):
        quantity = None
    # OCR boxes can descend slightly across the baseline rule. Authenticated
    # body indices use the center; actual cell assignment still checks containment.
    body_lines = [item for item in lines if _mid(item[0], 1) >= body_top]
    records = []
    prefix_lanes = lanes[:first_price]
    widths = [right - left for left, right in prefix_lanes]
    if len(widths) < 2 or widths.count(max(widths)) != 1:
        return []
    description_index = widths.index(max(widths))
    for row in nonempty[start:]:
        top, bottom = row[0][1], row[0][3]
        physical = {(box[0], box[2]) for box in row}
        if prefix_lanes[description_index] not in physical:
            continue
        prefix = [
            _slot_parts(body_lines, (lane[0], top, lane[1], bottom), minimum)
            if lane in physical
            else None
            for lane in prefix_lanes
        ]
        description = prefix[description_index]
        ids = [
            item
            for parts in prefix[:description_index]
            if parts
            for item in parts
            if item[1].replace(".", "").replace("-", "").isalnum()
        ]
        if (
            not ids
            or not description
            or not any(sum(ch.isalpha() for ch in text) >= 3 for _, text, _ in description)
        ):
            continue
        anchors = [*ids, *description]
        for index, path in paths.items():
            lane = lanes[index]
            if lane not in physical:
                continue
            price_parts = _slot_parts(body_lines, (lane[0], top, lane[1], bottom), minimum)
            if price_parts and (amount := _money(price_parts)):
                item = _render(clip, (*anchors, *path), amount)
                if item is not None:
                    records.append(item)
        if quantity:
            unit, value = prefix[-2:]
            if (
                unit
                and value
                and len(unit) == len(value) == 1
                and _UNIT.fullmatch(unit[0][1])
                and _value_like(value[0][1])
                and unit[0] not in anchors
                and value[0] not in anchors
            ):
                item = _render(clip, (*anchors, quantity), (*value, *unit))
                if item is not None:
                    records.append(item)
    return records
