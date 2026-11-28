# Packaged Next.js HTTPS origin repair — 21 November 2026

**Actual standalone sign-in is repaired and verified in Chromium.** Code
`76506b023f07ca90b008e145e54113b845c9baaf`, branch
`p3/packaged-web-acceptance-20261121`, parent `08f6eec5007a2db8ba822d0024ec9397cce427f7`.
Codex implementation and self-review; independent security/release review remains open.

## Defect and resulting behavior

The real standalone Next.js server returned **403 / csrf_rejected** for an otherwise
valid sign-in through private HTTPS ingress. Next 16.4.6 reconstructs request URLs
using its backend hostname/port; that origin differs from the fixed public HTTPS
origin. The previous test adapter had supplied the canonical URL directly, so its
23 passing checks could not reveal this framework-boundary defect.

The new [public-request boundary](../../apps/web/lib/public-request.ts), used by all
four auth routes and the API proxy, validates Host and X-Forwarded-Host against the
configured public authority and requires X-Forwarded-Proto=https. Only then does it
apply the configured origin to the existing path/query and preserve method, headers,
body stream and abort signal. Headers never select an origin, issuer or API target.
Foreign/missing/inconsistent metadata fails before auth/API handling. Disabled
browser-auth development behavior is unchanged. Existing Origin/CSRF, cookie,
PKCE/state/nonce, JWT, shared-store and authorization policies are unchanged.

The repaired real standalone POST now returns **303** to the configured issuer.
[Recorded before/after observation](packaged-web-2026-11-21/origin-reproduction.json).
No API schema, backend membership, migrations, retrieval model or evidence authority changed.

## Executed acceptance

| Gate | Passed | Failed/errors | Skipped | Evidence |
|---|---:|---:|---:|---|
| Two standalone Next processes, HTTPS ingress, real TLS Redis, browser journey | 32 | 0 | 0 | [JUnit](packaged-web-2026-11-21/packaged-final.xml), [log](packaged-web-2026-11-21/packaged-final.log) |
| Full web regression suite, including 15 new origin tests | 365 | 0 | 0 | [JUnit](packaged-web-2026-11-21/web-regressions.xml), [log](packaged-web-2026-11-21/web-regressions.log) |

The 32-case selection took **14.96 seconds**. It reuses the 23-case live assertions
through the actual Next runtime, adds eight packaged route/asset/ingress checks and
one real Chromium journey. Two direct Redis-refusal probes and Redis administrative
negative controls are explicitly part of the matrix, not browser HTTP requests.
Each strict run rebuilds the current source standalone artifact before execution.
No ordinary subprocess/parser mock substitutes for OS containment; parser code is
unchanged and its earlier 27-probe evidence was not unnecessarily repeated.

Actual scenarios include cross-process callback races/replay, wrong state and seven
signed-token attacks, session loss when store records disappear, same-process Redis
restart recovery, finite TTL, session ciphertext binding and key rotation, native
logout/401 revocation versus 403 preservation, and CSRF/header-identity denials.
A 172,032-byte proxy upload and 131,072-byte binary download preserve their hashes.
Actual Next asset URLs return JavaScript. Wrong backend Host/forwarded authority or
protocol returns request_origin_rejected; the fixture ingress overwrites client
forwarding headers rather than forwarding their authority.

### Real browser evidence

Chromium **153.0.8010.12**, Playwright **1.63.0**. The headless browser sandbox was
explicitly enabled and running browser command lines were checked for absence of
--no-sandbox and certificate-error bypass flags. A fresh browser without the fixture
CA fails with ERR_CERT_AUTHORITY_INVALID; a separate isolated NSS trust database
containing that public CA allows the normal flow. ignoreHTTPSErrors remains false.
No host-wide CA or browser profile was changed.

Chromium submitted the actual sign-in and sign-out forms against the built app. Tests
verified HttpOnly/Secure/Lax identity cookies, readable Secure/Strict CSRF proof,
no access token in session JSON, no identity cookie in document.cookie, actual
browser CSRF rejection and a 65,536-byte binary fetch with its original hash, native
logout and denial after replaying the old cookie. Hydrated pages produced **zero
JavaScript exceptions**. Provider sign-in leaves the user at explicit workspace
selection; it never invents membership. Screenshots were visually inspected:
[desktop sign-in](packaged-web-2026-11-21/packaged-login-desktop.png),
[mobile account](packaged-web-2026-11-21/packaged-account-mobile.png).
[Browser assertions](packaged-web-2026-11-21/browser-report.json).

