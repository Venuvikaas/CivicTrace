# Authentication profiles and local operation

## Explicit local development

Use the installed local launcher from the repository root:

```powershell
& ".venv-local\Scripts\python.exe" scripts/local_dev.py doctor
& ".venv-local\Scripts\python.exe" scripts/local_dev.py api
# In another terminal:
& ".venv-local\Scripts\python.exe" scripts/local_dev.py web
```

The launcher selects `CIVICTRACE_ENV=development`, `AUTH_MODE=fake` only for this
explicit local workflow, and binds `127.0.0.1`. Existing process/environment-file
configuration wins; a production profile is refused, and an explicitly configured
OIDC mode never falls back to fake. `npm run dev` also binds loopback. Compose is
explicitly development-only, with web/API host ports bound to loopback.

Under this profile, `x-test-issuer` / `x-test-subject` or
`Authorization: Bearer fake:<issuer>:<subject>` select disposable development
principals. The historical headerless `test-issuer/anonymous` default preserves
the Riverside demo's existing principal and grants. These are not production
identities. The launcher does not replace stored identities or apply migrations.
Do not expose this development deployment to an untrusted network.

## Production

Set `CIVICTRACE_ENV=production`, `AUTH_MODE=oidc`, an actual HTTPS `OIDC_ISSUER`
and explicit `OIDC_CLIENT_ID` matching the API token audience. Missing/invalid
configuration fails startup. General application settings no longer contain
implicit localhost issuer/client defaults. The API needs public signing
keys, not an OIDC client secret for JWT verification.

Discovery must return the exact configured issuer and a same-origin HTTPS JWKS
URL. Redirects and token-supplied URLs are refused. See ADR025 for supported key
types, claims, bounds, rotation/cache behavior and 401 versus 503 errors. A valid
token creates/maps a local user only; all workspace/case grants are application
data. A five-minute key cache is not immediate upstream token/key revocation.

The provider-neutral browser login/session implementation is described in
[the browser identity runbook](browser-identity.md). It uses a confidential OIDC
BFF, shared encrypted opaque sessions, PKCE/state/nonce and CSRF protection. Actual
provider/client, Redis, ingress and TLS integration still require execution in the
chosen environment; variable names or controlled tests are not SSO proof. Do not
put tokens in localStorage. Session mode uses only its server-held API token;
the older in-memory bearer callback remains a separate manual/integration profile.
Production transport still strips development headers and refuses fake bearers.
The explicit Next API route is the same-origin transport; do not restore the old
external rewrite ahead of it. Streaming uploads/downloads and upstream denial
statuses are preserved. Cookies are not forwarded, and responses are private/
no-store. `scripts/verify_auth_transport.py` exercises the **built** production
server against a controlled loopback upstream (not an actual issuer/login).
Database credentials, RLS, secret/key management and network isolation must also
be provisioned independently; development compose/Helm placeholders are not a
production security policy.

## Maintenance operators

By default no HTTP principal may run global outbox dispatch or stale-job sweeping.
If required, the server operator may configure `CIVICTRACE_OPERATIONS_USERS` as a
JSON array of active local **user IDs**, e.g. `["<provisioned-operator-user-id>"]`.
Do not populate it from request headers or workspace membership. The API actor
must still authenticate normally and have access to the supplied workspace; these
two operations affect global state and must be deliberately assigned. A local
fake-auth operator is only a development operator. A trusted in-process dispatcher
uses its narrowly typed maintenance context; ordinary investigators cannot select it.
For document processing, enqueue `process_job(job_id)` only after the upload/job
has been persisted through authorized application commands. The worker derives
scope and actor from its server-written execution binding in the existing progress
JSON and rechecks current grants. A changed identity profile or missing legacy
binding blocks execution until an authorized explicit retry. Legacy messages supplying
bytes or unscoped source IDs are refused; they are not auto-converted. Workers
require an explicit existing `DATABASE_URL` and never initialize a schema. Broker
credentials, ACLs and actual delivery must be configured/tested independently.

## Compatibility and preservation

No schema migration is needed. Old AI proposals without an original authorization
binding cannot be accepted; create a new proposal rather than manufacture a binding.
Foreign workspace listing is now a 404 denial, not empty success. Network errors
remain visible but omit raw exception text, which can contain credentials.
Use `scripts/verify_p1_readonly.py --root <existing-repository>` to check Riverside
through read-only DB/store adapters without authentication auto-provisioning.

See [queue delivery](queue-delivery.md) for separate dispatcher/consumer credentials,
real acknowledged publication and bounded crash recovery (ADR032).
