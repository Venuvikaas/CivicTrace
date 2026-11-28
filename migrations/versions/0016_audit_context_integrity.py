"""Forward-only audit context, fork prevention and monotonic append contract."""

# ruff: noqa: E501 -- Fixed PostgreSQL DDL retains its readable SQL layout.
from __future__ import annotations

import hashlib
import json
from datetime import UTC
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0016_audit_context_integrity"
down_revision = "0015_postgres_tenant_security"
branch_labels = None
depends_on = None


def fingerprint() -> str:
    return hashlib.sha256(Path(__file__).read_text(encoding="utf8").encode()).hexdigest()


def preflight(connection: Any) -> list[str]:
    problems = []
    for field in ("hash", "prev_hash"):
        rows = connection.exec_driver_sql(
            f"SELECT workspace_id FROM public.audit_events GROUP BY workspace_id,{field} HAVING count(*)>1 LIMIT 10"  # noqa: S608 -- fixed hash/prev_hash allowlist
        ).all()
        if rows:
            problems.append("Audit history has duplicate " + field + "; explicit recovery required")
    if problems:
        return problems
    unreachable = connection.exec_driver_sql("""
WITH RECURSIVE linked(workspace_id,hash) AS (
 SELECT workspace_id,hash FROM public.audit_events
 WHERE prev_hash=encode(sha256(convert_to('GENESIS:'||workspace_id,'UTF8')),'hex')
 UNION
 SELECT e.workspace_id,e.hash FROM public.audit_events e JOIN linked p
 ON e.workspace_id=p.workspace_id AND e.prev_hash=p.hash
)
SELECT e.id FROM public.audit_events e WHERE NOT EXISTS
 (SELECT 1 FROM linked p WHERE p.workspace_id=e.workspace_id AND p.hash=e.hash) LIMIT 10
""").all()
    if unreachable:
        problems.append(
            "Audit history contains disconnected/cyclic links; explicit recovery required"
        )
    # Frozen v1 canonical hash algorithm: no mutable application imports and no repairs.
    rows = connection.exec_driver_sql(
        'SELECT id,workspace_id,case_id,actor,action,object_type,object_id,reason,request_id,trace_id,timestamp,"before","after",prev_hash,hash FROM public.audit_events'
    ).mappings()
    for row in rows:
        if not isinstance(row["before"], dict) or not isinstance(row["after"], dict):
            problems.append("Audit history has unsupported payloads; explicit recovery required")
            break
        if "__audit_context_v2" in row["after"]:
            expected = {
                "schema": "audit-context-v2",
                **{key: row[key] for key in ("id", "case_id", "reason", "request_id", "trace_id")},
            }
            if row["after"]["__audit_context_v2"] != expected:
                problems.append(
                    "Audit history has invalid context bindings; explicit recovery required"
                )
                break
        instant = row["timestamp"]
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=UTC)
        canonical = {
            "prev": row["prev_hash"],
            "workspace_id": row["workspace_id"],
            "actor": row["actor"],
            "action": row["action"],
            "object_type": row["object_type"],
            "object_id": row["object_id"],
            "timestamp": instant.astimezone(UTC).isoformat(),
            "before": row["before"] or {},
            "after": row["after"] or {},
        }
        actual = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if actual != row["hash"]:
            problems.append(
                "Audit history has invalid canonical hashes; explicit recovery required"
            )
            break
    return problems


