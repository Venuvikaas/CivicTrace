"""Freeze the baseline ORM ownership contract for unreleased migration 0015.

This generator never opens a database. The migration reads the committed artifact,
not mutable application models. Regeneration requires deliberate migration review.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.local_dev import register_models  # noqa: E402


def main() -> None:
    tables = register_models().metadata.sorted_tables
    logical = {
        "claim_id": "claims",
        "claim_version_id": "claim_versions",
        "source_version_id": "source_versions",
        "processing_run_id": "processing_runs",
        "source_id": "sources",
        "earlier_version_id": "source_versions",
        "later_version_id": "source_versions",
        "selected_version_id": "source_versions",
        "prior_version_id": "claim_versions",
        "new_version_id": "claim_versions",
        "supersedes_package_id": "export_packages",
        "snapshot_id": "challenge_snapshots",
        "target_version_id": "claim_versions",
    }
    contract = {}
    for table in tables:
        parents = {f.parent.name: f.column.table.name for f in table.foreign_keys}
        for column in table.c:
            if column.name in logical:
                parents.setdefault(column.name, logical[column.name])
        if table.name == "computations":
            parents["supersedes_id"] = "computations"
        if table.name == "records_requests":
            parents["requirement_id"] = "evidence_requirements"
        if table.name == "coverage_entries":
            parents["request_id"] = "records_requests"
        kind = (
            "workspace"
            if "workspace_id" in table.c
            else {
                "workspaces": "root",
                "users": "directory",
                "processing_profiles": "global_readonly",
                "original_artifacts": "shared_artifact",
                "outbox_events": "outbox",
                "processing_stages": "job_child",
            }.get(table.name)
        )
        if kind is None:
            raise ValueError("Unclassified table: " + table.name)
        contract[table.name] = {
            "kind": kind,
            "columns": list(table.c.keys()),
            "parents": parents,
            "not_null": [c.name for c in table.c if not c.nullable],
        }
    output = ROOT / "migrations/contracts/0015-ownership.json"
    if not output.parent.is_dir():
        raise ValueError("Expected migrations/contracts directory")
    output.write_text(
        json.dumps(
            {"source_checkpoint": "b5192e854506f5cc98abd4bb27c45d1017723743", "tables": contract},
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf8",
    )
    print(f"Frozen {len(contract)} table contracts; no database access")


if __name__ == "__main__":
    main()
