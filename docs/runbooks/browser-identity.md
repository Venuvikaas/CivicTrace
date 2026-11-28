# Provider-neutral browser identity

Use `.env.production.example` as a list of required runtime settings. Its blank
values intentionally fail closed. Keep filled values in the deployment's secret
manager/environment; do not place them in source control, public Next variables,
browser storage, container build arguments or a chat report.

## Provider and API contract

Register a confidential web client with authorization code, client-secret Basic,
S256 PKCE and exact redirect URI `<CIVICTRACE_APP_ORIGIN>/auth/callback`. This client
requires signed RS256 ID tokens by default, or explicitly configured ES256. Issuer,
authorization, token and JWKS endpoints must use HTTPS on the configured issuer
origin. Redirecting discovery and foreign JWKS are refused. Configure the exact
issuer without a trailing slash, matching the existing API profile.

Set the API scopes required by the provider in `CIVICTRACE_OIDC_SCOPES` (always
include `openid`). A provider-supported HTTPS resource indicator may be supplied
separately. Offline access is deliberately excluded. The provider must issue a
signed RS256/ES256 API access JWT for this same user; opaque access tokens are not
supported by the existing API contract. Refresh tokens returned by a provider are
discarded. Users sign in again when this short session ends.

| API setting | Web setting | Contract |
| --- | --- | --- |
| `OIDC_ISSUER` | `CIVICTRACE_OIDC_ISSUER` | Exact same issuer |
| `OIDC_CLIENT_ID` | `CIVICTRACE_OIDC_API_AUDIENCE` | Exact same API token audience |
| — | `CIVICTRACE_OIDC_CLIENT_ID` | Confidential browser client ID; not an ID token to send to the API |
| — | `CIVICTRACE_OIDC_CLIENT_SECRET` | Server-only browser client credential |

Set `CIVICTRACE_BROWSER_AUTH=oidc`, the canonical HTTPS `CIVICTRACE_APP_ORIGIN` and
explicit server-only `CIVICTRACE_API_BASE_URL` ending `/api/v1`. API token transport
requires HTTPS outside loopback. The legacy public base variable is supported for
compatibility; use the private runtime variable in new deployments. Use a dedicated
web origin and a TLS ingress that overwrites Host, X-Forwarded-Host and
X-Forwarded-Proto with the configured public authority/https, strips client forwarding
metadata and prevents direct backend access. Exclude callback query parameters and credentials from proxy access logs.

The API still requires production OIDC, restricted PostgreSQL contract 16, separate
runtime/identity/maintenance credentials, and current persisted user/membership
grants. A successful issuer login creates no application admin role. Existing
anonymous/demo identities and Riverside data are not migrated into an SSO account.

## Shared sessions

Provide dedicated TLS Redis credentials in `CIVICTRACE_SESSION_REDIS_URL`, trusted
CA validation, TTL support, and ACL access to the application's `ct:bff:*` namespace.
Use the existing Redis 7.4 deployment profile with GET, SET/EX, GETDEL and DEL support
(GETDEL was introduced in Redis 6.2). All replicas share the store and the same
32-byte random `CIVICTRACE_SESSION_ENCRYPTION_KEY`, encoded as canonical base64url.
Issue that key through the secret manager. There is no default key or local-memory
session fallback. Keep broker delivery state and browser session credentials under
separate service credentials/ACLs.

Login attempts last five minutes and are consumed atomically. Sessions last at
most 15 minutes and never outlive either verified token. There is no sliding expiry
or automatic refresh. Logout deletes the shared session and clears browser cookies;
upstream API 401 also revokes it. API 403 preserves sign-in while denying the resource.
New browser writes need the session-specific CSRF header and exact Origin. The API
client adds that header only to unsafe same-origin `/api/v1/` calls. OAuth tokens,
opaque identity cookies and refresh tokens are never exposed to client JavaScript.

Loss/eviction of these disposable records signs users out or returns 503; it cannot
turn an unauthenticated request into a bearer fallback. After restoring session
storage, discard old session records/rotate the encryption key rather than revive
previously logged-out sessions. These actions do not restore or alter evidence DBs.

## Build and run

From `apps/web`, run `npm ci --ignore-scripts`, then `npm run build`. The build uses
no issuer credentials. The packaged entry point is:

```text
node .next/standalone/start.cjs
```

Supply runtime settings through the process environment. `start.cjs` validates the
same policy used by routes before starting Next. The framework `server.js` is an
internal artifact; the pre-start entry is required for the startup-refusal contract.
`instrumentation.ts` and route checks add further validation. An invalid required
setting produces a static error, without printing URL credentials or secret values.