DDL = """
ALTER TABLE ct_security.context_grants ADD COLUMN audit_prev_hash text;
ALTER TABLE ct_security.context_grants ADD COLUMN audit_event_timestamp timestamptz;
CREATE UNIQUE INDEX ct_audit_hash_unique ON public.audit_events(workspace_id,hash);
CREATE UNIQUE INDEX ct_audit_prev_unique ON public.audit_events(workspace_id,prev_hash);
CREATE OR REPLACE FUNCTION ct_security.audit_head(wid text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$ SELECT a.hash FROM public.audit_events a
 WHERE a.workspace_id=wid AND wid=ct_security.scope_workspace() AND NOT EXISTS
 (SELECT 1 FROM public.audit_events c WHERE c.workspace_id=wid AND c.prev_hash=a.hash) $$;
CREATE FUNCTION ct_security.audit_position(wid text) RETURNS TABLE(previous_hash text,event_timestamp timestamptz)
 LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $$
 DECLARE tip text; latest timestamptz; allowed boolean;
 BEGIN
 IF wid IS DISTINCT FROM ct_security.scope_workspace() THEN
  RAISE EXCEPTION 'Audit scope denied' USING ERRCODE='42501'; END IF;
 IF ct_security.scope_case()<>'' THEN allowed:=ct_security.can_case(ct_security.scope_case());
 ELSE SELECT EXISTS(SELECT 1 FROM public.workspace_memberships m JOIN public.workspaces w ON w.id=m.workspace_id
  JOIN public.users u ON u.id=m.user_id WHERE w.id=wid AND m.user_id=ct_security.scope_actor()
  AND m.status='active' AND w.status='active' AND u.status='active') INTO allowed; END IF;
 IF NOT coalesce(allowed,false) THEN RAISE EXCEPTION 'Audit scope denied' USING ERRCODE='42501'; END IF;
 PERFORM 1 FROM public.workspaces WHERE id=wid FOR UPDATE;
 SELECT a.hash INTO tip FROM public.audit_events a WHERE a.workspace_id=wid AND NOT EXISTS
  (SELECT 1 FROM public.audit_events c WHERE c.workspace_id=wid AND c.prev_hash=a.hash);
 SELECT max(a.timestamp) INTO latest FROM public.audit_events a WHERE a.workspace_id=wid;
 IF tip IS NULL AND latest IS NOT NULL THEN RAISE EXCEPTION 'Invalid audit history' USING ERRCODE='23514'; END IF;
 previous_hash:=coalesce(tip,encode(sha256(convert_to('GENESIS:'||wid,'UTF8')),'hex'));
 event_timestamp:=greatest(clock_timestamp(),latest+interval '1 microsecond');
 UPDATE ct_security.context_grants g SET audit_prev_hash=previous_hash,audit_event_timestamp=event_timestamp
 WHERE g.token=current_setting('civictrace.scope_token',true) AND g.backend_pid=pg_backend_pid()
 AND g.transaction_id=txid_current() AND g.workspace_id=wid;
 IF NOT FOUND THEN RAISE EXCEPTION 'Audit context denied' USING ERRCODE='42501'; END IF;
 RETURN NEXT;
 END $$;
REVOKE ALL ON FUNCTION ct_security.audit_position(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ct_security.audit_position(text) TO ct_runtime;
CREATE OR REPLACE FUNCTION ct_security.audit_insert() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog AS $$ DECLARE previous text; latest timestamptz; expected jsonb; issued_previous text; issued_timestamp timestamptz;
 BEGIN
 IF session_user IN ('ct_migrator','ct_test_admin') THEN RETURN NEW; END IF;
 IF current_user<>'ct_owner' THEN RAISE EXCEPTION 'Invalid trigger owner'; END IF;
 IF NEW.workspace_id IS DISTINCT FROM ct_security.scope_workspace() OR NEW.actor IS DISTINCT FROM ct_security.scope_actor() THEN
  RAISE EXCEPTION 'Audit scope mismatch' USING ERRCODE='23514'; END IF;
 IF NEW.case_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.cases WHERE id=NEW.case_id AND workspace_id=NEW.workspace_id) THEN
  RAISE EXCEPTION 'Audit parent mismatch' USING ERRCODE='23514'; END IF;
 PERFORM 1 FROM public.workspaces WHERE id=NEW.workspace_id FOR UPDATE;
 SELECT a.hash INTO previous FROM public.audit_events a WHERE a.workspace_id=NEW.workspace_id AND NOT EXISTS
  (SELECT 1 FROM public.audit_events c WHERE c.workspace_id=NEW.workspace_id AND c.prev_hash=a.hash);
 SELECT max(a.timestamp) INTO latest FROM public.audit_events a WHERE a.workspace_id=NEW.workspace_id;
 IF previous IS NULL AND latest IS NOT NULL THEN RAISE EXCEPTION 'Invalid audit history' USING ERRCODE='23514'; END IF;
 IF previous IS NULL THEN previous:=encode(sha256(convert_to('GENESIS:'||NEW.workspace_id,'UTF8')),'hex'); END IF;
 IF NEW.prev_hash IS DISTINCT FROM previous OR NEW.hash !~ '^[a-f0-9]{64}$' OR (latest IS NOT NULL AND NEW.timestamp<=latest) THEN
  RAISE EXCEPTION 'Audit head or timestamp mismatch' USING ERRCODE='23514'; END IF;
 SELECT g.audit_prev_hash,g.audit_event_timestamp INTO issued_previous,issued_timestamp
 FROM ct_security.context_grants g WHERE g.token=current_setting('civictrace.scope_token',true)
 AND g.backend_pid=pg_backend_pid() AND g.transaction_id=txid_current() AND g.workspace_id=NEW.workspace_id;
 IF issued_timestamp IS NULL OR NEW.timestamp IS DISTINCT FROM issued_timestamp OR NEW.prev_hash IS DISTINCT FROM issued_previous THEN
  RAISE EXCEPTION 'Audit position is not server-issued' USING ERRCODE='23514'; END IF;
 UPDATE ct_security.context_grants g SET audit_prev_hash=NULL,audit_event_timestamp=NULL
 WHERE g.token=current_setting('civictrace.scope_token',true) AND g.backend_pid=pg_backend_pid()
 AND g.transaction_id=txid_current();
 expected:=jsonb_build_object('schema','audit-context-v2','id',NEW.id,'case_id',NEW.case_id,
  'reason',NEW.reason,'request_id',NEW.request_id,'trace_id',NEW.trace_id);
 IF NEW.after::jsonb->'__audit_context_v2' IS DISTINCT FROM expected THEN
  RAISE EXCEPTION 'Audit protected context mismatch' USING ERRCODE='23514'; END IF;
 INSERT INTO ct_security.transaction_audits VALUES(txid_current(),NEW.workspace_id) ON CONFLICT DO NOTHING;
 RETURN NEW;
 END $$;
ALTER TABLE ct_security.contract DROP CONSTRAINT contract_version_check;
UPDATE ct_security.contract SET version=16;
ALTER TABLE ct_security.contract ADD CONSTRAINT contract_version_check CHECK(version=16);
"""


def upgrade() -> None:
    connection = op.get_bind()
    problems = preflight(connection)
    if problems:
        raise ValueError("; ".join(problems))
    op.execute(sa.text(DDL))
    op.execute(
        sa.text(
            "CREATE FUNCTION ct_security.audit_migration_fingerprint() RETURNS text "  # noqa: S608 -- derived SHA-256 literal only
            "LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$ SELECT '"
            + fingerprint()
            + "'::text $$; REVOKE ALL ON FUNCTION ct_security.audit_migration_fingerprint() FROM PUBLIC;"
        )
    )


def downgrade() -> None:
    raise ValueError("Audit downgrade requires an explicit reviewed owner recovery plan")
