"""Public command composition must have one durable transaction on both backends."""

from __future__ import annotations

import pytest
from sqlalchemy import event

from civictrace.application import ai, cases, claims
from civictrace.application.integrity import guarded
from civictrace.application.transactions import command_commit
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.models_ai import AIProposal
from civictrace.infrastructure.models_claims import Claim
from civictrace.infrastructure.models_identity import AuditEvent, Case, OutboxEvent
from civictrace.infrastructure.postgres_context import set_scope
from tests.test_command_transactions import database as shared_database
from tests.test_command_transactions import world as shared_world

database = shared_database
world = shared_world


def counts(session, world):
    return (session.query(OutboxEvent).count(),) + tuple(
        session.query(model).filter_by(workspace_id=world["workspace"]).count()
        for model in (Claim, AuditEvent)
    )


def proposal(world):
    with world["connect"]() as session:
        claims.seed_pack(session, world["ctx"])
        row = ai.propose(
            session,
            world["ctx"],
            "typed_claim_suggestion",
            {"template_key": "quantity-variance-v1", "fact_text": "Quantities require review."},
        )
        assert row.status == "proposed", row.failure_reasons
        return row.id


def test_nested_case_commands_rollback_with_the_parent(world):
    @guarded("source_write")
    def parent(session, ctx):
        cases.update_case(session, ctx, world["case"], {"title": "Nested one"}, 1)
        cases.update_case(session, ctx, world["case"], {"title": "Nested two"}, 2)
        raise RuntimeError("parent failed after child commands")

    with world["connect"]() as session:
        before = counts(session, world)
        with pytest.raises(RuntimeError, match="parent failed"):
            parent(session, world["ctx"])
        session.commit()
    with world["connect"]() as session:
        row = session.get(Case, world["case"])
        assert (row.title, row.version_no) == ("Initial case", 1)
        assert counts(session, world) == before


def test_ai_acceptance_audit_failure_cannot_leave_a_created_claim(world, monkeypatch):
    identity = proposal(world)

    def fail(*args, **kwargs):
        raise RuntimeError("late ai acceptance audit failure")

    with world["connect"]() as session:
        before = counts(session, world)
        with monkeypatch.context() as patch:
            patch.setattr(ai, "_audit", fail)
            with pytest.raises(RuntimeError, match="late ai acceptance"):
                ai.accept(session, world["ctx"], identity, reason="Human reviewed proposed wording")
        session.commit()
    with world["connect"]() as session:
        assert session.get(AIProposal, identity).status == "proposed"
        assert counts(session, world) == before


def test_ai_acceptance_success_commits_claim_and_disposition_once(world):
    identity = proposal(world)
    commits = []
    with world["connect"]() as session:
        event.listen(session, "after_commit", lambda _: commits.append(True))
        result = ai.accept(
            session, world["ctx"], identity, reason="Human reviewed proposed wording"
        )
        assert len(commits) == 1
    with world["connect"]() as session:
        row = session.get(Claim, result["created"]["claim_id"])
        assert row.state == "draft" and row.version_no == 1
        assert session.get(AIProposal, identity).status == "accepted"
        actions = {
            row.action
            for row in session.query(AuditEvent).filter_by(workspace_id=world["workspace"])
        }
        assert {"claim.create", "ai.accept"} <= actions


@pytest.mark.parametrize("attempt_commit", [True, False])
def test_caught_child_failure_aborts_the_whole_command(world, attempt_commit):
    @guarded("source_write")
    def parent(session, ctx):
        cases.update_case(session, ctx, world["case"], {"title": "Must roll back"}, 1)
        try:
            cases.update_case(session, ctx, world["case"], {"title": "Wrong version"}, 99)
        except cases._Conflict:
            pass
        if attempt_commit:
            command_commit(session)

    with world["connect"]() as session:
        with pytest.raises(IntegrityError) as caught:
            parent(session, world["ctx"])
        assert caught.value.code == "command_aborted"
        session.commit()
        # A later explicitly reauthorized operation can use the same session.
        set_scope(session, world["actor"], world["workspace"], world["case"])
        cases.update_case(session, world["ctx"], world["case"], {"title": "Fresh operation"}, 1)
    with world["connect"]() as session:
        row = session.get(Case, world["case"])
        assert (row.title, row.version_no) == ("Fresh operation", 2)
        updates = (
            session.query(AuditEvent)
            .filter_by(workspace_id=world["workspace"], action="case.update")
            .all()
        )
        assert len(updates) == 1


def test_failed_outer_commit_rolls_back_claim_and_proposal_together(world):
    identity = proposal(world)

    def fail(_):
        raise RuntimeError("injected outer commit failure")

    with world["connect"]() as session:
        before = counts(session, world)
        event.listen(session, "before_commit", fail)
        with pytest.raises(RuntimeError, match="outer commit failure"):
            ai.accept(session, world["ctx"], identity, reason="Human reviewed proposed wording")
        event.remove(session, "before_commit", fail)
        session.commit()
    with world["connect"]() as session:
        assert session.get(AIProposal, identity).status == "proposed"
        assert counts(session, world) == before
