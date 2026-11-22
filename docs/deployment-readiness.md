# CivicTrace deployment-readiness handoff

**Current acceptance update:** local implementation review and hosted CI now pass. Production release remains HOLD. See the [current approval checklist](verification/release-approval-2026-11-22.md). Earlier review/evidence below remains historical.

## Security review: confirmed false pass repaired; release on HOLD — 22 November 2026

A separately authorized GPT-6.2 Astra reviewer found a HIGH false-pass defect in the
earlier JSON-only security gate. Code `89e51c08a078cfb3c3396d553daae2093bd10b02` withdraws those
security flags and requires fixed-policy fresh scanning with pinned inputs and private
analysis caches. **16 regression checks pass**; actual fresh scans of all four images
correctly refuse clearance on **294 records / 39 unique CVEs**. Vendor/source versions
and the three scanner-critical CVEs are reviewed in [the approval decision](verification/security-review-2026-11-22.md).
Independent re-review was incomplete at this checkpoint because Astra reached its service usage limit.
**No release approval is granted**; production targets, signer/recovery infrastructure
and independent/human sign-off remain unverified. Earlier dated records are historical.

## Runtime inventories and measured remediation — 22 November 2026

Code `a362dc2458076e5b273b1e7232eae543314c17c3` clears **82 fixable high/critical package findings**
and all remaining available scanner fixes in the four recorded images. **75 targeted
checks pass**, zero failures/errors/skips. Current image SBOMs, scanner signature/DB
provenance and exact image IDs are recorded in [the measured handoff](verification/image-security-2026-11-22.md).
The strict release gate **still fails** on 294 raw high/critical records; vendor
applicability/exception review, native-code review, approved image signing and independent
security/release review remain open alongside real production services/OIDC/TLS/secrets,
deployment-host containment and independent backup/signing-key recovery. No production
security acceptance or deployment is claimed. Earlier dated results remain historical.

## Physical WAL recovery and native geometry repair — 21 November 2026

Code `49c3592b59f455d8cfe4a3c737240c8d0a05ec79` passes **6 actual physical backup/WAL recovery checks**,
**2 exact native table geometry checks**, **27 strict containment probes**, **3 actual
poisoned-output checks** and **53 affected processing checks**, zero failures/errors/skips.
The repair retains detected PDF-cell coordinates; a new immutable processing image
was verified without changing old evidence or promoting models. Recovery reaches a
named post-backup WAL point in a separate owned cluster with the source stopped,
restores roles/RLS/audits/externally trusted signed objects, and refuses corrupted or
incomplete inputs. [Measured record and next-session prerequisites](verification/physical-recovery-2026-11-21.md).
This is local same-host synthetic recovery. Independent failure-domain/production
backup, object retention, signing-key recovery and real deployment services/IdP/secrets,
image security and independent review remain open. Earlier dated records are historical.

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

## Local browser identity follow-up — 21 November 2026

Code `58ee936e05dd0516f1ea3b0ee1cbf62870de4255`, branch
`p3/local-browser-identity-20261121`: **23 real HTTPS protocol/TLS Redis/two-auth-process
checks and 73 affected auth regressions pass**, without failures/errors/skips. See
[the measured record and acceptance checklist](verification/local-browser-identity-2026-11-21.md).
The local issuer/API are controlled fixtures; the adapter does not accept registered
OIDC, packaged Next/browser/ingress, deployment services, recovery infrastructure or
independent review. Production auth/proxy and schema are unchanged. Earlier records follow.

## Local real-service follow-up — 21 November 2026

Code `34f13524003cb49466667c75fee9636121f1f8e2`, branch
`p2/real-service-recovery-20261121`: **9 actual Redis/restricted-PostgreSQL process
checks, 428 PostgreSQL role/RLS checks and 27 strict containment probes pass**,
with no failures/errors/skips. See [the measured service record](verification/real-service-recovery-2026-11-21.md).
Queued cancellation/revocation, real acknowledgement/commit gaps, unchanged
60/80-second recovery timing, finite attempts and immutable originals/audits are
exercised on owned local fixtures. This does not accept production Redis TLS/ACLs,
real provider-neutral OIDC/session infrastructure, PITR/key recovery, HA or
independent review. No main merge or deployment occurs. Earlier dated records follow.

