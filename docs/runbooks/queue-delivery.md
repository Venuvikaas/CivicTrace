# Queue delivery and crash recovery

The database is authoritative. Redis is disposable delivery/cache state. ADR032
defines receipts, at-least-once publication, worker identity and lease fencing.

## Provision separately

Use an already migrated contract-16 PostgreSQL database. The consumer needs
DATABASE_URL for ct_runtime and CIVICTRACE_AUTH_DATABASE_URL for ct_identity, plus
the same explicit CIVICTRACE_ENV/AUTH_MODE/OIDC issuer and audience used when the
job was authorized. It also needs the configured immutable object store and strict
processing appliance. Workers never create tables or use the migration login.

The dedicated dispatcher needs only CIVICTRACE_MAINTENANCE_DATABASE_URL for
ct_maintenance and REDIS_URL. It needs no runtime/identity database credential,
object store, parser appliance or model credential. Production requires PostgreSQL;
an explicit development/test profile can use an existing SQLite file. Do not point
these entry points at the historical compose superuser database: the restricted
runtime contract refuses it. Existing compose/Helm files remain development
placeholders and do not provision the new separate service/roles.

Both services require explicit REDIS_URL. Use rediss:// in production with trusted
TLS certificates and restricted broker ACLs. Plain redis:// is allowed only in
explicit development/test profiles for localhost/127.0.0.1/::1 or compose redis.
URL query/fragment overrides are refused. Keep credentials in the operator secret
store, not command arguments, reports, images or Git. Configure connect/socket
timeouts through the reviewed adapter, not URL overrides. Do not share an
untrusted producer account or writable broker with arbitrary callers.

Start the services from the project environment:

```powershell
python -B -m civictrace.workers.dispatcher
python -B -m civictrace.workers.main
```

The dispatcher checks broker connectivity and database role before announcing
startup. Every five seconds it recovers up to 20 stale leases, rearms up to 20
delayed queued jobs and publishes up to 20 pending events. The consumer validates
identity/runtime configuration before starting four worker threads. Neither
service falls back to a no-op publisher when dependencies are absent.

## Recovery procedure

1. Restore database/object availability and the correct credentials first. Preserve
   source bytes, audit events, failed runs and the incident record.
2. Restart the dispatcher. Pending rows remain pending on broker failure. Unknown
   acknowledgement windows can duplicate deliveries; consumers import idempotently.
3. New running leases expire after 80 seconds. Their atomic requeue rearms explicit
   job envelopes. Late results from the previous generation cannot overwrite queued,
   canceled or replaced work.
4. Acknowledged work still queued can be rearmed after 60 seconds with delivery
   backoff capped at 15 minutes. This does not consume a native processing attempt.
5. Native processing stops at the persisted max_attempts budget. Investigate a
   processing_attempts_exhausted job; do not reset attempts, forge authorization,
   delete history or increase the budget through arbitrary SQL.
6. Old jobs lacking an explicit execution binding/envelope or finite running lease
   require reviewed diagnosis and an authorized application retry where eligible.
   This implementation does not silently convert them. A dead historical run may
   retain running status; use current job state/generation to assess active work.

The existing authenticated global-operator hooks remain available:
POST /api/v1/ops/outbox/dispatch?workspace_id=... and
POST /api/v1/ops/jobs/sweep?workspace_id=.... Only an active user explicitly listed
in CIVICTRACE_OPERATIONS_USERS may invoke them; workspace administration alone is
insufficient. Dispatch returns dispatched/batch_limit/has_more; repeat bounded
batches until dispatched is zero. Sweep reports requeued/redelivery_scheduled and
explicitly forces immediate queued redelivery. Avoid repeated force calls during
an ordinary backlog; they intentionally bypass automatic delivery backoff.

A malformed job envelope fails the batch closed with delivery_unconfirmed. Preserve
and investigate it; never discard an audit/outbox row to make the counter advance.
The bounded notification stream is not an archive of all historical notifications.

## Required real-service acceptance

On an authorized disposable Redis instance and database, record actual versions,
TLS/ACL settings and service identities. Test enqueue/consume, broker outage before
ack, process death after ack/before SQL commit, Redis loss after published_at,
worker death after prepare, cancellation/revocation, repeated delivery and attempt
exhaustion. Require durable original/audit preservation and no duplicate imports.
Observe both services running after recovery. A stub transport or a green SQL test
is not real Redis acceptance. Do not clear a shared Redis database for a drill.

The local Linux containment gate now passes all 27 probes; see the measured record
below. Real identity/session infrastructure, deployment acceptance and independent
review remain separate release requirements.

## Owned local real-service gate

For disposable Linux-only development verification, use
`scripts/disposable_services.py` with already-local immutable PostgreSQL/Redis image
IDs and a new native temporary parent. The helper verifies ownership/loopback/image
bindings before lifecycle actions, uses private generated test credentials, and
keeps rootless network helpers in independent transient user services.
`scripts/verify_service_recovery.py --state <owned-state.json>` requires actual
services, the strict processing appliance and exactly 9 passing cases with no skips.
Use `resume` / `stop --state ...` to operate only the guarded owned fixtures.

The [21 November measured record](../verification/real-service-recovery-2026-11-21.md)
contains exact commands, 9 live / 428 SQL / 27 containment results and all limits.
These loopback fixtures do not accept production TLS/ACLs, real OIDC/session
infrastructure, multi-host failover or independent security/release review.
