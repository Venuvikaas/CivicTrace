"""Audit context and clock integrity, including actual restricted PostgreSQL."""

from __future__ import annotations

import copy
from datetime import UTC, datetime

import pytest

from civictrace.application import cases
from civictrace.domain.audit import canonical_ts, event_hash, genesis_hash, verify_chain
from civictrace.infrastructure.models_identity import AuditEvent
from tests.test_command_transactions import database as shared_database
from tests.test_command_transactions import world as shared_world

database = shared_database
world = shared_world


def events(session, world):
    return [
        {
            "id": row.id,
            "workspace_id": row.workspace_id,
            "case_id": row.case_id,
            "actor": row.actor,
            "action": row.action,
            "object_type": row.object_type,
            "object_id": row.object_id,
            "reason": row.reason,
            "request_id": row.request_id,
            "trace_id": row.trace_id,
            "timestamp": row.timestamp.isoformat(),
            "before": row.before,
            "after": row.after,
            "prev_hash": row.prev_hash,
            "hash": row.hash,
        }
        for row in session.query(AuditEvent)
        .filter_by(workspace_id=world["workspace"])
        .order_by(AuditEvent.timestamp, AuditEvent.id)
    ]


@pytest.mark.parametrize("field", ["id", "case_id", "reason", "request_id", "trace_id"])
def test_audit_metadata_tamper_is_detected(world, field):
    with world["connect"]() as session:
        cases.update_case(
            session,
            world["ctx"],
            world["case"],
            {"title": "Audited edit"},
            1,
            reason="Inspected source material",
        )
        chain = events(session, world)
    assert verify_chain(chain, world["workspace"])[0]
    changed = copy.deepcopy(chain)
    changed[-1][field] = "tampered-metadata"
    ok, detail = verify_chain(changed, world["workspace"])
    assert not ok, (field, detail)


def test_clock_rollback_cannot_fork_or_reorder_the_chain(world, monkeypatch):
    with world["connect"]() as session:
        prior = events(session, world)[-1]
    monkeypatch.setattr(cases, "utcnow", lambda: datetime(2020, 1, 1, tzinfo=UTC))
    with world["connect"]() as session:
        cases.update_case(session, world["ctx"], world["case"], {"title": "Clock edit one"}, 1)
        cases.update_case(session, world["ctx"], world["case"], {"title": "Clock edit two"}, 2)
        chain = events(session, world)
    first, second = chain[-2:]
    assert canonical_ts(first["timestamp"]) > canonical_ts(prior["timestamp"])
    assert canonical_ts(second["timestamp"]) > canonical_ts(first["timestamp"])
    assert first["prev_hash"] == prior["hash"] and second["prev_hash"] == first["hash"]
    assert verify_chain(chain, world["workspace"])[0]


def test_request_correlation_is_bound_to_the_audit(world):
    with world["connect"]() as session:
        session.info["ct_request_id"] = "server-correlation-fixture"
        session.info["ct_trace_id"] = "server-trace-fixture"
        cases.update_case(session, world["ctx"], world["case"], {"title": "Correlated edit"}, 1)
        row = events(session, world)[-1]
    assert row["request_id"] == "server-correlation-fixture"
    assert row["trace_id"] == "server-trace-fixture"
    assert row["after"]["__audit_context_v2"]["request_id"] == "server-correlation-fixture"


def test_wrong_workspace_is_rejected_even_when_hashes_recompute():
    event = {
        "workspace_id": "foreign",
        "actor": "actor",
        "action": "test",
        "object_type": "case",
        "object_id": "case",
        "timestamp": "2026-01-01T00:00:00+00:00",
        "before": {},
        "after": {},
        "prev_hash": genesis_hash("expected"),
    }
    event["hash"] = event_hash(
        event["prev_hash"],
        event["workspace_id"],
        event["actor"],
        event["action"],
        event["object_type"],
        event["object_id"],
        event["timestamp"],
        {},
        {},
    )
    assert not verify_chain([event], "expected")[0]


