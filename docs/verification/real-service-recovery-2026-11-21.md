# Actual local PostgreSQL / Redis recovery — 21 November 2026

**The next local service-verification stage passes.** Verified code:
`34f13524003cb49466667c75fee9636121f1f8e2` on `p2/real-service-recovery-20261121`, based on the
accepted Linux follow-up `379fc13ebdfd39cf16c52bbbcfe80c446d819ec6`.
Codex performed implementation and critical self-review. Independent security/release
review and production acceptance remain open. No main merge or deployment occurred.

## Executed results

| Gate | Passed | Failed/errors | Skipped | Evidence |
|---|---:|---:|---:|---|
| Actual Redis / restricted PostgreSQL / separate service processes | 9 | 0 | 0 | [JUnit](real-service-recovery-2026-11-21/real-service-final.xml), [log](real-service-recovery-2026-11-21/real-service-final.log) |
| Existing PostgreSQL runtime / role / FORCE-RLS selection | 428 | 0 | 0 | [JUnit](real-service-recovery-2026-11-21/linux-postgres-role-rls.xml), [log](real-service-recovery-2026-11-21/linux-postgres-role-rls.log) |
| Actual Linux containment, with the new services present | 27 | 0 | 0 | [JUnit](real-service-recovery-2026-11-21/containment-with-services.xml), [log](real-service-recovery-2026-11-21/containment-with-services.log) |

The SQL selection is exactly `test_postgres_runtime.py` and `test_rls_postgres.py`,
not the full historical portable restore/test runner. The nine live cases use real
Redis transport, real SQL sessions, separate consumer/dispatcher processes and the
pinned strict appliance. No stub broker or unconfined parser accepts these gates.
Ruff lint/format checks pass on the four changed Python files; strict mypy passes
on both new operator helpers. Dependency deprecations are warnings, not skipped controls.

## What was built

- [Owned fixture lifecycle helper](../../scripts/disposable_services.py): explicit
  non-root Linux/rootless Podman, immutable already-local image IDs, fresh native
  temporary roots, private generated test credentials and loopback-only published ports.
  Every action validates the ownership marker, exact container/image/label/port and
  endpoint binding. A forged state cannot stop another service. It never targets a
  shared Redis instance or guesses deployment credentials.
- [Strict nine-case entry point](../../scripts/verify_service_recovery.py): actual
  PostgreSQL ownership and processing preflight, exact test selection and a JUnit
  count check requiring nine tests, zero failures/errors and zero skips.
- [Live regressions](../../tests/test_real_service_recovery.py): real publish/consume,
  outages and process death with immutable originals, idempotent import, current
  authorization, finite attempts and valid protected-context audit chains.

The runtime/identity/maintenance/migration/owner role contract and frozen migrations
0015/0016 are unchanged. Each job test creates a separate `ct_test_*` database and
explicitly runs the existing 16-migration chain before the worker starts. Consumers
never initialize the schema. No application/API/GUI/model implementation changed.
The shared synthetic-profile fixture explicitly excludes this live module.

## Measured services and identities

- PostgreSQL **17.12**, official `postgres:17.12-bookworm` image.
- Redis **7.4.12**, official `redis:7.4.12-bookworm` image; authentication enabled,
  AOF enabled with `appendfsync always`, private loopback endpoints.
- Existing rootless Podman **5.8.10**, runc **1.3.4**, Ubuntu 24.04.5 / WSL2,
  native ext4 storage and the original strict cgroup/seccomp appliance.
- Both service containers use read-only roots, capability drop, NoNewPrivs and bounded
  CPU/memory/PID settings. PostgreSQL runs as container UID 999; Redis's UID 0 is inside
  the rootless user namespace with capabilities dropped. Neither is host-rootful.
- The worker receives only ct_runtime + ct_identity database credentials. The
  dispatcher receives only ct_maintenance; it receives no runtime/identity credential,
  store path or processing image. Bootstrap/migration secrets and fixture-state paths
  are absent from both child environments. Only environment **key names** are recorded.

