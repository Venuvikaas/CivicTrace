# P1 provider-neutral browser identity — implementation checkpoint

## Actual rootless web image — 21 November 2026

Code `a603500fca8c65073fad8047bd0a3a4ae2a448b9` now passes **34 actual production-image /
TLS / Chromium / runtime-control checks** and 3 focused native compatibility checks,
zero failures/errors/skips. The image uses a recorded immutable official Node base,
non-root user, read-only root, bounded resources and fixture-only credentials. See
[the measured image record](verification/rootless-web-image-2026-11-21.md). Image
vulnerability/signing and independent review, actual deployment/IdP/services/secrets,
and recovery infrastructure remain open. Earlier dated records below stay historical.

## Actual packaged web/browser repair — 21 November 2026

Code `76506b023f07ca90b008e145e54113b845c9baaf`, branch
`p3/packaged-web-acceptance-20261121`: fixed a reproduced standalone HTTPS sign-in
403 caused by Next's internal request origin. **32 packaged/real-browser checks and
365 full web tests pass**, zero failures/errors/skips; lint/types/startup security pass.
See [the measured record](verification/packaged-web-2026-11-21.md). Chromium used
sandboxing and private CA trust with certificate verification enabled. Real provider,
production services/ingress/web image, recovery infrastructure and independent review
remain open; the earlier adapter-only records below remain historical.

## Actual local Linux protocol follow-up — 21 November 2026

Verified code `58ee936e05dd0516f1ea3b0ee1cbf62870de4255` on
`p3/local-browser-identity-20261121`: **23 real HTTPS/two-process/TLS Redis cases and
73 affected auth regressions pass**, zero failures/errors/skips. Lint and types pass.
See [the measured local record](verification/local-browser-identity-2026-11-21.md).
The issuer/API are controlled protocol fixtures and the web server is a test adapter;
registered-provider, packaged Next/browser/ingress and production acceptance remain open.
The original dated implementation record below remains historical.

Date: 10 November 2026. Parent `ede271b`; branch `p1/production-identity`.
User preference: provider-neutral OIDC. Codex implementation and self-review under
the Sol handoff; no independent security certification is claimed.

## Implemented result

The existing frontend now has an Account/sign-in page, confidential OIDC login and
callback routes, shared opaque cookie sessions, explicit logout and a protected
same-origin API BFF. New production dependencies are pinned: openid-client 6.8.9,
jose 6.2.17, redis 6.3.1. Existing API JWT validation and DB memberships remain
authoritative; browser headers and IdP roles do not grant application permissions.

Authorization code + PKCE, state, nonce, signed ID and API JWT checks precede a
session. API audience/subject/authorized-party/time claims are checked separately.
Same-origin HTTPS endpoints, fixed callbacks, bounded responses and safe return
paths prevent request-selected identity endpoints or external return locations.
Redis stores encrypted records under hashed 256-bit cookie identities. Login
attempts are single-use, sessions rotate/expire/revoke, unsafe browser requests
require a separate CSRF secret and exact Origin, and store failure has no bearer
fallback. Tokens stay server-side; API upstreams never receive cookies/CSRF secrets.

A runtime-only private API-origin setting, blank production environment reference,
non-root production web Dockerfile and standalone packaging/startup validator are
provided. The actual build probe initially found that the framework hook alone
did not refuse incomplete configuration before listening. The repaired production
entry checks the same compiled policy before starting Next; its refusal probe now
passes. Docker/container execution and real external integration are not claimed.

No API schema or evidence database migration, role expansion, model authority,
real review approval, Riverside identity conversion or source processing was added.

## Executed verification

- **343 frontend unit/contract tests passed**, zero failures/skips. This includes
  real SDK cryptographic positive/negative tests plus session replay/race, CSRF,
  cookie rotation, expiry, ciphertext relocation, API credential replacement,
  configuration, safe return and account UI cases. Controlled transports and an
  in-test shared store are explicit test doubles; no real IdP/Redis is implied.
  An unauthenticated response preserves an in-progress login cookie; only explicit
  logout or the callback clears that attempt cookie, preventing a cross-tab race.
- **21 built-production browser journeys passed / one existing pinned-model skip**,
  13.7 seconds. Three new account journeys cover desktop/mobile, failed/unavailable
  sign-in, and explicit sign-out. The initial two new browser fixture errors
  (global alert scope and Secure-cookie fixture URL) were corrected and rerun.
- Production standalone build, TypeScript and strict touched-scope lint passed.
  Two existing native-link lint issues in touched files were repaired with Next
  Link while retaining their destination/diagnostic behavior.
- Actual packaged startup probe refused incomplete OIDC configuration before
  listening; the synthetic secret was absent from error output. Browser bundles
  contained no server-only credential/encryption-key access.
- Production dependency audit: **zero findings**. Full development tree retains
  **14 findings (10 moderate, two high, two critical)**; they are not release passes.
- No existing Redis server/listener was identified. No provider endpoint, real
  client credential, deployment host or TLS environment was supplied. Actual
  service integration was therefore **not executed**, not skipped into success.

Account preview screenshots were inspected at desktop/mobile widths. The full
repository's old frontend lint debt is not claimed resolved by scoped checks.
The original framework/audit/transaction evidence remains recorded separately.
The implementation is integrated into the requested main project folder at local
commit `6668a97`. Node 24.20.0 on Windows executed the integration checks:

- Fresh exact dependency install, production standalone build and packaged startup
  refusal passed in the main checkout. The browser-secret bundle scan passed.
- Actual built transport passed all five checks: fake/development header filtering,
  real bearer transport, upstream denial preservation, compressed binary download
  framing and streamed binary uploads. Owned service teardown completed. Evidence:
  `%LOCALAPPDATA%/Temp/opencode/auth-transport-p3vew_6m`.
- The additional real HTTP P1/manual journey passed (one Chromium test, 16.9s) using
  only its two newly generated SHA-pinned PDF fixtures, a fresh SQLite DB/store and
  explicit unsafe-synthetic compatibility. This is not OS-containment or SSO proof.
  Evidence: `%LOCALAPPDATA%/Temp/opencode/p1-browser-vmvd3lwv`.
- Its initial strict launch correctly refused Windows processing with
  `sandbox_unavailable` (one failed journey at `p1-browser-h3m6gc8m`). That refusal
  is retained as evidence, not converted into a Linux pass; no product fallback
  was enabled. The rerun used the existing tightly pinned fixture harness.
- Backend Ruff, strict mypy (98 source files) and OpenAPI drift passed. All 30
  protected Riverside files remained hash-identical, without SQLite companions.

All temporary HTTP services from these checks were stopped. The isolated source
checkout remains available for reproducing the implementation evidence. No external
provider/Redis/hosting configuration was applied and no credentials were generated
for a real account or deployment.

## Remaining roadmap and limits

Finish actual provider/Redis/ingress/Linux/container verification in the chosen
environment before production acceptance. The existing 27 Linux containment probes
remain deferred, and strict processing has no unsafe fallback. Existing Helm
placeholders and development-tool vulnerabilities need their own completion work.
Logout blocks later session lookups, not already forwarded requests or issuer JWTs;
it does not sign the user out of the upstream provider. Session loss affects login,
not authoritative domain state. See ADR031 and the operator runbook for exact scope.

P2 background delivery/recovery and operational workflows follow. No push, merge to
a shared branch, deployment, production SSO or independent-review pass is claimed.
