"""PostgreSQL runtime isolation; frozen ownership contract, no historical data repair."""
# ruff: noqa: E501 -- Frozen PostgreSQL DDL and policy expressions retain their SQL layout.

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0015_postgres_tenant_security"
down_revision = "0014_secure_disclosure"
branch_labels = None
depends_on = None

CONTRACT = json.loads(
    (Path(__file__).parents[1] / "contracts/0015-ownership.json").read_text(encoding="utf8")
)["tables"]
HISTORY = {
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
ACTORS = {
    "audit_events": "actor",
    "review_decisions": "reviewer",
    "evidence_value_verifications": "reviewer_id",
    "integrity_bindings": "created_by",
    "disclosure_bindings": "created_by",
    "export_keys": "created_by",
}
ARRAY_PARENTS = {
    "challenge_snapshots": {"link_ids": "evidence_links"},
    "alternative_explanations": {
        "supporting_links": "evidence_links",
        "contradicting_links": "evidence_links",
    },
    "controlling_source_decisions": {"candidate_version_ids": "source_versions"},
}
TARGETS = {
    "evidence_links": {
        "region": "regions",
        "table_cell": "table_cells",
        "image_region": "image_regions",
    },
    "retrieval_candidates": {
        "region": "regions",
        "table_cell": "table_cells",
        "image_region": "image_regions",
    },
    "embeddings": {
        "region": "regions",
        "table_cell": "table_cells",
        "image_region": "image_regions",
    },
    "evidence_value_verifications": {"region": "regions", "table_cell": "table_cells"},
    "redaction_proposals": {
        "region": "regions",
        "table_cell": "table_cells",
        "image_region": "image_regions",
    },
    "assignments": {"claim": "claims", "records_request": "records_requests"},
    "integrity_bindings": {
        "link": "evidence_links",
        "control": "controlling_source_decisions",
        "computation": "computations",
        "snapshot": "challenge_snapshots",
        "decision": "review_decisions",
    },
    "disclosure_bindings": {
        "redaction": "redaction_proposals",
        "package": "export_packages",
        "retraction": "export_packages",
        "supersession": "export_packages",
    },
}


def statement(sql: str) -> None:
    op.execute(sa.text(sql))


def preflight(connection: sa.Connection) -> list[str]:
    if connection.dialect.name != "postgresql":
        raise ValueError("0015 requires PostgreSQL; SQLite must not be migrated here")
    inspector = sa.inspect(connection)
    existing = set(inspector.get_table_names())
    problems = []
    for name, spec in CONTRACT.items():
        if name not in existing:
            problems.append("missing table: " + name)
            continue
        columns = {c["name"] for c in inspector.get_columns(name)}
        if set(spec["columns"]) != columns:
            problems.append("column contract differs: " + name)
        for column in spec["not_null"]:
            if (
                column in columns
                and connection.exec_driver_sql(
                    f'SELECT 1 FROM public."{name}" WHERE "{column}" IS NULL LIMIT 1'  # noqa:S608 -- frozen identifiers
                ).first()
            ):
                problems.append(f"historical NULL requires explicit remediation: {name}.{column}")
        for column, parent in spec["parents"].items():
            parent_spec = CONTRACT.get(parent, {})
            if (
                column not in columns
                or "workspace_id" not in spec["columns"]
                or "workspace_id" not in parent_spec.get("columns", [])
            ):
                continue
            conditions = ["p.workspace_id IS DISTINCT FROM c.workspace_id"]
            if "case_id" in spec["columns"] and "case_id" in parent_spec["columns"]:
                conditions.append("p.case_id IS DISTINCT FROM c.case_id")
            query = (
                f'SELECT 1 FROM public."{name}" c JOIN public."{parent}" p ON p.id=c."{column}" WHERE '  # noqa:S608 -- frozen identifiers
                + " OR ".join(conditions)
                + " LIMIT 1"
            )
            if connection.exec_driver_sql(query).first():
                problems.append(
                    f"historical parent scope requires explicit remediation: {name}.{column}"
                )
    return problems


def fingerprint() -> str:
    digest = hashlib.sha256(Path(__file__).read_bytes())
    digest.update((Path(__file__).parents[1] / "contracts/0015-ownership.json").read_bytes())
    return digest.hexdigest()


CORE = """
CREATE SCHEMA ct_security AUTHORIZATION ct_owner;
REVOKE ALL ON SCHEMA ct_security FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE TABLE ct_security.context_grants (
 token text PRIMARY KEY, workspace_id text NOT NULL, case_id text NOT NULL, actor_id text NOT NULL,
 backend_pid integer NOT NULL, transaction_id bigint NOT NULL, valid_until timestamptz NOT NULL
);
CREATE TABLE ct_security.transaction_audits (
 transaction_id bigint NOT NULL, workspace_id text NOT NULL, PRIMARY KEY(transaction_id,workspace_id)
);
CREATE TABLE ct_security.contract (version integer PRIMARY KEY CHECK(version=15), fingerprint text NOT NULL);
CREATE TABLE public.artifact_scopes (
 workspace_id text NOT NULL REFERENCES public.workspaces(id),
 case_id text NOT NULL REFERENCES public.cases(id), artifact_id text NOT NULL REFERENCES public.original_artifacts(id),
 created_by text NOT NULL REFERENCES public.users(id), created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,case_id,artifact_id)
);
CREATE FUNCTION ct_security.contract_version() RETURNS integer LANGUAGE sql SECURITY DEFINER
 SET search_path=pg_catalog AS $$ SELECT version FROM ct_security.contract $$;
CREATE FUNCTION ct_security.migration_fingerprint() RETURNS text LANGUAGE sql SECURITY DEFINER
 SET search_path=pg_catalog AS $$ SELECT fingerprint FROM ct_security.contract $$;
CREATE FUNCTION ct_security.scope_workspace() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$
 SELECT g.workspace_id FROM ct_security.context_grants g
 WHERE g.token=current_setting('civictrace.scope_token',true) AND g.backend_pid=pg_backend_pid()
 AND g.transaction_id=txid_current() AND g.valid_until>statement_timestamp()
 $$;
CREATE FUNCTION ct_security.scope_actor() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$
 SELECT g.actor_id FROM ct_security.context_grants g
 WHERE g.token=current_setting('civictrace.scope_token',true) AND g.backend_pid=pg_backend_pid()
 AND g.transaction_id=txid_current() AND g.valid_until>statement_timestamp()
 $$;
CREATE FUNCTION ct_security.scope_case() RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$
 SELECT g.case_id FROM ct_security.context_grants g
 WHERE g.token=current_setting('civictrace.scope_token',true) AND g.backend_pid=pg_backend_pid()
 AND g.transaction_id=txid_current() AND g.valid_until>statement_timestamp()
 $$;
CREATE FUNCTION ct_security.can_case(cid text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$
 SELECT coalesce((ct_security.scope_case()='' OR ct_security.scope_case()=cid)
 AND EXISTS(SELECT 1 FROM public.cases c JOIN public.case_memberships m ON m.case_id=c.id
 JOIN public.workspaces w ON w.id=c.workspace_id JOIN public.users u ON u.id=m.user_id
 WHERE c.id=cid AND c.workspace_id=ct_security.scope_workspace() AND m.workspace_id=c.workspace_id
 AND m.user_id=ct_security.scope_actor() AND m.status='active' AND w.status='active' AND u.status='active'
 AND m.role IN ('case_lead','workspace_admin','investigator','reviewer','disclosure_reviewer','viewer')
 AND NOT EXISTS(SELECT 1 FROM public.workspace_memberships x WHERE x.workspace_id=w.id
 AND x.user_id=u.id AND x.status<>'active')),false)
 $$;
CREATE FUNCTION ct_security.issue_scope(wid text,cid text,uid text,pid integer,xid bigint,bootstrap boolean DEFAULT false)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
 DECLARE token_value text; valid boolean;
 BEGIN
 IF uid !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' OR pid<=0 OR xid<=0 OR
 (wid<>'' AND wid !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') OR
 (cid<>'' AND cid !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
 RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501'; END IF;
 IF NOT EXISTS(SELECT 1 FROM public.users WHERE id=uid AND status='active') THEN
 RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501'; END IF;
 IF wid='' THEN valid := cid='' AND NOT bootstrap;
 ELSIF bootstrap THEN valid := cid='' AND NOT EXISTS(SELECT 1 FROM public.workspaces WHERE id=wid);
 ELSIF cid<>'' THEN
 SELECT EXISTS(SELECT 1 FROM public.cases c JOIN public.workspaces w ON w.id=c.workspace_id
 JOIN public.case_memberships m ON m.case_id=c.id AND m.workspace_id=w.id
 WHERE c.id=cid AND w.id=wid AND w.status='active' AND m.user_id=uid AND m.status='active'
 AND NOT EXISTS(SELECT 1 FROM public.workspace_memberships x WHERE x.workspace_id=wid AND x.user_id=uid AND x.status<>'active')) INTO valid;
 ELSE
 SELECT EXISTS(SELECT 1 FROM public.workspaces w WHERE w.id=wid AND w.status='active' AND
 (EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=wid AND m.user_id=uid AND m.status='active')
 OR (NOT EXISTS(SELECT 1 FROM public.workspace_memberships m WHERE m.workspace_id=wid AND m.user_id=uid AND m.status<>'active')
 AND EXISTS(SELECT 1 FROM public.case_memberships m JOIN public.cases c ON c.id=m.case_id AND c.workspace_id=m.workspace_id
 WHERE m.workspace_id=wid AND m.user_id=uid AND m.status='active')))) INTO valid;
 END IF;
 IF NOT coalesce(valid,false) THEN RAISE EXCEPTION 'Invalid scope' USING ERRCODE='42501'; END IF;
 DELETE FROM ct_security.context_grants WHERE valid_until<clock_timestamp();
 token_value := gen_random_uuid()::text;
 INSERT INTO ct_security.context_grants VALUES(token_value,wid,cid,uid,pid,xid,clock_timestamp()+interval '10 minutes');
 RETURN token_value;
 END $$;
CREATE FUNCTION ct_security.audit_head(wid text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$ SELECT hash FROM public.audit_events
 WHERE workspace_id=wid AND wid=ct_security.scope_workspace() ORDER BY timestamp DESC,id DESC LIMIT 1 $$;
CREATE FUNCTION ct_security.audit_insert() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog AS $$ DECLARE previous text;
 BEGIN
 IF session_user IN ('ct_migrator','ct_test_admin') THEN RETURN NEW; END IF;
 IF current_user<>'ct_owner' THEN RAISE EXCEPTION 'Invalid trigger owner'; END IF;
 IF NEW.workspace_id IS DISTINCT FROM ct_security.scope_workspace() OR NEW.actor IS DISTINCT FROM ct_security.scope_actor() THEN
 RAISE EXCEPTION 'Audit scope mismatch' USING ERRCODE='23514'; END IF;
 IF NEW.case_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM public.cases WHERE id=NEW.case_id AND workspace_id=NEW.workspace_id) THEN
 RAISE EXCEPTION 'Audit parent mismatch' USING ERRCODE='23514'; END IF;
 PERFORM 1 FROM public.workspaces WHERE id=NEW.workspace_id FOR UPDATE;
 SELECT hash INTO previous FROM public.audit_events WHERE workspace_id=NEW.workspace_id ORDER BY timestamp DESC,id DESC LIMIT 1;
 IF previous IS NULL THEN previous:=encode(sha256(convert_to('GENESIS:'||NEW.workspace_id,'UTF8')),'hex'); END IF;
 IF NEW.prev_hash IS DISTINCT FROM previous OR NEW.hash !~ '^[a-f0-9]{64}$' THEN
 RAISE EXCEPTION 'Audit head mismatch' USING ERRCODE='23514'; END IF;
 INSERT INTO ct_security.transaction_audits VALUES(txid_current(),NEW.workspace_id) ON CONFLICT DO NOTHING;
 RETURN NEW;
 END $$;
CREATE FUNCTION ct_security.require_audit() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog AS $$ DECLARE wid text;
 BEGIN
 IF session_user IN ('ct_migrator','ct_test_admin','ct_maintenance') THEN RETURN NULL; END IF;
 IF TG_OP='UPDATE' AND to_jsonb(OLD)=to_jsonb(NEW) THEN RETURN NULL; END IF;
 IF TG_OP='DELETE' THEN wid:=to_jsonb(OLD)->>'workspace_id'; ELSE wid:=to_jsonb(NEW)->>'workspace_id'; END IF;
 IF TG_TABLE_NAME='workspaces' THEN wid:=coalesce(to_jsonb(NEW)->>'id',to_jsonb(OLD)->>'id'); END IF;
 IF TG_TABLE_NAME='processing_stages' THEN SELECT workspace_id INTO wid FROM public.processing_jobs
 WHERE id=coalesce(to_jsonb(NEW)->>'job_id',to_jsonb(OLD)->>'job_id'); END IF;
 IF NOT EXISTS(SELECT 1 FROM ct_security.transaction_audits a WHERE a.transaction_id=txid_current() AND a.workspace_id=wid) THEN
 RAISE EXCEPTION 'Tenant write requires atomic audit' USING ERRCODE='23514'; END IF;
 RETURN NULL; END $$;
CREATE FUNCTION ct_security.reject_history() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
 BEGIN RAISE EXCEPTION 'History is append-only' USING ERRCODE='23514'; END $$;
CREATE FUNCTION ct_security.check_parents() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
 DECLARE data jsonb:=to_jsonb(NEW); old_data jsonb; spec jsonb:=TG_ARGV[0]::jsonb;
 key_name text; parent_name text; value_id text; parent_data jsonb; inherited_case text:=data->>'case_id';
 BEGIN
 IF TG_OP='UPDATE' THEN
 old_data:=to_jsonb(OLD);
 FOREACH key_name IN ARRAY ARRAY['id','workspace_id','case_id'] LOOP
 IF data ? key_name AND data->key_name IS DISTINCT FROM old_data->key_name THEN
 RAISE EXCEPTION 'Ownership is immutable' USING ERRCODE='23514'; END IF;
 END LOOP; END IF;
 IF TG_OP='UPDATE' AND TG_TABLE_NAME='processing_stages' AND data->'job_id' IS DISTINCT FROM old_data->'job_id' THEN
 RAISE EXCEPTION 'Inherited ownership is immutable' USING ERRCODE='23514'; END IF;
 IF current_user='ct_maintenance' THEN RETURN NEW; END IF;
 IF TG_TABLE_NAME='processing_jobs' AND data->'progress' ? 'authorization' THEN
 parent_data:=data->'progress'->'authorization';
 IF parent_data->>'job_id' IS DISTINCT FROM data->>'id'
 OR parent_data->>'workspace_id' IS DISTINCT FROM data->>'workspace_id'
 OR parent_data->>'case_id' IS DISTINCT FROM data->>'case_id'
 OR parent_data->>'source_version_id' IS DISTINCT FROM data->>'source_version_id'
 OR (current_user<>'ct_owner' AND (TG_OP='INSERT' OR parent_data IS DISTINCT FROM old_data->'progress'->'authorization')
 AND parent_data->>'actor_id' IS DISTINCT FROM ct_security.scope_actor()) THEN
 RAISE EXCEPTION 'Job authority binding mismatch' USING ERRCODE='23514'; END IF;
 END IF;
 FOR key_name,parent_name IN SELECT key,value FROM jsonb_each_text(spec->'parents') LOOP
 value_id:=data->>key_name;
 IF value_id IS NULL OR value_id='' OR parent_name IN ('users','processing_profiles') THEN CONTINUE; END IF;
 EXECUTE format('SELECT to_jsonb(p) FROM public.%I p WHERE id=$1',parent_name) INTO parent_data USING value_id;
 IF parent_data IS NULL OR (data ? 'workspace_id' AND parent_data ? 'workspace_id' AND parent_data->>'workspace_id' IS DISTINCT FROM data->>'workspace_id')
 OR (parent_data ? 'case_id' AND inherited_case IS NOT NULL AND parent_data->>'case_id' IS DISTINCT FROM inherited_case)
 OR (parent_data ? 'claim_id' AND coalesce(data->>'claim_id','')<>'' AND parent_data->>'claim_id' IS DISTINCT FROM data->>'claim_id')
 OR (parent_data ? 'source_version_id' AND coalesce(data->>'source_version_id','')<>'' AND parent_data->>'source_version_id' IS DISTINCT FROM data->>'source_version_id') THEN
 RAISE EXCEPTION 'Parent scope mismatch' USING ERRCODE='23514'; END IF;
 IF parent_data ? 'case_id' THEN inherited_case:=parent_data->>'case_id'; END IF;
 END LOOP;
 FOR key_name,parent_name IN SELECT key,value FROM jsonb_each_text(coalesce(spec->'arrays','{}'::jsonb)) LOOP
 FOR value_id IN SELECT jsonb_array_elements_text(coalesce(data->key_name,'[]'::jsonb)) LOOP
 EXECUTE format('SELECT to_jsonb(p) FROM public.%I p WHERE id=$1',parent_name) INTO parent_data USING value_id;
 IF parent_data IS NULL OR parent_data->>'workspace_id' IS DISTINCT FROM data->>'workspace_id'
 OR (parent_data ? 'case_id' AND parent_data->>'case_id' IS DISTINCT FROM inherited_case)
 OR (parent_data ? 'claim_id' AND coalesce(data->>'claim_id','')<>'' AND parent_data->>'claim_id' IS DISTINCT FROM data->>'claim_id') THEN
 RAISE EXCEPTION 'Array parent scope mismatch' USING ERRCODE='23514'; END IF;
 END LOOP; END LOOP;
 IF spec ? 'targets' AND coalesce(data->>'target_id','')<>'' THEN
 key_name:=CASE WHEN TG_TABLE_NAME IN ('integrity_bindings','disclosure_bindings') THEN 'kind' ELSE 'target_type' END;
 parent_name:=spec->'targets'->>(data->>key_name);
 value_id:=data->>'target_id';
 IF parent_name IS NULL AND TG_TABLE_NAME='redaction_proposals' AND data->>'target_type' IN ('field','inventory_field') THEN
 parent_name:='claims'; value_id:=split_part(value_id,':',2);
 END IF;
 IF parent_name IS NOT NULL THEN
 EXECUTE format('SELECT to_jsonb(p) FROM public.%I p WHERE id=$1',parent_name) INTO parent_data USING value_id;
 IF parent_data IS NULL OR parent_data->>'workspace_id' IS DISTINCT FROM data->>'workspace_id'
 OR (parent_data ? 'case_id' AND parent_data->>'case_id' IS DISTINCT FROM inherited_case)
 OR (parent_data ? 'source_version_id' AND coalesce(data->>'source_version_id','')<>'' AND parent_data->>'source_version_id' IS DISTINCT FROM data->>'source_version_id') THEN
 RAISE EXCEPTION 'Target scope mismatch' USING ERRCODE='23514'; END IF;
 ELSIF data->>'target_type'<>'metadata_field' THEN RAISE EXCEPTION 'Unsupported target' USING ERRCODE='23514'; END IF;
 END IF;
 IF TG_OP='INSERT' AND current_user<>'ct_owner' AND spec->>'actor' IS NOT NULL AND data->>(spec->>'actor') IS DISTINCT FROM ct_security.scope_actor() THEN
 RAISE EXCEPTION 'Actor binding mismatch' USING ERRCODE='23514'; END IF;
 RETURN NEW; END $$;
CREATE FUNCTION ct_security.check_outbox() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS $$
 DECLARE a jsonb;
 BEGIN
 SELECT to_jsonb(e) INTO a FROM public.audit_events e WHERE e.id=NEW.payload::jsonb->>'audit_event_id';
 IF a IS NULL OR a->>'workspace_id' IS DISTINCT FROM NEW.payload::jsonb->>'workspace_id'
 OR a->>'case_id' IS DISTINCT FROM NEW.payload::jsonb->>'case_id' THEN
 RAISE EXCEPTION 'Outbox requires its scoped audit event' USING ERRCODE='23514'; END IF;
 RETURN NEW; END $$;
CREATE FUNCTION ct_security.register_artifact(wid text,cid text,uid text,aid text,sha text,size_value bigint,mime text,declared text,key_value text,provenance jsonb)
 RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$ DECLARE result_id text;
 BEGIN
 IF sha !~ '^[a-f0-9]{64}$' OR size_value<0 OR size_value>1073741824 OR
 NOT EXISTS(SELECT 1 FROM public.case_memberships m JOIN public.cases c ON c.id=m.case_id AND c.workspace_id=m.workspace_id
 JOIN public.workspaces w ON w.id=c.workspace_id JOIN public.users u ON u.id=m.user_id
 WHERE c.id=cid AND w.id=wid AND w.status='active' AND u.id=uid AND u.status='active' AND m.status='active'
 AND m.role IN ('case_lead','workspace_admin','investigator')) THEN RAISE EXCEPTION 'Artifact registration denied' USING ERRCODE='42501'; END IF;
 INSERT INTO public.original_artifacts(id,sha256,size_bytes,detected_mime,declared_mime,object_key,scan_status,scan_provenance,created_at)
 VALUES(aid,sha,size_value,mime,declared,key_value,'clean',provenance,clock_timestamp()) ON CONFLICT(sha256) DO NOTHING;
 SELECT id INTO result_id FROM public.original_artifacts WHERE sha256=sha AND size_bytes=size_value;
 IF result_id IS NULL THEN RAISE EXCEPTION 'Artifact mismatch' USING ERRCODE='23514'; END IF;
 INSERT INTO public.artifact_scopes(workspace_id,case_id,artifact_id,created_by) VALUES(wid,cid,result_id,uid) ON CONFLICT DO NOTHING;
 RETURN result_id; END $$;
CREATE FUNCTION ct_security.job_binding(jid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path=pg_catalog AS $$ SELECT jsonb_build_object('id',id,'workspace_id',workspace_id,'case_id',case_id,
 'source_version_id',source_version_id,'authorization',progress::jsonb->'authorization') FROM public.processing_jobs WHERE id=jid $$;
"""


def visibility(name: str, spec: dict[str, Any]) -> str:
    kind = spec["kind"]
    if kind == "root":
        return "id=ct_security.scope_workspace()"
    if kind == "global_readonly":
        return "true"
    if kind == "directory":
        return "id=ct_security.scope_actor() OR EXISTS(SELECT 1 FROM public.case_memberships m WHERE m.user_id=users.id AND ct_security.can_case(m.case_id))"
    if kind == "job_child":
        return "EXISTS(SELECT 1 FROM public.processing_jobs j WHERE j.id=processing_stages.job_id)"
    if kind == "outbox":
        return "payload::jsonb->>'workspace_id'=ct_security.scope_workspace() AND EXISTS(SELECT 1 FROM public.audit_events a WHERE a.id=outbox_events.payload::jsonb->>'audit_event_id')"
    if kind == "shared_artifact":
        return "EXISTS(SELECT 1 FROM public.artifact_scopes a WHERE a.artifact_id=original_artifacts.id) OR EXISTS(SELECT 1 FROM public.source_versions v WHERE v.artifact_id=original_artifacts.id)"
    result = "workspace_id=ct_security.scope_workspace()"
    if "case_id" in spec["columns"]:
        result += " AND ct_security.can_case(case_id)"
        if name == "audit_events":
            result = "workspace_id=ct_security.scope_workspace() AND (case_id IS NULL OR ct_security.can_case(case_id))"
    if name == "coverage_history":
        result += " AND EXISTS(SELECT 1 FROM public.coverage_entries p WHERE p.id=coverage_history.entry_id)"
    if name == "source_version_links":
        result += " AND EXISTS(SELECT 1 FROM public.source_versions p WHERE p.id=source_version_links.earlier_version_id) AND EXISTS(SELECT 1 FROM public.source_versions p WHERE p.id=source_version_links.later_version_id)"
    return result


def upgrade() -> None:
    connection = op.get_bind()
    problems = preflight(connection)
    if problems:
        raise ValueError("PostgreSQL preflight refused: " + "; ".join(problems[:12]))
    if connection.exec_driver_sql("SELECT current_user").scalar_one() != "ct_owner":
        raise ValueError("Migration must run as the isolated ct_owner role")
    # Correct the historical UUID outbox PK without changing its values/history.
    statement("ALTER TABLE public.outbox_events ALTER COLUMN id TYPE text USING id::text")
    statement(CORE)
    connection.execute(
        sa.text("INSERT INTO ct_security.contract VALUES(15,:h)"), {"h": fingerprint()}
    )
    database = connection.exec_driver_sql("SELECT current_database()").scalar_one()
    statement(
        "REVOKE TEMPORARY ON DATABASE "
        + connection.dialect.identifier_preparer.quote(database)
        + " FROM PUBLIC"
    )
    statement("CREATE INDEX ct_context_expiry ON ct_security.context_grants(valid_until)")
    statement(
        "CREATE INDEX ct_ws_member_auth ON public.workspace_memberships(workspace_id,user_id,status)"
    )
    statement(
        "CREATE INDEX ct_case_member_auth ON public.case_memberships(workspace_id,case_id,user_id,status)"
    )
    specs = {
        **CONTRACT,
        "artifact_scopes": {
            "kind": "workspace",
            "columns": ["workspace_id", "case_id"],
            "parents": {},
        },
    }
    for name, spec in specs.items():
        for policy in connection.exec_driver_sql(
            "SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename=%s", (name,)
        ).scalars():
            statement(f'DROP POLICY "{policy}" ON public."{name}"')
        statement(f'ALTER TABLE public."{name}" ENABLE ROW LEVEL SECURITY')
        statement(f'ALTER TABLE public."{name}" FORCE ROW LEVEL SECURITY')
        statement(
            f'CREATE POLICY ct_owner_all ON public."{name}" TO ct_owner USING(true) WITH CHECK(true)'
        )
        predicate = visibility(name, spec)
        statement(
            f'CREATE POLICY ct_runtime_select ON public."{name}" FOR SELECT TO ct_runtime USING({predicate})'
        )
        if name not in {"users", "processing_profiles", "original_artifacts", "artifact_scopes"}:
            check = predicate
            if name in {"cases", "case_memberships", "audit_events"}:
                check = (
                    "workspace_id=ct_security.scope_workspace() AND (coalesce(ct_security.scope_case(),'')='' OR case_id=ct_security.scope_case())"
                    if name != "cases"
                    else "workspace_id=ct_security.scope_workspace()"
                )
            statement(
                f'CREATE POLICY ct_runtime_insert ON public."{name}" FOR INSERT TO ct_runtime WITH CHECK({check})'
            )
            statement(
                f'CREATE POLICY ct_runtime_update ON public."{name}" FOR UPDATE TO ct_runtime USING({predicate}) WITH CHECK({check})'
            )
            statement(f'GRANT SELECT,INSERT,UPDATE ON public."{name}" TO ct_runtime')
        else:
            statement(f'GRANT SELECT ON public."{name}" TO ct_runtime')
        if "workspace_id" in spec["columns"]:
            statement(
                f'CREATE INDEX IF NOT EXISTS "ct_scope_{name}" ON public."{name}" (workspace_id)'
            )
        if name in CONTRACT and spec["kind"] in {"workspace", "root", "job_child"}:
            descriptor = {
                "parents": spec["parents"],
                "actor": ACTORS.get(name),
                "arrays": ARRAY_PARENTS.get(name, {}),
            }
            if name in TARGETS:
                descriptor["targets"] = TARGETS[name]
            args = json.dumps(descriptor)
            quoted = args.replace("'", "''")
            statement(
                f"CREATE TRIGGER ct_parents BEFORE INSERT OR UPDATE ON public.\"{name}\" FOR EACH ROW EXECUTE FUNCTION ct_security.check_parents('{quoted}')"
            )
        if spec["kind"] in {"workspace", "root", "job_child"} and name not in {
            "artifact_scopes",
            "audit_events",
        }:
            statement(
                f'CREATE CONSTRAINT TRIGGER ct_atomic_audit AFTER INSERT OR UPDATE OR DELETE ON public."{name}" DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ct_security.require_audit()'
            )
        if name in HISTORY and name not in {
            "evidence_value_verifications",
            "integrity_bindings",
            "disclosure_bindings",
        }:
            statement(
                f'CREATE TRIGGER ct_history BEFORE UPDATE OR DELETE ON public."{name}" FOR EACH ROW EXECUTE FUNCTION ct_security.reject_history()'
            )
            statement(
                f'CREATE TRIGGER ct_history_truncate BEFORE TRUNCATE ON public."{name}" FOR EACH STATEMENT EXECUTE FUNCTION ct_security.reject_history()'
            )
    statement(
        "CREATE TRIGGER ct_audit_insert BEFORE INSERT ON public.audit_events FOR EACH ROW EXECUTE FUNCTION ct_security.audit_insert()"
    )
    statement(
        "CREATE TRIGGER ct_outbox_insert BEFORE INSERT ON public.outbox_events FOR EACH ROW EXECUTE FUNCTION ct_security.check_outbox()"
    )
    statement("REVOKE UPDATE,DELETE ON public.outbox_events FROM ct_runtime")
    statement("GRANT UPDATE(published_at) ON public.outbox_events TO ct_runtime")
    statement(
        "CREATE POLICY ct_identity_users ON public.users TO ct_identity USING(true) WITH CHECK(true)"
    )
    statement("GRANT SELECT,INSERT ON public.users TO ct_identity")
    for table in ("workspace_memberships", "case_memberships"):
        statement(
            f'CREATE POLICY ct_identity_meta ON public."{table}" FOR SELECT TO ct_identity USING(true)'
        )
        statement(f'GRANT SELECT ON public."{table}" TO ct_identity')
    for table, columns in (("workspaces", "id,status"), ("cases", "id,workspace_id")):
        statement(
            f'CREATE POLICY ct_identity_meta ON public."{table}" FOR SELECT TO ct_identity USING(true)'
        )
        statement(f'GRANT SELECT({columns}) ON public."{table}" TO ct_identity')
    for table in ("outbox_events", "processing_jobs"):
        statement(
            f'CREATE POLICY ct_maintenance ON public."{table}" TO ct_maintenance USING(true) WITH CHECK(true)'
        )
    statement("GRANT SELECT ON public.outbox_events TO ct_maintenance")
    statement("GRANT UPDATE(published_at) ON public.outbox_events TO ct_maintenance")
    statement(
        "GRANT SELECT(id,workspace_id,case_id,state,lease_owner,lease_expires_at,updated_at),UPDATE(state,lease_owner,lease_expires_at,updated_at) ON public.processing_jobs TO ct_maintenance"
    )
    statement("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ct_security FROM PUBLIC")
    statement("GRANT USAGE ON SCHEMA public TO ct_runtime,ct_identity,ct_maintenance")
    statement("GRANT USAGE ON SCHEMA ct_security TO ct_runtime,ct_identity")
    for function in (
        "scope_workspace()",
        "scope_actor()",
        "scope_case()",
        "can_case(text)",
        "contract_version()",
        "audit_head(text)",
    ):
        statement(f"GRANT EXECUTE ON FUNCTION ct_security.{function} TO ct_runtime")
    for function in (
        "issue_scope(text,text,text,integer,bigint,boolean)",
        "register_artifact(text,text,text,text,text,bigint,text,text,text,jsonb)",
        "job_binding(text)",
    ):
        statement(f"GRANT EXECUTE ON FUNCTION ct_security.{function} TO ct_identity")
    for table in CONTRACT:
        for column in CONTRACT[table]["not_null"]:
            statement(f'ALTER TABLE public."{table}" ALTER COLUMN "{column}" SET NOT NULL')
    statement(
        "INSERT INTO public.processing_profiles(id,profile_version,schema_version,spec,created_at) VALUES('00000000-0000-4000-8000-000000000015','profile-v1','processing-normalized-v1','{\"profile_version\":\"profile-v1\",\"schema_version\":\"processing-normalized-v1\"}',now()) ON CONFLICT(profile_version) DO NOTHING"
    )


def downgrade() -> None:
    raise ValueError("Security downgrade requires an explicit reviewed owner recovery plan")
