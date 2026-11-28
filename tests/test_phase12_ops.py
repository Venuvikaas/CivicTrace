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
def _restore_session_override(monkeypatch):  # type: ignore[no-untyped-def]
    """Drill scripts rebind the API session override to their own harness.

    Restore conftest's shared TestingSession override afterwards so later
    test modules keep talking to the same in-memory database.
    """
    # Drill harnesses also change this environment variable directly.
    import os

    previous_store = os.environ.get("CIVICTRACE_STORE_PATH")
    if previous_store is None:
        monkeypatch.delenv("CIVICTRACE_STORE_PATH", raising=False)
    else:
        monkeypatch.setenv("CIVICTRACE_STORE_PATH", previous_store)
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

    package = tmp_path / "canonical.zip"
    result = subprocess.run(  # noqa: S603 — pinned disposable local demo
        [
            sys.executable,
            "scripts/demo.py",
            "--offline",
            "--profile",
            "core",
            "--unsafe-synthetic-fixtures",
            "--package",
            str(package),
        ],
        cwd=Path(__file__).resolve().parents[1],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "demo profile=core: PASS" in result.stdout
    assert package.exists()
    # Back up only this invocation's disposable store, never a runtime/default store.
    store = Path(
        next(
            line.removeprefix("demo store=")
            for line in result.stdout.splitlines()
            if line.startswith("demo store=")
        )
    )
    assert store.is_dir()
    before = package.read_bytes()
    summary = drill.run(package, store=store)
    assert package.read_bytes() == before
    assert summary["steps"]["restored_store_identical"]["pass"]
    assert summary["steps"]["source_store_unchanged"]["pass"]
    assert summary["pass"] is True, summary
