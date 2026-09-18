"""PostgreSQL RLS tests (integration). Skipped unless TEST_POSTGRES=1 with a live DB.

Run: TEST_POSTGRES=1 DATABASE_URL=postgresql+psycopg://... pytest -m integration
Covers EXECUTION.md Phase 1: direct-SQL cross-case access denied under RLS.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.integration

if os.environ.get("TEST_POSTGRES") != "1":
    pytest.skip("postgres RLS tests require TEST_POSTGRES=1", allow_module_level=True)


def test_rls_blocks_cross_case_select():  # type: ignore[no-untyped-def]
    from sqlalchemy import text

    from civictrace.infrastructure.db import session_factory

    url = os.environ["DATABASE_URL"]
    s = session_factory(url)()
    # Attacker sets a foreign workspace claim and selects another case's row.
    s.execute(
        text(
            "SELECT set_config('app.workspace_id', 'other-ws', true), "
            "set_config('app.user_id', 'attacker', true)"
        )
    )
    rows = s.execute(text("SELECT id FROM cases LIMIT 1")).all()
    assert rows == []
    s.close()