## Linux follow-up — 21 November 2026

The repaired dedicated branch `p1/linux-containment-acceptance-20261121`, code
`714c2814b9adb9670a0da408d5fc44612941a216`, now passes the actual strict Linux gate: **27/0/0**.
Three real-container malformed/forged-output atomic-rejection checks, actual
resource counters and 46 affected application checks also pass. See
[Linux acceptance](verification/linux-containment-2026-11-21.md). This result applies
to that follow-up and pinned image; aa221bf was preserved and no main merge occurred.

Actual production PostgreSQL, broker/session Redis, real provider-neutral OIDC,
TLS/secrets, independent-cluster backup/PITR/signing-key recovery, image security
and independent release review remain open. The dated handoff below is retained
as its original historical record. No deployment or publication is accepted.

10 November 2026. Latest verified code checkpoint:
**5ba48df9a91db52ffa6f82fe75ab779e09b5152b**. Local follow-up branch:
p3/deployment-readiness-handoff. No remote push, shared merge or deployment.

**The local build and repair stages are checkpointed. Production acceptance remains
open at the real environment/service and independent-review boundaries.** This
continues the order agreed in “Research UI Vibecoding”; provider-neutral OIDC remains
the selected identity integration. No vendor, account, credential or paid resource
has been selected on the user's behalf.

## Current evidence

| Stage | Local checkpoint/evidence | Acceptance boundary |
|---|---|---|
| Framework and production identity interfaces | Next 16.4.6; neutral confidential OIDC/PKCE, encrypted shared sessions, CSRF and packaged startup policy | Actual IdP, session Redis, TLS and multi-replica operation remain unconfigured/unverified |
| Transactions, revocation, RLS and chained audit | Existing command/audit checkpoints; most recent full restricted PostgreSQL record: 516 passing checks | Independent review and actual deployment identities/grants still required |
| Queue recovery | 1dcf0d4; bounded receipt-confirmed dispatch, exact job binding, finite leases, generation checks and bounded redelivery | Actual Redis outage/ack-window/worker-loss acceptance remains unexecuted |
| Operational recovery | 59ef249; synthetic PostgreSQL logical restore of 80 tables/238 rows, 9 files, 4 audit chains and one externally trusted signed export | Same-cluster logical recovery does not prove production PITR, cluster loss, S3/Object Lock or KMS recovery |
| Scoped query cost | 63f2a5f; twelve-version metadata SELECT count reduced from 25 to 3 on SQLite and restricted PostgreSQL | Production load/capacity not inferred |
| Truthful evaluation | 42f688b; durable exact inputs/control, actual replay equality, typed output and measured cross-case API probe | No held-out release allowance consumed |
| Actual local retrieval models | 1fef7ed; pinned offline Qwen3 0.6B embedding/reranker, repeated clean-commit GPU measurements; 179 affected tests pass with no skips | Neither model promoted; recall-gain/confidence requirements unmet; visual/generative/production OCR acceptance remains open |
| Frontend lifetimes and full lint | 3f9966c; 350 unit tests, strict zero-warning lint/types, production build, 22 presentation journeys and a real synthetic native-PDF P1 journey pass | One explicit unconfigured local-AI browser profile skip; presentation fixtures are not real IdP/cryptography acceptance |
| Development dependency security | 5ba48df; clean lock install, full/production-only npm audits zero, 79 production lock entries unchanged; 350 tests/build/22 presentation journeys pass | Audit claim is scoped to the current npm catalog and recorded Node runtime |

The model comparison is development evidence on 30 queries: fused recall@5/MRR
0.9111/0.8222, real embedding 0.6333/0.6167, fusion plus real reranker
0.9111/0.8556. The repeated clean-commit runs reproduce aggregate and per-query quality metrics.
Candidate handles/order were not exported, so full ranking-order repeatability
is not claimed. The higher MRR does not satisfy the existing 0.05 recall-gain and
confidence requirement. Default serving/model registry state remains unchanged.

## Actual final preflight

At 5ba48df, with strict processing selected and unsafe fixture acknowledgements
removed, the command was:

```text
python -B scripts/verify_processing_isolation.py
```

