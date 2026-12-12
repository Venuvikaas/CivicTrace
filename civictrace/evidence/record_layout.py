"""Conservative source layout binding when a document has no closed grid."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Literal

import pymupdf

from civictrace.evidence.record_summary import BindingError, Box, _inside, normalize, valid_box
from civictrace.evidence.source_records import (
    _CONTINUATION,
    _LIST_ITEM,
    _REFERENTIAL_SUBJECT,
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
from civictrace.evidence.structured_summary import _source_ranges

type Line = tuple[Box, str]
_MONTH_DATE = re.compile(
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December) "
    r"\d{1,2},? \d{4}",
    re.I,
)
_AMOUNT_ACTION = re.compile(r"(?:ADD|DEDUCT|LESS|PLUS|MINUS) (.+)", re.I)
_FIELD_UNIT = re.compile(r"\d+ ?(?:calendar|business|working) days?", re.I)
_DAY_UNIT = re.compile(r"(?:calendar|business|working) days?", re.I)
_CELL_UNITS = frozenset(
    "ea each lf sf sy cy ft in m m² m³ kg lb lbs gal l liter ton tons tonne hr hrs "
    "hour hours day days ls lump sum unit units".split()
)
_AMOUNT_MARKERS = frozenset({"$", "€", "£", "-", "−", "–", "+", "(", ")"})
_ACCOUNTING_VALUE = re.compile(r"\(?[+−–-]?\d[\d,]*\.\d{2}\)?")
_NUMBERED_FIELD = re.compile(r"^(?P<index>[0-9]{1,3})[.)]\s+\D")
_CURRENCY = frozenset({"$", "€", "£"})
_UNIT_HEADER = re.compile(r"^(?:units?|uom|unit of measure)$", re.I)
_QUANTITY_HEADER = re.compile(r"\b(?:qty|quantity|quantities)\b", re.I)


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
            clear_lane = all(
                min(box[2], other[2]) - max(box[0], other[0])
                <= min(box[2] - box[0], other[2] - other[0]) * 0.1
                for other, _ in rows[-1]
            )
            if clear_lane and overlap >= min(bottom - top, box[3] - box[1]) * 0.45 and overlap > 0:
                rows[-1].append(region)
                continue
        rows.append([region])
    return [sorted(row, key=lambda item: item[0][0]) for row in rows]


def _joined(lines: list[Line]) -> Line:
    return _span(box for box, _ in lines), " ".join(text for _, text in lines)


def _form_values(row: list[Line], currency_lane: bool = False) -> list[Line]:
    # Join visibly adjacent printing tokens as one amount or measurement.
    result: list[Line] = []
    index = 0
    while index < len(row):
        box, text = row[index]
        if index + 1 < len(row):
            following = row[index + 1]
            gap = following[0][0] - box[2]
            money = currency_lane and index == 1 and text in _CURRENCY
            sign = text in _AMOUNT_MARKERS and _value_like(following[1])
            unit = _value_like(text) and _DAY_UNIT.fullmatch(following[1])
            if 0 <= gap and (money and gap <= 100 or (sign or unit) and gap <= 28):
                result.append(_joined(row[index : index + 2]))
                index += 2
                continue
        result.append((box, text))
        index += 1
    return result


def _near_lane(first: Box, second: Box) -> bool:
    return min(abs(first[0] - second[0]), abs(first[2] - second[2])) <= 9


def _accounting_lane(rows: list[list[Line]], index: int) -> bool:
    row = rows[index]
    if (
        len(row) != 3
        or row[1][1] not in _CURRENCY
        or not _ACCOUNTING_VALUE.fullmatch(row[2][1])
        or not any(ch.isalpha() for ch in row[0][1])
    ):
        return False
    label, marker, value = (item[0] for item in row)
    # Peer rows must agree on the label, currency and amount lanes. A nearby
    # number alone gives no authority to join over a wide gap.
    return any(
        other_index != index
        and abs(index - other_index) <= 6
        and len(peer) == 3
        and peer[1][1] == row[1][1]
        and bool(_ACCOUNTING_VALUE.fullmatch(peer[2][1]))
        and any(ch.isalpha() for ch in peer[0][1])
        and abs(peer[0][0][0] - label[0]) <= 28
        and abs(peer[1][0][0] - marker[0]) <= 5
        and _near_lane(peer[2][0], value)
        for other_index, peer in enumerate(rows)
    )


def _row_owns_value(label: Box, value: Box, rows: list[list[Line]]) -> bool:
    center = (value[1] + value[3]) / 2
    distance = abs((label[1] + label[3]) / 2 - center)
    return not any(
        other != label
        and abs(other[0] - label[0]) <= 5
        and other[2] <= value[0]
        and sum(ch.isalpha() for ch in text) >= 2
        and abs((other[1] + other[3]) / 2 - center) <= distance + 1
        for row in rows
        for other, text in row
    )


def _form_records(clip: Clip, rows: list[list[Line]]) -> list[SourceRecord]:
    candidates: list[tuple[int, list[Line]]] = []
    for index, row in enumerate(rows):
        values = _form_values(row, _accounting_lane(rows, index))
        for (label, label_text), (value, text) in zip(values, values[1:], strict=False):
            gap = value[0] - label[2]
            if not (
                _printed_value(text)
                and not _printed_value(label_text)
                and sum(char.isalpha() for char in label_text) >= 2
                and _row_owns_value(label, value, rows)
                and (
                    gap >= 8
                    or _FIELD_UNIT.fullmatch(text)
                    and gap >= 0
                    or text.startswith(("$", "€", "£"))
                    and gap >= 3
                )
            ):
                continue
            labels = [(label, label_text)]
            prior_row = (
                _form_values(rows[index - 1], _accounting_lane(rows, index - 1)) if index else []
            )
            if not any(
                _printed_value(previous) and _near_lane(box, value) for box, previous in prior_row
            ):
                for prev_box, prev_text in prior_row:
                    if (
                        not _printed_value(prev_text)
                        and not prev_text.endswith((".", "?", "!", ":"))
                        and -1 <= label[1] - prev_box[3] <= 8
                        and (
                            _near_lane(prev_box, label)
                            or label_text.startswith("(")
                            and 0 <= label[0] - prev_box[0] <= 35
                        )
                        and prev_box[2] < value[0]
                    ):
                        labels.insert(0, (prev_box, prev_text))
                        break
            candidates.append((index, [*labels, (value, text)]))

    results = []
    for index, lines in candidates:
        value = lines[-1][0]
        if any(
            0 < abs(index - other_index) <= 5
            and (
                _near_lane(value, other[-1][0])
                or _FIELD_UNIT.fullmatch(lines[-1][1])
                and abs(lines[-2][0][2] - other[-2][0][2]) <= 8
            )
            for other_index, other in candidates
        ):
            record = _make(clip, "field", lines)
            if record is not None:
                results.append(record)
    return results


def _baseline_form_records(clip: Clip, rows: list[list[Line]]) -> list[SourceRecord]:
    """Use all nearby numbered labels to disambiguate a tight numeric value lane."""
    entries = [line for row in rows for line in row]
    labels = []
    for box, text in entries:
        number = _NUMBERED_FIELD.match(text)
        if number and any(ch.isalpha() for ch in text):
            labels.append((box, text, int(number["index"])))
    if len(labels) < 3:
        return []
    values = [(box, text) for box, text in entries if _printed_value(text)]
    nominated: dict[Line, list[Line]] = {}
    for value, text in values:
        center = (value[1] + value[3]) / 2
        ranked = sorted(
            (abs((box[1] + box[3]) / 2 - center), box, label, index)
            for box, label, index in labels
            if box[2] + 8 <= value[0]
        )
        if not ranked:
            continue
        distance, box, label, index = ranked[0]
        if distance > (box[3] - box[1]) * 0.65 or (
            len(ranked) > 1 and ranked[1][0] - distance <= 1.0
        ):
            continue
        if any(
            box[2] <= other[0]
            and other[2] <= value[0]
            and sum(ch.isalpha() for ch in other_text) >= 2
            and min(other[3], value[3]) - max(other[1], value[1])
            >= min(other[3] - other[1], value[3] - value[1]) * 0.5
            for other, other_text in entries
        ):
            continue
        peers = {
            other_index
            for other, _, other_index in labels
            if abs(other[0] - box[0]) <= 5 and index - 4 <= other_index <= index + 4
        }
        if len(peers) >= 3:
            nominated.setdefault((box, label), []).append((value, text))
    unique = [(label, values[0]) for label, values in nominated.items() if len(values) == 1]
    records = []
    for field_label, field_value in unique:
        if sum(_near_lane(field_value[0], peer[0]) for _, peer in unique) < 3:
            continue
        record = _make(clip, "field", [field_label, field_value])
        if record is not None:
            records.append(record)
    return records


def _unread_fields(
    clip: Clip, rows: list[list[Line]], fields: list[SourceRecord], occupied: list[Box]
) -> list[SourceRecord]:
    used = {part.box for field in fields for part in field.citations}
    result = []
    for row in rows:
        if len(row) != 1:
            continue
        label, text = row[0]
        if label in used or len(text) > 100 or not any(character.isalpha() for character in text):
            continue
        neighbors = [
            (field.citations[0].box, field.citations[-1].box)
            for field in fields
            if field.kind == "field"
            and abs(field.citations[0].box[0] - label[0]) <= 7
            and abs(field.citations[-1].box[1] - label[1]) <= 55
            and label[2] + 8 < field.citations[-1].box[0]
        ]
        if len(neighbors) < 2 or not all(
            _near_lane(neighbors[0][1], value) for _, value in neighbors[1:]
        ):
            continue
        lane: Box = (
            min(value[0] for _, value in neighbors),
            label[1],
            max(value[2] for _, value in neighbors),
            label[3],
        )
        if not _inside(lane, clip.box) or any(_intersects(lane, bounds) for bounds in occupied):
            continue
        marker = _make(clip, "unread", row)
        if marker is not None:
            result.append(marker)
    return result


def _stacked_forms(clip: Clip, rows: list[list[Line]]) -> list[SourceRecord]:
    """Read vertically printed label/value pairs in repeatedly aligned lanes."""
    candidates = []
    for index in range(1, len(rows)):
        for value, text in _form_values(rows[index]):
            if not _printed_value(text):
                continue
            above = []
            for earlier in range(index - 1, max(-1, index - 5), -1):
                track = [
                    (box, text)
                    for box, text in _form_values(rows[earlier])
                    if abs(box[0] - value[0]) <= 12 and -1 <= value[1] - box[3] <= 38
                ]
                if not track:
                    continue
                above = [
                    (box, label)
                    for box, label in track
                    if not _printed_value(label) and label.endswith((":", ";"))
                ]
                break
            if len(above) != 1:
                continue
            label = above[0]
            if earlier >= 1:
                prior = [
                    (box, text)
                    for box, text in rows[earlier - 1]
                    if abs(box[0] - label[0][0]) <= 4
                    and -1 <= label[0][1] - box[3] <= 7
                    and any(c.isalpha() for c in text)
                    and not text.endswith((":", ";", ".", "?", "!"))
                ]
                if len(prior) == 1:
                    label = _joined([prior[0], label])
            candidates.append((index, label, (value, text)))
    result = []
    for index, label, entry in candidates:
        if any(
            0 < abs(index - other_index) <= 14 and abs(label[0][0] - other_label[0][0]) <= 6
            for other_index, other_label, _ in candidates
        ):
            record = _make(clip, "field", [label, entry])
            if record is not None:
                result.append(record)
    return result


_SIGNATURE_SECTION = re.compile(
    r"^(contractor|inspector|architect|engineer|owner)(?:[\x27\u2019]s)? "
    r"(?:application|certificate|certification|approval) (?:for|of) payment:$",
    re.I,
)


def _signature_dates(clip: Clip, regions: list[Line]) -> list[SourceRecord]:
    headings = [
        (box, text)
        for box, text in regions
        if text.isupper() and text.endswith(":") and len(text) < 90
    ]
    dates = [(box, text) for box, text in regions if _value_like(text)]
    records = []
    for label, text in regions:
        if text.casefold().rstrip(":") != "date":
            continue
        height = label[3] - label[1]
        before = [
            heading
            for heading in headings
            if heading[0][0] < label[0]
            and 0 <= label[1] - heading[0][3] <= 160
            and heading[0][2] < label[0]
        ]
        if not before:
            continue
        heading = max(before, key=lambda item: item[0][3])
        section = _SIGNATURE_SECTION.fullmatch(heading[1])
        if (
            not section
            or sum(abs(other[0][3] - heading[0][3]) < height / 2 for other in before) != 1
        ):
            continue
        peers = [
            (box, raw)
            for box, raw in regions
            if box[2] < label[0]
            and abs(box[1] - label[1]) < height / 2
            and raw.casefold().rstrip(":") == section[1].casefold()
        ]
        values = [
            (box, raw)
            for box, raw in dates
            if 0 <= label[1] - box[3] <= height and abs(box[0] - label[0]) <= min(height, 9)
        ]
        if len(peers) == len(values) == 1:
            value, _ = values[0]
            if any(
                min(box[3], value[3]) - max(box[1], value[1]) > height / 3
                and max(box[0] - value[2], value[0] - box[2], 0) <= 2 * height
                and any(char.isalpha() for char in raw)
                for box, raw in regions
                if box != value
            ):
                continue
            record = _make(clip, "field", [heading, peers[0], (label, text), values[0]])
            if record:
                records.append(record)
    return records


def _local_field_scope(
    clip: Clip, rows: list[list[Line]], fields: list[SourceRecord]
) -> list[SourceRecord]:
    field_boxes = {part.box for field in fields for part in field.citations}
    headings = [
        line
        for row in rows
        if len(row) == 1
        for line in row
        if line[0] not in field_boxes
        and len(line[1]) <= 90
        and line[1].isupper()
        and line[1].endswith(":")
    ]
    scoped = []
    for field in fields:
        start = field.citations[0].box
        eligible = [
            heading
            for heading in headings
            if 4 <= start[0] - heading[0][0] <= 84
            and 0 <= start[1] - heading[0][3] <= 160
            and heading[0][2] < field.citations[-1].box[0]
        ]
        if eligible:
            heading = max(eligible, key=lambda item: item[0][3])
            # Returning to the outer margin closes an indented section.
            if any(
                part.box[1] > heading[0][3]
                and part.box[3] < start[1]
                and part.box[0] <= heading[0][0] + 3
                for other in fields
                for part in other.citations[:1]
            ):
                scoped.append(field)
                continue
            proof = [heading, *((part.box, part.text) for part in field.citations)]
            record = _make(clip, "field", proof)
            if record is not None:
                scoped.append(record)
        else:
            scoped.append(field)
    return scoped


_SCHEDULE_HEADING = re.compile(
    r"^(?:(?:original|revised) contract times?|contract times? "
    r"(?:prior to this change order|with all approved change orders)):$",
    re.I,
)
_SCHEDULE_LABEL = re.compile(
    r"^(?:substantial completion|final completion|ready for final payment):?$", re.I
)


def _schedule_scope(
    clip: Clip,
    rows: list[list[Line]],
    fields: list[SourceRecord],
    gap_is_clear: Callable[[Box], bool],
) -> list[SourceRecord]:
    scoped = []
    for field in fields:
        if len(field.citations) != 2 or not _SCHEDULE_LABEL.fullmatch(field.citations[0].text):
            scoped.append(field)
            continue
        label, value = field.citations
        height = label.box[3] - label.box[1]
        left = label.box[0]
        possible = [
            row[0]
            for row in rows
            if len(row) == 1
            and left - 3 * height <= row[0][0][0] <= left
            and 0 <= label.box[1] - row[0][0][3] <= 4 * height
            and row[0][0][2] >= left
        ]
        nearest = max(possible, key=lambda line: line[0][3], default=None)
        if (
            not nearest
            or not _SCHEDULE_HEADING.fullmatch(nearest[1])
            or sum(abs(heading[0][3] - nearest[0][3]) < height / 3 for heading in possible) != 1
        ):
            scoped.append(field)
            continue
        # An intervening row is part of this section only when it is another
        # printed milestone and value in the same lanes.
        intermediates = [
            row for row in rows if nearest[0][3] <= row[0][0][1] < label.box[1] - height / 4
        ]
        if any(
            len(row) != 2
            or not _SCHEDULE_LABEL.fullmatch(row[0][1])
            or abs(row[0][0][0] - left) > height / 3
            or abs(row[1][0][0] - value.box[0]) > height / 3
            or not _printed_value(row[1][1])
            for row in intermediates
        ):
            scoped.append(field)
            continue
        bands = [nearest[0], *(_span(box for box, _ in row) for row in intermediates)]
        bands.append(_span((label.box, value.box)))
        if any(
            not gap_is_clear((clip.box[0], previous[3], clip.box[2], current[1]))
            for previous, current in zip(bands, bands[1:], strict=False)
        ):
            # A graphic or partially clipped word can change the schedule's role.
            continue
        bound = _make(clip, "field", [nearest, (label.box, label.text), (value.box, value.text)])
        if bound is not None:
            scoped.append(bound)
    return scoped


def _field_headings(
    clip: Clip, rows: list[list[Line]], fields: list[SourceRecord]
) -> list[SourceRecord]:
    if not rows or not fields:
        return fields
    first = rows[0]
    if (
        len(first) < 2
        or any(_printed_value(text) or not any(ch.isalpha() for ch in text) for _, text in first)
        or any(part.box == box for field in fields for part in field.citations for box, _ in first)
    ):
        return fields
    ends = [
        *(0.5 * (left[0][2] + right[0][0]) for left, right in zip(first, first[1:], strict=False)),
        clip.box[2],
    ]
    starts = [clip.box[0], *ends[:-1]]
    panels = [
        [
            field
            for field in fields
            if all(lo <= part.box[0] and part.box[2] <= hi for part in field.citations)
        ]
        for lo, hi in zip(starts, ends, strict=True)
    ]
    if any(len(group) < 2 for group in panels):
        return fields
    result = []
    for heading, group in zip(first, panels, strict=True):
        for field in group:
            proof = [heading, *((part.box, part.text) for part in field.citations)]
            record = _make(clip, "field", proof)
            if record is not None:
                result.append(record)
    # Preserve any field crossing two inferred panels for independent review.
    # It does not inherit either heading.
    assigned = {field for group in panels for field in group}
    return [*result, *(field for field in fields if field not in assigned)]


def _make(
    clip: Clip, kind: Literal["cell", "field", "unread"], lines: list[Line]
) -> SourceRecord | None:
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
        and all(_printed_value(text) or text.casefold() in _CELL_UNITS for _, text in row[1:])
        and sum(_printed_value(text) for _, text in row[1:]) >= 2
        and all(left[0][2] + 4 < right[0][0] for left, right in zip(row, row[1:], strict=False))
    )


def _data_shape(row: list[Line]) -> list[Line]:
    start = next(
        (
            i
            for i, (_, text) in enumerate(row)
            if _printed_value(text) or text.casefold() in _CELL_UNITS
        ),
        len(row),
    )
    if 1 < start < len(row):
        shaped = [_joined(row[:start]), *row[start:]]
        return shaped if _data_row(shaped) else row
    return row


def _table_records(clip: Clip, rows: list[list[Line]]) -> list[SourceRecord]:
    rows = [_data_shape(row) for row in rows]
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
            or any(_printed_value(text) and text.casefold() not in _CELL_UNITS for _, text in prev)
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
        units = [
            (header, value)
            for header, value in zip(mapped, row, strict=True)
            if len(header) == 1
            and _UNIT_HEADER.fullmatch(header[0][1])
            and value[1].casefold() in _CELL_UNITS
        ]
        for col, value in enumerate(row[1:], 1):
            if mapped[col] and _printed_value(value[1]):
                proof = [*label, *mapped[col], value]
                if len(units) == 1 and _QUANTITY_HEADER.search(
                    " ".join(text for _, text in mapped[col])
                ):
                    proof.extend([*units[0][0], units[0][1]])
                record = _make(clip, "cell", proof)
                if record is not None:
                    results.append(record)
    return results


def aligned_records(
    clip: Clip,
    regions: list[Line],
    *,
    unreadable: list[Box] | None = None,
    schedule_gap_is_clear: Callable[[Box], bool] | None = None,
) -> list[SourceRecord]:
    rows = _rows(regions)
    baseline = _baseline_form_records(clip, rows)
    baseline_values = {record.citations[-1].box for record in baseline}
    fields = [
        *baseline,
        *(
            record
            for record in _form_records(clip, rows)
            if record.citations[-1].box not in baseline_values
        ),
    ]
    stacked = _stacked_forms(clip, rows)
    locally_scoped = _local_field_scope(clip, rows, [*fields, *stacked])
    if schedule_gap_is_clear is not None:
        locally_scoped = _schedule_scope(clip, rows, locally_scoped, schedule_gap_is_clear)
    return [
        *_table_records(clip, rows),
        *_field_headings(clip, rows, locally_scoped),
        *_unread_fields(
            clip,
            rows,
            [*fields, *stacked],
            [*(box for box, _ in regions), *(unreadable or ())],
        ),
    ]


def _rect_box(rect: Any) -> Box:
    return float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])


def _clip_box(box: Box, scope: Box) -> Box:
    return (
        max(box[0], scope[0]),
        max(box[1], scope[1]),
        min(box[2], scope[2]),
        min(box[3], scope[3]),
    )


_FORWARD_REFERENCE = re.compile(r"\b(?:as follows|the following|described below)\b", re.I)
_LINKED_ACTION = re.compile(
    r"^(?:this |such |that |these |those )(?:notice|letter|request|change|approval|"
    r"exception|condition|dispute|amount|payment|requirement)\b",
    re.I,
)


def _passage_units(
    lines: list[Box], read: Callable[[Box], str], words: Callable[[Box], list[Line]]
) -> list[list[Line]]:
    if not lines:
        return []
    full = _span(lines)
    if len(lines) < 2 and len(read(full)) < 60:
        return [[(full, read(full))]]
    word_rows = [words(box) for box in lines]
    flat = " ".join(text for line in word_rows for _, text in line)
    if normalize(flat) != read(full) or any(
        normalize(" ".join(text for _, text in row)) != read(box)
        for row, box in zip(word_rows, lines, strict=True)
    ):
        return [[(full, read(full))]]
    bounds = _source_ranges(flat)
    if len(bounds) < 2:
        return [[(full, flat)]]

    # Do not separate explicit dependencies from the statements they govern.
    merged: list[tuple[int, int]] = []
    for start, end in bounds:
        if merged and (
            _CONTINUATION.match(flat[start:end])
            or _LINKED_ACTION.match(flat[start:end])
            or _REFERENTIAL_SUBJECT.match(flat[start:end])
            or _FORWARD_REFERENCE.search(flat[merged[-1][0] : merged[-1][1]])
        ):
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))

    offsets = []
    offset = 0
    for line_number, row in enumerate(word_rows):
        for box, text in row:
            offsets.append((offset, offset + len(text), line_number, box))
            offset += len(text) + 1

    result = []
    for start, end in merged:
        parts: dict[int, list[Box]] = {}
        for left, right, line_number, box in offsets:
            if left >= start and right <= end:
                parts.setdefault(line_number, []).append(box)
        if not parts:
            return [[(full, flat)]]
        # Boundary words can share a row with a neighboring sentence. A single
        # bounding rectangle would bring that neighboring sentence back in.
        pieces = [(_span(boxes), read(_span(boxes))) for boxes in parts.values()]
        if normalize(" ".join(text for _, text in pieces)) != flat[start:end]:
            return [[(full, flat)]]
        result.append(pieces)
    return result


def _continued_grid(header: Grid, body: Grid, gap_is_clear: Callable[[Box], bool]) -> Grid | None:
    leaves = header.rows[-1]
    if (
        len(leaves) < 3
        or len(body.rows) < 2
        or header.box[::2] != body.box[::2]
        or not 0 < body.box[1] - header.box[3] <= leaves[0][3] - leaves[0][1]
        or any(leaf[3] != header.box[3] for leaf in leaves)
        or any(cell[1] != body.box[1] for cell in body.rows[0])
    ):
        return None
    lanes = tuple(box[::2] for box in leaves)
    if any(a[1] != b[0] for a, b in zip(lanes, lanes[1:], strict=False)) or any(
        tuple(cell[::2] for cell in row) != lanes for row in body.rows
    ):
        return None
    labels = [header.read(box) for box in leaves]
    if (
        any(not any(char.isalpha() for char in label) or _printed_value(label) for label in labels)
        or any(_printed_value(header.read(box)) for row in header.rows[:-1] for box in row)
        or any(
            not any(char.isalpha() for char in body.read(row[0]))
            or sum(_printed_value(body.read(box)) for box in row[1:]) < 2
            for row in body.rows[:2]
        )
    ):
        return None
    gap = header.box[0], header.box[3], header.box[2], body.box[1]
    if not gap_is_clear(gap):
        return None
    return Grid(_span((header.box, body.box)), (*header.rows, *body.rows), header.read)


def _blank_gap_pixels(page: Any, box: Box) -> bool:
    # Exclude the ruled edges and inspect the gap itself, including any image.
    interior = box[0], box[1] + 1, box[2], box[3] - 1
    if not valid_box(interior):
        return False
    screen = pymupdf.Rect(interior) * page.rotation_matrix  # type: ignore[no-untyped-call]
    pixels = page.get_pixmap(dpi=144, clip=screen, colorspace=pymupdf.csGRAY, alpha=False).samples
    return bool(pixels) and min(pixels) == 255


_SLASH_BID_HEADING = re.compile(r"(?:contractor|bidder) / bid", re.I)
_SLASH_BID_AMOUNT = re.compile(r"[$€£] ?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\.[0-9]{2}")


def _slash_bid_records(
    clip: Clip,
    lines: list[Line],
    read: Callable[[Box], str],
    words: Callable[[Box], list[Line]],
    gap_is_clear: Callable[[Box], bool],
) -> list[SourceRecord]:
    records = []
    rows = _rows(lines)
    for index, row in enumerate(rows):
        if len(row) != 1 or not _SLASH_BID_HEADING.fullmatch(row[0][1]):
            continue
        heading = row[0][0]
        height = heading[3] - heading[1]
        heading_words = words(heading)
        if len(heading_words) != 3 or read(heading_words[-1][0]).casefold() != "bid":
            continue
        section = []
        bottom = heading[3]
        for body in rows[index + 1 :]:
            if len(body) != 1:
                break
            box, text = body[0]
            if not (0 <= box[1] - bottom <= 2 * height and abs(box[0] - heading[0]) <= height / 2):
                break
            if not gap_is_clear((clip.box[0], bottom, clip.box[2], box[1])):
                break
            bidder, separator, amount = text.partition(" / ")
            if (
                not separator
                or not _SLASH_BID_AMOUNT.fullmatch(amount)
                or not any(part.isalpha() for part in bidder)
            ):
                break
            tokens = words(box)
            cuts = [position for position, (_, word) in enumerate(tokens) if word == "/"]
            if len(cuts) != 1 or cuts[0] in {0, len(tokens) - 1}:
                break
            cut = cuts[0]
            party_box = _span(token[0] for token in tokens[:cut])
            value_box = _span(token[0] for token in tokens[cut + 1 :])
            if read(party_box) != bidder or read(value_box) != amount:
                break
            record = _make(
                clip,
                "cell",
                [
                    (party_box, bidder),
                    (heading_words[-1][0], heading_words[-1][1]),
                    (value_box, amount),
                ],
            )
            if record is None:
                break
            section.append(record)
            bottom = box[3]
        if len(section) >= 2:
            records.extend(section)
    return records


def native_records(page: Any, clip: Clip, *, typed_fields: bool = False) -> list[SourceRecord]:
    crop = pymupdf.Rect(clip.box)  # type: ignore[no-untyped-call]

    def read_text(box: Box) -> str:
        return normalize(page.get_text("text", clip=pymupdf.Rect(box), sort=True))  # type: ignore[no-untyped-call]

    # A crop can cut a word mid-letter or drop a prefix. Unclipped words
    # serve only as a boundary check. Every evidence read still uses the crop.
    incomplete = []
    for word in page.get_text("words"):
        full_word = _rect_box(word)
        visible_word = _clip_box(full_word, clip.box)
        if (
            valid_box(visible_word)
            and full_word != visible_word
            and read_text(visible_word) != normalize(word[4])
        ):
            incomplete.append(visible_word)

    def read(box: Box) -> str:
        if any(_intersects(box, boundary_word) for boundary_word in incomplete):
            return ""
        return read_text(box)

    tables = []
    grids = []
    for table in page.find_tables(clip=crop).tables:
        table_box = _rect_box(table.bbox)
        visible = _clip_box(table_box, clip.box)
        if not valid_box(visible):
            continue
        tables.append(visible)
        # The detector may extend a full table below the selected evidence.
        # Keep complete rows and require the header and width inside the crop.
        if table_box[:2] != visible[:2] or table_box[2] != visible[2]:
            continue
        bounded_rows = []
        for source_row in table.rows:
            row = tuple(sorted({_rect_box(cell) for cell in source_row.cells if cell}))
            if not all(_inside(cell, clip.box) for cell in row):
                break
            bounded_rows.append(row)
        if len(bounded_rows) >= 2:
            grids.append(Grid(visible, tuple(bounded_rows), read))

    def words(box: Box) -> list[Line]:
        # Reuse the line scope rather than a page-wide word pool, which could
        # pull text from the other side of a column break.
        word_clip = pymupdf.Rect(box)  # type: ignore[no-untyped-call]
        result = []
        for word in page.get_text("words", clip=word_clip, sort=True):
            word_box = _clip_box(_rect_box(word), box)
            text = normalize(word[4])
            if valid_box(word_box) and text:
                result.append((word_box, text))
        return result

    incomplete_lines = []
    for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            full_line = _rect_box(line["bbox"])
            visible_line = _clip_box(full_line, clip.box)
            if (
                valid_box(visible_line)
                and full_line[::2] != visible_line[::2]
                and read_text(visible_line)
                != normalize("".join(span["text"] for span in line["spans"]))
            ):
                incomplete_lines.append(visible_line)

    text_regions = []
    continuations: set[Box] = set()
    lines = []
    for block in page.get_text("dict", clip=crop, flags=pymupdf.TEXTFLAGS_TEXT, sort=True)[
        "blocks"
    ]:
        block_box = _rect_box(block["bbox"])
        if any(_intersects(block_box, cut) for cut in (*incomplete, *incomplete_lines)):
            continue
        parts: list[list[Box]] = []
        current: list[Box] = []
        for line in block.get("lines", []):
            # MuPDF rectangle operations round to single precision. Keep the
            # independently supplied crop coordinates for citation containment.
            box = _clip_box(_rect_box(line["bbox"]), clip.box)
            if not valid_box(box):
                continue
            line_text = read(box)
            if _LIST_ITEM.match(line_text) and current:
                parts.append(current)
                current = []
            current.append(box)
            for span in line["spans"]:
                span_box = _clip_box(_rect_box(span["bbox"]), clip.box)
                if valid_box(span_box) and not any(
                    _intersects(span_box, table) for table in tables
                ):
                    text = read(span_box)
                    if text:
                        lines.append((span_box, text))
        if current:
            parts.append(current)
        for part in parts:
            for unit in _passage_units(part, read, words):
                text_regions.extend(unit)
                continuations.update(box for box, _ in unit[1:])
    ordered = sorted(grids, key=lambda grid: (grid.box[1], grid.box[0]))

    def gap_is_clear(box: Box) -> bool:
        return (
            not read_text(box)
            and not any(_intersects(box, word) for word in incomplete)
            and _blank_gap_pixels(page, box)
        )

    aligned = aligned_records(
        clip, lines, schedule_gap_is_clear=gap_is_clear if typed_fields else None
    )
    continued = [
        joined
        for header, body in zip(ordered, ordered[1:], strict=False)
        if (joined := _continued_grid(header, body, gap_is_clear)) is not None
    ]
    return [
        *(
            fact
            for grid in [*grids, *continued]
            for fact in table_records(clip, grid, separate_units=typed_fields)
        ),
        *aligned,
        *(_signature_dates(clip, lines) if typed_fields else ()),
        *(_slash_bid_records(clip, lines, read, words, gap_is_clear) if typed_fields else ()),
        *(
            record
            for record in prose_records(clip, text_regions, tables, continuations=continuations)
            if not _printed_value(record.text)
        ),
    ]