`apps/web/Dockerfile.production` builds this artifact in a Node 24 build stage and
runs it as the non-root image user. `.dockerignore` excludes local environments,
node_modules, caches and test outputs. Build, scan, sign and pin the actual Linux
image in the deployment environment; no Docker image was built on this Windows host.
The existing development Dockerfile/compose profile remains local development.
Legacy Helm placeholders do not become a verified deployment through this change.

## Acceptance before deployment

The local build probe is `python -B scripts/verify_browser_auth_build.py`. It uses
synthetic settings only, checks actual standalone startup refusal, and scans browser
bundles for server-only secret access. Unit tests exercise the real OIDC SDK/JWT
signature checks against controlled responses; account browser tests stub session
status. Neither proves an actual issuer, Redis service, ingress or TLS deployment.

In the chosen environment, execute actual sign-in/callback/API reads and writes,
wrong/replayed state/nonce and expired-token denials, multi-replica callback races,
logout/replay, Redis outage/restart/TTL, key rotation, permission revocation, streamed
uploads/downloads and trusted-proxy handling. Record exact provider/client/scopes,
CA/Redis/runtime versions and image digests without credentials. The [accepted local Linux containment record](../verification/linux-containment-2026-11-21.md)
contains 27 actual passes for its pinned profile. A changed deployment runtime requires
fresh acceptance; independent review remains open.

References: [OIDC client flow](https://github.com/panva/openid-client/blob/main/examples/oidc.ts),
[code grant API](https://github.com/panva/openid-client/blob/main/docs/functions/authorizationCodeGrant.md),
[Redis GETDEL](https://redis.io/docs/latest/commands/getdel/),
[Redis TLS](https://redis.io/docs/latest/operate/oss_and_stack/management/security/encryption/).


## Owned local HTTPS/TLS fixture gate

Use `scripts/disposable_browser_identity.py` only for a new private native Linux fixture
with the reviewed rootless runtime and an already-local immutable Redis image ID.
`start` generates short-lived fixture certificates, a separate session ACL and test-only
credentials. Lifecycle actions refuse a foreign image/container/loopback binding.
`resume` and `stop --state <owned-state.json>` operate only that guarded fixture.

`python -B scripts/verify_browser_identity.py --state <owned-state.json>` rebuilds the
current test adapter and requires **23 passes, zero failures/errors/skips**. It launches
two auth-handler processes against a real HTTPS protocol fixture and real TLS Redis.
Use the [measured record](../verification/local-browser-identity-2026-11-21.md) for exact
commands, CA expiry, 73 regression checks and limits. Expired certificates require a
fresh fixture; never disable certificate/hostname verification. Stop the owned Redis
container after the gate. Keep every private state/config/key/data file outside Git.

This gate does not replace registered-provider sign-in, real API/database membership,
packaged Next/server/browser/proxy acceptance, production certificate rotation,
secret distribution, backups or independent review. It never selects an IdP vendor.


## Packaged Next.js and real Chromium gate

`python -B scripts/verify_packaged_identity.py --state <owned-state.json>` rebuilds
the actual standalone app and requires 31 passing service/route checks. Add the
explicit `--browser-runtime <reviewed-native-browser-runtime.json>` to require the
32nd real Chromium journey. This adds no skip-based acceptance or dependency install.
The [measured record](../verification/packaged-web-2026-11-21.md) contains exact paths,
private CA expiry, reviewed browser libraries and limits. Chromium must keep its sandbox
and certificate verification enabled; fixture trust stays inside fresh task profiles.

Next may reconstruct Request.url with its backend host/port. The route boundary checks
public Host/forwarded metadata before applying the configured canonical origin. It
preserves the original body stream and CSRF/Origin requirements. Untrusted headers
cannot choose the application origin, issuer or API URL. Deployment TLS termination
and backend network isolation are still operator acceptance requirements.


## Actual local web image gate

Supply a reviewed immutable official Node base through `NODE_IMAGE` when building
`apps/web/Dockerfile.production`, record the final image ID and run
`scripts/verify_web_image_identity.py --state <owned-TLS-state.json> --web-image
sha256:<local-image-ID> --browser-runtime <reviewed-native-browser-runtime.json>`.
The gate pulls/deploys nothing and requires 34 actual passes with no skips. Its
[measured record](../verification/rootless-web-image-2026-11-21.md) contains complete
commands, images, kernel control observations, fixture-only network allowance and
private credential boundaries. Do not copy that host-loopback topology into the
processing appliance or use it as a production firewall template. Stop the owned
TLS Redis fixture afterwards; the gate stops its app/browser/ingress processes.
Automated functional/runtime evidence does not replace image CVE/SBOM/signing,
registered-provider/deployment acceptance or independent security/release review.