The first browser expectation incorrectly assumed an automatic workspace and was
corrected to the existing explicit setup contract. Initial failures remain private;
only the final successful JUnit/logs above are the acceptance record.

## Runtime, tools and checks

- Existing Ubuntu-24.04 non-root/native checkout, Node 24.22.3 and rootless Podman profile.
- Credential-free standalone build succeeds; packaged startup refuses missing OIDC
  configuration before listening and browser bundles contain no server-secret access.
- Full web ESLint passes with zero warnings; full TypeScript, Python Ruff and strict
  mypy on the operator entry point pass.
- The locked Playwright installer obtained its matching headless browser from the
  official CDN. Official Ubuntu NSS/NSPR/audio packages were downloaded through apt
  and extracted only into the task-owned tools directory, without sudo/system install.
  [Package hashes](packaged-web-2026-11-21/browser-library-sha256.txt).
- The HTTPS issuer/API are controlled synthetic protocol fixtures; real registered
  IdP and actual PostgreSQL API membership acceptance are not claimed.
- Both Next processes, Chromium and protocol/ingress servers stopped at teardown.
  The owned TLS Redis container was stopped separately. Private synthetic data,
  browser profiles and fixtures are retained outside Git and handoff archives.

[Metadata](packaged-web-2026-11-21/acceptance.json),
[source hashes](packaged-web-2026-11-21/source-sha256.json) and
[evidence hashes](packaged-web-2026-11-21/SHA256SUMS.json) identify the exact run.
The curated build log normalizes progress-line carriage returns and trailing spaces;
its raw original remains private. No credentials, local databases, browser profiles,
signing keys or model caches are committed.

## Resume / production boundary

```sh
# Windows: wsl.exe -d Ubuntu-24.04
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
. /home/venuvikaas/civictrace-browser-acceptance-20261121/browser-env.sh
. .venv/bin/activate
root=/home/venuvikaas/civictrace-packaged-web-acceptance-20261121
state=$(cat "$root/active-state-path.txt")
python -B scripts/verify_packaged_identity.py --state "$state" --browser-runtime "$root/browser-runtime.json"
python -B scripts/disposable_browser_identity.py stop --state "$state"
```

Retain reviewed native Node/npm, locked web dependencies, non-root/user-systemd
rootless runtime, native fixture state, exact local Redis image, reviewed browser
cache and extracted libraries/certutil. The optional --browser-runtime manifest is
explicit; the browser case cannot silently become a skipped success. Without it,
the deliberately selected server-only gate requires exactly 31 passes.
The fixture CA expires **23 November 2026 at 14:36:16 IST**. Create a fresh owned
fixture after expiry; each browser run creates fresh private trust profiles and
imports only that fixture CA. Never disable verification to reuse expired material.

Production ingress must overwrite Host/X-Forwarded-Host/X-Forwarded-Proto to the
fixed HTTPS public authority, strip untrusted forwarded metadata, and restrict direct
backend access. Header consistency is not proof of an actual TLS connection or a
substitute for that deployment network boundary. The local ingress buffers bounded
fixture bodies and is not a production reverse-proxy template.

Still open: actual registered provider/client/scopes/callback, production PostgreSQL
and Redis TLS/ACL/HA/session-secret distribution, deployed ingress/certificate rotation,
built web-container image acceptance, independent-cluster/PITR/object-retention and
signing-key recovery, independent security/release review. The next locally actionable
verification targets are the web image and isolated physical recovery. No production
credential or resource was invented and no cloud provision, main merge or deployment occurred.
All **30 protected Riverside files** remain hash-identical and the original Windows
checkout remains unchanged. No real evidence processing, migration or export occurred.

References: [Chromium private NSS certificate management](https://chromium.googlesource.com/chromium/src/+/main/docs/linux/cert_management.md),
[Playwright browser installation](https://playwright.dev/docs/browsers#install-browsers).
