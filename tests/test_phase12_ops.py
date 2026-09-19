"""Phase 12 operations drills: load probe, chaos drill, backup/restore.

Small-N variants so CI stays fast; the full gates run via make targets."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import backup_restore_drill as drill  # noqa: E402
import chaos_test  # noqa: E402
import load_test  # noqa: E402
import pytest  # noqa: E402

from apps.api.deps import get_session  # noqa: E402
from apps.api.main import app  # noqa: E402
from tests.conftest import TestingSession  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_session_override():  # type: ignore[no-untyped-def]
    """Drill scripts rebind the API session override to their own harness.

    Restore conftest's shared TestingSession override afterwards so later
    test modules keep talking to the same in-memory database.
    """
    yield

    def _override():  # type: ignore[no-untyped-def]
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _override


def test_load_probe_small() -> None:
    summary = load_test.run(iterations=3)
    assert summary["failures"] == 0
    assert summary["pass"] is True


def test_chaos_drill() -> None:
    summary = chaos_test.run()
    assert summary["pass"] is True, summary


def test_backup_restore_roundtrip(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import subprocess

    subprocess.run(
        [sys.executable, "scripts/demo.py", "--offline", "--profile", "core"],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
        capture_output=True,
    )
    package = Path(__file__).resolve().parents[1] / "build" / "canonical.zip"
    assert package.exists()
    summary = drill.run(package)
    assert summary["pass"] is True, summary