Actual result: **exit 1**,
`BLOCKED: sandbox_unavailable; no actual Linux containment result`.
No containment probe passed in this preflight; the gate refused before executing
the suite. The earlier 27-skipped Windows suite remains unaccepted. It has not been
relabeled as Linux evidence. Strict processing did not fall back to unsafe/native
execution. Windows synthetic fixture runs are separate compatibility records.

## Next required acceptance environment

Use an explicitly provided, reviewed **non-root Linux session** with local rootless
Podman 5.x, delegated cgroup-v2 controls, subordinate UID/GID mappings and seccomp.
Use a fresh disposable checkout at the reviewed current release-candidate SHA.
Do not copy Riverside evidence, runtime .env files, database credentials or signing
keys. The historical a39719a reproduction in the isolation runbook proves only that
older checkpoint; final release acceptance must run the current reviewed candidate.

Follow docs/runbooks/processing-isolation.md to build the appliance, record its
immutable image digest and actual runtime/kernel identity, then execute the strict
gate. Require **27 actual passes and zero skipped containment probes**. Preserve
logs/JUnit and image identity. Do not use privileged/rootful containers, host
namespace/mount/runtime-socket access or unsafe processing as a replacement.
No host installation, optional-feature enablement, reboot or remote resource was
performed by this handoff.

On explicitly supplied disposable deployment services, complete these remaining
acceptance records in order:

1. **Production PostgreSQL identities:** validate the frozen schema/owner/FORCE-RLS
   contract and separate runtime, identity-issuer, maintenance and migration roles.
   Re-run the applicable restricted-role/revocation/concurrency/audit gates against
   that environment, without reusing real case data or startup schema creation.
2. **Actual Redis broker/worker recovery:** follow docs/runbooks/queue-delivery.md
   for real enqueue/consume, outage before acknowledgement, death after receipt but
   before SQL commit, acknowledged delivery loss, worker generation expiry,
   duplicate delivery, cancellation/revocation and attempt exhaustion. Preserve
   original bytes/audit and prove no duplicate imports. Do not clear shared Redis.
3. **Provider-neutral browser identity:** follow docs/runbooks/browser-identity.md
   using the registered exact HTTPS origin/callback, real issuer/client/audience,
   token validation, dedicated TLS session Redis/ACLs and secret-managed encryption
   key. Verify login, expiry/replay, CSRF/logout, API 401/403 and store outages across
   replicas. A fake issuer or disabled browser-auth profile does not accept this
   stage. No vendor selection is required to retain the current neutral code.
4. **Production restore/key infrastructure:** follow docs/runbooks/restore-drills.md
   and operations.md for independent-cluster/PITR, versioned/locked objects and
   managed signing-key recovery/rotation. Require row/object hashes, RLS, audit
   chain and externally trusted signature checks after restore.
5. **Independent release review:** preserve the separation between implementation,
   self-review and actual independent security/authorization/provenance/model
   acceptance. Re-run affected checks for discovered repairs. The existing locked
   held-out evaluation allowance is not consumed casually; a real release run must
   follow its existing one-run accounting and unchanged quality floors.

Only after those records pass should a reviewed deployment/publish action be made
concrete for approval. These instructions do not initiate deployment, publish
secrets, grant membership, approve evidence/reviews/exports or promote a model.

## Preservation and retained environment

All **30 protected Riverside files** remain hash-identical to the original inventory;
there are no new SQLite companion files. Frozen migrations 0015/0016, canonical
dataset labels, gates and the locked release ledger were preserved throughout the
current follow-up. No real evidence was processed, migrated, reviewed or exported.

The isolated GPU environment and verified public model cache are retained under
the task's owned work area; all 75 recorded core Python package versions remain
unchanged and Torch is absent from the project environment. The disposable local
PostgreSQL server was stopped after passing checks, retaining its synthetic files.
Browser/API helper process trees stopped and ports 3000/8000 were free. The temporary
baseline dependency junction was removed without touching the primary dependencies.

Detailed records: local-model-benchmark-verification.md,
frontend-lifecycle-verification.md, development-tool-security-verification.md,
queue-delivery-verification.md, operational-restore-verification.md and their
referenced runbooks. These records describe executed evidence and explicit gaps,
not independent production certification.
