"""Non-mutating regression against the retained, unmigrated Riverside case.

Requires an explicit repository --root. Opens only an existing SQLite file with
mode=ro, immutable=1 and query_only; refuses journal/WAL companions. TestClient
runs in-process with read-only sessions and an existing principal, without auth
auto-provisioning, service ports, migrations, backups or generated source copies.
Reports SHA-256 inventories before/after even when an application check fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WORKSPACE = "ddf9f031-2ad2-425f-9a3c-05a3ef5bc59c"
CASE = "f97bc654-b885-4c9f-9573-b4c2d389a575"
CLAIM = "429fde68-5bd0-47e8-8244-830be2cc01d9"
VERSION = "e95c8bc2-963a-4d35-8d6b-0bcaa680f00c"
PROTECTED = (
    "var/local/civictrace.db",
    "var/local/store",
    "var/local/investigation-demo/state.json",
    "fixtures/demo/riverside-2024/generated",
)
SIDECARS = ("-wal", "-shm", "-journal")


class ReadonlyError(ValueError):
    pass


def check(condition: Any, message: str) -> None:
    if not condition:
        raise ReadonlyError(message)


def existing(path: Path, *, directory: bool = False) -> Path:
    check(not path.is_symlink() and not path.is_junction(), f"Linked path refused: {path}")
    resolved = path.resolve(strict=True)
    check(resolved.is_dir() if directory else resolved.is_file(), f"Wrong path type: {path}")
    return resolved


def no_sqlite_companions(database: Path) -> None:
    for suffix in SIDECARS:
        check(
            not Path(str(database) + suffix).exists(),
            f"SQLite companion {suffix} exists; use a quiescent database, never delete it here",
        )


def _authorize(action: int, first: str | None, second: str | None, *_: Any) -> int:
    if action == sqlite3.SQLITE_PRAGMA:
        # Introspection pragmas take a table/index argument; other setters do not
        # belong in this verifier, including attempts to turn query_only off.
        introspection = {
            "table_info",
            "table_xinfo",
            "index_list",
            "index_info",
            "foreign_key_list",
        }
        reads = {"query_only", "read_uncommitted", "database_list", "journal_mode", "quick_check"}
        return (
            sqlite3.SQLITE_OK
            if first in introspection or (first in reads and second is None)
            else sqlite3.SQLITE_DENY
        )
    if action == sqlite3.SQLITE_FUNCTION and second == "load_extension":
        return sqlite3.SQLITE_DENY
    allowed = {
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_TRANSACTION,
        sqlite3.SQLITE_SAVEPOINT,
        sqlite3.SQLITE_RECURSIVE,
    }
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def readonly_connection(database: Path) -> sqlite3.Connection:
    database = existing(database)
    no_sqlite_companions(database)
    # immutable=1 prevents SQLite creating locking/WAL companions even on reads.
    # Reject existing companions rather than ignoring potentially uncheckpointed data.
    connection = sqlite3.connect(
        f"{database.as_uri()}?mode=ro&immutable=1", uri=True, check_same_thread=False
    )
    connection.execute("PRAGMA query_only=ON")
    connection.set_authorizer(_authorize)
    check(connection.execute("PRAGMA query_only").fetchone() == (1,), "query_only is not enabled")
    return connection


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def inventory(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}

    def visit(path: Path) -> None:
        check(not path.is_symlink() and not path.is_junction(), f"Linked path refused: {path}")
        key = path.relative_to(root).as_posix()
        if path.is_dir():
            result[key + "/"] = "directory"
            for child in sorted(path.iterdir()):
                visit(child)
        else:
            result[key] = sha256(existing(path).read_bytes())

    for relative in PROTECTED:
        path = root / relative
        check(path.exists(), f"Protected path must already exist: {relative}")
        visit(path)
    for suffix in SIDECARS:
        path = root / (PROTECTED[0] + suffix)
        if path.exists():
            visit(path)
        else:
            result[path.relative_to(root).as_posix()] = "absent"
    return result


def inventory_summary(entries: dict[str, str]) -> dict[str, Any]:
    summary = {}
    for relative in PROTECTED:
        subset = {
            key: value
            for key, value in entries.items()
            if key == relative or key.startswith(relative + "/")
        }
        summary[relative] = {
            "files": sum(value not in {"directory", "absent"} for value in subset.values()),
            "sha256": sha256(json.dumps(subset, sort_keys=True, separators=(",", ":")).encode()),
        }
    return summary


class ReadonlyStore:
    """Existing filesystem store; exposes no write implementation or mkdir."""

    def __init__(self, root: Path) -> None:
        self.root = existing(root, directory=True)

    def _path(self, key: str) -> Path:
        check(not Path(key).is_absolute(), "Absolute store key refused")
        candidate = self.root / key
        check(self.root in candidate.resolve().parents, "Store key escapes protected root")
        for path in (candidate, *candidate.parents):
            if path == self.root:
                break
            check(not path.is_symlink() and not path.is_junction(), "Linked store key refused")
        return existing(candidate)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def local_path(self, key: str) -> Path:
        return self._path(key)

    def put_if_absent(self, key: str, content: bytes) -> bool:
        raise ReadonlyError("Store writes are forbidden in the read-only verifier")


@contextmanager
def readonly_client(database: Path, store_root: Path) -> Iterator[tuple[Any, Any, dict[str, str]]]:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker

    from apps.api import routers_corpus
    from apps.api.deps import get_principal, get_session
    from apps.api.main import app
    from civictrace.infrastructure.oidc import Principal

    engine = create_engine("sqlite+pysqlite://", creator=lambda: readonly_connection(database))
    sessions = sessionmaker(bind=engine, autoflush=False)
    previous = app.dependency_overrides.copy()

    def session_override() -> Iterator[Session]:
        with sessions() as session:
            yield session

    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT u.id, u.issuer, u.subject, u.display_name FROM users u "
                "JOIN claims c ON c.created_by = u.id "
                "JOIN case_memberships m ON m.user_id = u.id AND m.case_id = c.case_id "
                "AND m.workspace_id = c.workspace_id "
                "WHERE c.id = ? AND c.case_id = ? AND c.workspace_id = ? "
                "AND u.status = 'active' AND m.status = 'active'",
                (CLAIM, CASE, WORKSPACE),
            ).one_or_none()
        check(row is not None, "An existing active Riverside author/principal/grant is required")
        principal = Principal(*row)

        def principal_override() -> Principal:
            return principal

        app.dependency_overrides[get_session] = session_override
        app.dependency_overrides[get_principal] = principal_override
        store = ReadonlyStore(store_root)
        with patch.object(routers_corpus, "default_store", return_value=store):
            with TestClient(app) as client:
                yield (
                    client,
                    engine,
                    {
                        "user_id": principal.user_id,
                        "issuer": principal.issuer,
                        "subject": principal.subject,
                    },
                )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        engine.dispose()


def verify(root: Path, report: dict[str, Any]) -> None:
    import pymupdf

    state = json.loads((root / PROTECTED[2]).read_text(encoding="utf-8"))
    for key, expected in (
        ("workspace_id", WORKSPACE),
        ("case_id", CASE),
        ("claim_id", CLAIM),
        ("claim_version_id", VERSION),
    ):
        check(state.get(key) == expected, f"Retained state has unexpected {key}")
    check(state.get("synthetic") is True, "Retained state is not explicitly synthetic")
    documents = state["documents"]
    check(
        set(documents) == {"contract", "amendment", "invoice", "measurement", "register"},
        "Expected five Riverside documents",
    )
    requests: list[dict[str, Any]] = []
    originals: dict[str, str] = {}
    counts = {
        "sources": 0,
        "pages": 0,
        "regions": 0,
        "tables": 0,
        "cells": 0,
        "native_pdf_pages": 0,
    }
    report.update(counts=counts, original_sha256=originals, api_checks=requests)

    with readonly_client(root / PROTECTED[0], root / PROTECTED[1]) as (client, engine, principal):
        report["principal"] = principal

        def get(path: str, status: int = 200) -> Any:
            response = client.get(
                "/api/v1" + path, params={"workspace_id": WORKSPACE, "case_id": CASE}
            )
            requests.append({"method": "GET", "path": path, "status": response.status_code})
            report["api_check_count"] = len(requests)
            check(
                response.status_code == status,
                f"GET {path}: expected {status}, got {response.status_code}",
            )
            return response

        with engine.connect() as connection:
            tables = {
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            check(
                not {"integrity_bindings", "evidence_value_verifications"} & tables,
                "Expected unmigrated Riverside; no P1 sidecars may be present",
            )
            check(
                connection.exec_driver_sql("PRAGMA query_only").scalar() == 1,
                "Session is not query_only",
            )
            for table in ("challenge_snapshots", "export_packages"):
                count = connection.exec_driver_sql(
                    f"SELECT COUNT(*) FROM {table} WHERE workspace_id = ? AND case_id = ?",  # noqa: S608 - fixed table allowlist
                    (WORKSPACE, CASE),
                ).scalar()
                check(count == 0, f"Unexpected retained human review/export state: {table}")

        sources = get(f"/cases/{CASE}/sources").json()["items"]
        counts["sources"] = len(sources)
        check(
            {item["id"] for item in sources} == {doc["source_id"] for doc in documents.values()},
            "Source listing differs from retained state",
        )
        for alias, doc in documents.items():
            source = get(f"/sources/{doc['source_id']}").json()
            check(
                {item["id"] for item in source["versions"]} == {doc["version_id"]},
                f"{alias}: source version changed",
            )
            pages = get(f"/sources/versions/{doc['version_id']}/pages").json()["items"]
            check(pages == doc["pages"], f"{alias}: page DTO differs from retained state")
            counts["pages"] += len(pages)
            expected_regions = {item["id"]: item for item in doc["regions"]}
            seen = set()
            for page in pages:
                regions = get(f"/pages/{page['id']}/regions").json()["items"]
                counts["regions"] += len(regions)
                for region in regions:
                    expected = expected_regions[region["id"]]
                    check(
                        all(region[key] == expected[key] for key in region),
                        f"{alias}: region DTO changed",
                    )
                    seen.add(region["id"])
            check(seen == set(expected_regions), f"{alias}: region identities changed")
            extracted = get(f"/sources/versions/{doc['version_id']}/tables").json()["items"]
            counts["tables"] += len(extracted)
            counts["cells"] += sum(len(table["cells"]) for table in extracted)
            content = get(f"/sources/versions/{doc['version_id']}/original").content
            check(
                sha256(content) == doc["artifact_sha256"], f"{alias}: original byte hash mismatch"
            )
            fixture = (root / Path(doc["fixture_path"].replace("\\", "/"))).resolve(strict=True)
            check(
                (root / PROTECTED[3]).resolve() in fixture.parents,
                "Fixture escapes protected generated root",
            )
            check(
                content == fixture.read_bytes(), f"{alias}: original and generated fixture differ"
            )
            with pymupdf.open(stream=content, filetype="pdf") as pdf:
                check(pdf.page_count == len(pages), f"{alias}: original page count mismatch")
                check(
                    "synthetic" in pdf.metadata["author"].lower(),
                    f"{alias}: missing synthetic metadata",
                )
                for page in pdf:
                    check(
                        "SYNTHETIC DEMONSTRATION - NOT A PUBLIC RECORD" in page.get_text(),
                        f"{alias}: missing native synthetic text",
                    )
                    check(not page.get_images(), f"{alias}: expected native text, not image/scan")
                counts["native_pdf_pages"] += pdf.page_count
            originals[alias] = sha256(content)

        claim = get(f"/claims/{CLAIM}").json()
        current = next(v for v in claim["versions"] if v["version_no"] == claim["version_no"])
        check(current["id"] == VERSION, "Current claim version changed")
        check(claim["state"] == "evidence_gathering", "Retained claim unexpectedly advanced")
        links = get(f"/claim-versions/{VERSION}/links").json()["items"]
        check(
            links and all(item["status"] == "proposed" for item in links),
            "Retained links must remain proposed",
        )
        computations = get(f"/cases/{CASE}/computations").json()["items"]
        check(
            computations
            and all(
                item["state"] == "provisional" and item["recorded_state"] == "provisional"
                for item in computations
            ),
            "All retained computations must remain provisional",
        )
        for item in computations:
            check(
                item["claim_version_id"] == VERSION and item["provisional_reasons"],
                "Missing provisional claim-version detail",
            )
            check(
                get(f"/computations/{item['id']}").json() == item,
                "Computation detail/list mismatch",
            )
        decisions = get(f"/claims/{CLAIM}/decisions").json()["items"]
        # The retained development principal requested source-control review and
        # marked an alternative unresolved. Neither record approves the finding.
        development_types = {
            ("source_control_request", "source_control_requested"),
            ("alternative", "alternative_unresolved"),
        }
        check(
            len(decisions) == 2
            and {(item["review_type"], item["decision"]) for item in decisions} == development_types
            and all(item["reviewer"] == state["reviewer"]["user_id"] for item in decisions)
            and any(
                item["id"] == state["source_control_review_request"]["id"]
                and item["review_type"] == "source_control_request"
                for item in decisions
            ),
            "Unexpected review history beyond the two retained development dispositions",
        )
        missing = get(f"/cases/{CASE}/evidence-verifications", 503).json()
        check(missing["code"] == "integrity_schema_required", "Missing schema did not fail closed")
        readiness = get(f"/claims/{CLAIM}/readiness/full").json()
        check(
            readiness["ready"] is False
            and any("P1 integrity schema required" in gate for gate in readiness["unmet_gates"]),
            "Legacy review readiness did not block trust",
        )
        check(
            readiness["material_digest"] is None and readiness["quorum"]["eligible"] == 0,
            "Legacy database acquired review authority",
        )
        check(
            counts["sources"] == 5
            and counts["pages"] == 6
            and counts["regions"] == 123
            and counts["native_pdf_pages"] == 6,
            "Riverside 5 PDF / 6 page / 123 region baseline changed",
        )
        report.update(
            proposed_links=len(links),
            provisional_computations=len(computations),
            schema_sidecars=0,
            human_reviews=0,
            development_review_requests=1,
            development_review_records=len(decisions),
            exports=0,
            readiness=readiness,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", required=True, type=Path, help="Existing CivicTrace repository root"
    )
    args = parser.parse_args(argv)
    report: dict[str, Any] = {"mode": "read-only", "workspace_id": WORKSPACE, "case_id": CASE}
    before = None
    root = None
    try:
        root = existing(args.root, directory=True)
        before = inventory(root)
        no_sqlite_companions(root / PROTECTED[0])
        verify(root, report)
        report["result"] = "passed"
    except Exception as error:
        report.update(result="failed", error=f"{type(error).__name__}: {error}")
    finally:
        if before is not None and root is not None:
            try:
                after = inventory(root)
                report["protected_before"] = inventory_summary(before)
                report["protected_after"] = inventory_summary(after)
                report["protected_file_count"] = sum(
                    value not in {"directory", "absent"} for value in before.values()
                )
                report["protected_unchanged"] = before == after
                report["changed_paths"] = sorted(
                    key for key in before.keys() | after.keys() if before.get(key) != after.get(key)
                )
                if before != after:
                    report["result"] = "failed"
            except Exception as error:
                report.update(result="failed", protected_unchanged=False, hash_error=str(error))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["result"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
