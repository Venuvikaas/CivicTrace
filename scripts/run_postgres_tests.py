"""Run the real PostgreSQL acceptance gate; missing/unrecognized runtime fails."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.disposable_postgres import guarded_admin, load_state  # noqa:E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    state = load_state(args.state)
    with guarded_admin(state):
        pass
    environment = os.environ.copy()
    environment["CIVICTRACE_POSTGRES_TEST_STATE"] = str(args.state.resolve())
    return subprocess.run(  # noqa:S603 -- fixed interpreter/test paths; guarded disposable state
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "tests/test_postgres_runtime.py",
            "tests/test_rls_postgres.py",
            "tests/test_command_transactions.py",
            "tests/test_audit_integrity.py",
            "tests/test_audit_migration.py",
            "tests/test_nested_commands.py",
            "tests/test_queue_delivery.py",
            "tests/test_delivery_broker.py",
            "tests/test_postgres_restore.py",
            "tests/test_retrieval_query_cost.py",
            "-k",
            "not sqlite",
            "--tb=short",
            "--show-capture=no",
            "--junitxml",
            str(Path(state["root"]) / "postgres-acceptance.xml"),
            "--basetemp",
            str(Path(state["root"]) / "pytest-runtime"),
        ],
        cwd=ROOT,
        env=environment,
        check=False,
    ).returncode  # noqa:S603


if __name__ == "__main__":
    raise SystemExit(main())
