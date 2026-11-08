# ADR 025 — Explicit identity profiles and persisted resource authority

Extends ADR005 and the ADR023/024 evidence, review and disclosure boundaries.
GPT-6.1 Sol is explicitly authorized for architecture/build/critical self-review;
this is not independent-model security certification.

## Runtime identity

`CIVICTRACE_ENV` defaults to **production**, `AUTH_MODE` to **oidc**. Production
requires explicit `OIDC_ISSUER` and `OIDC_CLIENT_ID` (the expected API audience),
an HTTPS issuer, and never permits `AUTH_MODE=fake`. Unknown profiles/modes fail.
ASGI lifespan validates configuration before startup; the request dependency
independently validates it too, so disabling lifespan cannot enable a fallback.
Startup validation checks configuration, not a live production login or IdP health.

Fake identity selection requires **both** `CIVICTRACE_ENV=development|test` and
`AUTH_MODE=fake`. It remains visibly non-production in startup logs/state. The
explicit local launcher selects development only, refuses a production profile,
and binds loopback. Development keeps the historical `test-issuer/anonymous`
default identity for the retained Riverside demo; it is never a production login.
Test headers and fake bearer tokens are accepted only in this profile. Real OIDC
rejects test headers, even when a valid bearer accompanies them. Misconfiguration
never falls back. Production Next transport strips development headers/fake
bearers through the explicit `app/api/v1/[...path]` route, and its API client
refuses to send fake bearer credentials. The old external rewrite is removed:
it would precede the dynamic handler and bypass filtering. A proposed root
`proxy.ts` hook was not registered by the pinned version on this Windows host;
the explicit route is verified using an actual production Next server and local
upstream, rather than assuming middleware discovery works.

## OIDC trust and bounds

Repair the existing PyJWT adapter rather than add another framework. Fetch the
configured issuer's discovery metadata, require exact `issuer` equality and a
secure, credential/query/fragment-free **same-origin** `jwks_uri`. No redirects,
proxy-environment routing, or token-provided `jku/jwk/x5u/x5c/crit` are used.
This intentionally excludes cross-origin JWKS/CDN layouts until separately reviewed.

Allow RS256 with RSA2048–8192 and ES256/P-256 signing keys only; require explicit
key algorithms and unique bounded `kid`s. Validate signatures before relying on
issuer/subject, audience, required `exp`/`iat`, optional `nbf`, and bounded subject.
Time claims must be numeric and finite enough for PyJWT's strict time validation;
malformed/nonfinite/deep credentials yield controlled errors. Required claims
are `iss`, `sub`, `aud`, `exp`, `iat`. Roles and resource scopes are never taken
from JWT claims. Ambiguous duplicate local identity mappings fail closed.

Bounds: 16KiB ASCII tokens, 64KiB discovery, 256KiB JWKS, 64 keys, two-second
socket timeout and six-second per-response reading deadline, five-minute cache,
five-second refresh/failure cooldown, eight configured-issuer cache entries.
Unknown kids can trigger a rate-bounded refresh for rotation; they cannot select
a URL. Expired keys are not reused during an outage. Bad credentials return 401;
unavailable/malformed provider metadata or keys return 503. Error text is static,
without bearer bytes/claims. DNS/OS resolver latency is not a hard process deadline.

## Resource authority

`ActorContext` is immutable input from a validated principal, not proof of a
grant. `workspace_role`/`case_role` query current persisted relationships, active
users and active parent workspaces. A case grant must name that case's **actual**
workspace; workspace administration alone does not imply a case grant. Only the
existing membership states `invited`, `active`, `revoked` are used. Inactive grants
do not authorize. Case-only invitations remain supported; an explicitly inactive
workspace membership denies inherited case access.

Router scope setup verifies these facts before installing RLS context. Application
commands independently retain capability checks; the P1 shared eligibility path
now uses the same parent-aware role resolution. `scoped_resource` loads typed
children by identity AND actual workspace/case. Existing P1 claim/target/version
and approval bindings remain authoritative. Source/claim detail routes derive
case scope from persisted ownership. Unauthorized workspace enumeration returns
404, not an apparently empty corpus. This does not promise constant-time responses.

