"""Synthetic record-binding tests separate geometry and scope from model output."""

from dataclasses import replace

import pytest

from civictrace.application.ai import validate_output
from civictrace.domain.ai_ops import SUMMARY_OPERATION
from civictrace.evidence.record_summary import (
    BindingError,
    Box,
    Fragment,
    ProseAnchor,
    bind_prose_fact,
    bind_table_fact,
    normalize,
    render,
)

TABLE: Box = (0, 0, 120, 100)
ROW = Fragment("row", "a" * 64, 2, (0, 35, 40, 55), "Requested disbursement")
HEADER = Fragment("header", "a" * 64, 2, (50, 10, 75, 30), "Current period")
VALUE = Fragment("value", "a" * 64, 2, (55, 42, 68, 51), "$ 1,200.25")


def test_table_renderer_is_exact_and_keeps_three_citations() -> None:
    result = render((bind_table_fact(TABLE, ROW, HEADER, VALUE),))
    assert result["sentences"] == [
        {
            "text": "Requested disbursement · Current period · $ 1,200.25",
            "citations": ["row", "header", "value"],
        }
    ]
    assert not validate_output(
        SUMMARY_OPERATION, result, [{"handle": part.handle} for part in (ROW, HEADER, VALUE)]
    )


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (replace(VALUE, box=(55, 42, 80, 51)), "column_not_bound"),
        (replace(VALUE, box=(55, 42, 68, 56)), "row_not_bound"),
        (replace(VALUE, box=(80, 41, 95, 51)), "column_not_bound"),
        (replace(VALUE, box=(55, 60, 68, 70)), "row_not_bound"),
        (replace(VALUE, page=3), "distinct_fragments_on_one_source_page_required"),
        (replace(VALUE, source_sha256="b" * 64), "distinct_fragments_on_one_source_page_required"),
        (replace(VALUE, text="  "), "blank_fragment"),
        (replace(VALUE, box=(55, 50, 68, 60)), "row_not_bound"),
        (replace(VALUE, box=(55, 95, 68, 105)), "outside_table"),
        (replace(VALUE, text="The project was finished."), "unsafe_fragment"),
        (replace(VALUE, text="Approved as ｃｏｍｐｌｅｔｅ."), "unsafe_fragment"),
    ],
)
def test_rejects_wrong_cell_or_unusable_source(value: Fragment, reason: str) -> None:
    with pytest.raises(BindingError, match=reason):
        bind_table_fact(TABLE, ROW, HEADER, value)


def test_group_header_preserves_units_only_when_bound_to_leaf_column() -> None:
    group = replace(HEADER, handle="group", box=(50, 0, 110, 10), text="Extension (days)")
    fact = bind_table_fact(TABLE, ROW, HEADER, VALUE, (group,))
    assert fact.text == "Requested disbursement · Extension (days) · Current period · $ 1,200.25"
    assert fact.citations == (ROW, group, HEADER, VALUE)
    unrelated = replace(group, box=(54, 0, 110, 10))
    with pytest.raises(BindingError, match="group_header_not_bound"):
        bind_table_fact(TABLE, ROW, HEADER, VALUE, (unrelated,))


def test_blank_value_detected_even_when_header_cannot_be_rendered() -> None:
    guarded_header = replace(HEADER, text="Final Completion")
    with pytest.raises(BindingError, match="blank_fragment"):
        bind_table_fact(TABLE, ROW, guarded_header, replace(VALUE, text="$"))
    with pytest.raises(BindingError, match="unsafe_fragment"):
        bind_table_fact(TABLE, ROW, guarded_header, VALUE)


def _anchor(clause: str, text: str) -> ProseAnchor:
    start = text.index(clause)
    return ProseAnchor(start, start + len(clause), clause)


