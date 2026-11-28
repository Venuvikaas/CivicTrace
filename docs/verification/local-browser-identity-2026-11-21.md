# Local HTTPS identity and shared TLS sessions — 21 November 2026

**The next local browser-identity fixture stage passes.** Verified code:
`58ee936e05dd0516f1ea3b0ee1cbf62870de4255` on
`p3/local-browser-identity-20261121`, based on the accepted service checkpoint
`b9c078c2a677f7a6e7f8d176f48b4fe5fbf24f2a`.
Codex performed implementation and self-review. Independent review remains open.

## Executed evidence

| Gate | Passed | Failures/errors | Skipped | Evidence |
|---|---:|---:|---:|---|
| Real HTTPS issuer, two auth-handler processes, TLS Redis | 23 | 0 | 0 | [JUnit](local-browser-identity-2026-11-21/identity-final.xml), [log](local-browser-identity-2026-11-21/identity-final.log) |
| Existing auth/config/OIDC/session/proxy regressions, six files | 73 | 0 | 0 | [JUnit](local-browser-identity-2026-11-21/auth-regressions.xml), [log](local-browser-identity-2026-11-21/auth-regressions.log) |

The final live gate took **10.12 seconds**. Ruff lint/format, strict mypy for both
operator helpers, full web TypeScript and zero-warning lint for both new web scripts
pass. The Linux locked `npm ci --ignore-scripts` reported zero audit findings; this
is that installation's catalog result, not an image vulnerability certification.
The previous 428 SQL / 9 delivery / 27 containment checks were not unnecessarily
repeated: their implementation is unchanged and their dated evidence remains separate.

## What was built and exercised

- [Owned TLS fixture helper](../../scripts/disposable_browser_identity.py): explicit
  rootless Linux Podman, immutable already-local Redis image, a new private native
  root, short-lived private-CA certificates and generated test credentials. Lifecycle
  actions verify ownership/image/loopback binding before touching a container.
- [Strict entry point](../../scripts/verify_browser_identity.py): rebuilds the current
  source adapter and requires exactly 23 passes with zero failures/errors/skips.
  Ordinary test runs skip this explicitly opted-in Linux module; the strict entry
  never treats a missing fixture or skipped test as success.
- [Live tests](../../tests/test_browser_identity_linux.py) and a
  [test-only HTTPS adapter](../../apps/web/scripts/browser-identity-worker.ts): two
  separate native Node processes import the existing BrowserAuth, OIDC client,
  encrypted Redis store and API proxy. Neither fetch nor Redis is stubbed.

The issuer is a controlled Python HTTPS protocol fixture with PyJWT/RSA signatures,
real discovery/JWKS/token endpoints, registered fixture callback, Basic credentials,
one-use codes and S256 PKCE enforcement. Its API endpoint is also a synthetic protocol
fixture: it verifies signed bearer tokens and supplies controlled 401/403 responses.
It is **not** the real CivicTrace PostgreSQL API or a registered external identity provider.
The Node adapter uses a fixed canonical origin to model two replicas behind ingress;
it does not execute packaged Next.js routing, a real browser or trusted-proxy behavior.

| Scenario | Observed enforcement |
|---|---|
| Login and cross-process status | Real HTTPS discovery/code exchange/signatures establish one opaque shared session usable by both processes |
| Concurrent callbacks / replay / wrong state | Redis GETDEL permits one actual exchange across the race; replay is denied and wrong state consumes the attempt before exchange |
| Seven signed-token attacks | Wrong nonce, ID/API audiences, signature, expiry, access subject and future issuance fail closed after an actual token exchange |
| Proxy writes and identity override | Missing CSRF/wrong Origin is denied before the fixture API; a 172,032-byte binary upload retains its hash; browser bearer/test identity headers cannot select another user |
| 403 / 401 / logout | 403 preserves sign-in, 401 deletes the shared session, and logout on one process invalidates the other's cookie replay |
| Expiry / encryption binding | An actual two-second fixture token/session expires in Redis; records are encrypted and ciphertext copied to another session key is rejected |
| TLS / ACL / credentials | Plaintext access, wrong hostname, untrusted CA, anonymous access, wrong password, foreign keys and session-user FLUSHDB are refused |
| Store outage / restart / loss | Both processes return sanitized 503 with no bearer fallback while Redis is stopped; the same processes recover after restart; owned record loss signs both out |
| Encryption-key rotation / ownership | A process restarted with a new key refuses old records; a forged fixture image identity cannot stop the owned broker |

The short expiry is issued by the test issuer; production token/session limits are
unchanged. FLUSHDB occurs only with ownership-verified administrator credentials on
this private fixture. Browser processes receive only their application configuration,
the session ACL credential and CA trust; they receive no Redis administrator credential
or issuer signing private key. Only environment/config **key names** are in the metadata.
OAuth tokens, cookies, client secrets, encryption keys and private certificates are
absent from committed reports. The TLS CA signing key is not retained; the transient
issuer signing key exists only in the protocol fixture's process memory.

