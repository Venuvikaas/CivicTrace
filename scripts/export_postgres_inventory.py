"""Render the reviewed, frozen table-by-table PostgreSQL isolation inventory."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    contract = json.loads(
        (ROOT / "migrations/contracts/0015-ownership.json").read_text(encoding="utf8")
    )["tables"]
    history = {
        "audit_events",
        "claim_versions",
        "computations",
        "review_decisions",
        "corrections",
        "retractions",
        "coverage_history",
        "evidence_value_verifications",
        "integrity_bindings",
        "disclosure_bindings",
    }
    lines = [
        "# PostgreSQL ownership and RLS inventory (ADR026)",
        "",
        "Frozen from checkpoint b5192e8; 78 ORM tables, 80 public tables after 0015,",
        "plus three private security tables. All 79 public data/configuration tables",
        "have ENABLE and FORCE RLS. The migration ledger and private tables use owner ACLs.",
        "",
        "Scope means a private opaque grant bound to backend PID and transaction ID;",
        "it never means caller-supplied app.workspace_id. Runtime has no DELETE or",
        "TRUNCATE privileges. Case data additionally uses the current actual case grant.",
        "",
        "| Table | Ownership / trusted parents | Runtime SELECT | "
        "Runtime INSERT / UPDATE / DELETE | Policy / privileged purpose |",
        "|---|---|---|---|---|",
    ]
    for name, spec in sorted(contract.items()):
        parents = (
            ", ".join(
                f"`{column}` → `{parent}`" for column, parent in sorted(spec["parents"].items())
            )
            or "none"
        )
        kind = spec["kind"]
        read = "authorized workspace/case; own participants only where directory"
        write = "I/U within scope, parent/actor checks, atomic audit; D denied"
        note = "ct_runtime_select/insert/update; ct_owner owner path"
        if name in history:
            write = "I in scope, atomic audit; U/D/TRUNCATE append-only denial"
        if kind == "directory":
            read = "current actor or visible case participants"
            write = "runtime I/U/D denied"
            note = "ct_runtime_select; ct_identity directory S/I only; owner manages lifecycle"
        elif kind == "global_readonly":
            read = "global versioned configuration (non-tenant)"
            write = "runtime I/U/D denied"
            note = "ct_runtime_select true; owner seeds approved processing profile"
        elif kind == "shared_artifact":
            read = "authorized artifact_scopes OR visible source-version parent"
            write = "runtime I/U/D denied"
            note = "ct_runtime_select; narrow control-role register_artifact "
            note += "after server byte inspection"
        elif kind == "outbox":
            parents = "payload workspace/case + exact audit_event_id"
            read = "visible scoped audit parent"
            write = "I requires matching audit; U published_at only; D denied"
            note = "ct_runtime_select/insert/update; ct_maintenance S + published_at U globally"
        elif kind == "job_child":
            parents = "processing_jobs (inherits workspace and case)"
            read = "visible parent job"
        if name == "processing_jobs":
            note += "; ct_maintenance lease/state-only column grants"
        lines.append(f"| `{name}` | {kind}: {parents} | {read} | {write} | {note} |")
    lines += [
        "| `artifact_scopes` | workspace, case, immutable original; broker-generated | "
        "authorized workspace/case | runtime I/U/D denied | "
        "narrow identity-role registration; owner recovery |",
        "| `schema_migrations` | global migration history | runtime denied; "
        "contract_version() returns 15 | runtime denied | ct_owner migration executor only |",
        "| `ct_security.context_grants` | private transaction-bound "
        "workspace/case/actor delegation | "
        "runtime and control direct SELECT denied | owner function only; runtime denied | "
        "issue_scope executable only by ct_identity; 10-minute expiry |",
        "| `ct_security.transaction_audits` | private transaction/workspace atomicity markers | "
        "runtime denied | audit trigger only | no public bypass; maintenance purpose exemption |",
        "| `ct_security.contract` | global security protocol version | "
        "runtime via fixed projection function only | runtime denied | owner migration only |",
        "",
        "## Scope and integrity details",
        "",
        "- Every ORM foreign key and the frozen logical claim/version/source/history references",
        "  pass the parent trigger where scoped. Empty legacy optional bindings remain",
        "  non-authoritative, not automatically repaired. Case/workspace and ID ownership",
        "  are immutable; polymorphic evidence/disclosure/integrity targets and supported",
        "  reference arrays are checked against visible actual parents.",
        "- User IDs are global identity references, not proof of membership. Directory",
        "  provisioning uses a separate trusted role; runtime cannot enumerate foreign users.",
        "- Audit event insertion checks scope/actor, serializes the workspace head, checks",
        "  the previous hash, and marks the transaction. Deferred triggers require an audit",
        "  in the same transaction for tenant writes (including indirect processing stages).",
        "  Full canonical payload-hash recomputation remains in the domain verifier.",
        "- Unbound legacy outbox rows stay owner/maintenance-only. Artifact ownership can",
        "  be inherited from already valid source versions without backfilling grants.",
        "",
        "This inventory does not claim complete business-state-machine enforcement against",
        "arbitrary SQL within an authorized workspace. Global UUID constraint/error oracles,",
        "database catalogue statistics and timing are not a covert-channel security guarantee.",
        "See the runtime ledger for actual SQL/API results and unverified boundaries.",
        "",
    ]
    (ROOT / "docs/postgresql-rls-inventory.md").write_text("\n".join(lines), encoding="utf8")
    print(f"Inventoried {len(contract) + 5} tables; no database access")


if __name__ == "__main__":
    main()
