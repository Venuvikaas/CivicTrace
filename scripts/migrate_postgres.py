"""Check by default, explicitly apply the real ordered chain to a guarded disposable PG database.

Requires a state file created by disposable_postgres.py. It never uses DATABASE_URL,
SQLite, create_all, stamping, or guessed production credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.disposable_postgres import guarded_admin, load_state, role_url  # noqa: E402


def revisions() -> list[Any]:
    result = []
    previous = None
    for path in sorted((ROOT / "migrations/versions").glob("*.py")):
        spec = importlib.util.spec_from_file_location("ct_revision_" + path.stem, path)
        if spec is None or spec.loader is None:
            raise ValueError("Migration module unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if module.down_revision != previous:
            raise ValueError("Migration ordering/dependency mismatch")
        result.append(module)
        previous = module.revision
    return result


def _security_fingerprints(module: Any) -> set[str]:
    values = {module.fingerprint()}
    if module.revision == "0015_postgres_tenant_security":
        path = Path(module.__file__)
        code = path.read_bytes().replace(b"\r\n", b"\n")
        data = (
            (path.parents[1] / "contracts/0015-ownership.json").read_bytes().replace(b"\r\n", b"\n")
        )
        for a in (code, code.replace(b"\n", b"\r\n")):
            for b in (data, data.replace(b"\n", b"\r\n")):
                values.add(hashlib.sha256(a + b).hexdigest())
    return values


def status(connection: Any, chain: list[Any]) -> dict[str, Any]:
    existing = set(inspect(connection).get_table_names())
    applied = (
        list(
            connection.execute(
                text("SELECT revision FROM schema_migrations ORDER BY revision")
            ).scalars()
        )
        if "schema_migrations" in existing
        else []
    )
    names = [item.revision for item in chain]
    if applied != names[: len(applied)]:
        raise ValueError("Unrecognized or non-prefix migration history")
    expected = set()
    for module in chain[: len(applied)]:
        source = Path(module.__file__).read_text(encoding="utf8")
        expected.update(re.findall(r"CREATE TABLE IF NOT EXISTS ([a-z_]+)", source))
        if module.revision.startswith("0013"):
            expected.update(("evidence_value_verifications", "integrity_bindings"))
        if module.revision.startswith("0014"):
            expected.add("disclosure_bindings")
        if module.revision.startswith("0015"):
            expected.add("artifact_scopes")
    if existing != expected:
        raise ValueError(
            "Incompatible/partial schema; table inventory does not match executed history"
        )
    fingerprints = {
        "0015_postgres_tenant_security": "migration_fingerprint",
        "0016_audit_context_integrity": "audit_migration_fingerprint",
    }
    for module in chain[: len(applied)]:
        if module.revision in fingerprints:
            function = fingerprints[module.revision]
            actual = connection.exec_driver_sql(f"SELECT ct_security.{function}()").scalar_one()
            if actual not in _security_fingerprints(module):
                raise ValueError(
                    "Applied security migration differs from its frozen source contract"
                )
    contract = json.loads(
        (ROOT / "migrations/contracts/0015-ownership.json").read_text(encoding="utf8")
    )["tables"]
    for table in existing.intersection(contract):
        columns = set(contract[table]["columns"])
        if table == "evidence_value_verifications" and "0017_evidence_text_spans" in applied:
            columns.add("text_span")
        if {c["name"] for c in inspect(connection).get_columns(table)} != columns:
            raise ValueError("Incompatible column inventory: " + table)
    return {"applied": applied, "pending": names[len(applied) :], "tables": len(existing)}


def migrate(state_file: Path, apply: bool = False, stop_after: str | None = None) -> dict[str, Any]:
    state = load_state(state_file)
    with guarded_admin(state):
        pass
    engine = create_engine(role_url(state, "ct_migrator"))
    chain = revisions()
    report: dict[str, Any] = {
        "mode": "apply" if apply else "check-only",
        "database": state["database"],
    }
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("SET ROLE ct_owner")
            if not apply:
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            before = status(connection, chain)
            report["before"] = before
            if not apply:
                next_module = chain[len(before["applied"])] if before["pending"] else None
                if next_module is not None and hasattr(next_module, "preflight"):
                    diagnostics = next_module.preflight(connection)
                    if diagnostics:
                        raise ValueError(
                            "Historical data/schema requires explicit remediation: "
                            + "; ".join(diagnostics[:10])
                        )
                if before["pending"] == []:
                    report["schema_contract_version"] = connection.exec_driver_sql(
                        "SELECT ct_security.contract_version()"
                    ).scalar_one()
                return report
            completed = []
            with Operations.context(MigrationContext.configure(connection)):
                for module in chain[len(before["applied"]) :]:
                    module.upgrade()
                    connection.execute(
                        text(
                            "INSERT INTO schema_migrations(revision) VALUES(:r) "
                            "ON CONFLICT DO NOTHING"
                        ),
                        {"r": module.revision},
                    )
                    completed.append(module.revision)
                    if stop_after == module.revision:
                        break
            report["executed"] = completed
            report["after"] = status(connection, chain)
        return report
    finally:
        engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(migrate(args.state, args.apply), indent=2))
        return 0
    except Exception as error:
        print(
            json.dumps(
                {
                    "result": "refused",
                    "error_type": type(error).__name__,
                    "detail": "Migration failed; inspect disposable evidence. "
                    "No automatic repair or stamp.",
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
