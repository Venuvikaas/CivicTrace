# Rootless production web image — 21 November 2026

**The actual production Dockerfile image passes local functional/runtime acceptance.**
Code `a603500fca8c65073fad8047bd0a3a4ae2a448b9` on
`p3/rootless-web-image-20261121`, based on `a8dd7593b54dba29cff8c127cdb9c2c38c6148f6`.
Codex implementation and self-review; independent review remains open.

## Immutable artifacts

Web image ID:
`sha256:4bd92e37d1766f678b68ab10fbd49b019a28a3dd44007b4b4103af80dbad9062`.
Official Node base actually used for both build and runtime stages:
`docker.io/library/node@sha256:0e2646ab57e77b7a384a0cb59b6815b182c77e1f9c3ba36bd8435bd9c4e6680e`.
The Dockerfile now accepts `NODE_IMAGE` so operators can supply a reviewed immutable
base while preserving the existing local Node 24 slim default. No runtime credential
is supplied at build time. The image's default environment contains no OIDC/session,
Redis or database secrets. Node's original non-root user and node/start.cjs command
are used without overriding the runtime user or entry point.

[Base provenance](rootless-web-image-2026-11-21/node-base-image.json),
[web image metadata](rootless-web-image-2026-11-21/web-image.json),
[build log](rootless-web-image-2026-11-21/web-image-build.log) and
[exact web source hashes](rootless-web-image-2026-11-21/web-build-source-sha256.json)
identify this local build. It was not pushed to a registry. Mutable tags, a Dockerfile
and zero npm findings alone are not supply-chain or vulnerability certification.
The curated build log normalizes CLI progress whitespace; raw logs remain private.

## Executed verification

| Gate | Passed | Failed/errors | Skipped | Evidence |
|---|---:|---:|---:|---|
| Two actual web containers, TLS sessions/issuer, ingress, Chromium and runtime/ownership controls | 34 | 0 | 0 | [JUnit](rootless-web-image-2026-11-21/web-image-final.xml), [log](rootless-web-image-2026-11-21/web-image-final.log) |
| Focused native standalone compatibility after the test-harness hook refactor | 3 | 0 | 0 | [JUnit](rootless-web-image-2026-11-21/native-compatibility.xml), [log](rootless-web-image-2026-11-21/native-compatibility.log) |

The image gate took **16.13 seconds**. It reuses the existing 31-case packaged matrix,
the strict real Chromium journey and two new image ownership/runtime cases. Direct
Redis controls and two native one-shot store-refusal probes remain explicit parts
of the matrix. The three native regressions selected login/shared status, binary
download and encryption-key rotation; 28 unrelated cases were deselected. The prior
365-test web record is retained, not relabeled as a fresh run in this image stage.

The image preserves actual discovery, signed JWT/PKCE exchange, cross-container
callback races and replay denial, CSRF and browser bearer replacement, token/session
TTL, 403 versus 401 behavior, logout, real Redis outage/restart/loss, ciphertext key
binding and key rotation. Binary upload/download hashes and public assets remain
correct. Chromium keeps its sandbox and certificate verification, rejects a missing
private CA, signs in/out through real forms and records zero JavaScript exceptions.
No workspace or membership is fabricated. [Browser result](rootless-web-image-2026-11-21/browser-report.json).

### Observed container controls

Both actual containers use the built image's `node` user. In-container probes report
UID/GID **1000/1000**, effective capabilities **0**, seccomp **2**, NoNewPrivs **1**.
Writing /app fails; bounded /tmp and /app/.next/cache tmpfs writes work. Actual cgroup
files report memory.max **536870912**, memory.swap.max **0**, pids.max **128** and
cpu.max **100000 100000**. Only environment key names are retained; no database or
signing credential is present. [Observed values](rootless-web-image-2026-11-21/web-runtime-controls.json).
These are readback/write-denial observations, not new memory-pressure/throttling or
adversarial-parser tests. The existing 27 actual processing probes remain separate.

The lifecycle wrapper checks exact container/image/ownership label, non-root image
user, read-only root and loopback publication before operations. Forging its expected
image refuses stop and leaves the owned app running. Each container's actual host PID
backs the process handle. App processes restart with new private environment files
for the key-rotation case; all four containers created by the run were stopped.

