"""Bind repeated scanned price columns to their independently located headings."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from itertools import combinations
from statistics import median

from civictrace.evidence.record_summary import BindingError, Box, _inside, normalize
from civictrace.evidence.source_records import (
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


_NUMBERED_PRICE = re.compile(
    r"^(?:bid\s+)?(?:unit\s+(?:price|cost|rate)|(?:total|extended)\s+(?:bid|price|cost|amount)|amount)\s+(\d{1,2})$",
    re.I,
)
_ITEM_HEADING = re.compile(r"^item\s*(?:#|no\.?|number)$", re.I)


def _numbered_heads(
    lines: Sequence[Reading], minimum: float
) -> tuple[list[tuple[Reading, Reading]], float] | None:
    numbered: list[tuple[int, Reading]] = []
    for line in lines:
        match = _NUMBERED_PRICE.fullmatch(normalize(line[1]))
        if match and line[2] >= minimum:
            numbered.append((int(match[1]), line))
    numbered.sort(key=lambda item: item[1][0][0])
    if len(numbered) < 4 or len(numbered) % 2:
        return None
    options: list[tuple[int, Reading, Reading]] = []
    for (first_id, rate), (second_id, total) in zip(numbered[::2], numbered[1::2], strict=True):
        rate_text, total_text = (normalize(item[1]).casefold() for item in (rate, total))
        if (
            first_id != second_id
            or (options and first_id != options[-1][0] + 1)
            or re.search(r"\bunit\b", rate_text) is None
            or re.search(r"\bunit\b", total_text) is not None
            or rate[0][2] >= total[0][0]
        ):
            return None
        options.append((first_id, rate, total))
    boxes = [line[0] for _, line in numbered]
    if any(a[2] >= b[0] for a, b in zip(boxes, boxes[1:], strict=False)):
        return None
    centers = [(_mid(box, 0), _mid(box, 1)) for box in boxes]
    slope = median((y2 - y1) / (x2 - x1) for (x1, y1), (x2, y2) in combinations(centers, 2))
    heights = [box[3] - box[1] for _, (box, _, _) in numbered]
    levels = [y - slope * x for x, y in centers]
    if abs(slope) > 0.035 or max(levels) - min(levels) > median(heights) / 2:
        return None
    return [(rate, total) for _, rate, total in options], slope


def _level_reading(reading: Reading, slope: float, origin: float) -> Reading:
    box, text, score = reading
    offset = slope * (_mid(box, 0) - origin)
    return (box[0], box[1] - offset, box[2], box[3] - offset), text, score


def _numbered_anchors(
    lines: Sequence[Reading],
    item: Reading,
    description: Reading,
    top: float,
    minimum: float,
) -> list[tuple[Reading, Reading]]:
    item_width = item[0][2] - item[0][0]
    desc_center = _mid(description[0], 0)
    desc_left = (item[0][2] + description[0][0]) / 2
    anchors: list[tuple[Reading, Reading]] = []
    for line in lines:
        box, raw, score = line
        text = normalize(raw)
        if (
            box[1] < top
            or score < minimum
            or not re.fullmatch(r"\d{1,4}[.]?", text)
            or abs(_mid(box, 0) - _mid(item[0], 0)) > item_width / 2
        ):
            continue
        height = box[3] - box[1]
        desc = [
            other
            for other in lines
            if other[2] >= minimum
            and other[0][0] >= desc_left
            and other[0][0] <= desc_center <= other[0][2]
            and abs(_mid(other[0], 1) - _mid(box, 1)) <= height * 0.6
            and sum(ch.isalpha() for ch in other[1]) >= 3
        ]
        if len(desc) == 1:
            anchors.append((line, desc[0]))
    anchors.sort(key=lambda pair: _mid(pair[0][0], 1))
    return anchors


def _open_cut(ink: Sequence[Reading], corridor: Lane) -> float | None:
    # Find an empty vertical cut between adjacent printed headings and
    # outside every ink box in this row. Keep separate cuts for each row.
    left, right = corridor
    gaps = []
    for box, _, _ in ink:
        if box[2] <= left or box[0] >= right:
            continue
        if box[0] > left:
            gaps.append((left, box[0]))
        left = max(left, box[2])
    if left < right:
        gaps.append((left, right))
    if not gaps:
        return None
    start, end = max(gaps, key=lambda gap: gap[1] - gap[0])
    return (start + end) / 2


def borderless_scan_records(
    clip: Clip, lines: Sequence[Reading], minimum: float
) -> tuple[Box, list[SourceRecord]] | None:
    """Use explicitly numbered bidder columns and repeated item baselines."""
    numbered = _numbered_heads(lines, minimum)
    if numbered is None:
        return None
    pairs, slope = numbered
    origin = clip.box[0]
    # OCR boxes stay in their original coordinate system for all citations.
    level_to_original = {_level_reading(line, slope, origin): line for line in lines}
    all_leaves = [_level_reading(leaf, slope, origin) for pair in pairs for leaf in pair]
    lines = tuple(level_to_original)
    price_top = min(leaf[0][1] for leaf in all_leaves)
    price_bottom = max(leaf[0][3] for leaf in all_leaves)
    height = median(leaf[0][3] - leaf[0][1] for leaf in all_leaves)
    heads = [
        it
        for it in lines
        if it[2] >= minimum
        and it[0][2] < all_leaves[0][0][0]
        and price_top <= _mid(it[0], 1) <= price_bottom
    ]
    items = [it for it in heads if _ITEM_HEADING.fullmatch(normalize(it[1]))]
    descriptions = [it for it in heads if _canonical(it[1]) in {"description", "item description"}]
    if len(items) != 1 or len(descriptions) != 1:
        return None
    item, description = items[0], descriptions[0]
    description_left = (item[0][2] + description[0][0]) / 2
    following_heads = [
        head[0][0]
        for head in heads
        if head[0][0] > description[0][2]
        and (_QUANTITY.fullmatch(_canonical(head[1])) or _canonical(head[1]) == "unit")
    ]
    anchors = _numbered_anchors(lines, item, description, price_bottom, minimum)
    if len(anchors) < 3:
        return None

    def ordinal(pair: tuple[Reading, Reading]) -> int:
        return int(normalize(pair[0][1]).rstrip("."))

    centers = [_mid(key[0], 1) for key, _ in anchors]
    gaps = [right - left for left, right in zip(centers, centers[1:], strict=False)]
    gap = median(gaps)
    if gap <= height or any(
        ordinal(right) != ordinal(left) + 1 or not gap * 0.7 <= distance <= gap * 1.4
        for left, right, distance in zip(anchors, anchors[1:], gaps, strict=False)
    ):
        return None
    first = all_leaves[0][0]
    last = all_leaves[-1][0]
    left_reach = min(first[2] - first[0], all_leaves[1][0][0] - first[0]) / 2
    right_reach = min(last[2] - last[0], last[2] - all_leaves[-2][0][2]) / 2
    corridors = [
        (max(clip.box[0], first[0] - left_reach), first[0]),
        *((a[0][2], b[0][0]) for a, b in zip(all_leaves, all_leaves[1:], strict=False)),
        (last[2], min(clip.box[2], last[2] + right_reach)),
    ]
    description_right = (
        (description[0][2] + min(following_heads)) / 2 if following_heads else corridors[0][0]
    )
    body_edges = [
        max(price_bottom, centers[0] - gap / 2),
        *((left + right) / 2 for left, right in zip(centers, centers[1:], strict=False)),
        centers[-1] + gap / 2,
    ]
    left = min(item[0][0], *(key[0][0] for key, _ in anchors))
    right = corridors[-1][1]
    offsets = [slope * (x - origin) for x in (left, right)]
    region: Box = (
        left,
        max(clip.box[1], price_top - 7 * height + min(offsets)),
        right,
        min(clip.box[3], body_edges[-1] + max(offsets)),
    )
    if not _inside(region, clip.box):
        return None
    header_edges = [(left + right) / 2 for left, right in corridors]
    groups = [
        _group_head(lines, (header_edges[i], header_edges[i + 2]), price_top, height, minimum)
        for i in range(0, len(pairs) * 2, 2)
    ]
    names = Counter(_canonical(group[1]) for group in groups if group)
    # An OCR box at the crop edge may be only the visible suffix of a heading.
    safe_heading_bounds: Box = (clip.box[0] + 1, clip.box[1] + 1, clip.box[2] - 1, clip.box[3] - 1)
    records = []
    for row_index, (key, desc) in enumerate(anchors):
        top, bottom = body_edges[row_index : row_index + 2]
        if key[0][1] < top or key[0][3] > bottom or desc[0][1] < top or desc[0][3] > bottom:
            continue
        ink = sorted(
            (line for line in lines if line[0][1] < bottom and line[0][3] > top),
            key=lambda line: line[0][0],
        )
        desc_lane = description_left, top, description_right, bottom
        if any(line != desc and _intersects(line[0], desc_lane) for line in ink):
            continue
        cuts = [_open_cut(ink, corridor) for corridor in corridors]
        for index, leaf in enumerate(all_leaves):
            group = groups[index // 2]
            left_cut, right_cut = cuts[index : index + 2]
            if (
                group is None
                or names[_canonical(group[1])] != 1
                or not _inside(level_to_original[group][0], safe_heading_bounds)
                or left_cut is None
                or right_cut is None
            ):
                continue
            value_box = left_cut, top, right_cut, bottom
            reading = _slot_parts(lines, value_box, minimum)
            if reading and (amount := _money(reading)):
                # The whitespace cut alone cannot assign a number floating
                # between two columns. The amount needs its own leaf anchor.
                if not leaf[0][0] <= _mid(amount[-1][0], 0) <= leaf[0][2]:
                    continue
                record = _render(
                    clip,
                    [level_to_original[line] for line in (key, desc, group, leaf)],
                    [level_to_original[line] for line in amount],
                )
                if record is not None:
                    records.append(record)
    return region, records