@pytest.mark.parametrize("database", ["postgres"], indirect=True)
@pytest.mark.parametrize(
    "attack", ["missing_context", "reason_mismatch", "fork", "backdate", "future_timestamp"]
)
def test_restricted_postgres_rejects_unbound_or_invalid_appends(world, attack):
    from sqlalchemy.exc import IntegrityError as DatabaseIntegrityError

    with world["connect"]() as session:
        before = session.query(AuditEvent).filter_by(workspace_id=world["workspace"]).count()
        event = cases._audit(
            session,
            world["workspace"],
            world["actor"],
            "audit.fixture",
            "case",
            world["case"],
            case_id=world["case"],
            reason="Original reason",
        )
        if attack == "missing_context":
            event.after = {}
        elif attack == "reason_mismatch":
            event.reason = "Altered after hashing"
        elif attack == "fork":
            event.prev_hash = genesis_hash(world["workspace"])
        elif attack == "backdate":
            event.timestamp = datetime(2020, 1, 1, tzinfo=UTC)
        else:
            event.timestamp = datetime(2099, 1, 1, tzinfo=UTC)
        event.hash = event_hash(
            event.prev_hash,
            event.workspace_id,
            event.actor,
            event.action,
            event.object_type,
            event.object_id,
            event.timestamp.isoformat(),
            event.before,
            event.after,
        )
        with pytest.raises(DatabaseIntegrityError):
            session.commit()
        session.rollback()
    with world["connect"]() as check:
        assert check.query(AuditEvent).filter_by(workspace_id=world["workspace"]).count() == before


@pytest.mark.parametrize("database", ["postgres"], indirect=True)
def test_audit_position_cannot_read_another_scope(world):
    from uuid import uuid4

    from sqlalchemy import text
    from sqlalchemy.exc import ProgrammingError

    with world["connect"]() as session:
        with pytest.raises(ProgrammingError) as raised:
            session.execute(
                text("SELECT * FROM ct_security.audit_position(:w)"), {"w": str(uuid4())}
            )
        assert raised.value.orig.sqlstate == "42501"
        session.rollback()


def test_legacy_history_is_explicit_and_can_be_refused():
    legacy = {
        "workspace_id": "legacy-workspace",
        "actor": "old-reviewer",
        "action": "legacy.action",
        "object_type": "case",
        "object_id": "case",
        "timestamp": "2026-01-01T00:00:00Z",
        "before": {},
        "after": {},
        "prev_hash": genesis_hash("legacy-workspace"),
    }
    legacy["hash"] = event_hash(
        legacy["prev_hash"],
        legacy["workspace_id"],
        legacy["actor"],
        legacy["action"],
        legacy["object_type"],
        legacy["object_id"],
        legacy["timestamp"],
        {},
        {},
    )
    ok, detail = verify_chain([legacy], "legacy-workspace")
    assert ok and "1 legacy" in detail
    assert not verify_chain([legacy], "legacy-workspace", require_context=True)[0]


@pytest.mark.parametrize(
    "malformation",
    [
        {},
        {"workspace_id": "ws", "prev_hash": "x"},
        {"workspace_id": "ws", "prev_hash": genesis_hash("ws"), "after": []},
    ],
)
def test_malformed_audit_data_is_a_failed_verdict(malformation):
    assert not verify_chain([malformation], "ws")[0]


@pytest.mark.parametrize("value", ["x" * 200, "contains whitespace", "contains/slash"])
def test_sqlite_correlation_headers_are_bounded_before_persistence(client, value):
    from tests.conftest import TestingSession, headers_for

    response = client.post(
        "/api/v1/workspaces",
        json={"name": "Correlation fixture"},
        headers={**headers_for("audit-correlation"), "x-correlation-id": value},
    )
    assert response.status_code == 201, response.text
    correlation = response.headers["x-correlation-id"]
    assert 1 <= len(correlation) <= 64 and correlation != value
    with TestingSession() as session:
        row = session.query(AuditEvent).filter_by(workspace_id=response.json()["id"]).one()
        assert row.request_id == correlation


@pytest.mark.parametrize("database", ["postgres"], indirect=True)
def test_aborted_position_cannot_be_replayed_in_another_transaction(world):
    from sqlalchemy.exc import IntegrityError as DatabaseIntegrityError

    with world["connect"]() as first:
        event = cases._audit(
            first,
            world["workspace"],
            world["actor"],
            "audit.fixture",
            "case",
            world["case"],
            case_id=world["case"],
        )
        values = {
            column.name: getattr(event, column.name) for column in AuditEvent.__table__.columns
        }
        first.rollback()
    with world["connect"]() as replay:
        replay.add(AuditEvent(**values))
        with pytest.raises(DatabaseIntegrityError):
            replay.commit()
        replay.rollback()