## Local-only networking and secret boundaries

Two rootless web containers use slirp4netns with fixture host-loopback access and a
private per-container hosts file mapping localhost to the rootless host gateway.
This permits the trusted web app to reach the synthetic HTTPS issuer/API and TLS
Redis using the existing localhost certificate SAN. Host /etc/hosts and system trust
are unchanged. This is an isolated test topology, not a production network template.
Processing-appliance network isolation is unchanged and never gets this allowance.

Published app ports bind only 127.0.0.1. The ingress overwrites public Host/forwarded
metadata. The container receives only application fixture credentials through a
mode-600 environment file and a read-only **public CA** certificate mount. No private
TLS/issuer signing key, Redis administrator secret, evidence store, database, host
workspace, runtime socket or model cache is mounted into it. Private files remain
inside mode-700 fixture roots and are excluded from Git/handoff archives.
The issuer/API are protocol fixtures; actual registered IdP and PostgreSQL API
membership/deployment acceptance remain open.

## Build / repeat the retained session

```sh
# Windows: wsl.exe -d Ubuntu-24.04
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
. /home/venuvikaas/civictrace-browser-acceptance-20261121/browser-env.sh
. .venv/bin/activate
root=/home/venuvikaas/civictrace-web-image-acceptance-20261121
state=$(cat "$root/active-state-path.txt")
python -B scripts/verify_web_image_identity.py --state "$state" \
  --web-image sha256:4bd92e37d1766f678b68ab10fbd49b019a28a3dd44007b4b4103af80dbad9062 \
  --browser-runtime /home/venuvikaas/civictrace-packaged-web-acceptance-20261121/browser-runtime.json
python -B scripts/disposable_browser_identity.py stop --state "$state"
```

Prerequisites are the retained reviewed native Node/venv, user systemd/rootless Podman,
local immutable web/Redis images, private owned fixture state, Chromium/library cache
and certutil manifest from packaged web verification. The strict image gate never
pulls, builds or deploys and requires exactly **34 passes, zero failures/errors/skips**.
It always requires the real-browser runtime. CA expiry is **23 November 2026 at
18:43:57 IST**; create a fresh guarded TLS fixture afterwards, without disabling TLS.

A rebuild from the reviewed context uses the recorded base reference with
`podman build --pull=never --cpu-period=100000 --cpu-quota=200000 --memory=2147483648`
`--memory-swap=2147483648 --ulimit=nproc=256:256 --build-arg NODE_IMAGE=<recorded-ref>`
`--file apps/web/Dockerfile.production --iidfile <owned-output> apps/web`.
The installed Podman build command uses CPU quota/period rather than --cpus;
those build options do not claim a runtime PID cgroup. Rebuilt images must be
identified and reverified. No OS install, host-security disablement or rootful runtime occurred.

## Remaining release gates

No image vulnerability/SBOM/signing certification was performed. Review the actual
OS/native dependency catalog, sign/pin the approved image and obtain independent
security/release acceptance. Production ingress, network isolation, TLS rotation,
registered provider/client/callback, actual PostgreSQL/Redis identities/ACL/HA and
secret distribution still require their real deployment environment. Independent
backup/PITR, object retention and signing-key recovery are also open; an isolated
physical recovery drill is the next locally actionable target.

All **30 protected Riverside files** remain unchanged without SQLite companions.
No real evidence migration, processing or export, model promotion, held-out release
run, main merge, cloud resource creation or CivicTrace deployment occurred.
[Metadata](rootless-web-image-2026-11-21/acceptance.json),
[source hashes](rootless-web-image-2026-11-21/source-sha256.json),
[evidence hashes](rootless-web-image-2026-11-21/SHA256SUMS.json) and
[shutdown record](rootless-web-image-2026-11-21/final-runtime-state.json) retain the scope.

References: [Official Node image definitions](https://github.com/docker-library/official-images/blob/master/library/node),
[Node image documentation](https://github.com/nodejs/docker-node/blob/main/README.md).
