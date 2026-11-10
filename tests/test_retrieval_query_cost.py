"""Measured metadata lookup cost, selected-corpus semantics and scope isolation."""

from __future__ import annotations

import re
from contextlib import contextmanager
from uuid import uuid4

import pymupdf
import pytest
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError

from civictrace.application import cases, ingest, retrieval
from civictrace.application.authz import ActorContext
from civictrace.domain.identity import CaseScope, DomainError
from civictrace.domain.integrity import IntegrityError
from civictrace.infrastructure.postgres_context import set_scope
from civictrace.infrastructure.storage import FilesystemObjectStore
from tests.test_command_transactions import database as shared_database
from tests.test_command_transactions import world as shared_world

database = shared_database
world = shared_world


@pytest.fixture
def corpus(world, tmp_path):
    store = FilesystemObjectStore(tmp_path / "metadata-store")

    def add(ctx, index):
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((60, 80), f"Synthetic metadata document {index}")
            content = document.tobytes()
        with world["connect"]() as session:
            set_scope(session, ctx.user_id, ctx.workspace_id, ctx.case_id)
            upload = ingest.create_upload_session(
                session,
                ctx,
                filename=f"metadata-{index}.pdf",
                declared_mime="application/pdf",
                declared_size=len(content),
                source_type="uploaded",
                access_basis="synthetic test",
                idempotency_key=f"metadata-{index}",
            )
            ingest.store_session_bytes(session, ctx, upload.id, content, store)
            return ingest.finalize_upload(session, ctx, upload.id, store)

    versions = [add(world["ctx"], index) for index in range(12)]
    with world["connect"]() as session:
        foreign_case = cases.create_case(
            session,
            ActorContext(world["actor"], world["workspace"]),
            CaseScope(title="Other metadata case"),
        ).id
    foreign = add(ActorContext(world["actor"], world["workspace"], foreign_case), "foreign-private")
    return {**world, "versions": versions, "foreign": foreign}


@contextmanager
def fact_queries(world):
    statements = []
    engine = world["factory"].kw["bind"]

    def capture(connection, cursor, statement, parameters, context, many):
        if statement.lstrip().upper().startswith("SELECT") and re.search(
            r"\bFROM\s+(?:source_versions|sources|original_artifacts)\b", statement, re.I
        ):
            statements.append({"sql": statement, "parameter_count": len(parameters)})

    event.listen(engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", capture)


def test_metadata_parent_lookups_have_constant_round_trip_cost(corpus, record_property):
    first = corpus["versions"][0]
    with corpus["connect"]() as session, fact_queries(corpus) as queries:
        one = retrieval._source_facts(session, corpus["ctx"], {first.version_id})
    one_count = len(queries)
    with corpus["connect"]() as session, fact_queries(corpus) as queries:
        many = retrieval._source_facts(session, corpus["ctx"])
    many_count = len(queries)
    record_property("metadata_one_version_queries", one_count)
    record_property("metadata_twelve_versions_queries", many_count)
    assert one == {first.version_id: many[first.version_id]}
    assert len(many) == 12
    assert many_count <= 3, f"Twelve versions required {many_count} metadata SELECTs"
    assert many_count == one_count


def test_selected_corpus_and_field_values_are_preserved(corpus):
    chosen = corpus["versions"][3]
    with corpus["connect"]() as session:
        facts = retrieval._source_facts(
            session, corpus["ctx"], {chosen.version_id, corpus["foreign"].version_id}
        )
        assert facts == {
            chosen.version_id: {
                "source_id": chosen.source_id,
                "source_type": "uploaded",
                "detected_mime": "application/pdf",
                "original_filename": "metadata-3.pdf",
                "asserted_effective_date": "",
                "asserted_publisher_date": "",
            }
        }
        assert retrieval._source_facts(session, corpus["ctx"], set()) == {}
        assert retrieval._source_facts(session, corpus["ctx"], {str(uuid4())}) == {}


def test_revoked_reader_is_denied_before_loading_metadata(corpus):
    with corpus["connect"]() as session:
        cases.set_membership(
            session, corpus["ctx"], corpus["case"], corpus["target"], "investigator", "revoked"
        )
    with fact_queries(corpus) as queries:
        with pytest.raises((DomainError, IntegrityError, DBAPIError)) as denied:
            # PostgreSQL can deny the revoked principal while issuing scope,
            # before the application metadata command is reached at all.
            with corpus["connect"](corpus["target"]) as session:
                retrieval._source_facts(
                    session, ActorContext(corpus["target"], corpus["workspace"], corpus["case"])
                )
        if isinstance(denied.value, DBAPIError):
            assert getattr(denied.value.orig, "sqlstate", "") == "42501"
    assert queries == []


def test_large_metadata_corpus_uses_bounded_parent_batches(corpus, record_property):
    from sqlalchemy.orm import Session

    from civictrace.infrastructure.models_corpus import Source, SourceVersion

    # A synthetic owner fixture creates metadata rows referencing an already valid
    # original. No native parsing, invented bytes, runtime grants or real data.
    with Session(corpus["owner"]) as owner:
        original = owner.get(SourceVersion, corpus["versions"][0].version_id).artifact_id
        sources = [
            Source(
                id=str(uuid4()),
                workspace_id=corpus["workspace"],
                case_id=corpus["case"],
                original_filename=f"bulk-{index}.pdf",
                created_by=corpus["actor"],
            )
            for index in range(501)
        ]
        owner.add_all(sources)
        owner.flush()
        owner.add_all(
            [
                SourceVersion(
                    id=str(uuid4()),
                    source_id=source.id,
                    workspace_id=corpus["workspace"],
                    case_id=corpus["case"],
                    artifact_id=original,
                )
                for source in sources
            ]
        )
        owner.commit()
    with corpus["connect"]() as session, fact_queries(corpus) as queries:
        facts = retrieval._source_facts(session, corpus["ctx"])
    assert len(facts) == 513
    assert len(queries) == 4  # versions + two source batches + one artifact batch
    assert max(query["parameter_count"] for query in queries) <= 502
    assert all(facts[source_id]["detected_mime"] == "application/pdf" for source_id in facts)
    record_property("metadata_513_versions_queries", len(queries))
    record_property(
        "metadata_max_bound_parameters", max(query["parameter_count"] for query in queries)
    )
