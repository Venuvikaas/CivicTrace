"""Derive review records from selected PDF geometry, without per-fact labels."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from civictrace.domain.ai_ops import check_forbidden, opaque_handle
from evals.local_models.record_summary import (
    BindingError,
    Box,
    Fragment,
    _check_fragment,
    _inside,
    check_table_binding,
    normalize,
    valid_box,
)
from evals.local_models.structured_summary import _ACTUAL_WORK_FINISH, _DIRECTIVE

_DIGITS = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NUMERAL = re.compile(
    rf"(?:[+−–-]?\s*[$€£]?\s*{_DIGITS}|"
    rf"[$€£]?\s*\(\s*[$€£]?\s*{_DIGITS}\s*\))"
    r"(?:\s*(?:%|m[²³]?|ft|sf|lf|ea|days?|USD))?",
    re.I,
)
_DOTTED_DATE = re.compile(r"^\d{1,4}[-/]\d{1,2}[-/]\d{1,4}$")
_CONTINUATION = re.compile(
    r"^(?:except|unless|however|provided|subject to|otherwise|if|"
    r"(?:the |one )?(?:only |following )?exception)\b",
    re.I,
)
_STATUS_HEADING = re.compile(
    r"^(?:draft|proposed|request(?:ed)?|recommend(?:ed|ation)|unsigned|pending)\b", re.I
)
_CURRENCY_AFFIX = re.compile(r"[$€£+−–()\-]+")
_NOMINAL_COMPLETION = re.compile(
    r"\b(?:substantial|final|overall|contract|project) completion\b|"
    r"\bcompletion (?:(?:target )?date|deadline|period|schedule|requirements?)\b|"
    r"\b(?:deadline|date|time) (?:set )?for completion\b",
    re.I,
)
_ADMIN_COMPLETION = re.compile(
    r"\bcomplete (?:(?:the|this|a|an|required) )?"
    r"(?:forms?|applications?|registration|questionnaire|disclosure)\b",
    re.I,
)
_ACTUAL_MILESTONE = re.compile(
    r"\b(?:actual|achieved|attained|reached|certified|recorded) "
    r"(?:substantial |final |overall |contract |project )?completion\b|"
    r"\bcompletion (?:has |had )?(?:been |was |were )?(?:achieved|attained|reached|occurred)\b",
    re.I,
)
_LIST_ITEM = re.compile(r"^(?:\(?[a-z0-9]+[.)]|[•▪])\s+", re.I)
_TIME_CONTINUATION = re.compile(r"^[,;:]?\s*(?:prior to|at|by|no later than)\s+\d", re.I)
_TOKEN = re.compile(r"[\w]+", re.UNICODE)
_IGNORED = frozenset(
    "a an as at are be by did do does for from has have how in is it its of on or per "
    "that the their they this to was were what when where which who will with would".split()
)
_MAX_PARAGRAPH = 1_200
_MAX_TABLE_ROWS = 100
_MAX_RECORDS = 30
_MAX_RECORD_CHARS = 10_000

Reader = Callable[[Box], str]


@dataclass(frozen=True)
class Clip:
    digest: str
    page: int
    selection: int
    box: Box

    def fragment(self, box: Box, text: str) -> Fragment:
        if not valid_box(box) or not _inside(box, self.box):
            raise BindingError("out_of_scope_fragment")
        scope = repr((self.digest, self.page, self.selection, box))
        return Fragment(opaque_handle("source-record", scope, 0), self.digest, self.page, box, text)


@dataclass(frozen=True)
class SourceRecord:
    kind: Literal["cell", "passage", "field", "unread"]
    citations: tuple[Fragment, ...]

    @property
    def text(self) -> str:
        parts = tuple(normalize(item.text) for item in self.citations)
        if self.kind == "unread":
            return f"Extraction abstained for field: {' '.join(parts)}"
        if self.kind == "field" and len(parts) > 1:
            return f"{' '.join(parts[:-1])} · {parts[-1]}"
        separator = " " if self.kind == "passage" else " · "
        return separator.join(parts)


def check_record(record: SourceRecord) -> None:
    fragments = record.citations
    if (
        not fragments
        or len({item.handle for item in fragments}) != len(fragments)
        or len({item.origin for item in fragments}) != 1
    ):
        raise BindingError("invalid_source_record_fragments")
    for item in fragments:
        _check_fragment(item)
        if not any(character.isalnum() for character in item.text):
            raise BindingError("blank_source_record_fragment")
    text = unicodedata.normalize("NFKC", " ".join(normalize(item.text) for item in fragments))
    if (
        _DIRECTIVE.search(text)
        or _ACTUAL_WORK_FINISH.search(text)
        or _ACTUAL_MILESTONE.search(text)
        or check_forbidden(
            _ADMIN_COMPLETION.sub("fill in form", _NOMINAL_COMPLETION.sub("milestone", text))
        )
    ):
        raise BindingError("unsafe_source_record")


@dataclass(frozen=True)
class Grid:
    box: Box
    rows: tuple[tuple[Box, ...], ...]
    read: Reader


def _span(boxes: Iterable[Box]) -> Box:
    cells = tuple(boxes)
    return (
        min(cell[0] for cell in cells),
        min(cell[1] for cell in cells),
        max(cell[2] for cell in cells),
        max(cell[3] for cell in cells),
    )


def _band(cell: Box, column: Box) -> bool:
    return column[0] <= cell[0] and cell[2] <= column[2]


def _value_like(text: str) -> bool:
    # A leading integer followed by another letter can be a row description.
    # Require a bare measure/date/amount or another known structured value shape.
    return bool(_NUMERAL.fullmatch(text) or _DOTTED_DATE.fullmatch(text))


def _leaf_row(rows: list[list[tuple[Box, str]]]) -> int | None:
    # Category headings can sit between the real column headers and the first
    # numerical row. A different dense, textual header breaks the search.
    header = None
    for index, row in enumerate(rows):
        cells = [text for _, text in row if any(character.isalpha() for character in text)]
        if any(_value_like(text) for _, text in row[1:]):
            return header
        if len(cells) >= 2 and not any(_value_like(text) for text in cells):
            if header is None or len(cells) >= 3:
                header = index
    return None


def _table_record(
    clip: Clip,
    grid: Grid,
    header: tuple[Box, str],
    ancestors: list[tuple[Box, str]],
    body: list[tuple[Box, str]],
    row: Fragment,
) -> SourceRecord | None:
    hbox, htext = header
    slots = [slot for slot, _ in body if _band(slot, hbox)]
    if not slots:
        return None
    if len(slots) > 1:
        filled = [grid.read(slot) for slot in slots]
        if sum(_value_like(text) for text in filled) != 1 or any(
            text and not (_value_like(text) or _CURRENCY_AFFIX.fullmatch(text)) for text in filled
        ):
            return None
    cell = _span(slots)
    if cell[0] != hbox[0] or cell[2] != hbox[2]:
        return None
    # A merged header can legitimately own two accounting subcells, e.g. a
    # currency sign and its value. Require an unbroken union inside that header.
    # Read the union directly, preserving signs and original ordering.
    if any(
        left[2] != right[0] or left[1::2] != right[1::2]
        for left, right in zip(slots, slots[1:], strict=False)
    ):
        return None
    text = grid.read(cell)
    if not _value_like(text):
        return None
    leaf = clip.fragment(hbox, htext)
    value = clip.fragment(cell, text)
    groups = tuple(clip.fragment(box, raw) for box, raw in ancestors)
    check_table_binding(grid.box, row, leaf, value, groups)
    record = SourceRecord("cell", (row, *groups, leaf, value))
    check_record(record)
    return record


def table_records(clip: Clip, grid: Grid) -> list[SourceRecord]:
    if len(grid.rows) > _MAX_TABLE_ROWS:
        return []
    rows = [[(box, grid.read(box)) for box in row] for row in grid.rows]
    leaf_index = _leaf_row(rows)
    if leaf_index is None:
        return []
    headers = [(box, text) for box, text in rows[leaf_index] if text]
    if len(headers) < 2:
        return []
    result = []
    bodies = rows[leaf_index + 1 :]
    first_data_column = min(
        (
            box[0]
            for box, _ in headers[1:]
            if any(_band(slot, box) and _value_like(raw) for body in bodies for slot, raw in body)
        ),
        default=grid.box[2],
    )
    section: Fragment | None = None
    for body in bodies:
        populated = [(box, text) for box, text in body if text]
        if (
            len(populated) == 1
            and populated[0][0][0] == grid.box[0]
            and populated[0][0][2] >= first_data_column
            and not _value_like(populated[0][1])
        ):
            section = clip.fragment(*populated[0])
            continue
        repeated_labels = set(text.casefold() for _, text in headers) & {
            text.casefold() for _, text in populated
        }
        if len(repeated_labels) >= 3:
            section = None
            continue
        value_columns = [
            (box, text)
            for box, text in headers[1:]
            if any(_band(slot, box) and _value_like(raw) for slot, raw in body)
        ]
        lead = [
            box
            for box, raw in body
            if raw and box[2] <= first_data_column and any(char.isalnum() for char in raw)
        ]
        if not lead or not value_columns:
            continue
        label_box = _span(lead)
        row = clip.fragment(label_box, grid.read(label_box))
        if not any(character.isalpha() for character in row.text):
            # A bare row code can only identify the row when its label is real text.
            continue
        for leaf in value_columns:
            hbox, _ = leaf
            # A strictly wider cell immediately above the leaf can qualify
            # its children. Multiple nested levels must contain one another.
            ancestors: list[tuple[Box, str]] = []
            child = hbox
            for earlier in reversed(rows[:leaf_index]):
                parent = next(
                    (
                        (box, text)
                        for box, text in earlier
                        if text
                        and box[3] == child[1]
                        and _band(child, box)
                        and (box[0], box[2]) != (child[0], child[2])
                    ),
                    None,
                )
                if parent:
                    ancestors.insert(0, parent)
                    child = parent[0]
            try:
                fact = _table_record(clip, grid, leaf, ancestors, body, row)
            except BindingError:
                continue
            if fact is not None:
                if section is not None:
                    fact = SourceRecord("cell", (section, *fact.citations))
                    try:
                        check_record(fact)
                    except BindingError:
                        continue
                result.append(fact)
    return result


def _intersects(first: Box, second: Box) -> bool:
    return min(first[2], second[2]) > max(first[0], second[0]) and min(first[3], second[3]) > max(
        first[1], second[1]
    )


def _related(first: Box, second: Box) -> bool:
    # Keep layout paragraphs independent in multi-column pages.
    height = min(first[3] - first[1], second[3] - second[1])
    return (
        -1 <= second[1] - first[3] <= min(24, max(height, 8))
        and abs(first[0] - second[0]) < min(18, max(height, 8))
        and min(first[2], second[2]) > max(first[0], second[0])
    )


def _vertically_adjacent(first: Box, second: Box) -> bool:
    return -4 <= second[1] - first[3] <= 26 and min(first[2], second[2]) > max(first[0], second[0])


def prose_records(
    clip: Clip,
    regions: list[tuple[Box, str]],
    table_bounds: list[Box],
    *,
    continuations: set[Box] | None = None,
) -> list[SourceRecord]:
    result = []
    groups: list[list[tuple[Box, str]]] = []
    paragraph: list[tuple[Box, str]] = []
    for box, raw in regions:
        if any(_intersects(box, table) for table in table_bounds):
            if paragraph:
                groups.append(paragraph)
                paragraph = []
            continue
        text = normalize(raw)
        if not text:
            continue
        if continuations and box in continuations:
            if paragraph:
                paragraph.append((box, text))
            continue
        if _CONTINUATION.match(text):
            if paragraph and _vertically_adjacent(paragraph[-1][0], box):
                paragraph.append((box, text))
            else:
                # The preceding record may depend on this continuation.
                paragraph = []
            continue
        if paragraph:
            prev_box, prior = paragraph[-1]
            linked_item = (
                _vertically_adjacent(prev_box, box)
                and box[0] >= paragraph[0][0][0] - 1
                and (
                    len(paragraph) > 1
                    and box[0] > paragraph[0][0][0] + 4
                    or prior.endswith(":")
                    and _LIST_ITEM.match(text)
                )
            )
            linked_time = _TIME_CONTINUATION.match(text) and _vertically_adjacent(prev_box, box)
            if not (
                linked_item
                or linked_time
                or _related(prev_box, box)
                and not prior.endswith((".", "?", "!"))
            ):
                groups.append(paragraph)
                paragraph = []
        paragraph.append((box, text))
    if paragraph:
        groups.append(paragraph)

    status: tuple[Box, str] | None = None
    for pieces in groups:
        if len(pieces[0][1]) <= 100 and _STATUS_HEADING.match(pieces[0][1]):
            status = pieces[0]
        if status and pieces[0] != status:
            if min(status[0][2], pieces[0][0][2]) <= max(status[0][0], pieces[0][0][0]):
                continue
            pieces = [status, *pieces]
        if sum(len(text) for _, text in pieces) > _MAX_PARAGRAPH or not any(
            char.isalpha() for char in " ".join(text for _, text in pieces)
        ):
            continue
        try:
            fragments = tuple(clip.fragment(box, raw) for box, raw in pieces)
            record = SourceRecord("passage", fragments)
            check_record(record)
            result.append(record)
        except BindingError:
            continue
    return result


def _terms(text: str) -> set[str]:
    return {
        (word[:-1] if len(word) > 4 and word.endswith("s") else word)
        for word in _TOKEN.findall(text.casefold())
        if word not in _IGNORED
    }


def rank_records(question: str, records: list[SourceRecord]) -> list[SourceRecord]:
    """Constrain selector context with a corpus-relative lexical ranking."""
    query = _terms(question)
    terms = [_terms(fact.text) for fact in records]
    frequency: dict[str, int] = defaultdict(int)
    for record_terms in terms:
        for token in record_terms & query:
            frequency[token] += 1
    codes = {word for word in query if len(word) > 1 and any(ch.isdigit() for ch in word)}
    order = sorted(
        range(len(records)),
        key=lambda index: (
            -len(terms[index] & codes),
            -sum(math.log(1 + len(records) / frequency[token]) for token in terms[index] & query),
        ),
    )
    selected = []
    size = 0
    for index in order[:_MAX_RECORDS]:
        fact = records[index]
        if size + len(fact.text) <= _MAX_RECORD_CHARS:
            selected.append(fact)
            size += len(fact.text)
    return selected