def test_prose_renderer_preserves_all_material_text_even_between_anchors() -> None:
    fragment = replace(
        VALUE,
        text=(
            "The proposal would extend the deadline.\nThe extension requires a joint signature."
            " The existing date still applies until the parties sign."
        ),
    )
    text = normalize(fragment.text)
    parts = (
        _anchor("would extend the deadline", text),
        _anchor("The proposal", text),
        _anchor("requires a joint signature", text),
    )
    fact = bind_prose_fact(fragment, parts)
    assert fact.citations == (fragment,)
    assert f"“{text}”" in fact.text
    assert "existing date still applies" in fact.text


def test_prose_rejects_invented_condition_and_collapsed_status() -> None:
    fragment = replace(VALUE, text="The proposal would extend the deadline only if signed.")
    text = normalize(fragment.text)
    parts = (
        _anchor("would extend the deadline", text),
        ProseAnchor(42, 47, "approved"),
    )
    with pytest.raises(BindingError, match="prose_anchor_not_bound"):
        bind_prose_fact(fragment, parts)
    with pytest.raises(BindingError, match="distinct_prose_anchors_required"):
        bind_prose_fact(fragment, ())


def test_prose_rejects_ambiguous_anchor_with_repeated_wording() -> None:
    text = "The request was deferred. The appeal was deferred."
    fragment = replace(VALUE, text=text)
    with pytest.raises(BindingError, match="ambiguous_prose_anchor"):
        bind_prose_fact(fragment, (_anchor("was deferred", text),))


def test_visual_measurement_symbols_remain_intact() -> None:
    measurement = replace(VALUE, text="2.50 m²")
    assert bind_table_fact(TABLE, ROW, HEADER, measurement).text.endswith("2.50 m²")


def test_selector_only_gets_ephemeral_ids_and_cannot_change_facts(monkeypatch) -> None:
    from threading import Event

    from civictrace.evidence.record_summary import select_records
    from civictrace.infrastructure import ai_local

    def complete(_model, prompt, _schema, _cancel):
        assert b"internal-dataset-key" not in prompt
        assert b"Current period" in prompt
        return b'{"selected":["r01"]}'

    monkeypatch.setattr(ai_local, "artifacts", lambda: object())
    monkeypatch.setattr(ai_local, "_complete", complete)
    assert select_records(
        "What was requested?", {"internal-dataset-key": "Current period · $40"}, Event()
    ) == ("internal-dataset-key",)


@pytest.mark.parametrize("selection", [b'{"selected":["r02"]}', b'{"selected":["r01","r01"]}'])
def test_selector_rejects_unknown_or_duplicate_ids(monkeypatch, selection) -> None:
    from threading import Event

    from civictrace.evidence.record_summary import select_records
    from civictrace.infrastructure import ai_local

    monkeypatch.setattr(ai_local, "artifacts", lambda: object())
    monkeypatch.setattr(ai_local, "_complete", lambda *_: selection)
    with pytest.raises(BindingError, match="invalid_record_selection"):
        select_records("What was requested?", {"seen-key": "Current period · $40"}, Event())


def test_selector_payload_keeps_records_atomic_under_escaped_utf8_budget(monkeypatch) -> None:
    import json
    from threading import Event

    from civictrace.evidence.record_summary import RECORD_SELECTION_BYTES, select_records

    def complete(prompt: bytes, schema: str, _cancel: Event) -> bytes:
        source = prompt.decode().split("<|im_start|>user\n", 1)[1].split("<|im_end|>", 1)[0]
        assert len(source.encode()) <= RECORD_SELECTION_BYTES
        payload = json.loads(source)
        assert payload == [
            {"review_question": "Which figure is recorded?"},
            {"id": "r01", "text": "Balance · 7"},
        ]
        assert json.loads(schema)["properties"]["selected"]["items"]["enum"] == ["r01"]
        return b'{"selected":["r01"]}'

    assert select_records(
        "Which figure is recorded?",
        {"over": "界<" * 900, "valid": "Balance · 7"},
        Event(),
        complete=complete,
    ) == ("valid",)