Records-request requirements must belong to the exact requested claim. Assignment
targets must exist in the authorized case. Assignee text remains a non-authoritative
workflow label; it never creates membership, authenticates a reviewer or grants access.
Low-level lexical/table/semantic/visual/reranking entry points authorize before
candidate/embedding/provider access, in addition to existing SQL scope predicates.

## AI acceptance

New proposals persist an internal `_authorization` record in the existing JSON
`input_handles`: operation, server-verified scope, original claim/version/image
selection and exact target-text fingerprints. Image decisions additionally bind
their source version and observable-input fingerprint; terminology relationships
retain original source versions. Acceptance cannot redirect through request extras,
including to another otherwise-authorized claim. Check all references before any
nested command can mutate, limit operation-specific extras and integer selection,
and retain authenticated actor attribution. Selected summary links must belong to
the selected claim version. Outputs still create proposals/comments/annotations,
never evidence confirmation, independent review or disclosure approval.

Legacy proposals lacking this binding remain readable/dismissible but must be
proposed again before acceptance. No existing proposal is backfilled or promoted.
No migration or Riverside record changes are required.

## Global operations and concurrency

Outbox dispatch and stale-lease recovery require a separate server-maintained
`CIVICTRACE_OPERATIONS_USERS` JSON allowlist of persisted active user IDs; workspace
roles, request headers and body flags cannot grant it. HTTP callers still require
a validated identity and visible workspace. Local allowlisting is explicitly a
development operator configuration, not production SSO setup. The trusted worker
entry uses a purpose-limited `MaintenanceService` context, never deserialized from
HTTP or an arbitrary queue payload. Direct application calls require a context too.
These are process trust boundaries, not isolation against arbitrary Python code.
Processing uses a job-ID-only worker entry: the stored job supplies its real
workspace, case and source version. The existing job schema has no submitter
column: authenticated enqueue/retry commands write a small `processing-authority-v1`
binding into its existing progress JSON, naming the actual actor, job, source,
scope and identity profile/issuer/audience. Execution checks the exact binding,
source parents and current actor grant. Missing legacy bindings, profile changes
or revoked actors block worker execution; authorized explicit retry can bind a
new command. Nothing is backfilled. No first-user/default
scope selection, invented worker user, schema creation or fake-auth fallback is
permitted. Unscoped legacy ingest/extract/OCR messages fail without opening a DB.
Worker DB configuration must be explicit and existing (SQLite uses `mode=rw`).
Real broker delivery/ACLs remain deployment verification, not demonstrated by
direct in-process worker tests.

Case membership commands now share the existing workspace serialization guard
and recheck authority after acquiring it. P1 commands retain their lock/recheck/
rollback/audit semantics. Reads authorize against the observed database state;
an already-authorized in-flight read can finish after revocation. Direct SQL,
user/workspace lifecycle changes outside this guard, and nested legacy commands
that commit in stages still require separate transaction/RLS hardening. All AI
references are preflighted to prevent ordinary scope rejection after partial writes;
full multi-command atomicity under concurrent revocation/failure is not certified.

## Deployment boundary

No production browser login/session is invented. A real issuer/client/API audience,
PKCE redirect configuration, TLS/reverse-proxy policy and reviewed session/token
transport remain operator/integration prerequisites. Tokens are not stored in
localStorage by this change. Existing Case Ledger routes and explicit error states
are retained; network exceptions are sanitized rather than echoed into UI messages.
The proxy streams bodies, preserves HTTP denial/error statuses and binary/range
responses, uses a fixed configured origin, forbids redirects on upstream fetch,
adds private/no-store caching and a 120-second upstream deadline, and omits
cookies/Set-Cookie. Cookie-based production sessions need a separate reviewed
integration; this is bearer transport, not a login or token-validation framework.
PostgreSQL runtime/RLS, least-privilege DB credentials and native file-processing
isolation are separate milestones. See the verification ledger for executed results.
