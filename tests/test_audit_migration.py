"""Frozen-source and historical-data acceptance for the forward audit migration."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from civictrace.domain.audit import event_hash, genesis_hash
from civictrace.infrastructure.models_identity import AuditEvent, User, Workspace
from scripts.disposable_postgres import load_state, role_url
from scripts.migrate_postgres import _security_fingerprints, migrate
from tests.test_postgres_runtime import fresh_state
from tests.test_postgres_runtime import pg as shared_pg

pg = shared_pg


def test_frozen_0015_fingerprint_accepts_only_line_ending_variants(tmp_path):
    versions = tmp_path / "versions"
    contracts = tmp_path / "contracts"
    versions.mkdir()
    contracts.mkdir()
    source = versions / "0015_postgres_tenant_security.py"
    contract = contracts / "0015-ownership.json"
    code = b"x = 1\n# fixed source\n"
    data = b'{"tables": {}}\n'
    source.write_bytes(code)
    contract.write_bytes(data)
    module = SimpleNamespace(
        revision="0015_postgres_tenant_security",
        __file__=str(source),
        fingerprint=lambda: hashlib.sha256(source.read_bytes() + contract.read_bytes()).hexdigest(),
    )
    expected = {
        hashlib.sha256(a + b).hexdigest()
        for a in (code, code.replace(b"\n", b"\r\n"))
        for b in (data, data.replace(b"\n", b"\r\n"))
    }
    assert _security_fingerprints(module) == expected
    source.write_bytes(code.replace(b"x = 1", b"x = 2"))
    assert _security_fingerprints(module).isdisjoint(expected)


@pytest.mark.integration
@pytest.mark.parametrize("attack", ["invalid_hash", "fork", "invalid_context"])
def test_bad_legacy_history_blocks_0016_without_repair(pg, attack):
    path = fresh_state(pg)
    migrate(path, True, stop_after="0015_postgres_tenant_security")
    state = load_state(path)
    owner = create_engine(
        role_url(state, "ct_migrator"), connect_args={"options": "-c role=ct_owner"}
    )
    actor, wid = str(uuid4()), str(uuid4())
    instant = datetime(2026, 1, 1, tzinfo=UTC)
    previous = genesis_hash(wid)
    payload = {"kept": True}
    if attack == "invalid_context":
        payload["__audit_context_v2"] = {"schema": "audit-context-v2", "reason": "forged"}
    with Session(owner) as session:
        session.add(User(id=actor, issuer="legacy-audit-fixture", subject=actor))
        session.flush()
        session.add(Workspace(id=wid, name="Legacy audit fixture", created_by=actor))
        session.flush()
        first_hash = event_hash(
            previous,
            wid,
            actor,
            "legacy.fixture",
            "workspace",
            wid,
            instant.isoformat(),
            {},
            payload,
        )
        session.add(
            AuditEvent(
                id=str(uuid4()),
                workspace_id=wid,
                actor=actor,
                action="legacy.fixture",
                object_type="workspace",
                object_id=wid,
                timestamp=instant,
                before={},
                after=payload,
                prev_hash=previous,
                hash="f" * 64 if attack == "invalid_hash" else first_hash,
            )
        )
        if attack == "fork":
            for offset in (1, 2):
                stamp = instant + timedelta(seconds=offset)
                child_hash = event_hash(
                    first_hash,
                    wid,
                    actor,
                    "legacy.child",
                    "workspace",
                    wid,
                    stamp.isoformat(),
                    {},
                    {},
                )
                session.add(
                    AuditEvent(
                        id=str(uuid4()),
                        workspace_id=wid,
                        actor=actor,
                        action="legacy.child",
                        object_type="workspace",
                        object_id=wid,
                        timestamp=stamp,
                        before={},
                        after={},
                        prev_hash=first_hash,
                        hash=child_hash,
                    )
                )
        session.commit()
    with owner.connect() as connection:
        before = list(connection.execute(text("SELECT * FROM audit_events ORDER BY id")).mappings())
    with pytest.raises(ValueError, match="recovery required"):
        migrate(path, True)
    with owner.connect() as connection:
        assert (
            list(connection.execute(text("SELECT * FROM audit_events ORDER BY id")).mappings())
            == before
        )
        assert (
            connection.execute(text("SELECT max(revision) FROM schema_migrations")).scalar_one()
            == "0015_postgres_tenant_security"
        )
        assert (
            connection.execute(
                text("SELECT count(*) FROM pg_indexes WHERE indexname='ct_audit_prev_unique'")
            ).scalar_one()
            == 0
        )
    owner.dispose()