[Acceptance metadata](real-service-recovery-2026-11-21/acceptance.json),
[image IDs / manifest digests](real-service-recovery-2026-11-21/service-images.json) and
[service environment keys](real-service-recovery-2026-11-21/service-environment-keys.json)
preserve these facts. Upstream image provenance is the official
[PostgreSQL image definition](https://github.com/docker-library/official-images/blob/master/library/postgres)
and [Redis image definition](https://github.com/docker-library/official-images/blob/master/library/redis).
Jobs do not pull images. The normal processor remains the previously accepted
`sha256:c76b2e442ed64c935ee3b306ff9fc74b025a26e47b787e1c8fb995e749e0637d`.

## Real failure windows and preservation

| Scenario | Observed enforcement |
|---|---|
| Normal delivery / duplicate messages | Actual consumer imports one page and two derivatives; repeated queue messages do not create another processing run/import |
| Broker outage before acknowledgement | Durable SQL publication remains pending; actual dispatcher and worker recover after broker restart |
| Acknowledged delivery before SQL commit | A separate publisher exits 73 immediately after the real broker acknowledgement; SQL rolls back and replay remains idempotent |
| Redis loss after publication | Only the ownership-verified private broker is cleared; the actual dispatcher rearms the queued job after **62.399s** of SQL time, preserving the 60-second minimum |
| Worker death after prepare | The real consumer exits 72 immediately before native invocation; the dispatcher recovers **0.885s after** the unmodified 80-second generation lease expires; a new generation imports once |
| Queued cancellation / grant revocation | Real consumed messages cannot create native runs or imported pages after the authorized cancellation/revocation |
| Attempt exhaustion | Three actual strict appliance timeouts consume the original three-attempt budget; generic upload retry remains restrictive and bounded run-retry cannot reset attempts |
| Fixture ownership | A forged service identity is refused before stopping anything; the owned broker remains responsive |

The timeout-budget case deliberately shortens the **test invocation's** native deadline
to 1ms to generate real bounded failures quickly. The production 20-second limit is
unchanged. Run retry uses the existing authorized enqueue portion of the run-retry
command and fresh request-scoped sessions after rejected commands. No retry allowlist
was broadened and no budget/timestamp was rewritten with arbitrary SQL.

Controlled worker death is after prepare and before native parsing; it does not prove
supervisor hard-crash reaping during an active hostile parser. The abandoned historical
run is retained. Exactly-once Redis delivery, instant revocation and multi-host failover
are not claimed. Queue recovery continues to depend on current job generation/state.

All original-byte assertions passed across the eight job workflows. All **nine**
workspace audit chains pass verification with mandatory v2 context binding. Detailed
[timers](real-service-recovery-2026-11-21/timings.json) and
[audit checks](real-service-recovery-2026-11-21/audit-checks.json) are retained.
Initial failed prototype runs remain in the private task evidence area and are not
relabeled green; the committed JUnit records identify the final successful executions.

## Reproduce / resume the retained local session

Prerequisites: the existing Ubuntu-24.04 non-root UID 1000 session, running user
systemd, cgroup v2 with delegated CPU/memory/PID controllers, subordinate UID/GID
100000:65536, seccomp, native ext4 checkout and isolated venv. Retain the task-local
Podman/runtime profile, the exact strict processor image above, both service image
IDs in the image metadata, and the private owned fixture state/data directories.
A changed kernel, runtime, image or source requires the affected gates to be rerun.
No additional OS, Windows feature, daemon package or BIOS setting was installed here.
Each fixture has its own transient user service so test-runner cgroup cleanup cannot
remove a rootless network helper. Normal control-group cleanup remains enabled.

```sh
# From Windows: wsl.exe -d Ubuntu-24.04
cd /home/venuvikaas/civictrace-linux-acceptance-20261121/CivicTrace
. ../runtime-env.sh
. ../appliance-env.sh
. .venv/bin/activate
state=/home/venuvikaas/civictrace-service-acceptance-20261121/civictrace-services-g25n3kbu/state.json
python -B scripts/disposable_services.py resume --state "$state"
python -B scripts/verify_service_recovery.py --state "$state"
CIVICTRACE_POSTGRES_TEST_STATE=/home/venuvikaas/civictrace-service-acceptance-20261121/civictrace-services-g25n3kbu/postgres/state.json python -B -m pytest -q tests/test_postgres_runtime.py tests/test_rls_postgres.py --tb=short --show-capture=no
python -B scripts/verify_processing_isolation.py
python -B scripts/disposable_services.py stop --state "$state"
```

A fresh fixture uses `disposable_services.py start --parent <existing-native-parent>`
with `--postgres-image sha256:<local-image-ID>` and `--redis-image sha256:<local-image-ID>`.
Review/pull images as trusted setup separately; the helper never pulls. State/config
files contain generated **test-only** secrets and remain local under mode-700 roots /
mode-600 files (the PostgreSQL bootstrap file is mode 400). Do not commit or copy them
into handoff artifacts. Use the container helper, not the native-binary cluster stop
command, for this backend. Logs/reports contain no credential values.

Both services were observed healthy after recovery and then stopped for handoff.
Their private synthetic data/configuration are retained; no parser containers remain.
[Final runtime state](real-service-recovery-2026-11-21/final-runtime-state.json) records shutdown.

## Acceptance boundaries still open

This is an authenticated **plaintext loopback** test broker, not production TLS/ACL
acceptance. Production certificate validation/rotation, least-privilege Redis ACLs,
remote/HA outages, actual deployment identities, shared encrypted session Redis,
real provider-neutral OIDC with an exact HTTPS callback, production secrets,
independent-cluster backup/PITR/object retention/signing-key recovery and independent
security/release review remain unverified. The user selected continued local fixtures;
no identity vendor/account, cloud resource or infrastructure credential was invented.

The Windows checkout stays clean at aa221bf; all **30 protected Riverside files**
remain hash-identical with no SQLite companions. No Riverside processing, migration,
export or evidence approval occurred. Model registry/held-out accounting remain intact.
No main merge, CivicTrace deployment or publication occurred.
