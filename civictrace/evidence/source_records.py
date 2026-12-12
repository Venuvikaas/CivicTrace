"""Derive review records from selected PDF geometry, without per-fact labels."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Literal

from civictrace.domain.ai_ops import check_forbidden, opaque_handle
from civictrace.domain.reconcile import UNIT_DIMENSIONS
from civictrace.evidence.record_summary import (
    BindingError,
    Box,
    Fragment,
    _check_fragment,
    _inside,
    check_table_binding,
    normalize,
    valid_box,
)
from civictrace.evidence.structured_summary import _ACTUAL_WORK_FINISH, _DIRECTIVE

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
_REFERENTIAL_SUBJECT = re.compile(r"^(?:this|that|these|those|such|they)\b", re.I)
_STATUS_HEADING = re.compile(
    r"^(?:draft|proposed|request(?:ed)?|recommend(?:ed|ation)|unsigned|pending)\b", re.I
)
_CURRENCY_AFFIX = re.compile(r"[$€£+−–()\-]+")
_NOMINAL_COMPLETION = re.compile(
    r"\b(?:substantial|final|overall|contract|project) completion\b|"
    r"\bcompletion (?:(?:target )?date|deadline|period|schedule|requirements?)\b|"
    r"\b(?:deadline|date|time) (?:set )?for completion\b|"
    r"\b(?:upon|until|pending|before|at) completion of\b|"
    r"\bfrom (?:design|planning|award|mobilization) to completion\b|"
    r"\b(?:will|shall|would) be (?:considered|deemed) substantially complete\b",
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
_QUANTITATIVE_HEADER = re.compile(
    r"\b(?:amounts?|costs?|prices?|rates?|qty|quantit(?:y|ies)|values?|dates?|totals?)\b",
    re.I,
)
_DESCRIPTION_COLUMN = re.compile(r"^(?:(?:item|work|bid item) )?description(?: of work)?$", re.I)
_ITEM_ID_COLUMN = re.compile(
    r"^(?:bid item|item (?:no\.?|number|#)|line (?:no\.?|number|#))$", re.I
)
_ITEM_CODE = re.compile(r"(?=[A-Z0-9.-]*[0-9])[A-Z0-9]+(?:[.-][A-Z0-9]+)*", re.I)
_UNIT_COLUMN = re.compile(r"^(?:units?|uom|unit of measure)$", re.I)
_PRINTED_UNITS = (
    frozenset(UNIT_DIMENSIONS)
    | frozenset(
        "ea each lf sf sy cy ft in m² m³ ft² ft³ lb lbs gal ton tons tonne hr hrs ls".split()
    )
    | {"lump sum"}
)
_BASE_SCOPED_HEADER = re.compile(r"\bbase bid\b", re.I)
_ALTERNATE_SCOPE = re.compile(r"\b(?:alt(?:ernate)?s?|option)\b", re.I)
_HYPOTHETICAL = re.compile(r"\b(?:if|whether|unless)\b", re.I)
_LIST_AUTHORITY = re.compile(
    r"\b(?:agrees to|undertakes to|shall be responsible for|is responsible for)\s*:$", re.I
)
_REQUIRED_LIST = re.compile(
    r"(?:\b(?:if|only when|only if|provided that|subject to)|stated requirements)\s*:$|"
    r"(?:;|,)\s*(?:and|or)\s*$",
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
    value_parts: int = 1

    @property
    def text(self) -> str:
        parts = tuple(normalize(item.text) for item in self.citations)
        if self.kind == "unread":
            return f"Extraction abstained for field: {' '.join(parts)}"
        if self.kind == "passage":
            return " ".join(parts)
        labels, value = parts[: -self.value_parts], " ".join(parts[-self.value_parts :])
        if self.kind == "field":
            return f"{' '.join(labels)} · {value}"
        return " · ".join((*labels, value))


def _unqualified_milestone_assertion(text: str) -> bool:
    for assertion in _ACTUAL_MILESTONE.finditer(text):
        lead = re.split(r"(?<=[.!?;])\s+", text[: assertion.start()])[-1]
        # Source-conditioned proof can ask WHETHER a milestone was achieved.
        # It cannot be rendered as an attained result without the condition.
        if not _HYPOTHETICAL.search(lead):
            return True
    return False


def check_record(record: SourceRecord) -> None:
    fragments = record.citations
    if (
        not fragments
        or record.kind in {"cell", "field"}
        and not 0 < record.value_parts < len(fragments)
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
        or _unqualified_milestone_assertion(text)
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
    *,
    separate_units: bool = False,
) -> SourceRecord | None:
    hbox, htext = header
    slots = [slot for slot, _ in body if _band(slot, hbox)]
    if not slots:
        return None
    if len(slots) > 1:
        filled = [grid.read(slot) for slot in slots]
        if sum(_value_like(text) for text in filled) > 1 or any(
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
    leaf = clip.fragment(hbox, htext)
    value = clip.fragment(cell, text)
    groups = tuple(clip.fragment(box, raw) for box, raw in ancestors)
    check_table_binding(grid.box, row, leaf, value, groups)
    is_other_scope = _BASE_SCOPED_HEADER.search(leaf.text) and _ALTERNATE_SCOPE.search(row.text)
    if is_other_scope and not groups:
        return None
    labels = (row, *groups) if is_other_scope else (row, *groups, leaf)
    if _value_like(text) or (
        separate_units and _UNIT_COLUMN.fullmatch(leaf.text) and text.casefold() in _PRINTED_UNITS
    ):
        record = SourceRecord("cell", (*labels, value))
    elif groups and (not text or _CURRENCY_AFFIX.fullmatch(text)):
        record = SourceRecord("unread", labels)
    else:
        return None
    check_record(record)
    return record


def table_records(clip: Clip, grid: Grid, *, separate_units: bool = False) -> list[SourceRecord]:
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
            for box, label in headers[1:]
            if (separate_units and _UNIT_COLUMN.fullmatch(label))
            or _QUANTITATIVE_HEADER.search(label)
            or any(_band(slot, box) and _value_like(raw) for body in bodies for slot, raw in body)
        ),
        default=grid.box[2],
    )
    description_columns = [
        box
        for box, label in headers
        if separate_units and box[2] <= first_data_column and _DESCRIPTION_COLUMN.fullmatch(label)
    ]
    item_id_columns = [
        box
        for box, label in headers
        if separate_units and box[2] <= first_data_column and _ITEM_ID_COLUMN.fullmatch(label)
    ]
    chains: dict[tuple[Box, str], list[tuple[Box, str]]] = {}
    for leaf in headers[1:]:
        hbox, _ = leaf
        ancestors: list[tuple[Box, str]] = []
        child = hbox
        ambiguous = False
        for earlier in reversed(rows[:leaf_index]):
            covering = [
                (box, text)
                for box, text in earlier
                if text and box[3] <= child[1] and box[0] < child[2] and box[2] > child[0]
            ]
            if not covering:
                continue
            if len(covering) != 1 or not _band(child, covering[0][0]):
                ambiguous = True
                break
            parent = covering[0]
            if parent[0][0] >= first_data_column and parent[1].casefold() != leaf[1].casefold():
                ancestors.insert(0, parent)
            child = parent[0]
        if not ambiguous:
            chains[leaf] = ancestors
    paths = {
        leaf: tuple(text.casefold() for _, text in (*ancestors, leaf))
        for leaf, ancestors in chains.items()
    }
    count = Counter(paths.values())
    unique_headers = [leaf for leaf, path in paths.items() if count[path] == 1]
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
            (box, text) for box, text in unique_headers if any(_band(slot, box) for slot, _ in body)
        ]
        lead = [
            box
            for box, raw in body
            if raw and box[2] <= first_data_column and any(char.isalnum() for char in raw)
        ]
        if not lead or not value_columns:
            continue
        descriptions = [
            box
            for box in lead
            if len(description_columns) == 1 and _band(box, description_columns[0])
        ]
        ids = [box for box in lead if len(item_id_columns) == 1 and _band(box, item_id_columns[0])]
        label_box = _span(lead)
        identity = []
        if len(descriptions) == len(ids) == 1 and set(lead) == {descriptions[0], ids[0]}:
            code = grid.read(ids[0])
            if _ITEM_CODE.fullmatch(code) and not code.casefold().startswith(("alt", "opt")):
                label_box = descriptions[0]
                identity = [clip.fragment(ids[0], code)]
        row = clip.fragment(label_box, grid.read(label_box))
        if not any(character.isalpha() for character in row.text):
            # A bare row code can only identify the row when its label is real text.
            continue
        for leaf in value_columns:
            ancestors = chains[leaf]
            try:
                fact = _table_record(
                    clip, grid, leaf, ancestors, body, row, separate_units=separate_units
                )
            except BindingError:
                continue
            if fact is not None:
                if section is not None or identity:
                    path = [section] if section is not None else []
                    fact = SourceRecord(
                        fact.kind, (*path, *identity, *fact.citations), fact.value_parts
                    )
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
        -min(3, height / 5) <= second[1] - first[3] <= min(24, max(height, 8))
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
        if _REFERENTIAL_SUBJECT.match(text):
            if paragraph and _related(paragraph[-1][0], box):
                paragraph.append((box, text))
            elif paragraph:
                groups.append(paragraph)
                paragraph = []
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
                    _LIST_ITEM.match(text)
                    and _REQUIRED_LIST.search(prior)
                    or not _LIST_ITEM.match(text)
                    and len(paragraph) > 1
                    and box[0] > paragraph[0][0][0] + 4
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
        if len(pieces[0][1]) <= 100 and (
            _STATUS_HEADING.match(pieces[0][1]) or _LIST_AUTHORITY.search(pieces[0][1])
        ):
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
        if word not in _IGNORED and (len(word) > 1 or word.isdecimal())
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
    names = _terms(" ".join(re.findall(r"\b[A-Z][\w-]{2,}(?=[\u2019\x27]s\b)", question)))
    order = sorted(
        range(len(records)),
        key=lambda index: (
            -len(terms[index] & codes),
            -len(terms[index] & names),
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