The initial failed run is retained privately. The fixture incorrectly compared raw
Basic bytes; decoding the OAuth form-encoded username/password fixed its interoperability
with the real SDK. No production OIDC/session/proxy behavior was weakened or repaired.
The final records above identify the successful current-source run.

## Runtime, provenance and cleanup

- Ubuntu-24.04 native checkout, existing rootless Podman 5.8.10 / runc 1.3.4 profile.
- Native Node **24.22.3**, npm **11.19.1**; official Linux x64 archive SHA-256 matched
  its HTTPS release manifest. This does not claim release-signature verification.
- Existing pinned web dependencies: openid-client 6.8.9, jose 6.2.17, redis 6.3.1;
  package/lock files are unchanged.
- Redis **7.4.12**, existing image
  `sha256:3a17a97bb6c7d9a7ee1bd3d5ecf7c6d02adf4bfd9fe73a974b3767b442dfbfaa`.
  TLS only (`port 0`), authenticated dedicated `ct_session` ACL limited to `ct:bff:*`,
  separate fixture administrator, AOF/always fsync and loopback-only publication.
- Read-only rootless container, capability drop, NoNewPrivs, 1 CPU / 256 MiB / 128 PID
  limits. Container UID 0 is inside the rootless namespace, not host-rootful.
- All auth child processes and the HTTPS protocol server stopped at teardown. Redis
  was observed healthy, then explicitly stopped. Private synthetic files are retained.

[Acceptance metadata](local-browser-identity-2026-11-21/acceptance.json),
[source hashes](local-browser-identity-2026-11-21/source-sha256.json),
[evidence hashes](local-browser-identity-2026-11-21/SHA256SUMS.json) and
[final runtime state](local-browser-identity-2026-11-21/final-runtime-state.json)
record the profile. No shared broker, production database or real account was targeted.

## Resume the retained local verification

From Windows enter `wsl.exe -d Ubuntu-24.04`. Retain the non-root account, user systemd,
rootless runtime/profile/native storage, reviewed Node runtime, locked web dependencies,
venv and exact local Redis image. Keep private fixture roots outside Git and reports.
The certificate expires **23 November 2026 at 14:21:54 IST**; after expiry create a fresh
fixture rather than disable TLS verification. No CA was installed into host-wide trust.

```sh
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
root=/home/venuvikaas/civictrace-browser-acceptance-20261121
. "$root/browser-env.sh"
. .venv/bin/activate
state=$(cat "$root/active-state-path.txt")
python -B scripts/disposable_browser_identity.py resume --state "$state"
python -B scripts/verify_browser_identity.py --state "$state"
python -B scripts/disposable_browser_identity.py stop --state "$state"
```

For a fresh fixture use `disposable_browser_identity.py start --parent "$root"`
with `--redis-image sha256:3a17a97bb6c7d9a7ee1bd3d5ecf7c6d02adf4bfd9fe73a974b3767b442dfbfaa`.
Select its returned state path explicitly. The helper never pulls an image.
The root is mode 700; private state/config/key files are mode 600. Never copy the
whole task root, state/config files, Redis data or private keys into an archive.

## Release-candidate checklist and boundaries

- [x] Local HTTPS protocol / real TLS Redis / two auth processes: 23 executed checks.
- [x] Affected existing auth regressions: 73 checks; lint and types pass.
- [x] Earlier local Linux containment and service-recovery records retained.
- [ ] Deployment-host containment, packaged web container, real browser/ingress and
  certificate rotation remain unverified by this adapter.
- [ ] Actual production PostgreSQL roles/FORCE-RLS and Redis TLS/ACL/HA/session
  infrastructure require acceptance against the chosen deployment services.
- [ ] Real provider-neutral OIDC requires a registered issuer/client, API audience,
  supported JWT/scopes, exact HTTPS origin/callback and controlled real sign-in.
- [ ] Deployment TLS, shared session key distribution/rotation and secret-manager
  credentials still require real configuration; local generated fixtures are not that.
- [ ] Independent-cluster backup/PITR, object retention and signing-key recovery remain open.
- [ ] Independent security/authorization/provenance and release review remain open.

The next real-provider session needs the approved staging endpoint/client registration,
HTTPS callback, certificate trust, scoped Redis credentials and secret delivery mechanism.
Secrets must be entered through that mechanism, never chat. Local continuation remains
the user's selected profile until such infrastructure is explicitly available.

All **30 protected Riverside files** remain hash-identical, without SQLite companions.
The Windows checkout remains clean at `aa221bf6b42c3eb1ea4144978cca7bcd9dd95569`.
No evidence migration/processing/export, schema or frozen-migration change, model
promotion, held-out release run, main merge, cloud provisioning or deployment occurred.

References: [Redis TLS](https://redis.io/docs/latest/operate/oss_and_stack/management/security/encryption/),
[Redis ACL](https://redis.io/docs/latest/operate/oss_and_stack/management/security/acl/),
[Node official distribution](https://nodejs.org/dist/latest-v24.x/).
