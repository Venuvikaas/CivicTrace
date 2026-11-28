"""Legacy gate entry now requires the guarded disposable runtime, not DATABASE_URL."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.test_postgres_runtime import pg, scope  # noqa:F401 -- shared real-PG fixture

pytestmark = pytest.mark.integration


def test_plain_workspace_settings_are_not_authority(request: pytest.FixtureRequest) -> None:
    database = request.getfixturevalue("pg")
    with database["runtime"].begin() as connection:
        b = database["rows"]["ids"]["b"]
        connection.execute(
            text("SELECT set_config('app.workspace_id',:w,true),set_config('app.user_id',:u,true)"),
            {"w": b["workspaces"], "u": b["users"]},
        )
        assert connection.execute(text("SELECT count(*) FROM cases")).scalar_one() == 0
        scope(database, connection, "a")
        assert connection.execute(text("SELECT id FROM cases")).scalars().all() == [
            database["rows"]["ids"]["a"]["cases"]
        ]
