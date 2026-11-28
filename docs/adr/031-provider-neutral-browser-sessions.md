# ADR 031 — confidential OIDC browser client and shared opaque sessions

Extends ADR 025/026/030. The user selected provider-neutral OIDC. Keep API identity
and persisted workspace/case capabilities authoritative; do not map IdP roles to
application permissions or convert existing Riverside identities.

The opt-in Next BFF uses `openid-client` for authorization code + S256 PKCE,
single-use state, nonce and signed ID-token verification. Independently verify the
API access JWT's issuer, audience, signature, subject, authorized party and time
claims with `jose`. The browser client ID and API audience are separate settings.
Same-origin HTTPS discovery/token/JWKS endpoints and confidential client-secret
Basic authentication define the supported provider profile. Unsupported/opaque API
tokens, cross-origin issuer endpoints and insecure URLs fail closed.

Store opaque 256-bit cookie identities in a shared TLS Redis store. Encrypt records
with AES-256-GCM and bind ciphertext to its hashed, namespace-specific storage key.
Consume login attempts with GETDEL; rotate the session at login, expire it after
at most 15 minutes/token expiry and revoke it on logout or upstream 401. There is
no memory fallback or refresh-token storage. Cookies use Secure, host-only names,
Path=/ and SameSite; identity cookies are HttpOnly. A separate readable request
secret supplies CSRF proof for same-origin unsafe requests. Browser Authorization
headers cannot select a different identity in session mode. Never forward cookies
or CSRF proof to the API.

This extends ADR 003 only for disposable browser authentication state: Redis loss
logs users out or makes authentication unavailable, without losing or authorizing
domain evidence/workflow state. PostgreSQL remains authoritative for those records
and grants. Session reads are shared on every request, but logout does not recall
an already forwarded request, revoke an issuer JWT, or sign out the IdP itself.

Ship a standalone production artifact with a pre-start policy compiled from the
same TypeScript validators used by routes. Validate before starting the listener;
the observed Next hook alone did not provide this pre-listen guarantee. Runtime
credentials are absent from the build and browser bundles. Existing local/manual
profiles stay separate and retain the transport's production fake-header filter.

See [verification](../browser-identity-verification.md) and the
[operator runbook](../runbooks/browser-identity.md). Actual provider/Redis/TLS,
Linux container/containment, deployment and independent security acceptance remain
separate gates. Implementation and controlled tests are not production SSO proof.


21 November local follow-up: [23 HTTPS protocol/TLS Redis/two-process checks and
73 auth regressions](../verification/local-browser-identity-2026-11-21.md) now pass.
The existing contract is unchanged; this adds isolated operator/test fixtures.
Production provider, packaged web/ingress and independent acceptance remain separate.


21 November packaged-runtime correction: Next standalone constructs internal request
origins. The auth/API route boundary now validates canonical Host/forwarded metadata
and applies the fixed configured HTTPS origin to path/query without changing CSRF,
JWT or membership rules. [32 packaged/browser checks and 365 full web tests](../verification/packaged-web-2026-11-21.md)
pass. Deployment TLS/backend isolation and independent acceptance remain separate.
