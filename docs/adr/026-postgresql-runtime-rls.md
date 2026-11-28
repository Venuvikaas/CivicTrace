# ADR 026 — PostgreSQL runtime roles and transaction-bound tenant grants

Extends ADR002/005/009/023–025. This is GPT-6.1 Sol implementation and critical
self-review, not external or independent-model security certification.

## Enforcement boundary

PostgreSQL 17 enforces the data ceiling independently of omitted application
WHERE clauses. The runtime login never owns tables, is not superuser/BYPASSRLS,
does not inherit owner/control roles, cannot create schema functions, disable
triggers/RLS or truncate history. All public data tables use ENABLE + FORCE RLS.
Existing recursive membership policies are replaced, not composed permissively.

**Freely settable custom settings are not identity.** Runtime policies resolve an
opaque random grant from a private owner-only table. A separately credentialed
`ct_identity` control connection issues a grant only for an active real actor and
verified actual workspace/case membership (or a narrowly defined new-workspace
bootstrap). The grant is bound to database backend PID, transaction ID and a
10-minute lifetime. Arbitrary app.workspace_id/app.user_id changes have no effect;
copied/old grants do not work in another backend or transaction. Runtime credentials
cannot read, mint or alter these grants or assume the issuing role.

HTTP identity remains ADR025 JWT/development-profile validation. The server maps
that identity and authorizes requested scope before provisioning. Control-role
credentials and the authenticated actor are never accepted from HTTP. Compromise
of the control-role credentials, database owner, host/process memory or trusted
server execution is outside the ordinary-runtime SQL boundary. This is not a
claim of protection against every SQL-injection effect or inference side channel.

## Roles

| Role | Purpose and privileges |
|---|---|
| `ct_owner` | NOLOGIN schema/table/function owner; explicit owner policy for migration/recovery |
| `ct_migrator` | Isolated LOGIN, NOINHERIT; may SET ROLE ct_owner for migrations only |
| `ct_runtime` | LOGIN, NOINHERIT, no owner membership, no elevated flags; scoped S/I/U, no DELETE/TRUNCATE |
| `ct_identity` | Separate trusted directory/context broker: user S/I, membership metadata and limited case/workspace columns; narrow grant/artifact/job-binding functions |
| `ct_maintenance` | Separate optional global outbox delivery and job lease/state column access; no evidence/claim reads or arbitrary tenant writes |
| disposable `ct_test_admin` | Provisioning/test database creation only; never evidence of runtime RLS enforcement |

Runtime/control connection checks inspect both current_user and session_user so
superuser credentials masked with SET ROLE cannot be used. Runtime connections
also require protocol version 15, owner-separated tables and forced RLS. PUBLIC
schema CREATE, database TEMP and security-function EXECUTE are revoked. Every
security-definer function is narrowly scoped and has a fixed pg_catalog search
path with qualified object names. There is no universal elevate/bypass function.

## Ownership and writes

`docs/postgresql-rls-inventory.md` accounts for all 78 ORM tables, the public
artifact-scope table and migration ledger, and three private security tables.
Direct workspace/case columns, inherited job/coverage parents, supported reference
arrays and polymorphic evidence/integrity/disclosure targets are checked. Ownership
IDs cannot be reassigned. New job authority JSON changes bind the actual context
actor. Global user references are not membership grants.

Originals are global immutable content-addressed metadata: runtime reads require
an authorized source version or broker-created artifact scope. Runtime cannot
insert/grant itself an arbitrary foreign artifact. The control-role registration
function is called only after the server inspects/scans and hashes actual uploaded
bytes, validates the actor's case write grant, and registers that workspace/case.
Cross-workspace byte deduplication remains internal. Processing profiles are global
read-only approved configuration; they are not tenant evidence.

Outbox ownership lives in existing JSON payload workspace/case/audit-event IDs,
avoiding a SQLite schema change. New rows must reference the exact scoped audit;
payload/identity cannot be rewritten and delivery timestamp is the only mutable
runtime column. Legacy unbound rows are not silently backfilled.

## Audit and transactions

History guards protect audit, claim versions, computations, reviewer decisions,
corrections/retractions, coverage history and the 0013/0014 sidecars. Existing key
identity/permanent revocation and withdrawal proof guards remain. Audit insertion
checks context actor/workspace, actual case parent, previous hash and serialized
workspace head. Deferred constraints require an audit in the same transaction as
tenant state changes. Full canonical hash recomputation remains the domain verifier;
the database does not independently certify the meaning of an audit rationale.

`RlsSession` installs local opaque grants at transaction begin and reauthorizes
fixed request/worker scopes on subsequent transactions. Database state resets on
commit/rollback; ORM scope is cleared on failure and restored deliberately for
savepoint rollback. Cross-workspace switches require completing the prior transaction.
Bare sessions/pool connections begin without data authority. Pending ORM changes
without an application audit receive a concise table-level transaction audit before
commit; raw SQL without atomic audit is rejected. This does not make multi-commit
legacy workflows one atomic transaction or guarantee instantaneous revocation.

## Migration contract and compatibility

Historical revisions 0001–0014 remain unchanged and are executed in order. Unreleased
0015 corrects the outbox UUID/text ORM mismatch without changing values, enforces
the frozen column/nullability contract, adds policies, roles' grants and safeguards.
The safe runner records only revisions actually executed, in one transaction. It
does not stamp, create_all, adopt partial installations, infer missing history,
repair historical NULLs or alter Riverside. Check-only diagnoses incompatible
columns/history/parent scope and requires explicit operator remediation.

The automated runner is deliberately restricted to state-guarded disposable local
clusters. Tested upgrade states and rollback recovery are in the ledger; production
upgrade compatibility is not inferred. SQLite continues using the existing session
and authorization paths; no local demo is switched to PostgreSQL automatically.

## Residual boundaries

RLS protects omitted filters and the tested runtime context/role attacks. It is not
full domain RBAC/state-machine validation for arbitrary SQL inside an authorized
tenant. Global uniqueness/FK error oracles, schema statistics and timing do not
provide an absolute no-inference guarantee; raw DB access must not be exposed to
HTTP. Runtime cannot alter the trusted context, but control-role/process compromise
is a privileged boundary. Production TLS/credential rotation, broker ACLs, distributed
identity, crash/power-loss durability, broad concurrency and file sandboxing remain
separate deployment/hardening work. No frontend/login solution is introduced.
