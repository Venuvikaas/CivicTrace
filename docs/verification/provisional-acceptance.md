# Acceptance evidence and provisional computations

Baseline `24d6471a8843adb4539f3945eabf9931380dbb5f`.

| Gate | Recorded evidence | Acceptance still required |
| --- | --- | --- |
| Default Python suite | Hosted CI on `8102c5ed` reported 1,386 passed and 622 skipped. The reviewer reported the same totals. [Hosted run](https://github.com/Venuvikaas/CivicTrace/actions/runs/46177136324) | The hosted output and reviewer summary contain no per-test skip inventory. Attach JUnit with node IDs and skip reasons to the next full run. |
| PostgreSQL, RLS, audit, queue and logical restore | The reviewer reported 516 passes on disposable PostgreSQL 16. The repository separately records a historical 516-pass run. [Gate selector](../../scripts/run_postgres_tests.py) · [Historical result](../metadata-query-cost-verification.md) | The reviewer supplied aggregate counts. A JUnit report and commit are needed to prove the exact intersection with the 622 skips. |
| Evaluation runner | The reviewer reported 23 passes after installing dependencies. The runner tests are in `tests/test_evals_runner.py`. [Evaluation integrity](../evaluation-integrity-verification.md) | Preserve the distinction between runner tests, model quality, and the locked release split. |
| Linux containment | 27 passing probes on the recorded processor fixture. [Test cases](linux-containment-2026-11-21/linux-containment.xml) · [Code and runtime identities](linux-containment-2026-11-21/acceptance.json) | Run the probes on the selected final image and Linux runtime with zero skips. |
| Browser identity | 23 passing tests with a local HTTPS issuer and TLS Redis. [Test cases](local-browser-identity-2026-11-21/identity-final.xml) · [Fixture and code identities](local-browser-identity-2026-11-21/acceptance.json) | Verify the registered issuer, trusted HTTPS ingress and shared session storage on the intended target. |
| Packaged frontend | Historical packaged browser and rootless image runs. The reviewer reported skipping the frontend on Node 22. [Packaged browser record](packaged-web-2026-11-21.md) · [Image record](rootless-web-image-2026-11-21.md) | Run the current frontend with the project's Node 24 profile and exercise the changed browser workflows. |
| Physical recovery | Six passing local physical restore/WAL cases on recorded images. [Test cases](physical-recovery-2026-11-21/physical-recovery.xml) · [Code and image identities](physical-recovery-2026-11-21/acceptance.json) | Verify final-image recovery, off-host storage and managed signing-key recovery on the intended infrastructure. |

The reviewer’s estimate of roughly 105 remaining skips is useful for planning.
The exact remaining set requires comparing node IDs from runs on the same
commit. The PostgreSQL gate deliberately deselects SQLite cases and includes
tests that can also run in other profiles, so counts alone cannot establish
the difference. Record the command, source commit, environment, image or
model digest where applicable, and pass, skip or deselection for each case.

## Provisional calculation coverage

The canonical API journey creates and verifies a signed disclosure. It then
creates an approved package awaiting build and submits a replacement calculation
with the same values and one missing verification ID. Replay must match the
stored digest and leave the replacement provisional. Review readiness must
identify the unresolved computation. Claim approval and new export requests
must fail, the previously ready package must be denied on download, and the
previously approved pending package must fail its build on readiness.
[Canonical regression](../../tests/test_phase12_canonical.py)

Existing focused tests exercise the initial challenge transition, the corrected
and verified successor calculation, stale extraction and correction evidence,
and reviewer revocation. [Review transition](../../tests/test_phase10_review.py)
· [Verification checks](../../tests/test_p1_evidence_verification.py)

An offline verifier can still verify the cryptographic integrity of bytes
already downloaded before review became stale. Current download authorization
is enforced by the application. [Export implementation](../../civictrace/application/export.py)
