"""Verifier guards use disposable files only; never open retained Riverside data."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from scripts.verify_p1_readonly import (
    PROTECTED,
    ReadonlyError,
    ReadonlyStore,
    inventory,
    main,
    readonly_connection,
    sha256,
)


@pytest.fixture
def database(tmp_path: Path) -> Path:
    path = tmp_path / "disposable.sqlite"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sentinel (value TEXT)")
        connection.execute("INSERT INTO sentinel VALUES ('preserve')")
    return path


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM sentinel",
        "UPDATE sentinel SET value = 'changed'",
        "INSERT INTO sentinel VALUES ('invented')",
        "CREATE TABLE invented (id INTEGER)",
        "CREATE TEMP TABLE invented (id INTEGER)",
        "DROP TABLE sentinel",
        "PRAGMA query_only=OFF",
        "PRAGMA journal_mode=WAL",
        "ATTACH DATABASE ':memory:' AS other",
    ],
)
def test_sqlite_refuses_writes_and_guard_disable(database: Path, statement: str) -> None:
    before = database.read_bytes()
    connection = readonly_connection(database)
    try:
        assert connection.execute("PRAGMA query_only").fetchone() == (1,)
        assert connection.execute("SELECT value FROM sentinel").fetchall() == [("preserve",)]
        with pytest.raises(sqlite3.DatabaseError):
            connection.execute(statement)
        assert connection.execute("PRAGMA query_only").fetchone() == (1,)
    finally:
        connection.close()
    assert database.read_bytes() == before
    assert sorted(path.name for path in database.parent.iterdir()) == [database.name]


def test_missing_database_is_never_created(tmp_path: Path) -> None:
    path = tmp_path / "absent.sqlite"
    with pytest.raises(FileNotFoundError):
        readonly_connection(path)
    assert not path.exists()


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_existing_companions_are_refused_and_preserved(database: Path, suffix: str) -> None:
    path = Path(str(database) + suffix)
    path.write_bytes(b"do not remove or ignore uncheckpointed data")
    before = database.read_bytes()
    with pytest.raises(ReadonlyError, match="companion"):
        readonly_connection(database)
    assert database.read_bytes() == before
    assert path.read_bytes() == b"do not remove or ignore uncheckpointed data"


def test_store_refuses_writes_traversal_and_missing_root(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        ReadonlyStore(tmp_path / "absent")
    assert not (tmp_path / "absent").exists()
    root = tmp_path / "store"
    root.mkdir()
    (root / "evidence").write_bytes(b"immutable original")
    (tmp_path / "outside").write_bytes(b"outside")
    store = ReadonlyStore(root)
    assert store.get("evidence") == b"immutable original"
    with pytest.raises(ReadonlyError, match="writes"):
        store.put_if_absent("evidence", b"replacement")
    for key in ("../outside", str(tmp_path / "outside")):
        with pytest.raises(ReadonlyError):
            store.get(key)
    assert (root / "evidence").read_bytes() == b"immutable original"


def test_inventory_detects_changed_bytes_new_files_and_empty_directories(tmp_path: Path) -> None:
    for relative in PROTECTED:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix:
            path.write_bytes(b"preserved")
        else:
            path.mkdir()
    before = inventory(tmp_path)
    assert before[PROTECTED[0]] == sha256(b"preserved")
    (tmp_path / PROTECTED[0]).write_bytes(b"mutated")
    assert inventory(tmp_path) != before
    (tmp_path / PROTECTED[0]).write_bytes(b"preserved")
    assert inventory(tmp_path) == before
    extra = tmp_path / PROTECTED[1] / "unexpected"
    extra.mkdir()
    assert inventory(tmp_path) != before
    extra.rmdir()
    extra.write_bytes(b"new file")
    assert inventory(tmp_path) != before


def test_main_fails_closed_on_missing_protected_paths_without_creating_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--root", str(tmp_path)]) == 1
    assert '"result": "failed"' in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []
